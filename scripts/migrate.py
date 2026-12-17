"""Apply ordered SQL migrations using the administrative database URL."""
from __future__ import annotations

import os
from pathlib import Path

import psycopg

ROOT = Path(__file__).resolve().parents[1]
MIGRATIONS = ROOT / "services" / "api" / "migrations"


def main() -> None:
    database_url = os.environ.get("DATABASE_ADMIN_URL")
    if not database_url:
        raise SystemExit("DATABASE_ADMIN_URL is required; do not run migrations as the app role")
    dsn = database_url.replace("postgresql+psycopg://", "postgresql://", 1)
    with psycopg.connect(dsn) as connection:
        connection.execute(
            """
            CREATE TABLE IF NOT EXISTS public.schema_migrations (
                version TEXT PRIMARY KEY,
                applied_at TIMESTAMPTZ NOT NULL DEFAULT now()
            )
            """
        )
        applied = {
            row[0]
            for row in connection.execute(
                "SELECT version FROM public.schema_migrations"
            ).fetchall()
        }
        for migration in sorted(MIGRATIONS.glob("*.sql")):
            if migration.name in applied:
                print(f"skip {migration.name}")
                continue
            sql = migration.read_text(encoding="utf-8")
            print(f"apply {migration.name}")
            with connection.transaction():
                connection.execute(sql, prepare=False)
                connection.execute(
                    "INSERT INTO public.schema_migrations(version) VALUES (%s)",
                    (migration.name,),
                )
    print("Database migrations complete")


if __name__ == "__main__":
    main()
