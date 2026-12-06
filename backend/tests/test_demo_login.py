"""Comprehensive unit and security tests for server-brokered Demo Visitor Login.

Verifies:
1. Fail-closed defaults (``DEMO_LOGIN_ENABLED=false`` -> disabled status & HTTP 404),
   admin-email collision protection, and minimum 12-char password policy.
2. Isolation of synthetic offline test users (``local-demo-user``) from live demo
   restrictions.
3. Prevention of first-user admin bootstrap escalation and automatic demotion of
   any drifted admin role on the demo visitor profile.
4. Server-brokered ``authenticate_demo_visitor`` & ``POST /api/auth/demo-login``
   anti-caching headers, self-healing Admin API password recovery on drift,
   admin ``SUSPENDED`` enforcement, and zero secret leakage in responses/logs.
5. IP-only and global rate-limit enforcement resistant to spoofed
   ``Authorization: Bearer`` headers.
6. Display-name immutability against shared-account profile graffiti.
7. Exact enforcement of the Demo Account Permission Matrix across Prompts,
   Regression, Labeling, Excel, and scoped Review documents while preserving
   full permissions for regular approved non-demo ``USER`` accounts.
"""
from datetime import datetime, timezone
import json
import logging
import os
import sys
import time
from types import SimpleNamespace
from typing import Any, Dict, List, Optional
from unittest.mock import AsyncMock, patch

# Allow running cleanly even if openpyxl is absent in minimal test runners
if "openpyxl" not in sys.modules:
    from unittest.mock import MagicMock

    sys.modules["openpyxl"] = MagicMock()
    sys.modules["openpyxl.styles"] = MagicMock()
    sys.modules["openpyxl.utils.exceptions"] = MagicMock()

import httpx
import jwt
import pytest
import sniffio
from fastapi import HTTPException, Response
from fastapi.routing import APIRoute

from api.dependencies.auth import get_current_user, require_non_demo_user
from api.rate_limit import RateLimiter
from api.routes import auth as auth_route
from api.routes import documents as documents_route
from api.routes import excel as excel_route
from api.routes import prompts as prompts_route
from api.routes import regression as regression_route
from config import get_settings
from models.user import UserProfile, UserRole, UserStatus
from schemas.document import DocumentUpdateRequest
from services.auth import demo_service, user_service

TEST_JWT_SECRET = "billingstream-demo-login-test-secret-32chars"
DEMO_EMAIL = "demo@billingstream.local"
DEMO_PASSWORD = "SuperStrongDemoPassword#2026"
ADMIN_EMAIL = "admin@billingstream.local"


def _run_coro(coro):
    """Drives a pure in-memory coroutine without opening OS socketpairs.

    Binds ``sniffio.current_async_library_cvar`` to ``"asyncio"`` so
    ``httpx==0.27.x`` ``AsyncClient`` (used in CI) detects an active async
    context identically to ``httpx>=0.28``.
    """
    token = sniffio.current_async_library_cvar.set("asyncio")
    try:
        coro.send(None)
    except StopIteration as stop:
        return stop.value
    finally:
        sniffio.current_async_library_cvar.reset(token)
        coro.close()
    raise AssertionError("Coroutine yielded unexpectedly for I/O in synchronous test")


async def _inline_to_thread(fn, *args, **kwargs):
    """Test helper executing ``asyncio.to_thread`` targets inline."""
    return fn(*args, **kwargs)


def _configure_demo(monkeypatch: pytest.MonkeyPatch, *, enabled: bool = True, email: str = DEMO_EMAIL, password: str = DEMO_PASSWORD) -> None:
    """Sets deterministic Supabase and Demo Visitor config on the singleton Settings."""
    settings = get_settings()
    monkeypatch.setattr(settings, "demo_login_enabled", enabled)
    monkeypatch.setattr(settings, "demo_user_email", email)
    monkeypatch.setattr(settings, "demo_user_password", password)
    monkeypatch.setattr(settings, "demo_user_full_name", "מבקר דמו (Demo Visitor)")
    monkeypatch.setattr(settings, "initial_admin_email", ADMIN_EMAIL)
    monkeypatch.setattr(settings, "supabase_url", "https://example.supabase.co")
    monkeypatch.setattr(settings, "supabase_anon_key", "anon-test-key")
    monkeypatch.setattr(settings, "supabase_service_role_key", "service-role-test-key")
    monkeypatch.setattr(settings, "supabase_jwt_secret", TEST_JWT_SECRET)


def _make_jwt(sub: str, email: str, full_name: str = "Visitor") -> str:
    """Builds a signed HS256 JWT conforming to Supabase GoTrue claims."""
    return jwt.encode(
        {
            "sub": sub,
            "email": email,
            "exp": int(time.time()) + 3600,
            "user_metadata": {"full_name": full_name},
            "app_metadata": {"provider": "email"},
        },
        TEST_JWT_SECRET,
        algorithm="HS256",
    )


def _route_dependencies(router: Any, path: str, method: str) -> List[Any]:
    """Extracts declared FastAPI dependency callables on a specific route."""
    for route in router.routes:
        if isinstance(route, APIRoute) and route.path == path and method.upper() in route.methods:
            return [dep.call for dep in route.dependant.dependencies]
    raise AssertionError(f"Route {method} {path} not found")


# ---------------------------------------------------------------------------
# 1. Fail-closed configuration & guardrails
# ---------------------------------------------------------------------------

def test_demo_disabled_fails_closed_status_and_login(monkeypatch: pytest.MonkeyPatch) -> None:
    """When DEMO_LOGIN_ENABLED=false, demo-status reports False and demo-login raises 404."""
    _configure_demo(monkeypatch, enabled=False)

    status_resp = Response()
    status_body = _run_coro(auth_route.get_demo_status(status_resp))
    assert status_body.enabled is False
    assert status_resp.headers["Cache-Control"] == "no-store"

    login_resp = Response()
    mock_db = AsyncMock()
    with pytest.raises(HTTPException) as exc_info:
        _run_coro(auth_route.demo_login(response=login_resp, db=mock_db))
    assert exc_info.value.status_code == 404
    assert login_resp.headers["Cache-Control"] == "no-store"
    assert login_resp.headers["Pragma"] == "no-cache"


def test_admin_email_collision_and_weak_password_fail_closed(monkeypatch: pytest.MonkeyPatch) -> None:
    """Demo email cannot equal INITIAL_ADMIN_EMAIL and password must be >= 12 chars."""
    settings = get_settings()

    _configure_demo(monkeypatch, enabled=True, email=ADMIN_EMAIL.upper(), password=DEMO_PASSWORD)
    assert settings.is_demo_configured is False
    assert settings.is_demo_email(ADMIN_EMAIL) is False

    _configure_demo(monkeypatch, enabled=True, email=DEMO_EMAIL, password="short-pw")
    assert settings.is_demo_configured is False

    _configure_demo(monkeypatch, enabled=True, email=DEMO_EMAIL, password=DEMO_PASSWORD)
    assert settings.is_demo_configured is True
    assert settings.is_demo_email("DEMO@BillingStream.local") is True


def test_synthetic_local_demo_user_is_isolated_from_demo_restrictions(monkeypatch: pytest.MonkeyPatch) -> None:
    """Offline test fixture identity ``local-demo-user`` is never flagged as a restricted visitor."""
    _configure_demo(monkeypatch, enabled=True, email=DEMO_EMAIL)
    synthetic = UserProfile(
        id="local-demo-user",
        email=DEMO_EMAIL,
        full_name="Local Demo User",
        role=UserRole.ADMIN,
        status=UserStatus.APPROVED,
    )
    assert demo_service.is_demo_user(synthetic) is False


# ---------------------------------------------------------------------------
# 2. First-user admin bootstrap escalation protection
# ---------------------------------------------------------------------------

def test_demo_user_never_bootstraps_to_admin_and_drifted_role_is_demoted(monkeypatch: pytest.MonkeyPatch) -> None:
    """Demo visitor JWT on a fresh DB without an admin gets USER (never ADMIN), and drifted ADMIN demotes."""
    _configure_demo(monkeypatch, enabled=True, email=DEMO_EMAIL)
    demo_uid = "supa-demo-uuid-100"
    demo_token = _make_jwt(demo_uid, DEMO_EMAIL, full_name="Custom Name Attempt")
    mock_db = AsyncMock()
    created_kwargs: Dict[str, Any] = {}

    async def fake_upsert(**kwargs):
        created_kwargs.update(kwargs)
        return UserProfile(
            id=kwargs["user_id"],
            email=kwargs["email"],
            full_name=kwargs["full_name"],
            role=kwargs["role"],
            status=kwargs["status"],
        )

    with patch("repositories.user_repository.has_approved_admin", new_callable=AsyncMock, return_value=False) as mock_has_admin, \
         patch("repositories.user_repository.get_user_by_id", new_callable=AsyncMock, return_value=None), \
         patch("repositories.user_repository.get_user_by_email", new_callable=AsyncMock, return_value=None), \
         patch("repositories.user_repository.upsert_user_profile", side_effect=fake_upsert):
        resolved = _run_coro(get_current_user(authorization=f"Bearer {demo_token}", db=mock_db))

    mock_has_admin.assert_not_awaited()
    assert resolved.role == UserRole.USER
    assert resolved.status == UserStatus.APPROVED
    assert created_kwargs["role"] == UserRole.USER
    assert created_kwargs["full_name"] == "מבקר דמו (Demo Visitor)"

    # Existing profile with drifted ADMIN role must be demoted back to USER
    drifted = UserProfile(
        id=demo_uid,
        email=DEMO_EMAIL,
        full_name="מבקר דמו (Demo Visitor)",
        role=UserRole.ADMIN,
        status=UserStatus.APPROVED,
    )
    with patch("repositories.user_repository.get_user_by_id", new_callable=AsyncMock, return_value=drifted):
        demoted = _run_coro(get_current_user(authorization=f"Bearer {demo_token}", db=mock_db))

    assert demoted.role == UserRole.USER
    mock_db.commit.assert_awaited_once()
    mock_db.refresh.assert_awaited_once_with(drifted)


# ---------------------------------------------------------------------------
# 3. Server-brokered login, self-healing, suspension & secret redaction
# ---------------------------------------------------------------------------

def test_authenticate_demo_visitor_self_heals_password_drift_without_logging_secrets(
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """Simulates password drift (400 invalid_grant) -> Admin API reset -> retry success with zero secret logs."""
    _configure_demo(monkeypatch, enabled=True)
    demo_uid = "supa-demo-uuid-999"
    state = {"token_calls": 0, "admin_updates": 0, "reset_payload": None}

    def handler(request: httpx.Request) -> httpx.Response:
        assert sniffio.current_async_library() == "asyncio"
        path = request.url.path
        if path == "/auth/v1/token":
            state["token_calls"] += 1
            if state["token_calls"] == 1:
                return httpx.Response(400, json={"error": "invalid_grant", "error_description": "Invalid login credentials"})
            return httpx.Response(
                200,
                json={
                    "access_token": "jwt-access-secret-token",
                    "refresh_token": "jwt-refresh-secret-token",
                    "expires_in": 3600,
                    "token_type": "bearer",
                    "user": {"id": demo_uid, "email": DEMO_EMAIL},
                },
            )
        if path == "/auth/v1/admin/users" and request.method == "POST":
            return httpx.Response(422, json={"msg": "User already registered"})
        if path == "/auth/v1/admin/users" and request.method == "GET":
            return httpx.Response(200, json={"users": [{"id": demo_uid, "email": DEMO_EMAIL}]})
        if path == f"/auth/v1/admin/users/{demo_uid}" and request.method == "PUT":
            state["admin_updates"] += 1
            state["reset_payload"] = json.loads(request.content.decode("utf-8"))
            return httpx.Response(200, json={"id": demo_uid, "email": DEMO_EMAIL})
        return httpx.Response(404)

    transport = httpx.MockTransport(handler)
    mock_db = AsyncMock()

    async def fake_upsert(**kwargs):
        return UserProfile(
            id=kwargs["user_id"],
            email=kwargs["email"],
            full_name=kwargs["full_name"],
            role=kwargs["role"],
            status=kwargs["status"],
        )

    caplog.set_level(logging.DEBUG)
    with patch("repositories.user_repository.get_user_by_email", new_callable=AsyncMock, return_value=None), \
         patch("repositories.user_repository.get_user_by_id", new_callable=AsyncMock, return_value=None), \
         patch("repositories.user_repository.upsert_user_profile", side_effect=fake_upsert):
        result = _run_coro(demo_service.authenticate_demo_visitor(mock_db, transport=transport))

    assert state["token_calls"] == 2
    assert state["admin_updates"] == 1
    assert state["reset_payload"]["password"] == DEMO_PASSWORD
    assert state["reset_payload"]["app_metadata"] == {"role": "user", "status": "approved", "is_demo": True}
    assert result.access_token == "jwt-access-secret-token"
    assert result.refresh_token == "jwt-refresh-secret-token"
    assert result.profile.role == UserRole.USER
    assert result.profile.status == UserStatus.APPROVED

    # Verify zero secret leakage in logs
    all_logs = "\n".join(r.getMessage() for r in caplog.records)
    assert DEMO_PASSWORD not in all_logs
    assert "jwt-access-secret-token" not in all_logs
    assert "jwt-refresh-secret-token" not in all_logs


def test_demo_login_route_sets_no_store_and_honors_suspension(monkeypatch: pytest.MonkeyPatch) -> None:
    """demo_login returns is_demo=True + no-store headers, and returns 403 when suspended."""
    _configure_demo(monkeypatch, enabled=True)
    demo_profile = UserProfile(
        id="supa-demo-uuid-123",
        email=DEMO_EMAIL,
        full_name="מבקר דמו (Demo Visitor)",
        role=UserRole.USER,
        status=UserStatus.APPROVED,
        created_at=datetime.now(timezone.utc),
    )
    mock_result = demo_service.DemoLoginResult(
        access_token="access-1",
        refresh_token="refresh-1",
        expires_in=3600,
        token_type="bearer",
        profile=demo_profile,
    )

    resp_ok = Response()
    mock_db = AsyncMock()
    with patch("api.routes.auth.authenticate_demo_visitor", new_callable=AsyncMock, return_value=mock_result):
        body = _run_coro(auth_route.demo_login(response=resp_ok, db=mock_db))

    assert resp_ok.headers["Cache-Control"] == "no-store"
    assert resp_ok.headers["Pragma"] == "no-cache"
    assert body.profile.is_demo is True
    assert body.profile.role == UserRole.USER

    # Suspended demo profile must fail closed with 403 before contacting Supabase
    suspended_profile = UserProfile(
        id="supa-demo-uuid-123",
        email=DEMO_EMAIL,
        full_name="מבקר דמו (Demo Visitor)",
        role=UserRole.USER,
        status=UserStatus.SUSPENDED,
    )
    with patch("repositories.user_repository.get_user_by_email", new_callable=AsyncMock, return_value=suspended_profile):
        with pytest.raises(demo_service.DemoAccountSuspendedError):
            _run_coro(demo_service.authenticate_demo_visitor(mock_db))


# ---------------------------------------------------------------------------
# 4. Rate limiting & display-name graffiti protection
# ---------------------------------------------------------------------------

def test_ip_and_global_rate_limiter_resist_spoofed_auth_headers() -> None:
    """IP-only and global limiters ignore spoofed Authorization headers on unauthenticated routes."""
    ip_limiter = RateLimiter(max_requests=2, window_seconds=60, use_credentials=False)
    for idx in range(2):
        req = SimpleNamespace(
            headers={"authorization": f"Bearer random-spoof-{idx}"},
            client=SimpleNamespace(host="203.0.113.10"),
        )
        _run_coro(ip_limiter(req))

    spoofed_third = SimpleNamespace(
        headers={"authorization": "Bearer random-spoof-999"},
        client=SimpleNamespace(host="203.0.113.10"),
    )
    with pytest.raises(HTTPException) as exc_ip:
        _run_coro(ip_limiter(spoofed_third))
    assert exc_ip.value.status_code == 429

    global_limiter = RateLimiter(max_requests=2, window_seconds=60, use_credentials=False, global_scope=True)
    _run_coro(global_limiter(SimpleNamespace(headers={}, client=SimpleNamespace(host="198.51.100.1"))))
    _run_coro(global_limiter(SimpleNamespace(headers={}, client=SimpleNamespace(host="198.51.100.2"))))
    with pytest.raises(HTTPException) as exc_global:
        _run_coro(global_limiter(SimpleNamespace(headers={}, client=SimpleNamespace(host="198.51.100.3"))))
    assert exc_global.value.status_code == 429


def test_sync_user_display_name_blocks_demo_graffiti(monkeypatch: pytest.MonkeyPatch) -> None:
    """POST /api/auth/sync-profile cannot rename the shared Demo Visitor account."""
    _configure_demo(monkeypatch, enabled=True)
    demo_user = UserProfile(
        id="supa-demo-uuid-123",
        email=DEMO_EMAIL,
        full_name="מבקר דמו (Demo Visitor)",
        role=UserRole.USER,
        status=UserStatus.APPROVED,
    )
    mock_db = AsyncMock()
    with patch("repositories.user_repository.update_user_full_name", new_callable=AsyncMock) as mock_update:
        result = _run_coro(user_service.sync_user_display_name(mock_db, demo_user, "Hacked Name"))

    mock_update.assert_not_awaited()
    assert result.full_name == "מבקר דמו (Demo Visitor)"


# ---------------------------------------------------------------------------
# 5. Finalized Demo Permission Matrix enforcement
# ---------------------------------------------------------------------------

def test_require_non_demo_user_and_route_locks(monkeypatch: pytest.MonkeyPatch) -> None:
    """All locked shared-state endpoints enforce ``require_non_demo_user`` and reject demo with 403."""
    _configure_demo(monkeypatch, enabled=True)

    demo_user = UserProfile(
        id="supa-demo-uuid-123",
        email=DEMO_EMAIL,
        full_name="מבקר דמו (Demo Visitor)",
        role=UserRole.USER,
        status=UserStatus.APPROVED,
    )
    regular_user = UserProfile(
        id="regular-approved-uuid",
        email="finance@company.co.il",
        full_name="Finance Operator",
        role=UserRole.USER,
        status=UserStatus.APPROVED,
    )

    # Dependency behavior: 403 for demo, pass for regular approved user
    with pytest.raises(HTTPException) as exc_demo:
        _run_coro(require_non_demo_user(current_user=demo_user))
    assert exc_demo.value.status_code == 403

    assert _run_coro(require_non_demo_user(current_user=regular_user)).id == regular_user.id

    # Verify Prompts route locks (Create, Activate, Delete, Enhance locked; GETs open)
    assert require_non_demo_user in _route_dependencies(prompts_route.router, "/", "POST")
    assert require_non_demo_user in _route_dependencies(prompts_route.router, "/{prompt_id}/activate", "POST")
    assert require_non_demo_user in _route_dependencies(prompts_route.router, "/{prompt_id}", "DELETE")
    assert require_non_demo_user in _route_dependencies(prompts_route.router, "/enhance", "POST")
    assert require_non_demo_user not in _route_dependencies(prompts_route.router, "/", "GET")
    assert require_non_demo_user not in _route_dependencies(prompts_route.router, "/{prompt_id}/technical", "GET")

    # Verify Regression & Labeling route locks (Run, Delete Run, Save Case locked; GETs open)
    assert require_non_demo_user in _route_dependencies(regression_route.router, "/run", "POST")
    assert require_non_demo_user in _route_dependencies(regression_route.router, "/runs/{run_id}", "DELETE")
    assert require_non_demo_user in _route_dependencies(regression_route.router, "/cases", "POST")
    assert require_non_demo_user not in _route_dependencies(regression_route.router, "/runs", "GET")
    assert require_non_demo_user not in _route_dependencies(regression_route.router, "/runs/compare", "GET")
    assert require_non_demo_user not in _route_dependencies(regression_route.router, "/cases", "GET")

    # Verify Excel manual sync locked while preview/download remain open
    assert require_non_demo_user in _route_dependencies(excel_route.router, "/sync", "POST")
    assert require_non_demo_user not in _route_dependencies(excel_route.router, "/preview", "GET")
    assert require_non_demo_user not in _route_dependencies(excel_route.router, "/download", "GET")


def test_review_document_scoping_for_demo_vs_regular_users(monkeypatch: pytest.MonkeyPatch) -> None:
    """Demo visitor can edit/delete own Sandbox uploads only; regular USER retains full access."""
    _configure_demo(monkeypatch, enabled=True)

    demo_user = UserProfile(
        id="supa-demo-uuid-123",
        email=DEMO_EMAIL,
        full_name="מבקר דמו (Demo Visitor)",
        role=UserRole.USER,
        status=UserStatus.APPROVED,
    )
    regular_user = UserProfile(
        id="regular-approved-uuid",
        email="finance@company.co.il",
        full_name="Finance Operator",
        role=UserRole.USER,
        status=UserStatus.APPROVED,
    )

    own_sandbox_doc = SimpleNamespace(
        id=101,
        original_filename="sandbox_upload.pdf",
        content_type="application/pdf",
        status="NEEDS_REVIEW",
        channel="sandbox",
        created_at=None,
        created_by_id=demo_user.id,
        extracted_data={"supplier_name": "ספק דמו", "total_amount": 118.0},
        issues=[],
        error=None,
        provider="mock",
        model="mock-v1",
        updated_at=None,
        updated_by=None,
        updated_by_id=None,
        stored_path="inbox/sandbox_upload.pdf",
    )
    showcase_doc = SimpleNamespace(
        id=102,
        original_filename="showcase_email.pdf",
        content_type="application/pdf",
        status="VALID",
        channel="email",
        created_at=None,
        created_by_id=None,
        extracted_data={"supplier_name": "ספק מערכת", "total_amount": 500.0},
        issues=[],
        error=None,
        provider="gemini",
        model="gemini-2.5-flash",
        updated_at=None,
        updated_by=None,
        updated_by_id=None,
        stored_path="inbox/showcase_email.pdf",
    )

    mock_db = AsyncMock()

    # 1. list_documents computes accurate can_modify without leaking created_by_id
    with patch("repositories.ingestion_repository.list_completed_documents", new_callable=AsyncMock, return_value=[own_sandbox_doc, showcase_doc]):
        demo_listed = _run_coro(documents_route.list_documents(status=None, limit=50, current_user=demo_user, db=mock_db))
        regular_listed = _run_coro(documents_route.list_documents(status=None, limit=50, current_user=regular_user, db=mock_db))

    assert [d["can_modify"] for d in demo_listed] == [True, False]
    assert all("created_by_id" not in d for d in demo_listed)
    assert [d["can_modify"] for d in regular_listed] == [True, True]

    # 2. Demo visitor blocked (403) when updating or deleting showcase document
    with patch("repositories.ingestion_repository.get_document_by_id", new_callable=AsyncMock, return_value=showcase_doc):
        with pytest.raises(HTTPException) as exc_patch:
            _run_coro(
                documents_route.update_document(
                    id=102,
                    updates=DocumentUpdateRequest(status="VALID"),
                    current_user=demo_user,
                    db=mock_db,
                )
            )
        assert exc_patch.value.status_code == 403

        with pytest.raises(HTTPException) as exc_del:
            _run_coro(documents_route.delete_document(id=102, current_user=demo_user, db=mock_db))
        assert exc_del.value.status_code == 403

    # 3. Demo visitor CAN update and delete its own Sandbox document
    with patch("repositories.ingestion_repository.get_document_by_id", new_callable=AsyncMock, return_value=own_sandbox_doc), \
         patch("api.routes.documents.sync_pending", new_callable=AsyncMock):
        upd_resp = _run_coro(
            documents_route.update_document(
                id=101,
                updates=DocumentUpdateRequest(status="VALID"),
                current_user=demo_user,
                db=mock_db,
            )
        )
    assert upd_resp["status"] == "ok"
    assert upd_resp["document"]["can_modify"] is True

    with patch("repositories.ingestion_repository.get_document_by_id", new_callable=AsyncMock, return_value=own_sandbox_doc), \
         patch("repositories.ingestion_repository.delete_document_and_claims", new_callable=AsyncMock) as mock_del_db, \
         patch("api.routes.documents.asyncio.to_thread", side_effect=_inline_to_thread), \
         patch("api.routes.documents.delete_stored_document"), \
         patch("api.routes.documents.get_excel_repository"):
        del_resp = _run_coro(documents_route.delete_document(id=101, current_user=demo_user, db=mock_db))
    assert del_resp == {"status": "ok", "message": "Document deleted"}
    mock_del_db.assert_awaited_once()
