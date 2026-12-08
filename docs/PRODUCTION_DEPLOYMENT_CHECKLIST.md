# Job Sentry — Production Deployment Checklist & Operations Runbook

This runbook covers everything required to deploy, verify, monitor, and operate **Job Sentry** safely in production.

---

## 1. Pre-Deployment Configuration Checklist

### Required Environment Variables (`backend/.env`)

| Variable | Production Requirement | Notes |
| :--- | :--- | :--- |
| `ENVIRONMENT` | `production` | Automatically enforces strong `JWT_SECRET`, disables `DEBUG` and public `/docs` & `/openapi.json`. |
| `JWT_SECRET` | **32+ random characters** (non-placeholder) | Startup fails fast if short or placeholder. Also used to derive the Fernet key for encrypting company SMTP passwords (unless `SMTP_ENCRYPTION_KEY` is explicitly set). |
| `POSTGRES_USER`, `POSTGRES_PASSWORD`, `POSTGRES_DB` | Strong unique credentials | Used by PostgreSQL 16 (`pgvector`) and `DATABASE_URL`. |
| `ALLOWED_CORS_ORIGINS` | Exact production origin(s), comma-separated | e.g., `https://app.yourdomain.com` (never `*` with credentials). |
| `OPENAI_API_KEY` | Valid OpenAI API key | Primary AI provider (`gpt-5.4`, `gpt-5.4-mini`, `gpt-5.4-nano`). Set `AI_MODEL=heuristic` for offline mode. |

### Recommended Optional Variables (`backend/.env`)

| Variable | Purpose |
| :--- | :--- |
| `SMTP_ENCRYPTION_KEY` | Optional dedicated secret for Fernet encryption of company SMTP passwords (falls back to `JWT_SECRET`). |
| `GOOGLE_API_KEY` | Fallback LLM provider (`google:gemini-3.6-flash`). |
| `GOOGLE_CLIENT_ID` | Enables Google OAuth Sign-In (optional; defaults to `""` safely when unset). |
| `BRIGHT_DATA_API_KEY` | Live LinkedIn profile cross-verification via `brightdata-sdk`. |
| `GITHUB_TOKEN` | Raises GitHub REST API rate limits from 60/hr to 5,000/hr. |
| `SENDPULSE_API_KEY` & `SENDPULSE_API_FROM_EMAIL` | Platform fallback email provider when a company does not configure direct SMTP. |
| `SENTRY_DSN` | Enables PII-scrubbed backend exception reporting (`send_default_pii=False`). |
| `LANGSMITH_TRACING` / `LANGSMITH_API_KEY` | Fire-and-forget AI run tracing and latency observability. |
| `READY_REQUIRE_WORKER` | Set `true` in production orchestrators if `/ready` should return `503` when 0 Celery workers are active. |

---

## 2. Production Security & Hardening Verification

All of the following controls are implemented in code and covered by automated tests ([test_security_hardening.py](file:///home/kiran/Development/job-sentry-agy/backend/tests/test_security_hardening.py) & [test_production_readiness.py](file:///home/kiran/Development/job-sentry-agy/backend/tests/test_production_readiness.py)):

- **Authentication & Passwords:** Argon2id password hashing; 15-minute access tokens with validated `iss`, `aud`, `exp`, `iat`, `sub`, `type`; refresh token rotation; strict public-route allowlist.
- **Multi-Tenant Isolation:** Every company, job, resume, candidate, ranking, and email-setting query is scoped to `company_id` with role-based access control (`admin`, `recruiter`, `viewer`).
- **Encrypted Company Mail Secrets:** Company SMTP passwords are encrypted at rest with Fernet (`cryptography`), bound to `SMTP_ENCRYPTION_KEY`/`JWT_SECRET`, and never returned by any API endpoint (`smtp_password_configured: bool` only).
- **Production API Lockdown:** When `ENVIRONMENT=production`, `DEBUG=False` and `DOCS_ENABLED=False`, disabling `/docs`, `/redoc`, and `/openapi.json` consistently.
- **HTTP Security Headers:**
  - Backend FastAPI: `X-Content-Type-Options: nosniff`, `X-Frame-Options: DENY`, `Referrer-Policy: strict-origin-when-cross-origin`, `Cache-Control: no-store`.
  - Frontend Nginx ([nginx.conf](file:///home/kiran/Development/job-sentry-agy/frontend/nginx.conf)): `X-Content-Type-Options: nosniff`, `X-Frame-Options: SAMEORIGIN`, `Cross-Origin-Opener-Policy: same-origin-allow-popups` (for Google Identity Services), `proxy_ignore_client_abort on`, 300s proxy send/read timeouts.
- **Database Resilience & Audit Integrity:** Async PostgreSQL connection pooling with `pool_pre_ping=True`, `pool_recycle=1800`, `pool_size=10`, `max_overflow=20`; append-only PostgreSQL audit triggers on `ranking_history` and `application_status_history`.
- **SSRF & Prompt-Injection Defenses:** External URL verification blocks private/loopback/link-local/cloud-metadata IPs and enforces redirect limits; untrusted resume text is strictly delimited and cannot override deterministic scoring.

---

## 3. Deployment & Post-Deploy Verification

```bash
# 1. Build and launch all services (backend runs `alembic upgrade head` on startup)
docker compose up -d --build

# 2. Verify container status
docker compose ps

# 3. Run the automated live smoke test against Nginx (:3000) and FastAPI (:8000)
python3 scripts/prod_smoke_test.py

# 4. Verify zero migration drift
docker exec job_sentry_backend alembic heads
docker exec job_sentry_backend alembic current
docker exec job_sentry_backend alembic check
```

Expected `/ready` response (`HTTP 200`):
```json
{
  "status": "ready",
  "checks": {
    "database": "ok",
    "redis": "ok",
    "migrations": "ok",
    "storage": "ok",
    "workers": 1
  }
}
```

---

## 4. Operations Runbook

### Inspecting Logs
```bash
docker compose logs -f --tail=100 backend
docker compose logs -f --tail=100 celery_worker
docker compose logs -f --tail=100 frontend
```

### Database Backup & Restore
```bash
# Create timestamped SQL backup
docker exec -t job_sentry_db pg_dump -U "${POSTGRES_USER:-kiran}" -d "${POSTGRES_DB:-kiran}" \
  > "backup_$(date +%Y%m%d_%H%M%S).sql"

# Restore from backup
docker exec -i job_sentry_db psql -U "${POSTGRES_USER:-kiran}" -d "${POSTGRES_DB:-kiran}" < backup_file.sql
```

### Alembic Migration Rollback (Emergency)
```bash
# View migration history
docker exec job_sentry_backend alembic history -v

# Step back one revision (guarded by ALEMBIC_CONFIRM_DB)
docker exec job_sentry_backend alembic downgrade -1
```

### Automated Test Suites (CI / Pre-Release Gate)
```bash
# Backend full suite (requires disposable PostgreSQL with pgvector for integration tests)
cd backend && .venv/bin/pytest -q

# Frontend static typecheck, Vitest suite, and production static build
cd frontend && npm run check && npm test && npm run build

# Live Docker Compose production smoke test
python3 scripts/prod_smoke_test.py
```
