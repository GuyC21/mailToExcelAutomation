"""Unit and security tests for Render & Vercel Free-Tier deployment readiness.

Verifies:
1. PostgreSQL DATABASE_URL normalization, TLS (sslmode) mapping, PgBouncer, and
   password redaction in ``db_url.py``.
2. Bundled regression suite seeding and idempotency in ``services.regression.seeder``.
3. Private Supabase Storage REST client, bucket hardening, SSRF/traversal key
   allowlists, ASCII-safe key generation for Hebrew filenames, and ephemeral
   extraction temp-file cleanup.
4. Proxied document preview headers (nosniff, private no-store, RFC 5987 filename).
5. Write-through regression suite sync and Admin-only deletion RBAC.
6. Production Dockerfile and frontend ``vercel.json`` configuration invariants.
"""
import json
import os
from pathlib import Path
import ssl
import sys
from types import SimpleNamespace
from unittest.mock import MagicMock

# Allow running unit tests on hosts without optional Excel/SQLite test extras
if "openpyxl" not in sys.modules:
    sys.modules["openpyxl"] = MagicMock()
    sys.modules["openpyxl.styles"] = MagicMock()
    sys.modules["openpyxl.utils.exceptions"] = MagicMock()

import httpx
import pytest
from fastapi import HTTPException

from api.dependencies.auth import require_admin
from api.routes import documents as documents_route
from api.routes import regression as regression_route
from db_url import build_async_engine_config, redact_db_url
from main import app
from models.user import UserProfile, UserRole, UserStatus
from schemas.extraction import DocumentExtraction
import services.regression.labeling as labeling
from services.regression.runner import discover_cases
from services.regression.seeder import (
    bundled_seed_dir,
    delete_case_from_supabase,
    hydrate_suite_from_supabase,
    push_case_to_supabase,
    seed_regression_suite_if_empty,
)
from services.storage.supabase_client import SupabaseStorageClient, validate_object_key
from services.storage.supabase_storage import SupabaseDocumentStorage

PDF_BYTES = b"%PDF-1.4\n% deployment test\n"


def _run_coro(coro):
    """Drives an in-memory coroutine without opening an OS event-loop socketpair."""
    try:
        coro.send(None)
    except StopIteration as stop:
        return stop.value
    finally:
        coro.close()
    raise AssertionError("Coroutine yielded unexpectedly for I/O in unit test")


async def _inline_to_thread(fn, *args, **kwargs):
    """Test helper running ``to_thread`` targets inline without socketpairs."""
    return fn(*args, **kwargs)


# ---------------------------------------------------------------------------
# 1. PostgreSQL DATABASE_URL normalization & TLS enforcement
# ---------------------------------------------------------------------------

def test_db_url_rewrites_postgres_schemes_and_preserves_password():
    """postgres:// and postgresql:// normalize to postgresql+asyncpg with intact passwords."""
    cfg1 = build_async_engine_config(
        "postgres://admin:p%40ss%2Fword@dpg-abc.oregon-postgres.render.com/billing",
        pg_driver="postgresql+asyncpg",
    )
    assert cfg1.url.drivername == "postgresql+asyncpg"
    assert cfg1.url.password == "p@ss/word"
    assert cfg1.connect_args["ssl"] == "require"
    assert cfg1.pool_kwargs == {"pool_pre_ping": True, "pool_recycle": 300}

    cfg2 = build_async_engine_config(
        "postgresql://user:secret@localhost:5432/billingstream",
        pg_driver="postgresql+asyncpg",
    )
    assert cfg2.url.drivername == "postgresql+asyncpg"
    assert cfg2.url.password == "secret"
    assert "ssl" not in cfg2.connect_args


def test_db_url_maps_sslmode_and_strips_libpq_query_params_for_asyncpg():
    """sslmode, channel_binding, and pgbouncer strip from query and map to asyncpg connect_args."""
    from sqlalchemy.pool import NullPool

    cfg_req = build_async_engine_config(
        "postgresql://u:pw@db.example.com:6543/db?sslmode=require&channel_binding=require&pgbouncer=true",
        pg_driver="postgresql+asyncpg",
    )
    assert dict(cfg_req.url.query) == {}
    assert cfg_req.connect_args["ssl"] == "require"
    assert cfg_req.connect_args["statement_cache_size"] == 0
    assert cfg_req.connect_args["prepared_statement_cache_size"] == 0
    name_fn_req = cfg_req.connect_args["prepared_statement_name_func"]
    assert callable(name_fn_req) and name_fn_req() != name_fn_req()
    assert cfg_req.pool_kwargs == {"poolclass": NullPool}

    cfg_port_only = build_async_engine_config(
        "postgresql://postgres.ref:pw@aws-0-eu-central-1.pooler.supabase.com:6543/postgres",
        pg_driver="postgresql+asyncpg",
    )
    assert cfg_port_only.connect_args["ssl"] == "require"
    assert cfg_port_only.connect_args["statement_cache_size"] == 0
    assert cfg_port_only.connect_args["prepared_statement_cache_size"] == 0
    name_fn_port = cfg_port_only.connect_args["prepared_statement_name_func"]
    assert callable(name_fn_port) and name_fn_port().startswith("__asyncpg_")
    assert name_fn_port() != name_fn_port()
    assert cfg_port_only.pool_kwargs == {"poolclass": NullPool}

    cfg_direct = build_async_engine_config(
        "postgresql://u:pw@db.example.com:5432/db?sslmode=require",
        pg_driver="postgresql+asyncpg",
    )
    assert "statement_cache_size" not in cfg_direct.connect_args
    assert "prepared_statement_cache_size" not in cfg_direct.connect_args
    assert "prepared_statement_name_func" not in cfg_direct.connect_args
    assert cfg_direct.pool_kwargs == {"pool_pre_ping": True, "pool_recycle": 300}

    cfg_full = build_async_engine_config(
        "postgresql://u:pw@db.example.com/db?sslmode=verify-full",
        pg_driver="postgresql+asyncpg",
    )
    assert isinstance(cfg_full.connect_args["ssl"], ssl.SSLContext)
    assert cfg_full.connect_args["ssl"].check_hostname is True
    assert cfg_full.connect_args["ssl"].verify_mode == ssl.CERT_REQUIRED

    cfg_ca = build_async_engine_config(
        "postgresql://u:pw@db.example.com/db?sslmode=verify-ca",
        pg_driver="postgresql+asyncpg",
    )
    assert isinstance(cfg_ca.connect_args["ssl"], ssl.SSLContext)
    assert cfg_ca.connect_args["ssl"].check_hostname is False
    assert cfg_ca.connect_args["ssl"].verify_mode == ssl.CERT_REQUIRED

    cfg_disabled = build_async_engine_config(
        "postgresql://u:pw@localhost/db?sslmode=disable",
        pg_driver="postgresql+asyncpg",
    )
    assert cfg_disabled.connect_args["ssl"] is False


def test_db_url_rejects_invalid_sslmode_and_preserves_sqlite():
    """Unknown sslmode raises ValueError; SQLite URLs pass through untouched."""
    with pytest.raises(ValueError):
        build_async_engine_config(
            "postgres://u:pw@host/db?sslmode=insecure-magic",
            pg_driver="postgresql+asyncpg",
        )

    sqlite_cfg = build_async_engine_config("sqlite+aiosqlite:///tmp/test.db")
    assert sqlite_cfg.url.drivername == "sqlite+aiosqlite"
    assert sqlite_cfg.connect_args == {}
    assert sqlite_cfg.pool_kwargs == {}


def test_redact_db_url_never_exposes_passwords():
    """Password redaction hides secrets from raw URLs and URL objects."""
    raw = "postgres://billing_user:SuperSecretPassword99@host.render.com/db?sslmode=require"
    redacted = redact_db_url(raw)
    assert "SuperSecretPassword99" not in redacted
    assert "billing_user" in redacted


# ---------------------------------------------------------------------------
# 2. Bundled regression suite seeder & cloud hydration
# ---------------------------------------------------------------------------

def test_bundled_seed_dir_has_all_sample_cases():
    """backend/seed_data/regression_suite contains all five canonical ground-truth pairs."""
    seed_path = bundled_seed_dir()
    cases, warnings = discover_cases(seed_path)
    assert warnings == []
    assert {c.name for c in cases} == {
        "AB_Mizug",
        "CleanTech",
        "MadiFarm1",
        "Shefa_Catering",
        "shl_valid",
    }


def test_seed_regression_suite_if_empty_is_idempotent(tmp_path):
    """Seeds empty directories once and never overwrites existing files."""
    seeded = seed_regression_suite_if_empty(target_dir=tmp_path)
    assert seeded == 5
    marker = tmp_path / "shl_valid_expected.json"
    marker.write_text('{"custom": true}', encoding="utf-8")

    second_run = seed_regression_suite_if_empty(target_dir=tmp_path)
    assert second_run == 0
    assert marker.read_text(encoding="utf-8") == '{"custom": true}'


# ---------------------------------------------------------------------------
# 3. Private Supabase Storage client, adapter & security checks
# ---------------------------------------------------------------------------

def _make_memory_supabase_transport(bucket: str = "billingstream-storage", initial_public: bool = False):
    """Builds an in-memory ``httpx.MockTransport`` simulating Supabase Storage REST."""
    state = {
        "bucket_exists": False,
        "public": initial_public,
        "objects": {},
        "requests": [],
    }

    def handler(request: httpx.Request) -> httpx.Response:
        state["requests"].append((request.method, request.url.path))
        path = request.url.path

        if path == f"/storage/v1/bucket/{bucket}":
            if request.method == "GET":
                if not state["bucket_exists"]:
                    return httpx.Response(404, json={"message": "Bucket not found"})
                return httpx.Response(200, json={"id": bucket, "name": bucket, "public": state["public"]})
            if request.method == "PUT":
                body = json.loads(request.content.decode("utf-8"))
                state["public"] = bool(body.get("public"))
                return httpx.Response(200, json={"message": "Successfully updated"})

        if path == "/storage/v1/bucket" and request.method == "POST":
            body = json.loads(request.content.decode("utf-8"))
            state["bucket_exists"] = True
            state["public"] = bool(body.get("public"))
            return httpx.Response(200, json={"name": bucket})

        if path == f"/storage/v1/object/list/{bucket}" and request.method == "POST":
            body = json.loads(request.content.decode("utf-8"))
            prefix = body.get("prefix", "")
            items = [
                {"name": ".emptyFolderPlaceholder", "id": None},
            ]
            for obj_key in sorted(state["objects"]):
                if obj_key.startswith(f"{prefix}/"):
                    items.append({"name": obj_key.split("/", 1)[1], "id": f"id-{obj_key}"})
            return httpx.Response(200, json=items)

        obj_prefix = f"/storage/v1/object/{bucket}/"
        if path.startswith(obj_prefix):
            key = path[len(obj_prefix):]
            if request.method == "POST":
                state["objects"][key] = bytes(request.content)
                return httpx.Response(200, json={"Key": f"{bucket}/{key}"})
            if request.method == "GET":
                if key not in state["objects"]:
                    return httpx.Response(404, json={"error": "not_found"})
                return httpx.Response(200, content=state["objects"][key])
            if request.method == "DELETE":
                if key not in state["objects"]:
                    return httpx.Response(404, json={"error": "not_found"})
                del state["objects"][key]
                return httpx.Response(200, json={"message": "Deleted"})

        return httpx.Response(500, json={"error": f"Unhandled mock route: {request.method} {path}"})

    return httpx.MockTransport(handler), state


def test_supabase_client_bucket_provisioning_and_key_allowlist():
    """Provisions private bucket, hardens public bucket, and blocks traversal keys before HTTP."""
    transport, state = _make_memory_supabase_transport(initial_public=True)
    client = SupabaseStorageClient(
        "https://example.supabase.co",
        "service-role-secret",
        "billingstream-storage",
        transport=transport,
    )

    # First call creates private bucket
    assert client.ensure_private_bucket() is True
    assert state["bucket_exists"] is True
    assert state["public"] is False

    # Simulate an accidentally public bucket -> ensure_private_bucket hardens it
    state["public"] = True
    assert client.ensure_private_bucket() is True
    assert state["public"] is False

    # Traversal and unexpected prefixes must raise ValueError BEFORE sending HTTP
    before_count = len(state["requests"])
    for bad_key in (
        "../secret.pdf",
        "inbox/../../etc/passwd",
        "inbox/2026-12-02/טופס.pdf",
        "other_folder/test.pdf",
        "regression_suite/../secret.pdf",
    ):
        with pytest.raises(ValueError):
            validate_object_key(bad_key)
        with pytest.raises(ValueError):
            client.upload_object(bad_key, PDF_BYTES, "application/pdf")
    assert len(state["requests"]) == before_count


def test_supabase_document_storage_round_trip_and_temp_cleanup():
    """Saves ASCII key for Hebrew filename, blocks cross-bucket URI, and cleans temp file on error."""
    transport, state = _make_memory_supabase_transport()
    client = SupabaseStorageClient(
        "https://example.supabase.co",
        "service-role-secret",
        "billingstream-storage",
        transport=transport,
    )
    state["bucket_exists"] = True
    storage = SupabaseDocumentStorage(client)

    stored = storage.save("טופס התחשבנות 1.pdf", PDF_BYTES, "application/pdf")
    assert stored.original_filename == "טופס התחשבנות 1.pdf"
    assert stored.stored_path.startswith("supabase://billingstream-storage/inbox/")
    assert stored.stored_path.endswith(".pdf")
    assert storage.resolve_local_path(stored.stored_path) is None
    assert storage.read_bytes(stored.stored_path) == PDF_BYTES

    # Cross-bucket URI manipulation must be refused cleanly
    assert storage.read_bytes("supabase://other-bucket/inbox/2026-12-02/abcdef012345.pdf") is None
    assert storage.delete("supabase://other-bucket/inbox/2026-12-02/abcdef012345.pdf") is False

    # Temp file created for extraction must be deleted even when extraction throws
    captured_tmp_path = None
    with pytest.raises(RuntimeError):
        with storage.local_path_for_extraction(stored.stored_path, PDF_BYTES, stored.original_filename) as p:
            captured_tmp_path = p
            assert os.path.isfile(captured_tmp_path)
            raise RuntimeError("Simulated LLM error")
    assert captured_tmp_path is not None and not os.path.exists(captured_tmp_path)

    assert storage.delete(stored.stored_path) is True
    assert storage.read_bytes(stored.stored_path) is None


def test_get_document_file_serves_supabase_bytes_with_security_headers(monkeypatch):
    """Document preview route proxies Supabase bytes with nosniff, no-store, and UTF-8 disposition."""
    transport, state = _make_memory_supabase_transport()
    client = SupabaseStorageClient(
        "https://example.supabase.co",
        "service-role-secret",
        "billingstream-storage",
        transport=transport,
    )
    state["bucket_exists"] = True
    storage = SupabaseDocumentStorage(client)
    stored = storage.save("חשבונית_בדיקה.pdf", PDF_BYTES, "application/pdf")

    async def _fake_get_doc(_db, _doc_id):
        return SimpleNamespace(
            id=42,
            stored_path=stored.stored_path,
            content_type="application/pdf",
            original_filename="חשבונית_בדיקה.pdf",
        )

    monkeypatch.setattr(documents_route.ingestion_repo, "get_document_by_id", _fake_get_doc)
    monkeypatch.setattr(documents_route.asyncio, "to_thread", _inline_to_thread)
    monkeypatch.setattr(documents_route, "resolve_inbox_file", storage.resolve_local_path)
    monkeypatch.setattr(documents_route, "read_stored_document", storage.read_bytes)

    resp = _run_coro(documents_route.get_document_file(42, db=MagicMock()))
    assert resp.status_code == 200
    assert resp.body == PDF_BYTES
    assert resp.headers["x-content-type-options"] == "nosniff"
    assert resp.headers["cache-control"] == "private, no-store"
    assert resp.headers["content-disposition"].startswith("inline; filename*=UTF-8''")
    resp.headers["content-disposition"].encode("latin-1")


# ---------------------------------------------------------------------------
# 4. Regression suite remote sync + Admin-only deletion RBAC
# ---------------------------------------------------------------------------

def test_regression_cloud_sync_and_hydration_preserves_admin_deletes(tmp_path, monkeypatch):
    """Custom labeled cases sync to Supabase; admin deletion removes remotely and stays deleted."""
    transport, state = _make_memory_supabase_transport()
    client = SupabaseStorageClient(
        "https://example.supabase.co",
        "service-role-secret",
        "billingstream-storage",
        transport=transport,
    )
    state["bucket_exists"] = True

    suite_local = tmp_path / "suite"
    suite_local.mkdir()
    monkeypatch.setattr(labeling, "suite_dir", lambda: suite_local)
    monkeypatch.setattr(labeling, "_remote_client_override", client)

    expected = DocumentExtraction.model_validate({
        "document_number": "INV-100",
        "document_date": "2026-10-01",
        "supplier_name": "ספק בדיקה",
        "line_items": [{"line_number": 1, "description": "שירות", "quantity": 1, "unit_price": 100, "line_total": 100}],
        "subtotal": 100,
        "vat_rate": 18,
        "vat_amount": 18,
        "total_amount": 118,
    })

    # 1. Seed a bundled case and push it, plus author a new custom case
    seed_regression_suite_if_empty(target_dir=suite_local)
    for c in discover_cases(suite_local)[0]:
        push_case_to_supabase(client, c.document_path, "application/pdf", c.expected_path, remove_stale_exts=False)
    labeling.save_labeled_case("custom_case", "custom.pdf", PDF_BYTES, expected)
    assert "regression_suite/custom_case.pdf" in state["objects"]
    assert "regression_suite/custom_case_expected.json" in state["objects"]

    # 2. Simulate ephemeral disk wipe -> fresh directory hydrates all 6 cases from Supabase
    wiped_dir = tmp_path / "ephemeral_reboot"
    hydrate_suite_from_supabase(client, wiped_dir)
    assert {c.name for c in discover_cases(wiped_dir)[0]} == {
        "AB_Mizug",
        "CleanTech",
        "MadiFarm1",
        "Shefa_Catering",
        "shl_valid",
        "custom_case",
    }

    # 3. Admin deletes custom_case -> deleted both locally and remotely
    monkeypatch.setattr(labeling, "suite_dir", lambda: wiped_dir)
    assert labeling.delete_labeled_case("custom_case") is True
    assert "regression_suite/custom_case.pdf" not in state["objects"]
    assert "regression_suite/custom_case_expected.json" not in state["objects"]

    # 4. Even if stale files existed locally before restart, hydration removes them
    (wiped_dir / "custom_case.pdf").write_bytes(PDF_BYTES)
    hydrate_suite_from_supabase(client, wiped_dir)
    assert not (wiped_dir / "custom_case.pdf").exists()


def test_regression_case_deletion_requires_admin_role(monkeypatch, tmp_path):
    """Non-admin users are rejected with 403 by require_admin; Admin can delete."""
    approved_user = UserProfile(
        id="user-1",
        email="user@billingstream.local",
        full_name="Regular User",
        role=UserRole.USER,
        status=UserStatus.APPROVED,
    )
    admin_user = UserProfile(
        id="admin-1",
        email="admin@billingstream.local",
        full_name="Admin User",
        role=UserRole.ADMIN,
        status=UserStatus.APPROVED,
    )

    with pytest.raises(HTTPException) as exc_info:
        _run_coro(require_admin(current_user=approved_user))
    assert exc_info.value.status_code == 403
    assert _run_coro(require_admin(current_user=admin_user)).id == "admin-1"

    # Verify the FastAPI DELETE route explicitly binds require_admin dependency
    delete_routes = [
        route
        for route in app.routes
        if getattr(route, "path", None) == "/api/regression/cases/{case_name}"
        and "DELETE" in getattr(route, "methods", set())
    ]
    assert len(delete_routes) == 1
    dep_calls = [dep.call for dep in delete_routes[0].dependant.dependencies]
    assert require_admin in dep_calls

    # Verify admin call succeeds through the route handler
    monkeypatch.setattr(labeling, "suite_dir", lambda: tmp_path)
    monkeypatch.setattr(regression_route.asyncio, "to_thread", _inline_to_thread)
    (tmp_path / "to_delete.pdf").write_bytes(PDF_BYTES)
    (tmp_path / "to_delete_expected.json").write_text("{}", encoding="utf-8")

    result = _run_coro(regression_route.delete_case("to_delete", _admin=admin_user))
    assert result.success is True
    assert not (tmp_path / "to_delete.pdf").exists()


# ---------------------------------------------------------------------------
# 5. Deployment config invariants (vercel.json & Dockerfile)
# ---------------------------------------------------------------------------

def test_vercel_json_and_dockerfile_production_invariants() -> None:
    """Validates frontend/vercel.json, render.yaml, and production backend/Dockerfile."""
    backend_dir = Path(__file__).resolve().parents[1]
    repo_root = backend_dir.parent

    vercel_path = repo_root / "frontend" / "vercel.json"
    if vercel_path.is_file():
        vercel_cfg = json.loads(vercel_path.read_text(encoding="utf-8"))
        assert any(r.get("destination") == "/index.html" for r in vercel_cfg.get("rewrites", []))
        global_headers = {
            h["key"]: h["value"]
            for block in vercel_cfg.get("headers", [])
            if block.get("source") == "/(.*)"
            for h in block.get("headers", [])
        }
        assert global_headers.get("X-Frame-Options") == "SAMEORIGIN"
        assert global_headers.get("X-Content-Type-Options") == "nosniff"
        assert "frame-ancestors 'self'" in global_headers.get("Content-Security-Policy", "")

    render_path = repo_root / "render.yaml"
    if render_path.is_file():
        render_yaml = render_path.read_text(encoding="utf-8")
        assert "runtime: docker" in render_yaml
        assert "rootDir: backend" in render_yaml
        assert "healthCheckPath: /api/health" in render_yaml
        assert "AUTH_DISABLED_FOR_TESTS" not in render_yaml

    dockerfile = (backend_dir / "Dockerfile").read_text(encoding="utf-8")
    active_lines = "\n".join(
        line for line in dockerfile.splitlines() if line.strip() and not line.strip().startswith("#")
    )
    assert "--reload" not in active_lines
    assert "${PORT:-8000}" in active_lines
    assert "USER appuser" in active_lines


def test_cors_origin_list_strips_trailing_slashes() -> None:
    """Ensures accidental trailing slashes in CORS_ORIGINS do not break browser Origin checks."""
    from config import Settings

    cfg = Settings(
        cors_origins="https://billing-stream.vercel.app/, http://localhost:5173/// , / ",
    )
    assert cfg.cors_origin_list == [
        "https://billing-stream.vercel.app",
        "http://localhost:5173",
    ]


def test_unhandled_exception_middleware_preserves_cors_and_sanitizes_500() -> None:
    """Uncaught server errors inside CORSMiddleware return CORS-valid sanitized JSON 500s."""
    from fastapi import FastAPI
    from fastapi.middleware.cors import CORSMiddleware

    from api.error_middleware import UnhandledExceptionMiddleware

    test_app = FastAPI()
    test_app.add_middleware(UnhandledExceptionMiddleware)
    test_app.add_middleware(
        CORSMiddleware,
        allow_origins=["https://billing-stream.vercel.app"],
        allow_credentials=True,
        allow_methods=["GET"],
        allow_headers=["Authorization"],
    )

    @test_app.get("/boom")
    async def _boom():
        raise RuntimeError("prepared statement __asyncpg_stmt_14__ does not exist; secret=topsecret")

    @test_app.get("/denied")
    async def _denied():
        raise HTTPException(status_code=403, detail="גישה נדחתה")

    def _invoke(path: str):
        sent = []
        scope = {
            "type": "http",
            "asgi": {"version": "3.0"},
            "http_version": "1.1",
            "method": "GET",
            "scheme": "https",
            "path": path,
            "raw_path": path.encode("ascii"),
            "query_string": b"",
            "headers": [(b"origin", b"https://billing-stream.vercel.app")],
        }

        async def receive():
            return {"type": "http.request", "body": b"", "more_body": False}

        async def send(message):
            sent.append(message)

        _run_coro(test_app(scope, receive, send))
        start = next(m for m in sent if m["type"] == "http.response.start")
        headers = {k.decode("latin-1").lower(): v.decode("latin-1") for k, v in start["headers"]}
        body = b"".join(m.get("body", b"") for m in sent if m["type"] == "http.response.body")
        return start["status"], headers, json.loads(body.decode("utf-8"))

    status_500, headers_500, payload_500 = _invoke("/boom")
    assert status_500 == 500
    assert headers_500.get("access-control-allow-origin") == "https://billing-stream.vercel.app"
    assert "secret=topsecret" not in json.dumps(payload_500)
    assert "__asyncpg_stmt_14__" not in json.dumps(payload_500)
    assert isinstance(payload_500.get("detail"), str) and payload_500["detail"]

    # Normal HTTPExceptions (401/403/404) must remain completely unaffected
    status_403, headers_403, payload_403 = _invoke("/denied")
    assert status_403 == 403
    assert headers_403.get("access-control-allow-origin") == "https://billing-stream.vercel.app"
    assert payload_403 == {"detail": "גישה נדחתה"}


def test_deferred_cloud_warmup_isolates_demo_provisioning_errors(monkeypatch) -> None:
    """Deferred startup cloud warmup logs non-fatal demo errors and still hydrates storage."""
    import asyncio
    import main as main_module
    import services.auth.demo_service as demo_svc

    events = []

    class _DummySessionCtx:
        async def __aenter__(self):
            return object()

        async def __aexit__(self, exc_type, exc, tb):
            return False

    async def _boom_demo(_db):
        events.append("demo_attempted")
        raise RuntimeError("transient supabase admin timeout")

    async def _ok_storage():
        events.append("storage_hydrated")

    monkeypatch.setattr(main_module, "async_session", lambda: _DummySessionCtx())
    monkeypatch.setattr(demo_svc, "ensure_demo_user_provisioned", _boom_demo)
    monkeypatch.setattr(main_module, "initialize_storage_and_suite", _ok_storage)

    asyncio.run(main_module._run_deferred_cloud_warmup())
    assert events == ["demo_attempted", "storage_hydrated"]
