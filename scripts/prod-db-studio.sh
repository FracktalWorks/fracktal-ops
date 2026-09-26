#!/usr/bin/env bash
# Open Prisma Studio on the PRODUCTION database, view-only.
#
#   bash scripts/prod-db-studio.sh              # opens Studio in your browser
#   bash scripts/prod-db-studio.sh --password   # print the read-only password (for Cloud SQL Studio / DBeaver)
#
# Connects as `fracktal_readonly`: SELECT-only on every table, and its sessions
# are read-only by default, so edits and deletes made in Studio are refused by
# the database. Nothing here can change production data.
#
# How: starts the Cloud SQL Auth Proxy (downloaded once to ~/.cache/fracktal),
# authenticated with your own gcloud login, reads the password from Secret
# Manager (fracktal-ops-db-readonly-password) without printing it, and runs the
# backend's Prisma Studio. Stops the proxy when Studio exits (Ctrl+C).
#
# Needs: gcloud logged in with access to project calm-segment-184114 (Cloud SQL
# Client + Secret Manager Secret Accessor), and `uv` (apps/backend's tooling).
# Env overrides: PROXY_PORT (default 5436), STUDIO_PORT (default 5555),
# STUDIO_BROWSER=none to not open a browser.
set -euo pipefail

PROJECT=calm-segment-184114
INSTANCE="$PROJECT:asia-south1:fracktal-ops-db"
SECRET=fracktal-ops-db-readonly-password
PROXY_VERSION=v2.25.4
PROXY_PORT="${PROXY_PORT:-5436}"
STUDIO_PORT="${STUDIO_PORT:-5555}"
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"

# Git Bash on Windows: route gcloud through its Python entrypoint (see the shim).
# shellcheck source=ci/_win-gcloud-shim.sh
source "$ROOT/scripts/ci/_win-gcloud-shim.sh"

read_password() {
  gcloud secrets versions access latest --secret="$SECRET" --project="$PROJECT"
}

if [ "${1:-}" = "--password" ]; then
  echo "Cloud SQL Studio / DBeaver login (view-only):"
  echo "  instance: fracktal-ops-db   database: postgres   user: fracktal_readonly"
  echo "  password: $(read_password)"
  exit 0
fi

# ---- Cloud SQL Auth Proxy ---------------------------------------------------
proxy="$(command -v cloud-sql-proxy || true)"
if [ -z "$proxy" ]; then
  case "$(uname -s)" in
    MINGW*|MSYS*|CYGWIN*) asset="cloud-sql-proxy.x64.exe"; name="cloud-sql-proxy.exe" ;;
    Darwin) asset="cloud-sql-proxy.darwin.$( [ "$(uname -m)" = arm64 ] && echo arm64 || echo amd64 )"; name="cloud-sql-proxy" ;;
    *) asset="cloud-sql-proxy.linux.amd64"; name="cloud-sql-proxy" ;;
  esac
  proxy="$HOME/.cache/fracktal/$PROXY_VERSION/$name"
  if [ ! -x "$proxy" ]; then
    echo "Downloading Cloud SQL Auth Proxy $PROXY_VERSION ..."
    mkdir -p "$(dirname "$proxy")"
    curl -fsSL -o "$proxy" "https://storage.googleapis.com/cloud-sql-connectors/cloud-sql-proxy/$PROXY_VERSION/$asset"
    chmod +x "$proxy"
  fi
fi

log="$(mktemp)"
"$proxy" --gcloud-auth --address 127.0.0.1 --port "$PROXY_PORT" "$INSTANCE" >"$log" 2>&1 &
proxy_pid=$!
trap 'kill "$proxy_pid" 2>/dev/null || true; rm -f "$log"' EXIT
for _ in $(seq 1 30); do
  grep -q "ready for new connections" "$log" && break
  if ! kill -0 "$proxy_pid" 2>/dev/null; then cat "$log"; echo "Cloud SQL Auth Proxy exited (is gcloud logged in?)." >&2; exit 1; fi
  sleep 1
done
grep -q "ready for new connections" "$log" || { cat "$log"; echo "Cloud SQL Auth Proxy did not become ready." >&2; exit 1; }

# ---- Prisma Studio ------------------------------------------------------------
password="$(read_password)"
[ -n "$password" ] || { echo "Could not read $SECRET from Secret Manager." >&2; exit 1; }
# token_urlsafe password: no characters that need URL-encoding.
export DATABASE_URL="postgresql://fracktal_readonly:${password}@127.0.0.1:${PROXY_PORT}/postgres"
export DIRECT_URL="$DATABASE_URL"
unset password

echo "Prisma Studio on PRODUCTION (view-only): http://localhost:$STUDIO_PORT  -- Ctrl+C to stop"
cd "$ROOT/apps/backend"
uv run prisma studio --port "$STUDIO_PORT" ${STUDIO_BROWSER:+--browser "$STUDIO_BROWSER"}
