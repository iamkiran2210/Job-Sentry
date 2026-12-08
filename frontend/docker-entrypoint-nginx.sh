#!/bin/sh
set -eu

# Listen port: 80 on Docker Compose / Fly.io, 8080 on Google Cloud Run (injected via $PORT)
PORT="${PORT:-80}"

# Auto-detect container DNS resolver (Docker 127.0.0.11, Fly.io 6PN [fdaa::3], or GCP resolver)
if [ -z "${NGINX_RESOLVER:-}" ]; then
    ns=$(awk '/^nameserver[[:space:]]+/ {print $2; exit}' /etc/resolv.conf 2>/dev/null || true)
    case "$ns" in
        *:*) NGINX_RESOLVER="[$ns]" ;;
        "")  NGINX_RESOLVER="127.0.0.11" ;;
        *)   NGINX_RESOLVER="$ns" ;;
    esac
fi

BACKEND_UPSTREAM="${BACKEND_UPSTREAM:-http://backend:8000}"

# Cloud Run HTTPS upstreams require Host to match the backend hostname (SNI + GFE routing),
# whereas internal HTTP upstreams (Docker / Fly 6PN) forward the browser's $http_host.
if [ -z "${BACKEND_HOST_HEADER:-}" ]; then
    case "$BACKEND_UPSTREAM" in
        https://*)
            BACKEND_HOST_HEADER=$(printf '%s' "$BACKEND_UPSTREAM" | sed -E 's#^https://([^/]+).*#\1#')
            ;;
        *)
            BACKEND_HOST_HEADER='$http_host'
            ;;
    esac
fi

export PORT NGINX_RESOLVER BACKEND_UPSTREAM BACKEND_HOST_HEADER

envsubst '${PORT} ${NGINX_RESOLVER} ${BACKEND_UPSTREAM} ${BACKEND_HOST_HEADER}' \
    < /etc/nginx/templates/default.conf.template \
    > /etc/nginx/conf.d/default.conf
