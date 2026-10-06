#!/bin/sh
# One-time (idempotent): staging role + database on the shared Cloud SQL
# instance fracktal-ops-db. Runs as the instance admin (postgres) through the
# Cloud SQL proxy on localhost:15433; prints no secrets. Usage (2026-10-06):
#   1. cloud-sql-proxy --token "$(gcloud auth print-access-token)"
#        --address 0.0.0.0 --port 15433 calm-segment-184114:asia-south1:fracktal-ops-db &
#   2. export ADMIN_PW="$(gcloud secrets versions access latest --secret fracktal-ops-db-password)"
#      export STAGING_PW="$(gcloud secrets versions access latest --secret staging-db-password)"
#   3. docker run --rm -e ADMIN_PW -e STAGING_PW -v "$PWD/scripts/ops:/s"
#        postgres:17-alpine sh /s/staging_db.sh
# Ends by proving isolation: as staging_app, reading production tables fails.
set -e
export PGHOST=host.docker.internal PGPORT=15433 PGUSER=postgres PGDATABASE=postgres PGPASSWORD="$ADMIN_PW"

psql -v ON_ERROR_STOP=1 -q -v pw="$STAGING_PW" <<'SQL'
SELECT format('CREATE ROLE staging_app LOGIN PASSWORD %L', :'pw')
  WHERE NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'staging_app') \gexec
SELECT format('ALTER ROLE staging_app LOGIN PASSWORD %L', :'pw') \gexec
-- PG16+: CREATE DATABASE ... OWNER needs SET ROLE on the owner. This makes
-- the admin a member of staging_app (admin -> staging), never the reverse.
GRANT staging_app TO postgres WITH SET TRUE, INHERIT FALSE;
SELECT 'CREATE DATABASE fracktal_staging OWNER staging_app'
  WHERE NOT EXISTS (SELECT 1 FROM pg_database WHERE datname = 'fracktal_staging') \gexec
SQL
echo "role + database: ok"
echo "staging_app memberships: $(psql -tAc "SELECT coalesce(string_agg(r.rolname, ','), 'none') FROM pg_auth_members m JOIN pg_roles r ON r.oid = m.roleid JOIN pg_roles u ON u.oid = m.member WHERE u.rolname = 'staging_app'")"

# Isolation checks, as the staging role itself.
export PGUSER=staging_app PGPASSWORD="$STAGING_PW"
if psql -d postgres -tAc 'SELECT count(*) FROM users' >/dev/null 2>&1; then
  echo "ISOLATION FAILED: staging_app can read production tables"; exit 1
else
  echo "isolation: staging_app cannot read production tables (good)"
fi
psql -d fracktal_staging -v ON_ERROR_STOP=1 -qc 'CREATE TABLE IF NOT EXISTS _staging_probe (id int); DROP TABLE _staging_probe;'
echo "staging_app can create tables in fracktal_staging (good)"
