"""PostgreSQL and SQLite connection URL normalization and TLS configuration.

Converts platform-provided connection strings (such as Render or Supabase URLs
starting with ``postgres://`` or ``postgresql://``) into SQLAlchemy async-ready
engine arguments while preserving TLS guarantees and transaction-pooler
compatibility.
"""
from dataclasses import dataclass
import ssl
from typing import Any, Dict, Optional, Tuple, Union
import uuid

from sqlalchemy.engine import URL, make_url
from sqlalchemy.pool import NullPool

ALLOWED_SSL_MODES = frozenset({
    "disable",
    "allow",
    "prefer",
    "require",
    "verify-ca",
    "verify-full",
})

_NORMALIZABLE_PG_DRIVERS = frozenset({
    "postgres",
    "postgresql",
    "postgresql+psycopg2",
    "postgresql+asyncpg",
})

_CLOUD_SSL_HOST_SUFFIXES: Tuple[str, ...] = (
    ".render.com",
    ".supabase.co",
    ".supabase.com",
    ".neon.tech",
    ".railway.app",
    ".aivencloud.com",
)


@dataclass(frozen=True)
class AsyncEngineConfig:
    """Validated SQLAlchemy async engine URL and keyword arguments.

    Attributes:
        url: Normalized SQLAlchemy ``URL`` object (never converted via ``str()``,
            which masks passwords).
        connect_args: Driver-specific connection keyword arguments (e.g., TLS
            context or PgBouncer statement cache settings).
        pool_kwargs: SQLAlchemy connection-pool resilience parameters.
    """

    url: URL
    connect_args: Dict[str, Any]
    pool_kwargs: Dict[str, Any]


def resolve_pg_driver() -> str:
    """Selects the installed async PostgreSQL driver dialect.

    Prefers ``asyncpg`` (standard on Linux/Docker/Render) and falls back to
    ``psycopg`` when running directly on Windows hosts without ``asyncpg``.

    Returns:
        SQLAlchemy dialect+driver string (``postgresql+asyncpg`` or
        ``postgresql+psycopg``).
    """
    try:
        import asyncpg  # noqa: F401
        return "postgresql+asyncpg"
    except ImportError:
        try:
            import psycopg  # noqa: F401
            return "postgresql+psycopg"
        except ImportError:
            return "postgresql+asyncpg"


def redact_db_url(raw_or_url: Union[str, URL]) -> str:
    """Returns a password-redacted database URL safe for diagnostic logging.

    Args:
        raw_or_url: Raw connection string or parsed SQLAlchemy ``URL``.

    Returns:
        Connection string with any password replaced by ``***``.
    """
    if isinstance(raw_or_url, URL):
        return raw_or_url.render_as_string(hide_password=True)
    raw = (raw_or_url or "").strip()
    if not raw:
        return ""
    try:
        return make_url(raw).render_as_string(hide_password=True)
    except Exception:
        return "<invalid-database-url>"


def _extract_query_flag(query: Dict[str, Any], key: str) -> str:
    """Extracts a single string parameter from a SQLAlchemy query dictionary."""
    value = query.get(key, "")
    if isinstance(value, (tuple, list)):
        value = value[-1] if value else ""
    return str(value).strip()


def _build_asyncpg_ssl_arg(sslmode: str) -> Union[bool, str, ssl.SSLContext]:
    """Maps an allowlisted PostgreSQL ``sslmode`` to an ``asyncpg`` ``ssl`` arg."""
    if sslmode == "disable":
        return False
    if sslmode == "verify-full":
        return ssl.create_default_context()
    if sslmode == "verify-ca":
        # Verify server certificate against trusted CAs without hostname check,
        # matching libpq verify-ca semantics for managed IP/proxy endpoints.
        ctx = ssl.create_default_context()
        ctx.check_hostname = False
        ctx.verify_mode = ssl.CERT_REQUIRED
        return ctx
    return sslmode


def build_async_engine_config(
    raw_url: str,
    *,
    ssl_mode_override: str = "",
    pg_driver: Optional[str] = None,
) -> AsyncEngineConfig:
    """Normalizes a database URL and constructs safe async engine parameters.

    Rewrites ``postgres://`` and ``postgresql://`` URLs to use an async driver,
    translates libpq query parameters (``sslmode``, ``channel_binding``,
    ``pgbouncer``) into ``asyncpg``-compatible ``connect_args`` without silently
    downgrading TLS, and enables pool health checks for PostgreSQL.

    Args:
        raw_url: Raw ``DATABASE_URL`` environment string.
        ssl_mode_override: Optional explicit ``DB_SSL_MODE`` override.
        pg_driver: Optional explicit SQLAlchemy PostgreSQL driver dialect
            (defaults to auto-detection via :func:`resolve_pg_driver`).

    Returns:
        An :class:`AsyncEngineConfig` ready to pass to ``create_async_engine``.

    Raises:
        ValueError: If ``raw_url`` is empty or specifies an unsupported ``sslmode``.
    """
    cleaned = (raw_url or "").strip()
    if not cleaned:
        raise ValueError("DATABASE_URL must not be empty")

    url = make_url(cleaned)

    if url.drivername.startswith("sqlite"):
        return AsyncEngineConfig(url=url, connect_args={}, pool_kwargs={})

    if url.drivername in _NORMALIZABLE_PG_DRIVERS:
        final_driver = pg_driver or resolve_pg_driver()
    else:
        final_driver = url.drivername

    query: Dict[str, Any] = dict(url.query)

    raw_sslmode = (ssl_mode_override or "").strip().lower() or _extract_query_flag(query, "sslmode").lower()
    if not raw_sslmode:
        host = (url.host or "").lower()
        if host.endswith(_CLOUD_SSL_HOST_SUFFIXES):
            # Enforce TLS by default for managed cloud hosts even when the
            # provider-injected connection string omits ?sslmode=.
            raw_sslmode = "require"

    if raw_sslmode and raw_sslmode not in ALLOWED_SSL_MODES:
        raise ValueError(f"Unsupported PostgreSQL sslmode: {raw_sslmode!r}")

    pgbouncer_flag = _extract_query_flag(query, "pgbouncer").lower()
    is_pgbouncer = pgbouncer_flag in ("1", "true", "yes") or url.port == 6543

    connect_args: Dict[str, Any] = {}
    if final_driver == "postgresql+asyncpg":
        # asyncpg rejects libpq-specific URL query parameters as unexpected kwargs.
        query.pop("sslmode", None)
        query.pop("channel_binding", None)
        query.pop("pgbouncer", None)
        if raw_sslmode:
            connect_args["ssl"] = _build_asyncpg_ssl_arg(raw_sslmode)
        if is_pgbouncer:
            # Transaction poolers (PgBouncer / Supabase Supavisor on port 6543)
            # multiplex transactions across shared backend PostgreSQL PIDs without
            # running DISCARD ALL. Disable both statement caches AND generate unique
            # UUID statement names so SQLAlchemy's connection.prepare() calls never
            # collide on sequential "__asyncpg_stmt_1__" names across rolling deploys.
            connect_args["statement_cache_size"] = 0
            connect_args["prepared_statement_cache_size"] = 0
            connect_args["prepared_statement_name_func"] = (
                lambda: f"__asyncpg_{uuid.uuid4().hex}__"
            )
    elif final_driver == "postgresql+psycopg":
        query.pop("pgbouncer", None)
        if raw_sslmode:
            query["sslmode"] = raw_sslmode
        if is_pgbouncer:
            connect_args["prepare_threshold"] = None

    normalized_url = url.set(drivername=final_driver, query=query)
    # Delegate connection pooling entirely to PgBouncer/Supavisor in transaction
    # mode to avoid idle socket drops and cross-transaction statement GC closes.
    pool_kwargs: Dict[str, Any] = (
        {"poolclass": NullPool}
        if is_pgbouncer
        else {
            "pool_pre_ping": True,
            "pool_recycle": 300,
        }
    )
    return AsyncEngineConfig(
        url=normalized_url,
        connect_args=connect_args,
        pool_kwargs=pool_kwargs,
    )
