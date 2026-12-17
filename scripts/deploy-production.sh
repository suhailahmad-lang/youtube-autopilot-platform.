#!/bin/sh
# Idempotent production deployment. Run from the repository root on the Docker host.
set -eu

ENV_FILE="${1:-.env.production}"
if [ ! -f "$ENV_FILE" ]; then
  echo "Missing $ENV_FILE; create it from .env.production.example and configure real values." >&2
  exit 1
fi

compose() {
  docker compose --env-file "$ENV_FILE" "$@"
}

echo "[1/5] Validate Compose configuration"
compose config --quiet

echo "[2/5] Start PostgreSQL"
compose up -d db
attempt=0
until compose exec -T db pg_isready -U "${POSTGRES_USER:-postgres}" -d "${POSTGRES_DB:-youtube_autopilot}" >/dev/null 2>&1; do
  attempt=$((attempt + 1))
  if [ "$attempt" -ge 30 ]; then
    echo "PostgreSQL did not become ready." >&2
    exit 1
  fi
  sleep 2
done

echo "[3/5] Apply pending database migrations as administrator"
compose --profile ops run --rm migrate

echo "[4/5] Build and start application services"
compose up -d --build api worker render-worker web

echo "[5/5] Verify API, web, and worker containers"
attempt=0
until compose exec -T api python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/health/ready', timeout=3)" >/dev/null 2>&1; do
  attempt=$((attempt + 1))
  if [ "$attempt" -ge 30 ]; then
    compose logs --tail=100 api >&2
    echo "API readiness check failed." >&2
    exit 1
  fi
  sleep 2
done

attempt=0
until compose exec -T web wget -qO /dev/null http://127.0.0.1:8080/; do
  attempt=$((attempt + 1))
  if [ "$attempt" -ge 30 ]; then
    compose logs --tail=100 web >&2
    echo "Web readiness check failed." >&2
    exit 1
  fi
  sleep 2
done

for service in worker render-worker; do
  if ! compose ps --status running --services | grep -qx "$service"; then
    compose logs --tail=100 "$service" >&2
    echo "$service is not running." >&2
    exit 1
  fi
done

compose ps
echo "Deployment containers are running and API/web readiness checks passed."
echo "Complete external TLS, DNS, backup, monitoring, and private YouTube upload verification separately."
