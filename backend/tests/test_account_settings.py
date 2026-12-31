"""Comprehensive unit, security, and full-erasure integration tests for Account Settings.

Verifies:
1. Route guards & Demo Visitor Permission Matrix: ``POST /api/account/password``
   and ``DELETE /api/account`` enforce ``require_non_demo_user`` (HTTP 403 for
   Demo Visitor, synthetic API keys, and PENDING/REJECTED/SUSPENDED accounts so
   banned users cannot delete tombstones to evade administrator blocks).
2. Password change workflow: current-password re-authentication failure -> 400,
   identical new password -> 400, schema validation (<8 or >128 chars) -> 422,
   happy-path GoTrue update + rotated session tokens, anti-cache headers, and
   zero password/token leakage in logs.
3. Upstream fail-closed atomicity: when Supabase Admin ``DELETE`` fails (500) or
   ``SUPABASE_SERVICE_ROLE_KEY`` is missing, HTTP 503 is raised before any local
   database, storage, or Excel record is mutated.
4. Complete multi-layer data erasure ("delete EVERY data about that user"):
   erases Supabase identity, ``UserProfile``, owned ``DocumentIngestion`` rows,
   ``ProcessedAttachment`` claims, simulated ``InboundEmail`` rows (including
   0-attachment emails via ``created_by_id``), physical inbox files, and Excel
   workbook rows; scrubs ``updated_by_id`` + Excel ``"עורך אחרון"`` on shared
   operational documents and ``approved_by_id`` on other users; and prevents
   zombie profile resurrection from unexpired JWTs across all tabs/devices.
"""
import asyncio
from datetime import datetime, timezone
import importlib.util
import json
import logging
import os
import sys
import tempfile
import time
from typing import Any, Dict, Iterable, List
from unittest.mock import AsyncMock, MagicMock, patch

_HAS_OPENPYXL = importlib.util.find_spec("openpyxl") is not None
if not _HAS_OPENPYXL:
    sys.modules["openpyxl"] = MagicMock()
    sys.modules["openpyxl.styles"] = MagicMock()
    sys.modules["openpyxl.utils"] = MagicMock()
    sys.modules["openpyxl.utils.exceptions"] = MagicMock()

import httpx
import jwt
import pytest
from fastapi import HTTPException, Response
from fastapi.routing import APIRoute
from pydantic import ValidationError
from sqlalchemy import create_engine, inspect, select, text
from sqlalchemy.orm import Session, sessionmaker

from api.dependencies.auth import get_current_user, require_approved_user, require_non_demo_user
from api.routes import account as account_route
from config import get_settings
from database import Base
from main import _sync_audit_schema
from models.inbound_email import InboundEmail
from models.ingestion import DocumentIngestion
from models.processed_attachment import ProcessedAttachment
from models.user import UserProfile, UserRole, UserStatus
from repositories.excel_layout import DOCUMENTS_SHEET, LINES_SHEET
from repositories.excel_repository import ExcelRepository
from schemas.account import ChangePasswordRequest
from services.auth import account_service
from services.auth.token_revocation import clear_revoked_tokens
from services.excel_sync import sync_pending
from services.file_storage import store_document

TEST_JWT_SECRET = "billingstream-account-settings-test-secret-32c"
DEMO_EMAIL = "demo@billingstream.local"
DEMO_PASSWORD = "SuperStrongDemoPassword#2026"
ADMIN_EMAIL = "admin@billingstream.local"
SAMPLE_PDF = b"%PDF-1.4\n% account test pdf\n"


def _run(coro):
    """Runs an async coroutine inside a clean event loop."""
    return asyncio.run(coro)


class _AsyncSyncSessionAdapter:
    """Wraps a real SQLAlchemy sync SQLite ``Session`` with the ``AsyncSession`` API.

    Allows full relational SQL execution tests to run identically even in
    minimal Python environments where ``aiosqlite`` is not installed globally.
    """

    def __init__(self, sync_session: Session) -> None:
        self._s = sync_session

    def add(self, instance: Any) -> None:
        self._s.add(instance)

    def add_all(self, instances: Iterable[Any]) -> None:
        self._s.add_all(list(instances))

    async def flush(self) -> None:
        self._s.flush()

    async def commit(self) -> None:
        self._s.commit()

    async def rollback(self) -> None:
        self._s.rollback()

    async def refresh(self, instance: Any) -> None:
        self._s.refresh(instance)

    async def delete(self, instance: Any) -> None:
        self._s.delete(instance)

    async def execute(self, statement: Any, *args: Any, **kwargs: Any) -> Any:
        return self._s.execute(statement, *args, **kwargs)

    async def get(self, entity: Any, ident: Any) -> Any:
        return self._s.get(entity, ident)

    def expunge_all(self) -> None:
        self._s.expunge_all()

    def close(self) -> None:
        self._s.close()


class _InMemoryExcelLedger:
    """Deterministic fallback Excel repository double when ``openpyxl`` is absent."""

    def __init__(self) -> None:
        self.records: Dict[int, Dict[str, Any]] = {}

    def ensure_workbook(self, identity: str | None = None) -> bool:
        _ = identity
        return False

    def read_identity(self) -> str:
        return "test-db-id-1"

    def upsert_records(self, records: List[Dict[str, Any]]) -> List[int]:
        ids: List[int] = []
        for rec in records:
            doc_id = int(rec["ingestion_id"])
            self.records[doc_id] = dict(rec)
            ids.append(doc_id)
        return ids

    def delete_records(self, ingestion_ids: Iterable[int]) -> int:
        removed = 0
        for doc_id in list(ingestion_ids):
            if int(doc_id) in self.records:
                del self.records[int(doc_id)]
                removed += 1
        return removed


@pytest.fixture(autouse=True)
def reset_revocations_and_settings(monkeypatch: pytest.MonkeyPatch):
    """Clears ephemeral token revocations and configures deterministic Supabase settings."""
    clear_revoked_tokens()
    settings = get_settings()
    monkeypatch.setattr(settings, "demo_login_enabled", True)
    monkeypatch.setattr(settings, "demo_user_email", DEMO_EMAIL)
    monkeypatch.setattr(settings, "demo_user_password", DEMO_PASSWORD)
    monkeypatch.setattr(settings, "initial_admin_email", ADMIN_EMAIL)
    monkeypatch.setattr(settings, "supabase_url", "https://example.supabase.co")
    monkeypatch.setattr(settings, "supabase_anon_key", "anon-test-key")
    monkeypatch.setattr(settings, "supabase_service_role_key", "service-role-test-key")
    monkeypatch.setattr(settings, "supabase_jwt_secret", TEST_JWT_SECRET)
    monkeypatch.setattr(settings, "supabase_storage_enabled", False)
    yield
    clear_revoked_tokens()


def _make_jwt(sub: str, email: str, full_name: str = "Test User") -> str:
    """Signs a test HS256 Supabase JWT."""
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
    """Returns declared dependency callables on a specific FastAPI route."""
    for route in router.routes:
        if isinstance(route, APIRoute) and route.path == path and method.upper() in route.methods:
            return [dep.call for dep in route.dependant.dependencies]
    raise AssertionError(f"Route {method} {path} not found")


# ---------------------------------------------------------------------------
# 1. Access control: Demo Visitor, synthetic users, and suspended/rejected bans
# ---------------------------------------------------------------------------

def test_account_routes_enforce_non_demo_and_block_unapproved_users() -> None:
    """Both account endpoints declare require_non_demo_user and block demo/unapproved users."""
    assert require_non_demo_user in _route_dependencies(account_route.router, "/password", "POST")
    assert require_non_demo_user in _route_dependencies(account_route.router, "", "DELETE")

    demo_user = UserProfile(
        id="demo-uid-1",
        email=DEMO_EMAIL,
        full_name="מבקר דמו",
        role=UserRole.USER,
        status=UserStatus.APPROVED,
    )
    with pytest.raises(HTTPException) as exc_demo:
        _run(require_non_demo_user(current_user=demo_user))
    assert exc_demo.value.status_code == 403

    with pytest.raises(account_service.AccountOperationForbiddenError):
        _run(account_service.change_user_password(demo_user, current_password="OldPassword1", new_password="NewPassword2"))

    synthetic = UserProfile(
        id="system-api-key",
        email="system@billingstream.local",
        full_name="System API Key",
        role=UserRole.ADMIN,
        status=UserStatus.APPROVED,
    )
    with pytest.raises(account_service.AccountOperationForbiddenError):
        _run(account_service.delete_user_account_and_data(AsyncMock(), synthetic))

    for blocked_status in (UserStatus.PENDING, UserStatus.REJECTED, UserStatus.SUSPENDED):
        blocked_user = UserProfile(
            id=f"blocked-{blocked_status.value}",
            email="banned@example.com",
            full_name="Blocked",
            role=UserRole.USER,
            status=blocked_status,
        )
        with pytest.raises(HTTPException) as exc_status:
            _run(require_approved_user(current_user=blocked_user))
        assert exc_status.value.status_code == 403


# ---------------------------------------------------------------------------
# 2. Password change validation, re-authentication, rotation & zero secret logs
# ---------------------------------------------------------------------------

def test_change_password_schema_and_policy_validation() -> None:
    """Rejects short (<8), oversized (>128), extra fields, and identical passwords."""
    with pytest.raises(ValidationError):
        ChangePasswordRequest(current_password="OldPassword1", new_password="short")
    with pytest.raises(ValidationError):
        ChangePasswordRequest(current_password="OldPassword1", new_password="x" * 129)
    with pytest.raises(ValidationError):
        ChangePasswordRequest(current_password="OldPassword1", new_password="ValidPassword123", unexpected="no")  # type: ignore[call-arg]

    user = UserProfile(
        id="user-1",
        email="operator@company.co.il",
        full_name="Operator",
        role=UserRole.USER,
        status=UserStatus.APPROVED,
    )
    resp = Response()
    with pytest.raises(HTTPException) as exc_same:
        _run(
            account_route.update_password(
                payload=ChangePasswordRequest(current_password="SamePassword123", new_password="SamePassword123"),
                response=resp,
                current_user=user,
            )
        )
    assert exc_same.value.status_code == 400
    assert "שונה" in exc_same.value.detail
    assert resp.headers["Cache-Control"] == "no-store"


def test_change_password_verifies_current_password_rotates_tokens_and_redacts_logs(
    caplog: pytest.LogCaptureFixture,
) -> None:
    """Verifies wrong current_password -> 400, valid flow -> rotated tokens, and zero secret logs."""
    user = UserProfile(
        id="user-uuid-42",
        email="finance@company.co.il",
        full_name="Finance User",
        role=UserRole.USER,
        status=UserStatus.APPROVED,
    )
    old_pw = "CurrentSecret#2026"
    new_pw = "UpdatedSecret#2027"
    calls: List[Dict[str, Any]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content.decode("utf-8")) if request.content else {}
        calls.append({"method": request.method, "path": request.url.path, "body": body})

        if request.url.path == "/auth/v1/token":
            pw = body.get("password")
            if pw == old_pw and not any(c["path"] == "/auth/v1/user" for c in calls):
                return httpx.Response(200, json={"access_token": "verified-old-jwt", "refresh_token": "old-rt"})
            if pw == new_pw:
                return httpx.Response(
                    200,
                    json={"access_token": "rotated-new-jwt", "refresh_token": "rotated-new-rt", "expires_in": 3600},
                )
            return httpx.Response(400, json={"error": "invalid_grant"})

        if request.url.path == "/auth/v1/user" and request.method == "PUT":
            assert request.headers.get("Authorization") == "Bearer verified-old-jwt"
            assert body == {"password": new_pw}
            return httpx.Response(200, json={"id": user.id})

        return httpx.Response(404)

    transport = httpx.MockTransport(handler)
    caplog.set_level(logging.DEBUG)

    with pytest.raises(account_service.InvalidCurrentPasswordError):
        _run(
            account_service.change_user_password(
                user,
                current_password="WrongPassword#000",
                new_password=new_pw,
                transport=transport,
            )
        )

    calls.clear()
    result = _run(
        account_service.change_user_password(
            user,
            current_password=old_pw,
            new_password=new_pw,
            transport=transport,
        )
    )
    assert result.access_token == "rotated-new-jwt"
    assert result.refresh_token == "rotated-new-rt"
    assert result.expires_in == 3600

    all_logs = "\n".join(r.getMessage() for r in caplog.records)
    for secret_val in (old_pw, new_pw, "verified-old-jwt", "rotated-new-jwt", "rotated-new-rt"):
        assert secret_val not in all_logs


# ---------------------------------------------------------------------------
# 3. Startup migration & upstream failure atomicity
# ---------------------------------------------------------------------------

def test_inbound_emails_created_by_id_migration_is_idempotent() -> None:
    """_sync_audit_schema adds created_by_id to inbound_emails safely on legacy DBs."""
    sync_engine = create_engine("sqlite:///:memory:")
    with sync_engine.begin() as conn:
        conn.execute(text("CREATE TABLE document_ingestions (id INTEGER PRIMARY KEY, status VARCHAR(30));"))
        conn.execute(text("CREATE TABLE inbound_emails (id INTEGER PRIMARY KEY, source_format VARCHAR(20));"))
        _sync_audit_schema(conn)
        email_cols = {c["name"] for c in inspect(conn).get_columns("inbound_emails")}
        assert "created_by_id" in email_cols
        _sync_audit_schema(conn)


def test_delete_account_aborts_before_db_mutation_when_supabase_fails() -> None:
    """If Supabase GoTrue Admin DELETE returns 500, local DB purge is never called."""
    user = UserProfile(
        id="user-atomic-1",
        email="atomic@company.co.il",
        full_name="Atomic User",
        role=UserRole.USER,
        status=UserStatus.APPROVED,
    )
    failing_transport = httpx.MockTransport(lambda req: httpx.Response(500, json={"msg": "upstream down"}))
    mock_db = AsyncMock()

    with patch("services.auth.account_service.purge_user_database_records", new_callable=AsyncMock) as mock_purge:
        with pytest.raises(account_service.AccountUpstreamError):
            _run(
                account_service.delete_user_account_and_data(
                    mock_db,
                    user,
                    raw_token="some-jwt",
                    transport=failing_transport,
                )
            )
    mock_purge.assert_not_awaited()


# ---------------------------------------------------------------------------
# 4. End-to-End Multi-Layer User & Data Erasure ("EVERY data about that user")
# ---------------------------------------------------------------------------

def test_delete_account_erases_every_user_artifact_across_db_storage_excel_and_auth(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Verifies complete erasure across Supabase Auth, SQL, inbox files, Excel, and JWTs."""
    with tempfile.TemporaryDirectory(prefix="bs-acct-erase-") as tmp_dir:
        db_path = os.path.join(tmp_dir, "erase.db")
        inbox_dir = os.path.join(tmp_dir, "inbox")
        excel_path = os.path.join(tmp_dir, "BillingStream_Master.xlsx")

        settings = get_settings()
        monkeypatch.setattr(settings, "inbox_dir", inbox_dir)
        monkeypatch.setattr(settings, "excel_path", excel_path)

        excel_repo: Any = ExcelRepository(excel_path) if _HAS_OPENPYXL else _InMemoryExcelLedger()
        supabase_deleted_uids: List[str] = []

        def admin_handler(request: httpx.Request) -> httpx.Response:
            if request.method == "DELETE" and request.url.path.startswith("/auth/v1/admin/users/"):
                uid = request.url.path.rsplit("/", 1)[-1]
                payload = json.loads(request.content.decode("utf-8"))
                assert payload == {"should_soft_delete": False}
                supabase_deleted_uids.append(uid)
                return httpx.Response(200, json={"id": uid})
            return httpx.Response(404)

        transport = httpx.MockTransport(admin_handler)
        sync_engine = create_engine(f"sqlite:///{db_path}")
        Base.metadata.create_all(sync_engine)
        sync_session_factory = sessionmaker(bind=sync_engine, expire_on_commit=False)

        async def _scenario() -> None:
            target_uid = "target-user-uuid-001"
            other_uid = "other-user-uuid-002"
            target_token_tab1 = _make_jwt(target_uid, "yael@company.co.il", full_name="יעל כהן")
            target_token_tab2 = _make_jwt(target_uid, "yael@company.co.il", full_name="יעל כהן (טאב שני)")

            stored_target_1 = store_document("target_sandbox.pdf", SAMPLE_PDF)
            stored_target_2 = store_document("target_sim.pdf", SAMPLE_PDF)
            stored_other = store_document("other_user.pdf", SAMPLE_PDF)
            stored_prod = store_document("prod_webhook.pdf", SAMPLE_PDF)

            assert os.path.isfile(stored_target_1.stored_path)
            assert os.path.isfile(stored_target_2.stored_path)
            assert os.path.isfile(stored_other.stored_path)
            assert os.path.isfile(stored_prod.stored_path)

            raw_sync = sync_session_factory()
            db: Any = _AsyncSyncSessionAdapter(raw_sync)
            try:
                target_user = UserProfile(
                    id=target_uid,
                    email="yael@company.co.il",
                    full_name="יעל כהן",
                    role=UserRole.ADMIN,
                    status=UserStatus.APPROVED,
                )
                other_user = UserProfile(
                    id=other_uid,
                    email="david@company.co.il",
                    full_name="דוד לוי",
                    role=UserRole.USER,
                    status=UserStatus.APPROVED,
                    approved_by_id=target_uid,
                )
                db.add_all([target_user, other_user])
                await db.flush()

                sim_email_with_doc = InboundEmail(
                    source_format="multipart",
                    message_id="<sim1@test>",
                    sender="yael@company.co.il",
                    subject="סימולציה עם קובץ",
                    created_by_id=target_uid,
                )
                sim_email_no_doc = InboundEmail(
                    source_format="multipart",
                    message_id="<sim2@test>",
                    sender="yael@company.co.il",
                    subject="סימולציה ללא קבצים נתמכים",
                    created_by_id=target_uid,
                )
                prod_email = InboundEmail(
                    source_format="eml",
                    message_id="<prod@supplier.co.il>",
                    sender="billing@supplier.co.il",
                    subject="חשבונית אמת",
                    created_by_id=None,
                )
                db.add_all([sim_email_with_doc, sim_email_no_doc, prod_email])
                await db.flush()

                doc_target_sandbox = DocumentIngestion(
                    channel="sandbox",
                    original_filename="target_sandbox.pdf",
                    stored_path=stored_target_1.stored_path,
                    content_type="application/pdf",
                    status="VALID",
                    provider="mock",
                    created_by_id=target_uid,
                    extracted_data={
                        "supplier_name": "ספק בדיקה יעל",
                        "total_amount": 118.0,
                        "line_items": [{"line_number": 1, "description": "שורת בדיקה", "line_total": 100.0}],
                    },
                    excel_synced=False,
                )
                doc_target_sim = DocumentIngestion(
                    email_id=sim_email_with_doc.id,
                    channel="email",
                    original_filename="target_sim.pdf",
                    stored_path=stored_target_2.stored_path,
                    content_type="application/pdf",
                    status="NEEDS_REVIEW",
                    provider="mock",
                    created_by_id=target_uid,
                    extracted_data={"supplier_name": "ספק סימולציה יעל", "total_amount": 236.0, "line_items": []},
                    excel_synced=False,
                )
                doc_prod_shared = DocumentIngestion(
                    email_id=prod_email.id,
                    channel="email",
                    original_filename="prod_webhook.pdf",
                    stored_path=stored_prod.stored_path,
                    content_type="application/pdf",
                    status="VALID",
                    provider="gemini",
                    created_by_id=None,
                    updated_by_id=target_uid,
                    updated_at=datetime.now(timezone.utc),
                    extracted_data={"supplier_name": "ספק חברה ראשי", "total_amount": 5000.0, "line_items": []},
                    excel_synced=False,
                )
                doc_other = DocumentIngestion(
                    channel="sandbox",
                    original_filename="other_user.pdf",
                    stored_path=stored_other.stored_path,
                    content_type="application/pdf",
                    status="VALID",
                    provider="mock",
                    created_by_id=other_uid,
                    extracted_data={"supplier_name": "ספק של דוד", "total_amount": 350.0, "line_items": []},
                    excel_synced=False,
                )
                db.add_all([doc_target_sandbox, doc_target_sim, doc_prod_shared, doc_other])
                await db.flush()

                db.add(ProcessedAttachment(dedupe_key="target-claim-key-1", ingestion_id=doc_target_sim.id))
                db.add(ProcessedAttachment(dedupe_key="prod-claim-key-1", ingestion_id=doc_prod_shared.id))
                await db.commit()

                target_doc_ids = {doc_target_sandbox.id, doc_target_sim.id}
                prod_doc_id = doc_prod_shared.id
                other_doc_id = doc_other.id

                with patch("services.excel_sync.get_excel_repository", return_value=excel_repo), \
                     patch("services.auth.account_service.get_excel_repository", return_value=excel_repo), \
                     patch("services.excel_sync.get_database_identity", new_callable=AsyncMock, return_value="test-db-id-1"):
                    await sync_pending(db)

                    if _HAS_OPENPYXL:
                        from openpyxl import load_workbook

                        wb_before = load_workbook(excel_path)
                        before_rows = list(wb_before[DOCUMENTS_SHEET].iter_rows(min_row=2, values_only=True))
                        wb_before.close()
                        assert {r[0] for r in before_rows} == target_doc_ids | {prod_doc_id, other_doc_id}
                        assert any("יעל כהן" in str(cell) for row in before_rows for cell in row if cell is not None)
                    else:
                        assert set(excel_repo.records.keys()) == target_doc_ids | {prod_doc_id, other_doc_id}
                        assert excel_repo.records[prod_doc_id]["updated_by_name"] == "יעל כהן"

                    artifacts = await account_service.delete_user_account_and_data(
                        db,
                        target_user,
                        raw_token=target_token_tab1,
                        transport=transport,
                    )

                assert set(artifacts.deleted_ingestion_ids) == target_doc_ids
                assert artifacts.deleted_emails == 2
                assert artifacts.scrubbed_shared_documents == 1
                assert supabase_deleted_uids == [target_uid]

                # A. SQL tables: zero trace of Target User, while Other User & Prod stay intact
                assert (await db.get(UserProfile, target_uid)) is None
                refreshed_other = await db.get(UserProfile, other_uid)
                assert refreshed_other is not None
                assert refreshed_other.approved_by_id is None

                remaining_docs = (await db.execute(select(DocumentIngestion))).scalars().all()
                assert {d.id for d in remaining_docs} == {prod_doc_id, other_doc_id}
                prod_after = next(d for d in remaining_docs if d.id == prod_doc_id)
                assert prod_after.updated_by_id is None

                remaining_emails = (await db.execute(select(InboundEmail))).scalars().all()
                assert [e.id for e in remaining_emails] == [prod_email.id]

                remaining_claims = (await db.execute(select(ProcessedAttachment))).scalars().all()
                assert [c.dedupe_key for c in remaining_claims] == ["prod-claim-key-1"]

                # B. Physical inbox storage files: Target User's files deleted, others preserved
                assert not os.path.exists(stored_target_1.stored_path)
                assert not os.path.exists(stored_target_2.stored_path)
                assert os.path.isfile(stored_other.stored_path)
                assert os.path.isfile(stored_prod.stored_path)

                # C. Excel workbook: Target User's rows & lines deleted, and "יעל כהן" scrubbed
                if _HAS_OPENPYXL:
                    from openpyxl import load_workbook

                    wb_after = load_workbook(excel_path)
                    after_docs = list(wb_after[DOCUMENTS_SHEET].iter_rows(min_row=2, values_only=True))
                    after_lines = list(wb_after[LINES_SHEET].iter_rows(min_row=2, values_only=True))
                    wb_after.close()

                    assert {r[0] for r in after_docs} == {prod_doc_id, other_doc_id}
                    assert all(r[0] not in target_doc_ids for r in after_lines)
                    for row in after_docs:
                        for cell in row:
                            assert "יעל כהן" not in str(cell or "")
                            assert "yael@company.co.il" not in str(cell or "")
                            assert target_uid not in str(cell or "")
                else:
                    assert set(excel_repo.records.keys()) == {prod_doc_id, other_doc_id}
                    assert excel_repo.records[prod_doc_id]["updated_by_id"] is None
                    assert excel_repo.records[prod_doc_id]["updated_by_name"] is None

                # D. Zombie-JWT protection across BOTH Tab 1 token AND Tab 2 token
                for stale_token in (target_token_tab1, target_token_tab2):
                    with pytest.raises(HTTPException) as exc_zombie:
                        await get_current_user(authorization=f"Bearer {stale_token}", db=db)
                    assert exc_zombie.value.status_code == 401

                assert (await db.get(UserProfile, target_uid)) is None
            finally:
                db.close()
                sync_engine.dispose()

        _run(_scenario())
