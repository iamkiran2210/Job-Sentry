from __future__ import annotations

import ssl as ssl_module
from typing import Any, AsyncGenerator
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

from app.core.config import settings
from sqlalchemy import event, text
from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)
from sqlalchemy.orm import DeclarativeBase
from sqlalchemy.pool import NullPool

# Include `extensions` so Supabase's default pgvector schema resolves seamlessly alongside `job_sentry` and `public`.
POSTGRES_SEARCH_PATH = "job_sentry,public,extensions"

_SUPABASE_HOST_SUFFIXES = (".supabase.co", ".supabase.com")
_ASYNCPG_UNSUPPORTED_PARAMS = {"sslmode", "pgbouncer", "channel_binding", "options"}


def _is_supabase_host(hostname: str | None) -> bool:
    if not hostname:
        return False
    lowered = hostname.casefold()
    return any(lowered.endswith(suffix) for suffix in _SUPABASE_HOST_SUFFIXES)


def _is_transaction_pooler(hostname: str | None, port: int | None, query_params: dict[str, str]) -> bool:
    if settings.DB_DISABLE_PREPARED_STATEMENTS:
        return True
    if query_params.get("pgbouncer", "").casefold() in {"1", "true", "yes"}:
        return True
    # Supabase Supavisor Transaction Pooler listens on port 6543.
    if port == 6543 and (hostname or "").casefold().endswith(".pooler.supabase.com"):
        return True
    return False


def _build_ssl_arg(sslmode: str | None, hostname: str | None) -> Any:
    mode = (sslmode or settings.DB_SSL_MODE or "").strip().casefold()
    if not mode and _is_supabase_host(hostname):
        mode = "require"
    if not mode or mode == "disable":
        return None
    if mode in {"require", "prefer", "allow"}:
        # Encrypted transport without breaking managed poolers that use custom/intermediate CAs.
        ctx = ssl_module.create_default_context()
        ctx.check_hostname = False
        ctx.verify_mode = ssl_module.CERT_NONE
        return ctx
    if mode in {"verify-ca", "verify-full"}:
        ctx = ssl_module.create_default_context()
        ctx.check_hostname = mode == "verify-full"
        ctx.verify_mode = ssl_module.CERT_REQUIRED
        return ctx
    return "require"


def prepare_async_db_config(
    raw_url: str,
    *,
    pool_size: int | None = None,
    max_overflow: int | None = None,
    pool_recycle: int = 1800,
    use_null_pool: bool = False,
) -> tuple[str, dict[str, Any]]:
    """Normalize PostgreSQL/Supabase/SQLite URLs and return (url, create_async_engine kwargs).

    Handles:
    - ``postgres://`` and ``postgresql://`` -> ``postgresql+asyncpg://``
    - ``sslmode=...`` & ``pgbouncer=true`` query params stripped before asyncpg parses the DSN
    - Automatic TLS for Supabase hosts (``*.supabase.co`` / ``*.supabase.com``)
    - Disabling prepared statement caches for Supavisor / PgBouncer transaction poolers (port 6543)
    - ``search_path=job_sentry,public,extensions`` so Supabase's ``extensions.vector`` works seamlessly
    """
    normalized = raw_url.strip()
    if normalized.startswith("postgres://"):
        normalized = "postgresql+asyncpg://" + normalized[len("postgres://") :]
    elif normalized.startswith("postgresql://"):
        normalized = "postgresql+asyncpg://" + normalized[len("postgresql://") :]

    engine_kwargs: dict[str, Any] = {
        "echo": False,
        "future": True,
    }

    if normalized.startswith("postgresql"):
        split = urlsplit(normalized)
        raw_pairs = parse_qsl(split.query, keep_blank_values=True)
        query_map = {k.casefold(): v for k, v in raw_pairs}
        filtered_pairs = [
            (k, v) for k, v in raw_pairs if k.casefold() not in _ASYNCPG_UNSUPPORTED_PARAMS
        ]
        cleaned_url = urlunsplit(
            (split.scheme, split.netloc, split.path, urlencode(filtered_pairs), split.fragment)
        )

        connect_args: dict[str, Any] = {}
        ssl_arg = _build_ssl_arg(query_map.get("sslmode"), split.hostname)
        if ssl_arg is not None:
            connect_args["ssl"] = ssl_arg

        is_tx_pooler = _is_transaction_pooler(split.hostname, split.port, query_map)
        if is_tx_pooler:
            # Required for PgBouncer / Supabase Transaction Pooler (port 6543).
            connect_args["statement_cache_size"] = 0
            connect_args["prepared_statement_cache_size"] = 0
        else:
            connect_args["server_settings"] = {"search_path": POSTGRES_SEARCH_PATH}

        engine_kwargs["connect_args"] = connect_args
        if use_null_pool or is_tx_pooler:
            # External transaction pooler already multiplexes connections; avoid double-pooling.
            engine_kwargs["poolclass"] = NullPool
        else:
            engine_kwargs.update(
                {
                    "pool_pre_ping": True,
                    "pool_recycle": pool_recycle,
                    "pool_size": settings.DB_POOL_SIZE if pool_size is None else pool_size,
                    "max_overflow": settings.DB_MAX_OVERFLOW if max_overflow is None else max_overflow,
                }
            )
        return cleaned_url, engine_kwargs

    if "sqlite" in normalized:
        engine_kwargs["connect_args"] = {"check_same_thread": False}
        if use_null_pool:
            engine_kwargs["poolclass"] = NullPool
        return normalized, engine_kwargs

    if use_null_pool:
        engine_kwargs["poolclass"] = NullPool
    return normalized, engine_kwargs


def create_configured_async_engine(
    raw_url: str,
    *,
    pool_size: int | None = None,
    max_overflow: int | None = None,
    pool_recycle: int = 1800,
    use_null_pool: bool = False,
) -> AsyncEngine:
    """Create a SQLAlchemy AsyncEngine pre-configured for PostgreSQL, Supabase, or SQLite."""
    cleaned_url, engine_kwargs = prepare_async_db_config(
        raw_url,
        pool_size=pool_size,
        max_overflow=max_overflow,
        pool_recycle=pool_recycle,
        use_null_pool=use_null_pool,
    )
    async_engine = create_async_engine(cleaned_url, **engine_kwargs)

    # Transaction poolers (e.g., Supabase Supavisor :6543) drop startup server_settings,
    # so scope search_path per transaction with SET LOCAL.
    connect_args = engine_kwargs.get("connect_args") or {}
    if cleaned_url.startswith("postgresql") and "server_settings" not in connect_args:

        @event.listens_for(async_engine.sync_engine, "begin")
        def _set_tx_search_path(conn) -> None:
            conn.execute(text(f"SET LOCAL search_path TO {POSTGRES_SEARCH_PATH}"))

    return async_engine


engine = create_configured_async_engine(settings.DATABASE_URL)

# Async session factory
AsyncSessionLocal = async_sessionmaker(
    bind=engine,
    class_=AsyncSession,
    autocommit=False,
    autoflush=False,
    expire_on_commit=False,
)


class Base(DeclarativeBase):
    """Base declarative class for all SQLAlchemy models."""

    pass


async def get_db() -> AsyncGenerator[AsyncSession, None]:
    """
    FastAPI dependency that provides an asynchronous database session.
    Ensures proper rollback on exceptions and cleanup on completion.
    """
    async with AsyncSessionLocal() as session:
        try:
            yield session
            await session.commit()
        except Exception:
            await session.rollback()
            raise
        finally:
            await session.close()
