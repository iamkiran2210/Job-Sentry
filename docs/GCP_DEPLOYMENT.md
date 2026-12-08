# Deploying Job Sentry on Google Cloud Run (Zero-Leak Guide)

This guide deploys Job Sentry onto **Google Cloud Run** (FastAPI API, internal always-on Celery Worker + Beat, Alembic Cloud Run Job, and Nginx Frontend SPA) with **Google Secret Manager**, **Supabase PostgreSQL 16 + `pgvector`**, **Google Cloud Storage (GCS) or Blomp S3**, and **Upstash / Memorystore Redis**.

---

## Architecture Overview

| Component | Service | Security & Scaling Notes |
| :--- | :--- | :--- |
| **Frontend SPA** | Cloud Run (`job-sentry-web`, 256 MiB) | Scales to zero when idle; proxies `/api/*` to Cloud Run API with SNI & proper `Host` header |
| **Backend API** | Cloud Run (`job-sentry-api`, 1 GiB) | Uses `$PORT` (`8080`), `--proxy-headers`, and least-privilege Service Account |
| **Celery Worker + Beat** | Cloud Run (`job-sentry-worker`, 1 GiB) | `--ingress=internal`, `--no-allow-unauthenticated`, `--no-cpu-throttling`, `min=1 max=1` (zero public exposure!) |
| **DB Migrations** | Cloud Run Job (`job-sentry-migrate`) | Runs `alembic upgrade head` **once** before traffic shifts |
| **Secrets** | **Google Secret Manager** | Mounted via `--set-secrets`; zero secrets in plain env vars, git, or Docker images |
| **Database** | **Supabase PostgreSQL 16 + `pgvector`** | Dedicated `job_sentry` schema; `anon`/`authenticated` revoked via `deploy/supabase_init.sql` |
| **Object Storage** | **Google Cloud Storage (GCS HMAC S3)** *or Blomp S3* | Private bucket shared across API & Worker containers |
| **Redis** | **Upstash Redis (`rediss://`)** *or Cloud Memorystore* | Broker + AI L2 cache + worker heartbeat |

---

## Step 1: Install & Authenticate `gcloud` CLI (2 minutes)

```bash
# Install Google Cloud CLI (Fedora / Linux):
# https://cloud.google.com/sdk/docs/install
gcloud auth login
gcloud config set project YOUR_GCP_PROJECT_ID
```

---

## Step 2: Prepare Supabase DB, Redis & Bucket (3 minutes)

1. **Supabase PostgreSQL:** Run [`deploy/supabase_init.sql`](../deploy/supabase_init.sql) once in Supabase SQL Editor, then copy the **Session Pooler (`:5432`)** connection string.
2. **Object Storage (Pick One):**
   - **Option A — Google Cloud Storage (Recommended on GCP):**
     1. Create a **private** GCS bucket (Uniform bucket-level access, Public access prevention **Enforced**):
        ```bash
        gcloud storage buckets create gs://YOUR_UNIQUE_RESUMES_BUCKET \
          --location=asia-south1 \
          --uniform-bucket-level-access \
          --public-access-prevention
        ```
     2. In **Cloud Console → Cloud Storage → Settings → Interoperability → Access keys for your user / service account**, click **Create a key** (HMAC Access Key + Secret).
     3. Use `RESUMES_S3_ENDPOINT_URL=https://storage.googleapis.com` and `RESUMES_S3_REGION=auto`.
   - **Option B — Blomp S3:**
     Use `RESUMES_S3_ENDPOINT_URL=https://storage.blomp.com`, `RESUMES_S3_REGION=us-east-1`, `RESUMES_S3_BUCKET=<email-with-at>`, `RESUMES_S3_KEY_PREFIX=job-sentry/resumes`.
3. **Redis:** Create a free/paid **Upstash Redis** instance (closest region to your Cloud Run region, e.g. Mumbai/Singapore) and copy the `rediss://...` URL.

---

## Step 3: Fill Secrets Locally (Gitignored)

```bash
cp deploy/gcp/.env.gcp.example deploy/gcp/.env.gcp
chmod 600 deploy/gcp/.env.gcp
openssl rand -hex 32   # -> JWT_SECRET
openssl rand -hex 32   # -> SMTP_ENCRYPTION_KEY
```

Edit `deploy/gcp/.env.gcp` and fill in `DATABASE_URL`, `ALEMBIC_DATABASE_URL`, `REDIS_URL`, `RESUMES_CELERY_BROKER_URL`, `RESUMES_S3_*`, `JWT_SECRET`, `SMTP_ENCRYPTION_KEY`, and optional `GOOGLE_CLIENT_ID`/`GOOGLE_CLIENT_SECRET`.

> **Zero-Leak Rule:** Leave `OPENAI_API_KEY` and `GOOGLE_API_KEY` unset — every company supplies its own BYOK key inside `/billing`.

---

## Step 4: Deploy Everything in One Command

```bash
GCP_PROJECT=YOUR_GCP_PROJECT_ID GCP_REGION=asia-south1 ./scripts/deploy_gcp.sh
```

What `./scripts/deploy_gcp.sh` automates:
1. Runs `scripts/preflight_fly_supabase.py` (blocks deploy on any leak, weak secret, DB/Redis/S3 issue, or missing Supabase `anon` lock).
2. Enables required GCP APIs & creates Artifact Registry repo + least-privilege `job-sentry-runtime` Service Account.
3. Uploads secrets straight into **Google Secret Manager** (never printed to stdout).
4. Builds & pushes backend & frontend images remotely via **Google Cloud Build**.
5. Executes `alembic upgrade head` once via Cloud Run Job `job-sentry-migrate`.
6. Deploys `job-sentry-api`, internal `job-sentry-worker` (always-on CPU, zero public ingress), and `job-sentry-web`.
7. Auto-updates `FRONTEND_URL` & `ALLOWED_CORS_ORIGINS` to the live Cloud Run HTTPS URL and runs `scripts/prod_smoke_test.py`.

---

## Step 5: Post-Deploy Checklist

- **Google Sign-In:** Add the printed `https://job-sentry-web-...run.app` URL under **Google Cloud Console → APIs & Services → Credentials → OAuth 2.0 Client → Authorized JavaScript origins**.
- **Verify Readiness:** Open `https://job-sentry-web-...run.app/ready` and confirm `database`, `redis`, `migrations`, `storage` are `"ok"` and `workers >= 1`.
- **Clean Up Local Copy (optional):** Delete `deploy/gcp/.env.gcp` after verifying (all secrets now live encrypted in Google Secret Manager).
