#!/usr/bin/env bash
# ============================================================================
# DO NOT RUN until file promotion is DEPLOYED AND VERIFIED in production.
#
# The lifecycle rule below DELETES every `quote/` object once it is at least
# 35 days past its customTime. A purchased file survives only because
# apps/backend/app/services/orders.py::create_order_from_quote_lines copies it
# to `order/` (StorageService.promote_to_order) at order creation. If this
# script is applied before that code is live (STORAGE_BACKEND=gcs, and an order
# has been placed and seen to produce an `order/<sha>.<ext>` object), purchased
# files WILL be deleted with no copy left.
#
# Pre-flight checklist (all must be true):
#   1. Backend with StorageService promotion is deployed with STORAGE_BACKEND=gcs.
#   2. A real (test) order was created and `gcloud storage ls gs://$BUCKET/order/`
#      shows its file, with a customTime set:
#        gcloud storage objects describe gs://$BUCKET/order/<sha>.stl \
#          --format='value(custom_time)'
#   3. Uploaded quote files also carry a customTime (same command on quote/...).
#      Objects WITHOUT customTime never match daysSinceCustomTime and are never
#      deleted -- that fails safe (costs storage) rather than losing data.
#   4. Export GCS_BUCKET, then acknowledge below.
#
# Usage (from repo root):
#   GCS_BUCKET=<bucket> PROMOTION_VERIFIED=yes scripts/gcs/apply-lifecycle.sh
#
# Nothing runs when this file is sourced/imported: all work is in main(),
# invoked only when the script is executed directly.
# ============================================================================
# Nothing above or below main() runs, sets shell options, or defines variables
# when this file is sourced -- `set -euo pipefail` and the env tweaks live
# inside main(), which only runs when the script is executed directly.

main() {
  set -euo pipefail

  # Git-Bash on Windows rewrites "/quote/..." style args; harmless elsewhere.
  export MSYS_NO_PATHCONV=1

  local PROJECT="${GCP_PROJECT:-calm-segment-184114}"   # same project as scripts/ci/setup-gcp-deployer.sh
  local LOCATION="${GCS_LOCATION:-asia-south1}"
  # Soft delete keeps deleted bytes billable for the retention window; expiry here
  # is meant to actually stop billing, so it is turned off (0s). Override with
  # SOFT_DELETE_DURATION=7d to keep the GCS default.
  local SOFT_DELETE_DURATION="${SOFT_DELETE_DURATION:-0s}"
  local HERE
  HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
  local LIFECYCLE_FILE="${HERE}/lifecycle.json"

  : "${GCS_BUCKET:?set GCS_BUCKET to the bucket name (no gs:// prefix)}"
  if [[ "${PROMOTION_VERIFIED:-}" != "yes" ]]; then
    echo "Refusing to run: read the header of this script, then re-run with PROMOTION_VERIFIED=yes" >&2
    exit 2
  fi
  local bucket_url="gs://${GCS_BUCKET}"

  if ! gcloud storage buckets describe "$bucket_url" --project "$PROJECT" >/dev/null 2>&1; then
    echo "[1/3] creating ${bucket_url} in ${LOCATION}"
    gcloud storage buckets create "$bucket_url" \
      --project "$PROJECT" \
      --location "$LOCATION" \
      --default-storage-class STANDARD \
      --uniform-bucket-level-access \
      --public-access-prevention
  else
    echo "[1/3] ${bucket_url} exists"
  fi

  echo "[2/3] applying lifecycle rules from ${LIFECYCLE_FILE}"
  gcloud storage buckets update "$bucket_url" \
    --project "$PROJECT" \
    --lifecycle-file "$LIFECYCLE_FILE" \
    --uniform-bucket-level-access \
    --soft-delete-duration "$SOFT_DELETE_DURATION"

  echo "[3/3] resulting lifecycle config:"
  gcloud storage buckets describe "$bucket_url" --project "$PROJECT" --format='json(lifecycle_config,soft_delete_policy)'

  cat <<EOF

Applied. Revert (stops ALL automatic deletion):
  gcloud storage buckets update ${bucket_url} --project ${PROJECT} --clear-lifecycle
EOF
}

if [[ "${BASH_SOURCE[0]}" == "${0}" ]]; then
  main "$@"
fi
