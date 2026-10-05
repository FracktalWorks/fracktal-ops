#!/usr/bin/env bash
# Smoke-test one deployed Cloud Run service. Used by .github/workflows/
# deploy.yml against a new revision's tagged URL (before it gets traffic) and
# again against the production URL after the traffic shift; a failure there
# rolls the service back.
#
#   bash scripts/ci/smoke-service.sh <slicer-service|dfm|estimator> <url> [id-token]
#
# Each check is a real request, not just /health: a service can be "up" and
# still unable to do its one job (e.g. a slicer image whose CuraEngine binary
# lost a shared library). Read-only: nothing is written anywhere.
set -euo pipefail

service="$1"
url="${2%/}"
token="${3:-}"
here="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
stl="$here/apps/slicer-service/test_box.stl"

auth=()
[ -n "$token" ] && auth=(-H "Authorization: Bearer $token")

fail() { echo "::error::[$service] $*"; exit 1; }
py=$(command -v python3 || command -v python) || fail "python is required"
# json <expression over `d`>: evaluate against the JSON on stdin, print the result.
json() { "$py" -c "import json,sys; d=json.load(sys.stdin); r=($1); print('' if r is None else r)"; }

health=$(curl -sS -m 30 "${auth[@]}" "$url/health") || fail "GET /health failed"
echo "[$service] /health -> $health"
echo "$health" | grep -q '"status":"ok"' || fail "/health did not report ok"

case "$service" in
  slicer-service)
    echo "$health" | grep -q '"cura_engine":"available"' || fail "CuraEngine is not available in this image"
    out=$(curl -sS -m 240 "${auth[@]}" -F "file=@$stl" -F printerId=julia_250 -F qualityType=normal \
      -F infillPercent=20 -F materialKey=pla "$url/analyze") || fail "POST /analyze failed"
    secs=$(echo "$out" | json "(d.get('slicer') or {}).get('printTimeSeconds') or d.get('printTimeSeconds') or 0")
    echo "[$service] test_box.stl -> printTimeSeconds=$secs"
    awk -v s="$secs" 'BEGIN { exit !(s > 0) }' || fail "a real slice returned no print time: $(echo "$out" | head -c 400)"
    ;;
  dfm)
    out=$(curl -sS -m 120 "${auth[@]}" -F "file=@$stl" -F materialKey=pla "$url/analyze") || fail "POST /analyze failed"
    score=$(echo "$out" | json "d.get('score')")
    echo "[$service] test_box.stl -> score=$score"
    [ -n "$score" ] || fail "DFM returned no score: $(echo "$out" | head -c 400)"
    ;;
  estimator)
    out=$(curl -sS -m 30 "${auth[@]}" "$url/estimator/profiles") || fail "GET /estimator/profiles failed"
    [ "$(echo "$out" | json "bool(d.get('slicerPrinterIds'))")" = "True" ] || fail "unexpected /estimator/profiles response: $(echo "$out" | head -c 400)"
    echo "[$service] /estimator/profiles ok"
    ;;
  *)
    fail "unknown service '$service'"
    ;;
esac

echo "[$service] smoke checks passed against $url"
