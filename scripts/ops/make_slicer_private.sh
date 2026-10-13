#!/usr/bin/env bash
# Make slicer-service private (#199): only our own services may call it.
#
# Today `allUsers` can invoke slicer-service, so anyone who sees its URL can
# trigger unlimited CuraEngine slices (pure compute cost). Every real caller
# already sends a Google identity token (backend: pricing.py / routes/slicer.py,
# estimator: slicer_backend.py, deploy smoke checks: _deploy-service.yml), and
# the browser never calls it, so removing public access breaks nothing.
#
# What it does, in order:
#   1. production only: give the slicer-service-warmup scheduler job an OIDC token
#   2. grant roles/run.invoker to the services' own account
#   3. remove allUsers
#   4. verify: anonymous call -> 403, your identity token -> 200, and the
#      backend still slices through it. If the backend can't, it restores
#      public access automatically and exits 1.
#
# Usage:
#   bash scripts/ops/make_slicer_private.sh staging       # rehearse first
#   bash scripts/ops/make_slicer_private.sh production
#   bash scripts/ops/make_slicer_private.sh production --rollback   # re-open
set -euo pipefail

ENV=${1:-}
MODE=${2:-}
PROJECT=calm-segment-184114
REGION=asia-south1
NUMBER=317797157742
SA="${NUMBER}-compute@developer.gserviceaccount.com" # backend, estimator and slicer all run as this
here="$(cd "$(dirname "$0")/../.." && pwd)"
STL="$here/apps/slicer-service/test_box.stl"

case "$ENV" in
  staging)    SVC=slicer-service-staging; BACKEND=backend-staging ;;
  production) SVC=slicer-service;         BACKEND=backend ;;
  *) echo "usage: $0 staging|production [--rollback]"; exit 2 ;;
esac
SLICER_URL="https://${SVC}-${NUMBER}.${REGION}.run.app"
BACKEND_URL="https://${BACKEND}-${NUMBER}.${REGION}.run.app"
run() { gcloud "$@" --project "$PROJECT" --quiet; }

open_up() {
  run run services add-iam-policy-binding "$SVC" --region "$REGION" \
    --member=allUsers --role=roles/run.invoker >/dev/null
  echo "Public access restored on $SVC."
}

if [ "$MODE" = "--rollback" ]; then open_up; exit 0; fi

anon_status() { curl -s -o /dev/null -w '%{http_code}' -m 60 "$SLICER_URL/health"; }
token_status() {
  curl -s -o /dev/null -w '%{http_code}' -m 60 \
    -H "Authorization: Bearer $(gcloud auth print-identity-token)" "$SLICER_URL/health"
}
backend_slices() { # backend -> slicer, using the backend's own identity token
  # A random infill avoids the backend's slice cache, so this really reaches
  # the slicer (a cached answer would pass even if the backend were locked out).
  curl -s -o /dev/null -w '%{http_code}' -m 300 -X POST "$BACKEND_URL/api/slicer/analyze" \
    -F "file=@$STL" -F printerId=julia_250 -F qualityType=normal \
    -F "infillPercent=$((21 + RANDOM % 70))" -F materialKey=pla
}

echo "== $SVC: before"
echo "  anonymous /health:        $(anon_status)"
echo "  backend -> slicer slice:  $(backend_slices)"

if [ "$ENV" = "production" ]; then
  echo "== giving the warm-up scheduler job an OIDC token"
  run scheduler jobs update http slicer-service-warmup --location "$REGION" \
    --oidc-service-account-email="$SA" --oidc-token-audience="$SLICER_URL" >/dev/null
fi

echo "== granting run.invoker to $SA"
run run services add-iam-policy-binding "$SVC" --region "$REGION" \
  --member="serviceAccount:$SA" --role=roles/run.invoker >/dev/null

echo "== removing allUsers"
run run services remove-iam-policy-binding "$SVC" --region "$REGION" \
  --member=allUsers --role=roles/run.invoker >/dev/null

# IAM takes 1-3 minutes to apply (measured 2026-10-12: ~2 min). Until
# anonymous calls are refused, the backend check below would prove nothing.
echo "== waiting for IAM to apply (up to 5 min)"
anon=$(anon_status)
for _ in $(seq 1 30); do
  [ "$anon" = "403" ] && break
  sleep 10
  anon=$(anon_status)
done

tok=$(token_status); be=$(backend_slices)
echo "== $SVC: after"
echo "  anonymous /health:        $anon   (want 403)"
echo "  your identity token:      $tok   (want 200)"
echo "  backend -> slicer slice:  $be   (want 200)"

if [ "$be" != "200" ]; then
  echo "!! The backend can no longer slice. Rolling back."
  open_up
  exit 1
fi
if [ "$anon" != "403" ]; then
  echo "!! Anonymous calls still get $anon after 5 min: not private yet. Check the IAM policy:"
  echo "   gcloud run services get-iam-policy $SVC --region $REGION --project $PROJECT"
  exit 1
fi
if [ "$ENV" = "production" ]; then
  echo "== running the warm-up job once"
  run scheduler jobs run slicer-service-warmup --location "$REGION" >/dev/null || true
  echo "  check: gcloud scheduler jobs describe slicer-service-warmup --location $REGION --project $PROJECT --format='value(status)'"
fi
echo "Done: $SVC is private."
