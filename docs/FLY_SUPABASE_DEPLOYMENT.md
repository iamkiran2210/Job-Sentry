# Deploying Job Sentry on Fly.io + Supabase (Zero-Leak Guide)

This guide transitions Job Sentry smoothly from local Docker Compose to **Fly.io** (FastAPI + Celery Worker + Celery Beat + Nginx SPA) backed by **Supabase** (managed PostgreSQL 16 + `pgvector` + private S3 Storage) and **Upstash/Fly Redis**.

---

## Architecture Overview

| Component | Host | Notes |
| :--- | :--- | :--- |
| **PostgreSQL 16 + `pgvector`** | **Supabase** | Dedicated `job_sentry` schema; `anon` & `authenticated` roles explicitly revoked |
| **Resume Object Storage** | **Fly.io Tigris** *(or Blomp / Supabase S3)* | Native Fly object storage (`fly storage create`) auto-injects `BUCKET_NAME` + `AWS_*` secrets; zero manual S3 config |
| **Redis (Broker + L2 Cache)** | **Upstash / Fly Redis** | Native TLS (`rediss://`) auto-configured for Celery, health checks, and AI cache |
| **API + Worker + Beat** | **Fly.io (`job-sentry-api`)** | Single Fly app with 3 process groups (`app`, `worker`, `beat`) & auto `alembic upgrade head` |
| **Frontend SPA (Nginx)** | **Fly.io (`job-sentry-web`)** | Proxies `/api/*` to `http://job-sentry-api.internal:8000` over Fly's encrypted 6PN network |

---

## Step 1: One-Time Supabase Setup (3 minutes)

1. **Create a Supabase project** in the same region as your Fly.io app (e.g., `ap-southeast-1` Singapore ↔ Fly region `sin`, or `us-east-1` ↔ `iad`).
2. **Run the zero-leak SQL initializer:**
   - Open **Supabase Dashboard → SQL Editor → New Query**.
   - Paste and run [`deploy/supabase_init.sql`](../deploy/supabase_init.sql).
   - Confirm the final query returns:
     - `pgvector_enabled = true`
     - `job_sentry_schema_ready = true`
     - `anon_has_usage_should_be_false = false`
     - `authenticated_has_usage_should_be_false = false`
3. **Copy your Database Connection String:**
   - Go to **Connect → Session Pooler** (port **`5432`** — supports IPv4 on Fly.io, `search_path`, AND Alembic migrations).
   - Change the prefix from `postgresql://` to `postgresql+asyncpg://` and append `?sslmode=require` (Job Sentry also normalizes `postgresql://` and `sslmode=require` automatically).
   - *(Optional)* If you prefer **Transaction Pooler** (port `6543`) for `DATABASE_URL`, Job Sentry automatically disables prepared statements (`statement_cache_size=0`) and sets `SET LOCAL search_path`, **but always keep `ALEMBIC_DATABASE_URL` on Session Pooler (`:5432`)**.
4. **Provision Fly.io Native Object Storage (Tigris — Recommended, 30 seconds):**
   - After creating your API app (`fly apps create job-sentry-api`), run:
     ```bash
     fly storage create -a job-sentry-api
     ```
   - Keep the bucket **private** (default). Fly.io automatically injects `BUCKET_NAME`, `AWS_ENDPOINT_URL_S3`, `AWS_REGION`, `AWS_ACCESS_KEY_ID`, and `AWS_SECRET_ACCESS_KEY` into `job-sentry-api` secrets — Job Sentry reads them automatically with Tigris virtual-hosted addressing and compatible checksums.
   - *(Alternative: if you prefer **Blomp S3**, uncomment the `RESUMES_S3_*` lines in `deploy/fly/.env.fly` with `https://storage.blomp.com`, region `us-east-1`, bucket `<email-with-at>`, and `RESUMES_S3_KEY_PREFIX=job-sentry/resumes`.)*

---

## Step 2: Create Managed Redis (1 minute)

```bash
fly redis create
```

Pick the same region as your Supabase project and copy the `redis://` or `rediss://` URL. (Upstash direct TLS URLs starting with `rediss://` are also fully supported.)

---

## Step 3: Prepare Secrets Locally (Never Committed)

```bash
cp deploy/fly/.env.fly.example deploy/fly/.env.fly
chmod 600 deploy/fly/.env.fly
```

Generate two distinct 64-char hex secrets:

```bash
openssl rand -hex 32   # -> paste into JWT_SECRET
openssl rand -hex 32   # -> paste into SMTP_ENCRYPTION_KEY
```

Fill in `deploy/fly/.env.fly` (`DATABASE_URL`, `ALEMBIC_DATABASE_URL`, `REDIS_URL`, `RESUMES_CELERY_BROKER_URL`, `RESUMES_S3_*`, `FRONTEND_URL`, `ALLOWED_CORS_ORIGINS`, and optional `GOOGLE_CLIENT_ID`/`GOOGLE_CLIENT_SECRET`).

> **Zero-Leak Rule:** Leave `OPENAI_API_KEY` and `GOOGLE_API_KEY` unset! Every company configures its own BYOK key inside `/billing`.

---

## Step 4: Run Automated Preflight & Deploy

Run the preflight check first to verify zero leaks, Supabase TLS, `pgvector`, schema isolation from `anon`, Redis ping, and S3 bucket access:

```bash
PYTHONPATH=backend backend/.venv/bin/python scripts/preflight_fly_supabase.py \
  --env-file deploy/fly/.env.fly
```

Once every check shows `[PASS]`, deploy both Fly apps in one command:

```bash
./scripts/deploy_fly.sh
```

*(Customize app names or region anytime: `API_APP=my-api WEB_APP=my-web REGION=iad ./scripts/deploy_fly.sh`)*

What `./scripts/deploy_fly.sh` does automatically:
1. Re-runs the zero-leak preflight check (aborts immediately on any leak or missing secret).
2. Creates the Fly apps if they do not exist yet.
3. Imports `deploy/fly/.env.fly` into Fly's encrypted secret vault without echoing values.
4. Deploys `job-sentry-api` (`app`, `worker`, `beat`) and runs `alembic upgrade head` once via Fly's `release_command`.
5. Deploys `job-sentry-web` wired to `http://<api-app>.internal:8000` over Fly's encrypted private 6PN WireGuard network.
6. Runs `scripts/prod_smoke_test.py` against `https://<web-app>.fly.dev`.

---

## Step 5: Post-Deploy Checklist

- **Google Sign-In:** Add `https://<web-app>.fly.dev` (and your custom domain, if any) under **Google Cloud Console → APIs & Services → Credentials → OAuth 2.0 Client → Authorized JavaScript origins**.
- **Verify Readiness:** Visit `https://<web-app>.fly.dev/ready` and confirm `database`, `redis`, `migrations`, and `storage` all return `"ok"` and `workers >= 1`.
- **Clean Up Local Secret Copy (optional):** Once verified on Fly.io, you can shred/delete `deploy/fly/.env.fly` (it is already gitignored and dockerignored).
- **Zero-Exposure Backend (optional hardening):** Since `job-sentry-web` talks to `job-sentry-api` privately over `.internal:8000`, you can remove public IPs from `job-sentry-api` (`fly ips list -a job-sentry-api` → `fly ips release ...`) so only the Nginx frontend is internet-facing!

---

## Troubleshooting

- **`MaxClientsInSessionMode` on Supabase:** Lower `DB_POOL_SIZE` / `DB_MAX_OVERFLOW` in `deploy/fly/fly.api.toml` or switch `DATABASE_URL` (app only) to Supabase Transaction Pooler (`:6543`) while keeping `ALEMBIC_DATABASE_URL` on Session Pooler (`:5432`).
- **`502 Bad Gateway` on `/api/*`:** Confirm `job-sentry-api` is healthy (`fly status -a job-sentry-api`) and `BACKEND_UPSTREAM` on `job-sentry-web` matches `http://<exact-api-app-name>.internal:8000`.
- **Celery worker shows `"degraded"` in `/ready`:** Check `fly logs -a job-sentry-api -p worker` and confirm `REDIS_URL` and `RESUMES_CELERY_BROKER_URL` both point to the same Redis instance.
- **Logs & Shell Access:**
  ```bash
  fly logs -a job-sentry-api
  fly ssh console -a job-sentry-api -C "alembic current"
  ```
