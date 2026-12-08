#!/usr/bin/env bash
# =============================================================================
# Job Sentry — Smooth, Zero-Leak Google Cloud Run Deployment Script
# =============================================================================
# Provisions Artifact Registry, least-privilege Runtime Service Account,
# Google Secret Manager secrets (never plain env vars), builds images via
# Cloud Build, runs Alembic migrations via a Cloud Run Job, and deploys:
#   1. job-sentry-api     (FastAPI)
#   2. job-sentry-worker  (Celery Worker + Beat, internal-only, always-on CPU)
#   3. job-sentry-web     (Nginx SPA proxying /api/* -> job-sentry-api)
#
# Usage:
#   GCP_PROJECT=my-gcp-project GCP_REGION=asia-south1 ./scripts/deploy_gcp.sh
# =============================================================================

set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT_DIR"

export PATH="$HOME/google-cloud-sdk/bin:$HOME/.local/bin:/snap/bin:$PATH"

GCP_PROJECT="${GCP_PROJECT:-$(gcloud config get-value project 2>/dev/null || true)}"
if [ -z "$GCP_PROJECT" ] || [ "$GCP_PROJECT" = "(unset)" ]; then
    GCP_PROJECT="job-sentry-ai-cgpt"
fi
GCP_REGION="${GCP_REGION:-asia-south1}"
REPO_NAME="${REPO_NAME:-job-sentry}"
API_SERVICE="${API_SERVICE:-job-sentry-api}"
WORKER_SERVICE="${WORKER_SERVICE:-job-sentry-worker}"
WEB_SERVICE="${WEB_SERVICE:-job-sentry-web}"
MIGRATE_JOB="${MIGRATE_JOB:-job-sentry-migrate}"
ENV_FILE="${ENV_FILE:-deploy/gcp/.env.gcp}"
PYTHON_BIN="${PYTHON_BIN:-backend/.venv/bin/python}"
if [ ! -x "$PYTHON_BIN" ]; then
    PYTHON_BIN="python3"
fi

if ! command -v gcloud >/dev/null 2>&1; then
    echo "ERROR: 'gcloud' CLI is not installed. Install: https://cloud.google.com/sdk/docs/install" >&2
    exit 1
fi

if [ -z "$GCP_PROJECT" ] || [ "$GCP_PROJECT" = "(unset)" ]; then
    echo "ERROR: Set GCP_PROJECT=<your-project-id> or run: gcloud config set project <your-project-id>" >&2
    exit 1
fi

ACTIVE_ACCOUNT="$(gcloud auth list --filter=status:ACTIVE --format='value(account)' 2>/dev/null | head -n 1 || true)"
if [ -z "$ACTIVE_ACCOUNT" ]; then
    echo "ERROR: Not authenticated with Google Cloud. Run: gcloud auth login" >&2
    exit 1
fi

echo "==> Job Sentry Google Cloud Run Deployment"
echo "    Project : $GCP_PROJECT"
echo "    Region  : $GCP_REGION"
echo "    Account : $ACTIVE_ACCOUNT"
echo "    Secrets : $ENV_FILE"
echo ""

# 1. Zero-leak & live Supabase/Redis/S3 preflight check BEFORE touching GCP
echo "==> [1/8] Running preflight zero-leak & connectivity checks..."
PYTHONPATH=backend "$PYTHON_BIN" scripts/preflight_fly_supabase.py --env-file "$ENV_FILE"

# 2. Enable required Google Cloud APIs
echo ""
echo "==> [2/8] Enabling required GCP APIs..."
gcloud services enable \
    run.googleapis.com \
    artifactregistry.googleapis.com \
    cloudbuild.googleapis.com \
    secretmanager.googleapis.com \
    storage.googleapis.com \
    --project "$GCP_PROJECT"

# 3. Create Artifact Registry repo & least-privilege runtime service account
echo ""
echo "==> [3/8] Ensuring Artifact Registry repository & runtime Service Account exist..."
if ! gcloud artifacts repositories describe "$REPO_NAME" --location="$GCP_REGION" --project="$GCP_PROJECT" >/dev/null 2>&1; then
    gcloud artifacts repositories create "$REPO_NAME" \
        --repository-format=docker \
        --location="$GCP_REGION" \
        --description="Job Sentry container images" \
        --project="$GCP_PROJECT"
fi

RUNTIME_SA_NAME="job-sentry-runtime"
RUNTIME_SA="${RUNTIME_SA_NAME}@${GCP_PROJECT}.iam.gserviceaccount.com"
if ! gcloud iam service-accounts describe "$RUNTIME_SA" --project="$GCP_PROJECT" >/dev/null 2>&1; then
    gcloud iam service-accounts create "$RUNTIME_SA_NAME" \
        --display-name="Job Sentry Cloud Run Runtime" \
        --project="$GCP_PROJECT"
fi

gcloud projects add-iam-policy-binding "$GCP_PROJECT" \
    --member="serviceAccount:${RUNTIME_SA}" \
    --role="roles/secretmanager.secretAccessor" \
    --condition=None >/dev/null

# 4. Upload sensitive values to Google Secret Manager (NEVER echoed or passed as plain env vars)
echo ""
echo "==> [4/8] Syncing secrets to Google Secret Manager..."
SECRET_KEYS=(
    DATABASE_URL
    ALEMBIC_DATABASE_URL
    REDIS_URL
    RESUMES_CELERY_BROKER_URL
    RESUMES_S3_ACCESS_KEY_ID
    RESUMES_S3_SECRET_ACCESS_KEY
    JWT_SECRET
    SMTP_ENCRYPTION_KEY
    GOOGLE_CLIENT_ID
    GOOGLE_CLIENT_SECRET
    SENTRY_DSN
)

get_env_val() {
    local key="$1"
    "$PYTHON_BIN" -c '
import sys
from pathlib import Path
key = sys.argv[1]
for line in Path(sys.argv[2]).read_text(encoding="utf-8").splitlines():
    s = line.strip()
    if not s or s.startswith("#") or "=" not in s:
        continue
    k, v = s.split("=", 1)
    if k.strip() == key:
        v = v.strip()
        if len(v) >= 2 and v[0] == v[-1] and v[0] in ("\"", "\x27"):
            v = v[1:-1]
        sys.stdout.write(v)
        break
' "$key" "$ENV_FILE"
}

SECRET_MOUNTS=()
for key in "${SECRET_KEYS[@]}"; do
    val="$(get_env_val "$key")"
    if [ -z "$val" ]; then
        continue
    fi
    secret_id="job-sentry-$(echo "$key" | tr '[:upper:]_' '[:lower:]-')"
    if ! gcloud secrets describe "$secret_id" --project="$GCP_PROJECT" >/dev/null 2>&1; then
        gcloud secrets create "$secret_id" --replication-policy="automatic" --project="$GCP_PROJECT" >/dev/null
    fi
    printf '%s' "$val" | gcloud secrets versions add "$secret_id" --data-file=- --project="$GCP_PROJECT" >/dev/null
    SECRET_MOUNTS+=("${key}=${secret_id}:latest")
    echo "    Synced secret: ${key} -> ${secret_id}"
done

SECRETS_FLAG="$(IFS=,; echo "${SECRET_MOUNTS[*]}")"

S3_BUCKET="$(get_env_val RESUMES_S3_BUCKET)"
S3_ENDPOINT="$(get_env_val RESUMES_S3_ENDPOINT_URL)"
S3_REGION="$(get_env_val RESUMES_S3_REGION)"
S3_PREFIX="$(get_env_val RESUMES_S3_KEY_PREFIX)"
FRONTEND_URL_VAL="$(get_env_val FRONTEND_URL)"
CORS_VAL="$(get_env_val ALLOWED_CORS_ORIGINS)"

# 5. Build & push container images via Cloud Build (zero local docker push issues)
echo ""
echo "==> [5/8] Building backend & frontend images with Cloud Build..."
TAG="$(git rev-parse --short HEAD 2>/dev/null || date +%Y%m%d%H%M%S)"
BACKEND_IMAGE="${GCP_REGION}-docker.pkg.dev/${GCP_PROJECT}/${REPO_NAME}/backend:${TAG}"
FRONTEND_IMAGE="${GCP_REGION}-docker.pkg.dev/${GCP_PROJECT}/${REPO_NAME}/frontend:${TAG}"

gcloud builds submit backend --tag "$BACKEND_IMAGE" --project "$GCP_PROJECT"
gcloud builds submit frontend --tag "$FRONTEND_IMAGE" --project "$GCP_PROJECT"

COMMON_ENV="ENVIRONMENT=production,DEBUG=false,DOCS_ENABLED=false,AI_ENV=production,LOG_LEVEL=INFO,ALEMBIC_CONFIRM_DB=postgres,DB_POOL_SIZE=5,DB_MAX_OVERFLOW=5,DB_WORKER_POOL_SIZE=2,DB_WORKER_MAX_OVERFLOW=2,RESUMES_STORAGE_BACKEND=s3,RESUMES_S3_BUCKET=${S3_BUCKET},RESUMES_S3_ENDPOINT_URL=${S3_ENDPOINT},RESUMES_S3_REGION=${S3_REGION:-auto},RESUMES_S3_KEY_PREFIX=${S3_PREFIX},RESUMES_TESSERACT_CMD=/usr/bin/tesseract,RESUMES_LOG_TRACEBACKS=false"

# 6. Run Alembic database migrations ONCE via Cloud Run Job
echo ""
echo "==> [6/8] Running Alembic database migrations via Cloud Run Job '${MIGRATE_JOB}'..."
gcloud run jobs deploy "$MIGRATE_JOB" \
    --image "$BACKEND_IMAGE" \
    --region "$GCP_REGION" \
    --project "$GCP_PROJECT" \
    --service-account "$RUNTIME_SA" \
    --memory 512Mi \
    --max-retries 1 \
    --command "alembic" \
    --args "upgrade,head" \
    --set-env-vars "$COMMON_ENV" \
    --set-secrets "$SECRETS_FLAG"

gcloud run jobs execute "$MIGRATE_JOB" \
    --region "$GCP_REGION" \
    --project "$GCP_PROJECT" \
    --wait

# 7. Deploy API, internal Celery Worker+Beat, and Frontend Web SPA
echo ""
echo "==> [7/8] Deploying Cloud Run services (${API_SERVICE}, ${WORKER_SERVICE}, ${WEB_SERVICE})..."

gcloud run deploy "$API_SERVICE" \
    --image "$BACKEND_IMAGE" \
    --region "$GCP_REGION" \
    --project "$GCP_PROJECT" \
    --service-account "$RUNTIME_SA" \
    --allow-unauthenticated \
    --memory 1Gi \
    --cpu 1 \
    --min-instances 1 \
    --max-instances 5 \
    --timeout 300 \
    --set-env-vars "${COMMON_ENV},GIT_COMMIT=${TAG},FRONTEND_URL=${FRONTEND_URL_VAL},ALLOWED_CORS_ORIGINS=${CORS_VAL}" \
    --set-secrets "$SECRETS_FLAG"

API_URL="$(gcloud run services describe "$API_SERVICE" --region "$GCP_REGION" --project "$GCP_PROJECT" --format='value(status.url)')"
echo "    API URL: $API_URL"

# Worker + Beat runs with always-on CPU (`--no-cpu-throttling`) and `--ingress=internal` (zero public exposure!)
gcloud run deploy "$WORKER_SERVICE" \
    --image "$BACKEND_IMAGE" \
    --region "$GCP_REGION" \
    --project "$GCP_PROJECT" \
    --service-account "$RUNTIME_SA" \
    --ingress internal \
    --no-allow-unauthenticated \
    --no-cpu-throttling \
    --memory 1Gi \
    --cpu 1 \
    --min-instances 1 \
    --max-instances 1 \
    --command "python" \
    --args "scripts/run_worker_cloudrun.py" \
    --set-env-vars "${COMMON_ENV},CELERY_CONCURRENCY=2,CELERY_RUN_BEAT=true" \
    --set-secrets "$SECRETS_FLAG"

gcloud run deploy "$WEB_SERVICE" \
    --image "$FRONTEND_IMAGE" \
    --region "$GCP_REGION" \
    --project "$GCP_PROJECT" \
    --allow-unauthenticated \
    --memory 256Mi \
    --cpu 1 \
    --min-instances 0 \
    --max-instances 5 \
    --set-env-vars "BACKEND_UPSTREAM=${API_URL}"

WEB_URL="$(gcloud run services describe "$WEB_SERVICE" --region "$GCP_REGION" --project "$GCP_PROJECT" --format='value(status.url)')"
echo "    Web URL: $WEB_URL"

# Ensure API's FRONTEND_URL & ALLOWED_CORS_ORIGINS include the deployed Cloud Run web URL
if [[ "$CORS_VAL" != *"$WEB_URL"* ]]; then
    echo "    Updating API CORS & FRONTEND_URL to include ${WEB_URL}..."
    NEW_CORS="${WEB_URL}"
    if [ -n "$CORS_VAL" ] && [[ "$CORS_VAL" != *"example.com"* ]]; then
        NEW_CORS="${CORS_VAL},${WEB_URL}"
    fi
    gcloud run services update "$API_SERVICE" \
        --region "$GCP_REGION" \
        --project "$GCP_PROJECT" \
        --update-env-vars "FRONTEND_URL=${WEB_URL},ALLOWED_CORS_ORIGINS=${NEW_CORS}" >/dev/null
fi

# 8. Post-deploy live smoke test
echo ""
echo "==> [8/8] Running live smoke verification against ${WEB_URL}..."
sleep 5
"$PYTHON_BIN" scripts/prod_smoke_test.py --base-url "$WEB_URL"

echo ""
echo "==================================================================="
echo "Google Cloud Run deployment complete!"
echo "  App URL : ${WEB_URL}"
echo "  Health  : ${WEB_URL}/health"
echo "  Ready   : ${WEB_URL}/ready"
echo ""
echo "Reminder (if using Google Sign-In):"
echo "  Add '${WEB_URL}' to Google Cloud Console -> APIs & Services ->"
echo "  Credentials -> OAuth 2.0 Client -> Authorized JavaScript origins."
echo "==================================================================="
