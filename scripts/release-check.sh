#!/usr/bin/env bash
# Read-only route/DB contract check for a deployed backend.
#
# Used by .github/workflows/release.yml before AND after shifting traffic to a
# new backend revision, and safe to run by hand against any backend URL:
#
#   bash scripts/release-check.sh https://backend-317797157742.asia-south1.run.app
#
# It only issues GETs, one body-less PUT (rejected by request validation, so
# nothing is written) and one CORS preflight. It exists because the frontend
# and backend are deployed separately and must move together: each check below
# pins a route fact the CURRENT frontend build depends on, so an old backend
# (or a half-applied migration) fails here instead of in a customer's browser.
#
# Exit code is the number of failed checks (0 = all passed).

set -u

BASE="${1:?usage: release-check.sh <backend-base-url> [frontend-origin]}"
BASE="${BASE%/}"
ORIGIN="${2:-https://fracktal-quotes.appliedadditive.com}"
failures=0

status() { curl -s -o /dev/null -m 30 -w '%{http_code}' "$@" 2>/dev/null || echo 000; }

expect() { # expect <name> <actual-status> <allowed-status>...
  local name="$1" actual="$2"
  shift 2
  for allowed in "$@"; do
    if [ "$actual" = "$allowed" ]; then
      echo "PASS  $name (HTTP $actual)"
      return 0
    fi
  done
  echo "FAIL  $name - got HTTP $actual, expected: $*"
  failures=$((failures + 1))
}

# A brand-new Cloud Run revision can take several seconds to cold start.
code=000
for _ in 1 2 3 4 5 6; do
  code=$(status "$BASE/")
  [ "$code" = "200" ] && break
  sleep 5
done
expect "backend answers: GET /" "$code" 200

expect "database readable: GET /api/materials/" \
  "$(status -L "$BASE/api/materials/")" 200

# Reads the projects table with the columns the deployed code expects, so a
# missing migration (e.g. the guest-contact fields) shows up as a 5xx here.
expect "projects table readable: GET /api/projects/<unknown id>" \
  "$(status "$BASE/api/projects/00000000-0000-0000-0000-000000000000")" 200 401 403 404

# Single-slice architecture (#178): upload moved POST -> PUT. An old backend
# answers 405 here. 422 = route exists and rejected the empty body. The
# explicit empty body (-d '') matters: Cloud Run's front end answers 411 to a
# PUT with no Content-Length before the request ever reaches the app.
expect "upload route is PUT: PUT /api/files/upload" \
  "$(status -X PUT -d '' "$BASE/api/files/upload")" 422

# Admin/Internal consolidation (2026-09-12): staff routes moved to
# /api/internal. An old backend answers 404 here; 401/403 = route exists and
# is auth-guarded.
expect "staff routes under /api/internal: GET /api/internal/materials/" \
  "$(status "$BASE/api/internal/materials/")" 401 403

# CORS: without this the browser blocks every call even though curl works.
headers=$(curl -s -m 30 -D - -o /dev/null -X OPTIONS \
  -H "Origin: $ORIGIN" -H "Access-Control-Request-Method: GET" \
  "$BASE/api/materials/" | tr -d '\r')
if echo "$headers" | grep -qiF "access-control-allow-origin: $ORIGIN" ||
   echo "$headers" | grep -qiF "access-control-allow-origin: *"; then
  echo "PASS  CORS allows $ORIGIN"
else
  echo "FAIL  CORS does not allow $ORIGIN - check backend CORS_ALLOWED_ORIGINS"
  failures=$((failures + 1))
fi

echo
if [ "$failures" -eq 0 ]; then
  echo "All checks passed for $BASE"
else
  echo "$failures check(s) failed for $BASE"
fi
exit "$failures"
