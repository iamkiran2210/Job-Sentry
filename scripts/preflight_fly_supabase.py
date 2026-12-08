#!/usr/bin/env python3
"""Pre-deployment zero-leak and connectivity validator for Fly.io + Supabase.

Checks local git hygiene, secret strength, BYOK key isolation, Supabase PostgreSQL
TLS connectivity, pgvector extension, `job_sentry` schema isolation from Supabase's
public `anon`/`authenticated` roles, Redis TLS connectivity, and Supabase S3 bucket access.

NEVER prints secret values to stdout or stderr.

Usage:
    PYTHONPATH=backend backend/.venv/bin/python scripts/preflight_fly_supabase.py \
        --env-file deploy/fly/.env.fly
"""

from __future__ import annotations

import argparse
import asyncio
import os
import subprocess
import sys
from pathlib import Path
from urllib.parse import urlsplit

ROOT = Path(__file__).resolve().parents[1]
BACKEND_DIR = ROOT / "backend"
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

_PLACEHOLDER_MARKERS = (
    "replace_with",
    "replace-with",
    "your_project_ref",
    "your_db_password",
    "your_redis",
    "your_supabase",
    "your_blomp",
    "your.email-at-",
    "blmp_your_",
    "changeme",
    "change-me",
)


def _parse_env_file(path: Path) -> dict[str, str]:
    values: dict[str, str] = {}
    for raw_line in path.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, val = line.split("=", 1)
        key = key.strip()
        val = val.strip()
        if len(val) >= 2 and val[0] == val[-1] and val[0] in {"'", '"'}:
            val = val[1:-1]
        values[key] = val
    return values


def _has_placeholder(val: str) -> bool:
    low = val.casefold()
    return any(marker in low for marker in _PLACEHOLDER_MARKERS)


class Report:
    def __init__(self) -> None:
        self.results: list[tuple[str, str, str]] = []

    def ok(self, check: str, detail: str) -> None:
        self.results.append(("PASS", check, detail))

    def warn(self, check: str, detail: str) -> None:
        self.results.append(("WARN", check, detail))

    def fail(self, check: str, detail: str) -> None:
        self.results.append(("FAIL", check, detail))

    @property
    def failed(self) -> bool:
        return any(status == "FAIL" for status, _, _ in self.results)

    def print_summary(self) -> None:
        print("\n=== Job Sentry Fly.io + Supabase Preflight Report ===")
        for status, check, detail in self.results:
            print(f"[{status:4s}] {check}: {detail}")
        passed = sum(1 for s, _, _ in self.results if s == "PASS")
        warns = sum(1 for s, _, _ in self.results if s == "WARN")
        fails = sum(1 for s, _, _ in self.results if s == "FAIL")
        print(f"\nSummary: {passed} passed, {warns} warnings, {fails} failed")


def check_git_hygiene(report: Report) -> None:
    try:
        tracked = subprocess.check_output(
            ["git", "ls-files"], cwd=str(ROOT), text=True, stderr=subprocess.DEVNULL
        ).splitlines()
    except Exception:
        report.warn("Git hygiene", "Not a git repository or git unavailable; skipping tracked-file scan")
        return

    leaked = [
        f
        for f in tracked
        if (
            f.endswith((".env", ".env.fly", ".env.production", ".pem", ".key", ".p12", ".db", ".sqlite3"))
            and not f.endswith(".env.example")
        )
    ]
    if leaked:
        report.fail("Git leak check", f"Sensitive files are tracked in git: {', '.join(leaked)}")
    else:
        report.ok("Git leak check", "Zero .env / key / local DB files tracked in git")


def check_secrets(env: dict[str, str], report: Report) -> None:
    # 1. JWT_SECRET
    jwt_secret = env.get("JWT_SECRET", "").strip()
    if len(jwt_secret) < 32 or _has_placeholder(jwt_secret):
        report.fail("JWT_SECRET", "Must be a random non-placeholder string >= 32 characters")
    else:
        report.ok("JWT_SECRET", f"Configured ({len(jwt_secret)} chars, non-placeholder)")

    # 2. SMTP_ENCRYPTION_KEY
    enc_key = env.get("SMTP_ENCRYPTION_KEY", "").strip()
    if not enc_key or len(enc_key) < 32 or _has_placeholder(enc_key):
        report.fail("SMTP_ENCRYPTION_KEY", "Set a dedicated random key (>= 32 chars) separate from JWT_SECRET")
    elif enc_key == jwt_secret:
        report.warn("SMTP_ENCRYPTION_KEY", "Matches JWT_SECRET; using a separate key is safer for rotation")
    else:
        report.ok("SMTP_ENCRYPTION_KEY", "Dedicated encryption key configured")

    # 3. Host AI API keys must NOT be set (BYOK policy)
    for host_key in ("OPENAI_API_KEY", "GOOGLE_API_KEY"):
        if env.get(host_key, "").strip():
            report.fail(
                f"BYOK isolation ({host_key})",
                f"{host_key} is set in Fly secrets! Remove it so personal/host keys are never billed or leaked.",
            )
        else:
            report.ok(f"BYOK isolation ({host_key})", "Unset (per-company BYOK enforced)")

    # 4. CORS & FRONTEND_URL
    frontend_url = env.get("FRONTEND_URL", "").strip()
    if not frontend_url.startswith("https://"):
        report.fail("FRONTEND_URL", "Must start with https:// for production Fly.io deployment")
    else:
        report.ok("FRONTEND_URL", f"HTTPS origin configured ({urlsplit(frontend_url).netloc})")

    cors = env.get("ALLOWED_CORS_ORIGINS", "").strip()
    origins = [o.strip() for o in cors.split(",") if o.strip()]
    if not origins:
        report.fail("ALLOWED_CORS_ORIGINS", "Must list at least one explicit HTTPS origin")
    elif any(o == "*" for o in origins):
        report.fail("ALLOWED_CORS_ORIGINS", "Wildcard '*' is forbidden in production")
    elif any(not o.startswith("https://") for o in origins):
        report.warn("ALLOWED_CORS_ORIGINS", "One or more origins do not use https://")
    else:
        report.ok("ALLOWED_CORS_ORIGINS", f"{len(origins)} explicit HTTPS origin(s)")

    # 5. Alembic DB URL check
    alembic_url = env.get("ALEMBIC_DATABASE_URL", "").strip() or env.get("DATABASE_URL", "").strip()
    if not alembic_url or _has_placeholder(alembic_url):
        report.fail("DATABASE_URL", "Missing or still contains placeholder values")
    else:
        parsed = urlsplit(alembic_url)
        if parsed.port == 6543 and (parsed.hostname or "").endswith(".pooler.supabase.com"):
            report.fail(
                "ALEMBIC_DATABASE_URL",
                "Port 6543 (Transaction Pooler) should NOT be used for Alembic migrations; use Session Pooler (:5432).",
            )
        else:
            report.ok("Database URL format", f"Host={parsed.hostname}, port={parsed.port or 5432}")


async def check_supabase_db(env: dict[str, str], report: Report) -> None:
    db_url = env.get("DATABASE_URL", "").strip()
    if not db_url or _has_placeholder(db_url):
        return

    from sqlalchemy import text
    from app.core.database import create_configured_async_engine

    engine = create_configured_async_engine(db_url, use_null_pool=True)
    try:
        async with engine.connect() as conn:
            await conn.execute(text("SELECT 1"))
            report.ok("Supabase PostgreSQL TLS", "Connected and answered SELECT 1")

            has_vector = (
                await conn.execute(
                    text("SELECT EXISTS (SELECT 1 FROM pg_extension WHERE extname = 'vector')")
                )
            ).scalar()
            if has_vector:
                report.ok("Supabase pgvector", "Extension `vector` is enabled")
            else:
                report.fail("Supabase pgvector", "Run deploy/supabase_init.sql to enable pgvector")

            has_schema = (
                await conn.execute(
                    text("SELECT EXISTS (SELECT 1 FROM information_schema.schemata WHERE schema_name = 'job_sentry')")
                )
            ).scalar()
            if not has_schema:
                report.fail("Supabase schema", "`job_sentry` schema missing — run deploy/supabase_init.sql")
            else:
                report.ok("Supabase schema", "`job_sentry` schema exists")
                # Verify Supabase PostgREST public roles cannot read `job_sentry`
                for role in ("anon", "authenticated"):
                    role_exists = (
                        await conn.execute(
                            text("SELECT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = :r)"),
                            {"r": role},
                        )
                    ).scalar()
                    if role_exists:
                        has_priv = (
                            await conn.execute(
                                text("SELECT has_schema_privilege(:r, 'job_sentry', 'USAGE')"),
                                {"r": role},
                            )
                        ).scalar()
                        if has_priv:
                            report.fail(
                                f"Supabase RLS/schema lock ({role})",
                                f"Role `{role}` has USAGE on `job_sentry`! Run deploy/supabase_init.sql to REVOKE.",
                            )
                        else:
                            report.ok(
                                f"Supabase schema lock ({role})",
                                f"Role `{role}` has zero access to `job_sentry`",
                            )
    except Exception as exc:
        report.fail("Supabase PostgreSQL TLS", f"Connection check failed ({type(exc).__name__})")
    finally:
        await engine.dispose()


def check_redis(env: dict[str, str], report: Report) -> None:
    redis_url = env.get("REDIS_URL", "").strip()
    if not redis_url or _has_placeholder(redis_url):
        report.fail("REDIS_URL", "Missing or contains placeholder values")
        return
    try:
        import redis

        client = redis.Redis.from_url(redis_url, socket_connect_timeout=5, socket_timeout=5)
        try:
            client.ping()
            scheme = urlsplit(redis_url).scheme
            report.ok("Redis connectivity", f"PING succeeded over `{scheme}://`")
        finally:
            client.close()
    except Exception as exc:
        report.fail("Redis connectivity", f"PING failed ({type(exc).__name__})")


def check_s3_storage(env: dict[str, str], report: Report) -> None:
    bucket = (env.get("RESUMES_S3_BUCKET") or env.get("BUCKET_NAME") or "").strip()
    endpoint = (env.get("RESUMES_S3_ENDPOINT_URL") or env.get("AWS_ENDPOINT_URL_S3") or "").strip()
    access_key = (env.get("RESUMES_S3_ACCESS_KEY_ID") or env.get("AWS_ACCESS_KEY_ID") or "").strip()
    secret_key = (env.get("RESUMES_S3_SECRET_ACCESS_KEY") or env.get("AWS_SECRET_ACCESS_KEY") or "").strip()
    region = (env.get("RESUMES_S3_REGION") or env.get("AWS_REGION") or "us-east-1").strip()
    prefix = env.get("RESUMES_S3_KEY_PREFIX", "").strip()

    if not any((bucket, endpoint, access_key, secret_key)):
        report.warn(
            "S3 object storage",
            "Not in local env file — assuming Fly.io Tigris (`fly storage create -a <api-app>` sets BUCKET_NAME & AWS_* secrets directly on Fly)",
        )
        return

    if not all((bucket, endpoint, access_key, secret_key)) or any(
        _has_placeholder(v) for v in (bucket, endpoint, access_key, secret_key)
    ):
        report.fail("S3 object storage", "Partial or placeholder S3 variables configured")
        return

    if "blomp.com" in endpoint.casefold() and "@" in bucket:
        report.fail(
            "Blomp S3 bucket format",
            "Replace '@' with '-at-' in RESUMES_S3_BUCKET (e.g. user@gmail.com -> user-at-gmail.com)",
        )
        return

    try:
        from pydantic import SecretStr
        from app.ai_features.resumes.config import ResumeSettings
        from app.ai_features.resumes.storage.s3 import S3Storage

        cfg = ResumeSettings(
            _env_file=None,
            storage_backend="s3",
            s3_bucket=bucket,
            s3_endpoint_url=endpoint,
            s3_region=region,
            s3_key_prefix=prefix,
            s3_access_key_id=SecretStr(access_key),
            s3_secret_access_key=SecretStr(secret_key),
        )
        storage = S3Storage(cfg)
        storage.check_health()
        host = urlsplit(endpoint).netloc or endpoint
        suffix = f" (prefix `{prefix}`)" if prefix else ""
        report.ok("S3 object storage", f"Bucket `{bucket}` reachable on `{host}`{suffix}")
    except Exception as exc:
        report.fail("S3 object storage", f"Connectivity check for `{bucket}` failed ({type(exc).__name__})")


def main() -> int:
    parser = argparse.ArgumentParser(description="Validate Fly.io + Supabase deployment readiness and leak hygiene.")
    parser.add_argument(
        "--env-file",
        default="deploy/fly/.env.fly",
        help="Path to local Fly secrets file (default: deploy/fly/.env.fly)",
    )
    parser.add_argument(
        "--skip-network",
        action="store_true",
        help="Only run static secret/git checks without connecting to Supabase/Redis/S3",
    )
    args = parser.parse_args()

    report = Report()
    check_git_hygiene(report)

    env_path = Path(args.env_file)
    if not env_path.is_absolute():
        env_path = ROOT / env_path
    if not env_path.exists():
        report.fail(
            "Env file",
            f"{env_path} not found. Copy deploy/fly/.env.fly.example -> deploy/fly/.env.fly and fill real values.",
        )
        report.print_summary()
        return 1

    env = {**os.environ, **_parse_env_file(env_path)}
    check_secrets(env, report)

    if not args.skip_network:
        asyncio.run(check_supabase_db(env, report))
        check_redis(env, report)
        check_s3_storage(env, report)

    report.print_summary()
    return 1 if report.failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
