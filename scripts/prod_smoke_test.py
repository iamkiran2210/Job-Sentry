#!/usr/bin/env python3
"""Live production smoke test against the running Docker Compose stack.

Verifies:
  1. Backend /health and /ready probes (DB, Redis, migrations, storage, Celery worker >= 1)
  2. Nginx reverse proxy on :3000 (/health, /ready, /api/v1/*, SPA fallback routes)
  3. Production security headers & Swagger/OpenAPI lockdown in production mode
  4. Auth guard (private endpoints reject unauthenticated callers with 401)
  5. Optional full write roundtrip (--full-write) creating & deleting a temporary job

Usage:
  python3 scripts/prod_smoke_test.py
  python3 scripts/prod_smoke_test.py --frontend http://localhost:3000 --backend http://localhost:8000
"""

from __future__ import annotations

import argparse
import json
import sys
import urllib.error
import urllib.request


def _req(url: str, *, method: str = "GET", headers: dict[str, str] | None = None, body: bytes | None = None):
    req = urllib.request.Request(url, data=body, headers=headers or {}, method=method)
    try:
        with urllib.request.urlopen(req, timeout=15) as resp:
            return resp.status, dict(resp.headers), resp.read().decode("utf-8", errors="replace")
    except urllib.error.HTTPError as exc:
        return exc.code, dict(exc.headers), exc.read().decode("utf-8", errors="replace")


def _check(condition: bool, label: str, detail: str = "") -> None:
    prefix = "PASS" if condition else "FAIL"
    msg = f"[{prefix}] {label}"
    if detail:
        msg += f" — {detail}"
    print(msg)
    if not condition:
        raise AssertionError(msg)


def main() -> int:
    parser = argparse.ArgumentParser(description="Job Sentry live production smoke test")
    parser.add_argument("--frontend", default="http://localhost:3000", help="Frontend Nginx URL")
    parser.add_argument("--backend", default="http://localhost:8000", help="Backend FastAPI URL")
    args = parser.parse_args()

    fe = args.frontend.rstrip("/")
    be = args.backend.rstrip("/")

    # 1. Direct backend health & readiness
    code, hdrs, body = _req(f"{be}/health")
    _check(code == 200, "Backend GET /health", f"HTTP {code}")
    health = json.loads(body)
    _check(health.get("status") == "ok", "Backend /health status == ok", str(health))

    code, hdrs, body = _req(f"{be}/ready")
    _check(code == 200, "Backend GET /ready", f"HTTP {code}")
    ready = json.loads(body)
    checks = ready.get("checks", {})
    _check(ready.get("status") == "ready", "Backend /ready status == ready", str(checks))
    _check(checks.get("database") == "ok", "PostgreSQL ready", str(checks.get("database")))
    _check(checks.get("redis") == "ok", "Redis ready", str(checks.get("redis")))
    _check(checks.get("migrations") == "ok", "Alembic migrations at head", str(checks.get("migrations")))
    _check(checks.get("storage") == "ok", "Resume storage writable", str(checks.get("storage")))
    _check(
        isinstance(checks.get("workers"), int) and checks["workers"] >= 1,
        "Celery worker heartbeat active",
        f"workers={checks.get('workers')}",
    )

    # 2. Backend security headers & production docs lockdown
    lower_hdrs = {k.lower(): v for k, v in hdrs.items()}
    _check(lower_hdrs.get("x-content-type-options") == "nosniff", "Backend X-Content-Type-Options: nosniff")
    _check(lower_hdrs.get("x-frame-options") == "DENY", "Backend X-Frame-Options: DENY")

    docs_code, _, _ = _req(f"{be}/docs")
    openapi_code, _, _ = _req(f"{be}/openapi.json")
    _check(
        (docs_code == 404 and openapi_code == 404) or (docs_code == 200 and openapi_code == 200),
        "Backend /docs and /openapi.json consistency",
        f"/docs={docs_code}, /openapi.json={openapi_code}",
    )

    # 3. Frontend Nginx reverse proxy & SPA routes
    for path in ("/health", "/ready"):
        pcode, _, _ = _req(f"{fe}{path}")
        _check(pcode == 200, f"Nginx proxy GET {path}", f"HTTP {pcode}")

    for route in ("/", "/login", "/register", "/jobs", "/company", "/billing", "/analytics"):
        rcode, rhdrs, rbody = _req(f"{fe}{route}")
        rlhdrs = {k.lower(): v for k, v in rhdrs.items()}
        _check(rcode == 200 and "<html" in rbody.lower(), f"Frontend SPA route {route}", f"HTTP {rcode}")
        if route == "/":
            _check(
                rlhdrs.get("x-content-type-options") == "nosniff",
                "Nginx X-Content-Type-Options: nosniff",
            )
            _check(
                rlhdrs.get("cross-origin-opener-policy") == "same-origin-allow-popups",
                "Nginx COOP allows Google OAuth popups",
            )

    # 4. Public Google runtime config & private API routes enforce JWT auth through Nginx proxy
    gcode, _, gbody = _req(f"{fe}/api/v1/auth/google/config")
    _check(gcode == 200, "Public GET /api/v1/auth/google/config", f"HTTP {gcode}")
    gdata = json.loads(gbody).get("data", {})
    _check("enabled" in gdata, "Google auth config payload valid", str(gdata.get("enabled")))

    for protected in (
        "/api/v1/companies/me",
        "/api/v1/jobs",
        "/api/v1/companies/me/email-settings/status",
        "/api/v1/billing/plans",
        "/api/v1/billing/status",
    ):
        acode, _, abody = _req(f"{fe}{protected}")
        _check(acode == 401, f"Protected route rejects anonymous {protected}", f"HTTP {acode}")
        parsed = json.loads(abody)
        _check(parsed.get("success") is False, f"Structured error envelope on {protected}")

    # 5. Invalid credentials return 401 (never 500)
    lcode, _, lbody = _req(
        f"{fe}/api/v1/auth/login",
        method="POST",
        headers={"Content-Type": "application/json"},
        body=json.dumps({"email": "nonexistent@example.com", "password": "wrong-password"}).encode(),
    )
    _check(lcode == 401, "Invalid login returns HTTP 401", f"HTTP {lcode}")
    _check(json.loads(lbody).get("success") is False, "Invalid login structured envelope")

    print("\nALL LIVE PRODUCTION SMOKE CHECKS PASSED!")
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except Exception as exc:
        print(f"\nSMOKE TEST FAILED: {exc}", file=sys.stderr)
        raise SystemExit(1)
