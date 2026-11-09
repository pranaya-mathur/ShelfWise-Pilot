#!/bin/sh
set -e

# Wait for Postgres, then optionally migrate, then exec the service command.
python - <<'PY'
import os
import sys
import time

import psycopg2

host = os.environ.get("POSTGRES_SERVER", "postgres")
port = int(os.environ.get("POSTGRES_PORT", "5432"))
user = os.environ.get("POSTGRES_USER", "postgres")
password = os.environ.get("POSTGRES_PASSWORD", "postgres")
dbname = os.environ.get("POSTGRES_DB", "catalog_db")

deadline = time.time() + 90
last_err = None
while time.time() < deadline:
    try:
        conn = psycopg2.connect(
            host=host,
            port=port,
            user=user,
            password=password,
            dbname=dbname,
        )
        conn.close()
        print(f"Postgres ready at {host}:{port}/{dbname}", flush=True)
        sys.exit(0)
    except Exception as exc:  # noqa: BLE001 — bootstrap wait loop
        last_err = exc
        time.sleep(1)

print(f"Timed out waiting for Postgres: {last_err}", flush=True)
sys.exit(1)
PY

if [ "${RUN_MIGRATIONS:-false}" = "true" ]; then
  echo "Running alembic upgrade head..."
  alembic upgrade head
fi

exec "$@"
