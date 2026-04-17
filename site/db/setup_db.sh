#!/usr/bin/env bash
set -euo pipefail

PGPORT=5433
SCHEMA_DIR="$(cd "$(dirname "$0")" && pwd)"

echo "==> Creating role hansard_svc if it doesn't exist..."
sudo -u postgres psql -p "$PGPORT" <<'SQL'
DO $$
BEGIN
    IF NOT EXISTS (SELECT FROM pg_roles WHERE rolname = 'hansard_svc') THEN
        CREATE ROLE hansard_svc WITH LOGIN PASSWORD 'hansard_dev';
        RAISE NOTICE 'Role hansard_svc created.';
    ELSE
        RAISE NOTICE 'Role hansard_svc already exists.';
    END IF;
END
$$;
SQL

echo "==> Creating database hansard if it doesn't exist..."
sudo -u postgres psql -p "$PGPORT" <<'SQL'
SELECT 'CREATE DATABASE hansard OWNER hansard_svc'
WHERE NOT EXISTS (SELECT FROM pg_database WHERE datname = 'hansard')
\gexec
SQL

echo "==> Running schema.sql against hansard database..."
sudo -u postgres psql -p "$PGPORT" -d hansard -f "${SCHEMA_DIR}/schema.sql"

echo "==> Granting privileges to hansard_svc..."
sudo -u postgres psql -p "$PGPORT" -d hansard <<'SQL'
GRANT ALL ON ALL TABLES    IN SCHEMA public TO hansard_svc;
GRANT ALL ON ALL SEQUENCES IN SCHEMA public TO hansard_svc;
ALTER DEFAULT PRIVILEGES IN SCHEMA public GRANT ALL ON TABLES TO hansard_svc;
ALTER DEFAULT PRIVILEGES IN SCHEMA public GRANT ALL ON SEQUENCES TO hansard_svc;
SQL

echo "Done."
