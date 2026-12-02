"""Async SQLAlchemy engine, session factory and FastAPI session dependency.

Normalizes platform connection strings (Render/Supabase ``postgres://`` or
``postgresql://``), preserves TLS enforcement, and adapts automatically between
``asyncpg`` (Linux/Docker/Render) and ``psycopg`` (Windows hosts).
"""
from collections.abc import AsyncGenerator

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.orm import declarative_base

from config import get_settings
from db_url import build_async_engine_config

_settings = get_settings()
_engine_cfg = build_async_engine_config(
    _settings.database_url,
    ssl_mode_override=_settings.db_ssl_mode,
)

engine = create_async_engine(
    _engine_cfg.url,
    echo=_settings.sql_echo,
    connect_args=_engine_cfg.connect_args,
    **_engine_cfg.pool_kwargs,
)
async_session = async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)

Base = declarative_base()


async def get_db() -> AsyncGenerator[AsyncSession, None]:
    """Yields a request-scoped asynchronous database session.

    Yields:
        An active SQLAlchemy ``AsyncSession`` closed automatically on exit.
    """
    async with async_session() as session:
        yield session
