#!/usr/bin/env bash
# =============================================================================
# Job Sentry — Smooth Guided Fly.io + Supabase Deployment Script
# =============================================================================
# Runs preflight zero-leak checks, creates Fly apps if missing, imports secrets
# securely without echoing values, deploys API (with auto Alembic migration),
# deploys Frontend SPA proxying over Fly 6PN private networking, and runs the
# live production smoke test suite.
#
# Usage:
#   ./scripts/deploy_fly.sh
#   API_APP=my-api WEB_APP=my-web REGION=sin ENV_FILE=deploy/fly/.env.fly ./scripts/deploy_fly.sh
# =============================================================================

set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT_DIR"

API_APP="${API_APP:-job-sentry-api}"
WEB_APP="${WEB_APP:-job-sentry-web}"
REGION="${REGION:-sin}"
ENV_FILE="${ENV_FILE:-deploy/fly/.env.fly}"
PYTHON_BIN="${PYTHON_BIN:-backend/.venv/bin/python}"
if [ ! -x "$PYTHON_BIN" ]; then
    PYTHON_BIN="python3"
fi

echo "==> Job Sentry Fly.io + Supabase Deployment"
echo "    API App : $API_APP"
echo "    Web App : $WEB_APP"
echo "    Region  : $REGION"
echo "    Secrets : $ENV_FILE"
echo ""

# 1. Verify flyctl is installed & authenticated
if ! command -v fly >/dev/null 2>&1; then
    echo "ERROR: 'fly' CLI (flyctl) is not installed. Install via: curl -L https://fly.io/install.sh | sh" >&2
    exit 1
fi

if ! fly auth whoami >/dev/null 2>&1; then
    echo "ERROR: Not logged into Fly.io. Run: fly auth login" >&2
    exit 1
fi

# 2. Run preflight zero-leak & live Supabase/Redis/S3 validation BEFORE touching Fly.io
echo "==> [1/6] Running preflight zero-leak & connectivity checks..."
PYTHONPATH=backend "$PYTHON_BIN" scripts/preflight_fly_supabase.py --env-file "$ENV_FILE"

# 3. Ensure Fly apps exist
echo ""
echo "==> [2/6] Ensuring Fly apps exist..."
if ! fly status -a "$API_APP" >/dev/null 2>&1; then
    echo "    Creating API app '$API_APP'..."
    fly apps create "$API_APP"
else
    echo "    API app '$API_APP' already exists."
fi

if ! fly status -a "$WEB_APP" >/dev/null 2>&1; then
    echo "    Creating Web app '$WEB_APP'..."
    fly apps create "$WEB_APP"
else
    echo "    Web app '$WEB_APP' already exists."
fi

# 4. Ensure Fly.io Tigris object storage exists if no custom RESUMES_S3_* configured
if ! grep -Eq '^\s*RESUMES_S3_BUCKET=' "$ENV_FILE"; then
    if ! fly secrets list -a "$API_APP" 2>/dev/null | grep -q 'BUCKET_NAME'; then
        echo ""
        echo "==> [3a/6] Creating private Fly.io Tigris object storage bucket for '$API_APP'..."
        fly storage create -a "$API_APP"
    else
        echo "    Fly.io Tigris storage (BUCKET_NAME) already attached to '$API_APP'."
    fi
fi

# 5. Securely import secrets into API app (never prints values; strips comments/blank lines)
echo ""
echo "==> [3/6] Importing secrets into '$API_APP' (staged until deploy)..."
grep -Ev '^\s*(#|$)' "$ENV_FILE" | fly secrets import --stage -a "$API_APP"

# 5. Deploy Backend API + Worker + Beat (release_command runs `alembic upgrade head`)
echo ""
echo "==> [4/6] Deploying backend API, Celery worker & beat to '$API_APP'..."
fly deploy \
    --app "$API_APP" \
    --primary-region "$REGION" \
    --config deploy/fly/fly.api.toml \
    --dockerfile backend/Dockerfile \
    backend

# 6. Deploy Frontend SPA pointing at backend over Fly private 6PN network
echo ""
echo "==> [5/6] Deploying frontend SPA to '$WEB_APP' (6PN upstream: http://${API_APP}.internal:8000)..."
fly deploy \
    --app "$WEB_APP" \
    --primary-region "$REGION" \
    --config deploy/fly/fly.web.toml \
    --dockerfile frontend/Dockerfile \
    --env "BACKEND_UPSTREAM=http://${API_APP}.internal:8000" \
    frontend

# 7. Run live production smoke tests against deployed HTTPS URL
WEB_URL="https://${WEB_APP}.fly.dev"
echo ""
echo "==> [6/6] Running live smoke verification against ${WEB_URL}..."
sleep 5
"$PYTHON_BIN" scripts/prod_smoke_test.py --base-url "$WEB_URL" || {
    echo ""
    echo "WARN: Smoke test reported an issue. Inspect logs with:"
    echo "      fly logs -a $API_APP"
    echo "      fly logs -a $WEB_APP"
    exit 1
}

echo ""
echo "==================================================================="
echo "Deployment complete!"
echo "  App URL : ${WEB_URL}"
echo "  Health  : ${WEB_URL}/health"
echo "  Ready   : ${WEB_URL}/ready"
echo ""
echo "Reminder (if using Google Sign-In):"
echo "  Add '${WEB_URL}' to Google Cloud Console -> OAuth 2.0 Client ->"
echo "  Authorized JavaScript origins."
echo "==================================================================="
