#!/bin/sh
set -eu

: "${APP_DB_PASSWORD:?APP_DB_PASSWORD is required}"
: "${WORKER_DB_PASSWORD:?WORKER_DB_PASSWORD is required}"

psql --username "$POSTGRES_USER" --dbname "$POSTGRES_DB" \
  --set=ON_ERROR_STOP=1 \
  --set=api_password="$APP_DB_PASSWORD" \
  --set=worker_password="$WORKER_DB_PASSWORD" \
  --set=db_name="$POSTGRES_DB" <<'SQL'
SELECT format('CREATE ROLE youtube_api LOGIN PASSWORD %L', :'api_password')
WHERE NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'youtube_api')
\gexec
SELECT format('CREATE ROLE youtube_worker LOGIN PASSWORD %L', :'worker_password')
WHERE NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'youtube_worker')
\gexec
GRANT CONNECT ON DATABASE :"db_name" TO youtube_api, youtube_worker;
GRANT USAGE ON SCHEMA public TO youtube_api, youtube_worker;
SQL
