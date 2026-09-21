#!/usr/bin/env bash
# dev-db.sh -- zero-cost LOCAL Postgres for development (no shared cloud DB).
#
#   scripts/dev-db.sh up        start the `db` compose service, wait until healthy
#   scripts/dev-db.sh migrate   prisma migrate deploy against the LOCAL db
#   scripts/dev-db.sh seed      run seed_config -> seed_catalog -> seed_admin (+ internal user)
#   scripts/dev-db.sh status    container health, migration count, row counts (no host psql needed)
#   scripts/dev-db.sh url       print the local DATABASE_URL to put in apps/backend/.env
#   scripts/dev-db.sh reset     DROP the local volume (asks first; --yes skips the prompt)
#   scripts/dev-db.sh all       up + migrate + seed
#
# Safety: this script never reads apps/backend/.env and always talks to its own
# LOCAL URL (override with LOCAL_DATABASE_URL). `migrate` and `seed` REFUSE to
# run unless that URL's host is localhost / 127.0.0.1 / ::1, so it cannot be
# pointed at the shared/cloud database by accident. Only `prisma migrate
# deploy` is used -- never `migrate dev` / `db push`.
#
# Works from Linux/macOS and from Git Bash on Windows (needs docker + uv).
# NOTE: apps/backend/main.py calls load_dotenv(override=True), so a real .env
# beats the environment when you RUN the backend -- point that .env at the
# local URL (see apps/backend/.env.example) before starting uvicorn.
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
BACKEND="$ROOT/apps/backend"
COMPOSE_PROJECT="fracktal-ops"
CONTAINER="fracktal_dev_db"
VOLUME_KEY="fracktal_dev_db_data"
LOCAL_URL_DEFAULT="postgresql://fracktal:fracktal_dev@localhost:5433/fracktal_dev"
LOCAL_URL="${LOCAL_DATABASE_URL:-$LOCAL_URL_DEFAULT}"

die() { echo "dev-db: $*" >&2; exit 1; }

compose() { (cd "$ROOT" && docker compose -p "$COMPOSE_PROJECT" -f docker-compose.yml "$@"); }

# host of a postgres URL: strips scheme, userinfo (up to the LAST @), path,
# query and port; understands bracketed IPv6 ([::1]).
url_host() {
  local rest="${1#*://}" auth hostport
  auth="${rest%%/*}"; auth="${auth%%\?*}"
  hostport="${auth##*@}"
  if [[ "$hostport" == \[* ]]; then
    hostport="${hostport#\[}"; printf '%s' "${hostport%%]*}"
  else
    printf '%s' "${hostport%%:*}"
  fi
}

require_local_url() {
  # libpq/Prisma let a `host=`/`hostaddr=` query parameter override the authority
  # host (e.g. postgresql://u:p@localhost/db?host=/cloudsql/...): never allow it.
  case "$LOCAL_URL" in
    *[\?\&]host=*|*[\?\&]hostaddr=*) die "refusing: the URL carries a host=/hostaddr= query parameter that overrides the host. dev-db only ever touches a local database." ;;
  esac
  local host; host="$(url_host "$LOCAL_URL")"
  case "$host" in
    localhost|127.0.0.1|::1) ;;
    *) die "refusing: database host is '${host:-<empty>}', not localhost/127.0.0.1/::1. dev-db only ever touches a local database." ;;
  esac
}

# Everything that talks to the database gets ONLY these variables for the URL.
db_env() {
  export DATABASE_URL="$LOCAL_URL" DIRECT_URL="$LOCAL_URL"
  export PYTHONUTF8=1 PYTHONIOENCODING=utf-8   # seeders print non-ASCII; Windows cp1252 would crash
}

cmd_up() {
  command -v docker >/dev/null || die "docker not found on PATH"
  docker info >/dev/null 2>&1 || die "docker daemon is not running (start Docker Desktop)"
  compose up -d db
  printf 'waiting for %s to become healthy' "$CONTAINER"
  local i status
  for i in $(seq 1 60); do
    status="$(docker inspect --format '{{if .State.Health}}{{.State.Health.Status}}{{else}}none{{end}}' "$CONTAINER" 2>/dev/null || echo missing)"
    if [[ "$status" == "healthy" ]]; then echo " ... healthy"; echo "local URL: $LOCAL_URL"; return 0; fi
    printf '.'; sleep 2
  done
  echo; die "database did not become healthy within 120s (docker logs $CONTAINER)"
}

cmd_migrate() {
  require_local_url; db_env
  cd "$BACKEND"
  echo "applying migrations to $(url_host "$LOCAL_URL") (prisma migrate deploy) ..."
  uv run prisma migrate deploy
}

cmd_seed() {
  require_local_url; db_env
  cd "$BACKEND"
  # Order matters: seed_catalog reads the precision_factor_* EngineSetting rows
  # that seed_config creates, so config must run first.
  echo "== seed_config.py (engine settings, process params, DFM rules, charges)"
  uv run python seed_config.py
  echo "== seed_catalog.py (process, machines, materials, precision, infill)"
  uv run python seed_catalog.py
  # Throwaway local logins -- never use these values anywhere real.
  echo "== seed_admin.py"
  local out rc=0
  out="$(ADMIN_EMAIL="${ADMIN_EMAIL:-admin@fracktal.local}" ADMIN_PASSWORD="${ADMIN_PASSWORD:-admin12345}" \
         ADMIN_NAME="${ADMIN_NAME:-Local Admin}" uv run python seed_admin.py 2>&1)" || rc=$?
  echo "$out"
  if [[ $rc -ne 0 ]] && ! grep -q "Refusing to run" <<<"$out"; then die "seed_admin.py failed"; fi
  echo "== seed_internal_user.py"
  INTERNAL_USER_EMAIL="${INTERNAL_USER_EMAIL:-internal@fracktal.local}" \
    INTERNAL_USER_PASSWORD="${INTERNAL_USER_PASSWORD:-internal12345}" uv run python seed_internal_user.py
  echo
  echo "local staff logins: ${ADMIN_EMAIL:-admin@fracktal.local} / ${ADMIN_PASSWORD:-admin12345} (admin), internal@fracktal.local / internal12345 (internal)"
}

cmd_status() {
  docker info >/dev/null 2>&1 || die "docker daemon is not running"
  local state
  state="$(docker inspect --format '{{.State.Status}} / health={{if .State.Health}}{{.State.Health.Status}}{{else}}none{{end}}' "$CONTAINER" 2>/dev/null || true)"
  if [[ -z "$state" ]]; then echo "container $CONTAINER: not created (run: scripts/dev-db.sh up)"; return 0; fi
  echo "container $CONTAINER: $state"
  echo "local URL: $LOCAL_URL"
  # psql runs INSIDE the container, so nothing needs installing on the host.
  q() { docker exec "$CONTAINER" psql -U fracktal -d fracktal_dev -tA -c "$1" 2>/dev/null || true; }
  echo "applied migrations: $(q 'SELECT count(*) FROM _prisma_migrations WHERE finished_at IS NOT NULL')"
  for t in materials processes machines machine_materials infill_options precision_options parameter_sets \
           process_parameters engine_settings dfm_rules post_processing_charges app_settings users; do
    printf '  %-24s %s\n' "$t" "$(q "SELECT count(*) FROM $t")"
  done
}

cmd_reset() {
  command -v docker >/dev/null || die "docker not found on PATH"
  if [[ "${1:-}" != "--yes" ]]; then
    printf 'This DELETES the local dev database volume (%s). Type "reset" to continue: ' "$VOLUME_KEY"
    local ans; read -r ans || ans=""
    [[ "$ans" == "reset" ]] || die "aborted"
  fi
  local vol
  vol="$(docker inspect --format '{{range .Mounts}}{{.Name}}{{end}}' "$CONTAINER" 2>/dev/null || true)"
  compose rm -sfv db >/dev/null 2>&1 || true
  [[ -n "$vol" ]] || vol="${COMPOSE_PROJECT}_${VOLUME_KEY}"
  docker volume rm "$vol" >/dev/null 2>&1 && echo "removed volume $vol" || echo "no volume $vol to remove"
}

case "${1:-}" in
  up)      cmd_up ;;
  migrate) cmd_migrate ;;
  seed)    cmd_seed ;;
  status)  cmd_status ;;
  url)     echo "$LOCAL_URL" ;;
  reset)   shift; cmd_reset "${1:-}" ;;
  all)     cmd_up; cmd_migrate; cmd_seed ;;
  *)       sed -n '2,12p' "${BASH_SOURCE[0]}" | sed 's/^# \{0,1\}//'; [[ -z "${1:-}" ]] || exit 2 ;;
esac
