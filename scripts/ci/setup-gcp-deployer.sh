#!/usr/bin/env bash
# One-time: keyless GitHub Actions -> GCP deploy identity for the Release workflow.
# Least privilege; trusted ONLY for repo FracktalWorks/fracktal-ops on refs/heads/main.
# Revert commands are printed at the end. Run from any terminal where gcloud is logged in as a project owner.
set -euo pipefail
export MSYS_NO_PATHCONV=1
source "$(dirname "${BASH_SOURCE[0]}")/_win-gcloud-shim.sh"

P=calm-segment-184114
PN=317797157742
REPO=FracktalWorks/fracktal-ops
SA_NAME=gha-deployer
SA=${SA_NAME}@${P}.iam.gserviceaccount.com
RUNTIME_SA=${PN}-compute@developer.gserviceaccount.com
SRC_BUCKET=gs://run-sources-${P}-asia-south1

echo "[1/7] enable Security Token Service API (free; needed for keyless auth)"
gcloud services enable sts.googleapis.com --project "$P"

echo "[2/7] deploy service account"
gcloud iam service-accounts describe "$SA" --project "$P" >/dev/null 2>&1 \
  || gcloud iam service-accounts create "$SA_NAME" --project "$P" --display-name "GitHub Actions release deployer"

echo "[3/7] workload identity pool + GitHub OIDC provider (restricted to repo + main)"
gcloud iam workload-identity-pools describe github --location=global --project "$P" >/dev/null 2>&1 \
  || gcloud iam workload-identity-pools create github --location=global --project "$P" --display-name "GitHub Actions"
gcloud iam workload-identity-pools providers describe fracktal-ops --location=global --workload-identity-pool=github --project "$P" >/dev/null 2>&1 \
  || gcloud iam workload-identity-pools providers create-oidc fracktal-ops \
       --location=global --workload-identity-pool=github --project "$P" \
       --issuer-uri="https://token.actions.githubusercontent.com" \
       --attribute-mapping="google.subject=assertion.sub,attribute.repository=assertion.repository,attribute.ref=assertion.ref" \
       --attribute-condition="assertion.repository=='${REPO}' && assertion.ref=='refs/heads/main'"

echo "[4/7] allow that GitHub identity to act as the deploy service account"
gcloud iam service-accounts add-iam-policy-binding "$SA" --project "$P" \
  --role=roles/iam.workloadIdentityUser \
  --member="principalSet://iam.googleapis.com/projects/${PN}/locations/global/workloadIdentityPools/github/attribute.repository/${REPO}" \
  --condition=None >/dev/null

echo "[5/7] project roles (deploy revisions, run builds, push images, read build logs)"
for role in roles/run.developer roles/cloudbuild.builds.editor roles/artifactregistry.writer \
            roles/serviceusage.serviceUsageConsumer roles/logging.viewer roles/cloudsql.client; do
  gcloud projects add-iam-policy-binding "$P" --member="serviceAccount:${SA}" --role="$role" --condition=None >/dev/null
  echo "      + $role"
done

echo "[6/7] bucket-scoped access to the source-upload bucket only"
# objectAdmin alone is not enough: `gcloud run deploy --source` checks
# storage.buckets.get on the bucket before uploading the source tarball
# (confirmed live 2026-09-22 -- "Uploading sources....failed" /
# "does not have storage.buckets.get access"), which is a bucket-level
# permission objectAdmin doesn't include. legacyBucketReader adds exactly
# that (plus objects.list), scoped to this one bucket, no wider than needed.
gcloud storage buckets add-iam-policy-binding "$SRC_BUCKET" --member="serviceAccount:${SA}" --role=roles/storage.objectAdmin >/dev/null
gcloud storage buckets add-iam-policy-binding "$SRC_BUCKET" --member="serviceAccount:${SA}" --role=roles/storage.legacyBucketReader >/dev/null

echo "[7/7] permission to deploy as the backend's runtime service account"
gcloud iam service-accounts add-iam-policy-binding "$RUNTIME_SA" --project "$P" \
  --member="serviceAccount:${SA}" --role=roles/iam.serviceAccountUser --condition=None >/dev/null

echo
echo "DONE. Values for GitHub secrets:"
echo "  GCP_DEPLOY_SERVICE_ACCOUNT       = ${SA}"
echo "  GCP_WORKLOAD_IDENTITY_PROVIDER   = projects/${PN}/locations/global/workloadIdentityPools/github/providers/fracktal-ops"

cat <<'REVERT'

To undo everything this script created:
  gcloud projects remove-iam-policy-binding calm-segment-184114 --member=serviceAccount:gha-deployer@calm-segment-184114.iam.gserviceaccount.com --role=<each role listed above>
  gcloud iam workload-identity-pools delete github --location=global --project calm-segment-184114
  gcloud iam service-accounts delete gha-deployer@calm-segment-184114.iam.gserviceaccount.com --project calm-segment-184114
REVERT
