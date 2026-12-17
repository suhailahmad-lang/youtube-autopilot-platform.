#!/bin/sh
# Post-deployment smoke test. Run from the repository root on the Docker host.
set -eu

ENV_FILE="${1:-.env.production}"
if [ ! -f "$ENV_FILE" ]; then
  echo "Missing $ENV_FILE." >&2
  exit 1
fi

compose() {
  docker compose --env-file "$ENV_FILE" "$@"
}

fail() {
  echo "SMOKE CHECK FAILED: $1" >&2
  exit 1
}

echo "[1/5] Validate production environment and Compose"
python3 scripts/validate-production-env.py "$ENV_FILE"
compose config --quiet

echo "[2/5] Verify required services are running"
for service in db api worker render-worker automation-worker web caddy; do
  if ! compose ps --status running --services | grep -qx "$service"; then
    compose logs --tail=80 "$service" >&2 || true
    fail "$service is not running"
  fi
done

echo "[3/5] Verify PostgreSQL accepts connections"
compose exec -T db sh -c 'pg_isready -U "$POSTGRES_USER" -d "$POSTGRES_DB"' >/dev/null \
  || fail "PostgreSQL is not accepting connections"

echo "[4/5] Verify API liveness and readiness"
compose exec -T api python -c '
import urllib.error
import urllib.request
for path in ("/health/live", "/health/ready"):
    try:
        with urllib.request.urlopen("http://127.0.0.1:8000" + path, timeout=5) as response:
            if response.status != 200:
                raise SystemExit(f"{path} returned HTTP {response.status}")
    except (urllib.error.URLError, TimeoutError) as exc:
        raise SystemExit(f"{path} failed: {type(exc).__name__}") from None
' || fail "API health endpoints failed"

echo "[5/5] Verify web responds over its internal HTTP listener"
compose exec -T web wget -qO /dev/null http://127.0.0.1:8080/ \
  || fail "Web dashboard did not return HTTP success"

compose ps
echo "Smoke checks passed. This does not verify external TLS/DNS, provider credentials, YouTube uploads, or Android release signing."
