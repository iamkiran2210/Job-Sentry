"""Tests for Fly.io + Supabase deployment hardening, TLS, poolers, S3 readiness, and zero-leak guards."""

from __future__ import annotations

import ssl
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import pytest
from sqlalchemy.pool import NullPool

from app.ai_features.resumes.celery_app import build_broker_ssl_options
from app.ai_features.resumes.config import ResumeSettings
from app.ai_features.resumes.errors import StorageError
from app.core.config import Settings
from app.core.database import POSTGRES_SEARCH_PATH, prepare_async_db_config
from app.core.observability import SecurityHeadersMiddleware, redact
from app.modules.health.router import check_storage


def test_prepare_async_db_config_normalizes_supabase_session_pooler():
    url = "postgresql://postgres.projref:secret@aws-0-ap-southeast-1.pooler.supabase.com:5432/postgres?sslmode=require"
    cleaned, kwargs = prepare_async_db_config(url)

    assert cleaned.startswith("postgresql+asyncpg://postgres.projref:secret@")
    assert "sslmode=" not in cleaned
    assert isinstance(kwargs["connect_args"]["ssl"], ssl.SSLContext)
    assert kwargs["connect_args"]["server_settings"] == {"search_path": POSTGRES_SEARCH_PATH}
    assert "extensions" in POSTGRES_SEARCH_PATH
    assert kwargs["pool_pre_ping"] is True
    assert "statement_cache_size" not in kwargs["connect_args"]


def test_prepare_async_db_config_auto_tls_for_supabase_host_without_sslmode():
    url = "postgres://postgres:secret@db.projref.supabase.co:5432/postgres"
    cleaned, kwargs = prepare_async_db_config(url)

    assert cleaned.startswith("postgresql+asyncpg://")
    assert isinstance(kwargs["connect_args"]["ssl"], ssl.SSLContext)


def test_prepare_async_db_config_handles_supabase_transaction_pooler_6543():
    url = "postgresql://postgres.projref:secret@aws-0-ap-southeast-1.pooler.supabase.com:6543/postgres?sslmode=require"
    cleaned, kwargs = prepare_async_db_config(url)

    assert cleaned.startswith("postgresql+asyncpg://")
    assert "sslmode=" not in cleaned
    assert kwargs["connect_args"]["statement_cache_size"] == 0
    assert kwargs["connect_args"]["prepared_statement_cache_size"] == 0
    assert "server_settings" not in kwargs["connect_args"]
    assert kwargs["poolclass"] is NullPool
    assert isinstance(kwargs["connect_args"]["ssl"], ssl.SSLContext)


def test_prepare_async_db_config_keeps_local_postgres_non_ssl():
    url = "postgresql+asyncpg://postgres:postgres@db:5432/job_sentry"
    cleaned, kwargs = prepare_async_db_config(url)

    assert cleaned == url
    assert "ssl" not in kwargs["connect_args"]
    assert kwargs["connect_args"]["server_settings"] == {"search_path": POSTGRES_SEARCH_PATH}


def test_prepare_async_db_config_handles_sqlite():
    url = "sqlite+aiosqlite:///:memory:"
    cleaned, kwargs = prepare_async_db_config(url)
    assert cleaned == url
    assert kwargs["connect_args"] == {"check_same_thread": False}


def test_production_settings_reject_wildcard_cors():
    with pytest.raises(ValueError, match="ALLOWED_CORS_ORIGINS"):
        Settings(
            _env_file=None,
            ENVIRONMENT="production",
            JWT_SECRET="a-very-strong-random-jwt-secret-key-at-least-32-chars",
            ALLOWED_CORS_ORIGINS="*",
        )

    valid = Settings(
        _env_file=None,
        ENVIRONMENT="production",
        JWT_SECRET="a-very-strong-random-jwt-secret-key-at-least-32-chars",
        ALLOWED_CORS_ORIGINS="https://job-sentry-web.fly.dev",
    )
    assert valid.ALLOWED_CORS_ORIGINS == ["https://job-sentry-web.fly.dev"]
    assert valid.DEBUG is False
    assert valid.DOCS_ENABLED is False


def test_resume_settings_broker_falls_back_to_redis_url(monkeypatch):
    monkeypatch.delenv("RESUMES_CELERY_BROKER_URL", raising=False)
    monkeypatch.setenv("REDIS_URL", "rediss://default:pass@upstash.example.com:6379")
    cfg = ResumeSettings(_env_file=None)
    assert cfg.celery_broker_url == "rediss://default:pass@upstash.example.com:6379"


def test_celery_broker_ssl_options_for_rediss_vs_redis():
    assert build_broker_ssl_options("rediss://default:pw@example.upstash.io:6379") == {
        "ssl_cert_reqs": ssl.CERT_REQUIRED
    }
    assert build_broker_ssl_options("redis://redis:6379/0") is None


@pytest.mark.asyncio
async def test_health_check_storage_uses_s3_health_probe_when_s3_enabled():
    fake_storage = MagicMock()
    fake_storage.check_health = MagicMock(return_value=None)

    with (
        patch(
            "app.modules.health.router.get_resume_settings",
            return_value=SimpleNamespace(storage_backend="s3", local_storage_dir="/nonexistent"),
        ),
        patch("app.ai_features.resumes.storage.get_storage", return_value=fake_storage),
    ):
        await check_storage()

    fake_storage.check_health.assert_called_once()


@pytest.mark.asyncio
async def test_health_check_storage_propagates_s3_failure():
    fake_storage = MagicMock()
    fake_storage.check_health = MagicMock(side_effect=StorageError("bucket unreachable"))

    with (
        patch(
            "app.modules.health.router.get_resume_settings",
            return_value=SimpleNamespace(storage_backend="s3", local_storage_dir="/nonexistent"),
        ),
        patch("app.ai_features.resumes.storage.get_storage", return_value=fake_storage),
    ):
        with pytest.raises(StorageError):
            await check_storage()


@pytest.mark.asyncio
async def test_security_headers_middleware_adds_hsts_behind_fly_https_proxy():
    captured_headers: dict[bytes, bytes] = {}

    async def dummy_app(scope, receive, send):
        await send(
            {
                "type": "http.response.start",
                "status": 200,
                "headers": [(b"content-type", b"application/json")],
            }
        )
        await send({"type": "http.response.body", "body": b"{}"})

    async def capture_send(message):
        if message["type"] == "http.response.start":
            for k, v in message["headers"]:
                captured_headers[k.lower()] = v

    middleware = SecurityHeadersMiddleware(dummy_app)
    scope = {
        "type": "http",
        "scheme": "http",
        "headers": [(b"x-forwarded-proto", b"https")],
    }
    await middleware(scope, None, capture_send)

    assert b"strict-transport-security" in captured_headers
    assert b"max-age=31536000" in captured_headers[b"strict-transport-security"]
    assert captured_headers[b"cache-control"] == b"no-store"


def test_observability_redact_scrubs_supabase_and_s3_secrets():
    payload = {
        "supabase_key": "sb_secret_123",
        "s3_secret_key": "aws_secret_456",
        "access_key_id": "AKIA12345",
        "smtp_encryption_key": "fernet_secret",
        "database_url": "postgresql+asyncpg://postgres:pw@db.supabase.co:5432/postgres",
        "safe_field": "ok",
    }
    cleaned = redact(payload)
    assert cleaned["supabase_key"] == "[REDACTED]"
    assert cleaned["s3_secret_key"] == "[REDACTED]"
    assert cleaned["access_key_id"] == "[REDACTED]"
    assert cleaned["smtp_encryption_key"] == "[REDACTED]"
    assert cleaned["database_url"] == "[REDACTED]"
    assert cleaned["safe_field"] == "ok"


def test_blomp_s3_storage_prefix_checksum_and_health_fallback():
    """Blomp S3 uses path-style, when_required checksums, optional key prefix, and list_objects_v2 fallback."""
    from pydantic import SecretStr
    from app.ai_features.resumes.storage.s3 import S3Storage, _build_s3_botocore_config

    cfg = ResumeSettings(
        _env_file=None,
        storage_backend="s3",
        s3_bucket="kiran-at-gmail.com",
        s3_endpoint_url="https://storage.blomp.com",
        s3_region="us-east-1",
        s3_key_prefix="job-sentry/resumes/",
        s3_access_key_id=SecretStr("BLMP_TEST_KEY"),
        s3_secret_access_key=SecretStr("secret-key"),
        s3_force_path_style=True,
    )
    botocore_cfg = _build_s3_botocore_config(cfg)
    assert botocore_cfg.signature_version == "s3v4"
    assert botocore_cfg.s3 == {"addressing_style": "path"}
    if hasattr(botocore_cfg, "request_checksum_calculation"):
        assert botocore_cfg.request_checksum_calculation == "when_required"

    mock_client = MagicMock()
    mock_client.head_bucket.side_effect = RuntimeError("405 Method Not Allowed on Swift gateway")
    mock_client.list_objects_v2.return_value = {"Contents": []}
    with patch("boto3.client", return_value=mock_client):
        storage = S3Storage(cfg)
        storage.put("company-1/resume.pdf", b"%PDF-1.4", content_type="application/pdf")
        storage.check_health()

    mock_client.put_object.assert_called_once_with(
        Bucket="kiran-at-gmail.com",
        Key="job-sentry/resumes/company-1/resume.pdf",
        Body=b"%PDF-1.4",
        ContentType="application/pdf",
    )
    mock_client.list_objects_v2.assert_called_once_with(
        Bucket="kiran-at-gmail.com",
        MaxKeys=1,
        Prefix="job-sentry/resumes/",
    )


def test_fly_tigris_native_env_vars_auto_configure_s3_virtual_style(monkeypatch):
    """`fly storage create` injects BUCKET_NAME + AWS_*; Job Sentry picks them up with virtual-hosted style."""
    from app.ai_features.resumes.storage.s3 import _build_s3_botocore_config

    for k in (
        "RESUMES_S3_BUCKET",
        "RESUMES_S3_ENDPOINT_URL",
        "RESUMES_S3_REGION",
        "RESUMES_S3_ACCESS_KEY_ID",
        "RESUMES_S3_SECRET_ACCESS_KEY",
        "RESUMES_S3_FORCE_PATH_STYLE",
    ):
        monkeypatch.delenv(k, raising=False)

    monkeypatch.setenv("BUCKET_NAME", "job-sentry-resumes-tigris")
    monkeypatch.setenv("AWS_ENDPOINT_URL_S3", "https://fly.storage.tigris.dev")
    monkeypatch.setenv("AWS_REGION", "auto")
    monkeypatch.setenv("AWS_ACCESS_KEY_ID", "tid_test_123")
    monkeypatch.setenv("AWS_SECRET_ACCESS_KEY", "tsec_test_456")

    cfg = ResumeSettings(_env_file=None, storage_backend="s3")
    assert cfg.s3_bucket == "job-sentry-resumes-tigris"
    assert cfg.s3_endpoint_url == "https://fly.storage.tigris.dev"
    assert cfg.s3_region == "auto"
    assert cfg.s3_access_key_id.get_secret_value() == "tid_test_123"
    assert cfg.s3_secret_access_key.get_secret_value() == "tsec_test_456"

    botocore_cfg = _build_s3_botocore_config(cfg)
    assert botocore_cfg.s3 == {"addressing_style": "virtual"}
    if hasattr(botocore_cfg, "request_checksum_calculation"):
        assert botocore_cfg.request_checksum_calculation == "when_required"
