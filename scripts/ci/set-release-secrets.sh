#!/usr/bin/env bash
# One-time: set the GitHub Actions secrets that .github/workflows/release.yml needs.
#
# Run AFTER scripts/ci/setup-gcp-deployer.sh, from a terminal where both
# `gcloud` and `gh` are logged in (gh needs admin on the repo). Nothing secret
# is printed or written to disk; values go straight into `gh secret set` via stdin.
#
# Before running, create a Cloudflare API token:
#   Cloudflare dashboard > My Profile > API Tokens > Create Token > Custom token
#   Permissions: Account > Cloudflare Pages > Edit      Account resources: this account
# You will be prompted for it (input is hidden).
#
# NOTE: PROD_DATABASE_URL / PROD_DIRECT_URL are copied from the live backend's
# Cloud Run config. When the database moves (e.g. to Cloud SQL) re-run this
# script, or `gh secret set PROD_DATABASE_URL` / `PROD_DIRECT_URL`, with the new URLs.
set -euo pipefail

# See scripts/ci/setup-gcp-deployer.sh for why: prefer gcloud.cmd on Windows
# Git Bash when present, fall through to plain `gcloud` elsewhere.
if command -v gcloud.cmd >/dev/null 2>&1; then
  gcloud() { command gcloud.cmd "$@"; }
fi

REPO=FracktalWorks/fracktal-ops
P=calm-segment-184114
PN=317797157742
REGION=asia-south1
CF_ACCOUNT_ID=1a351bd6c4cd2e6c8eb9da5afbc36989   # from the Cloudflare dashboard URL; not a secret

put() { # put <NAME> <VALUE>
  printf '%s' "$2" | gh secret set "$1" --repo "$REPO"
  echo "set $1"
}

put GCP_DEPLOY_SERVICE_ACCOUNT "gha-deployer@${P}.iam.gserviceaccount.com"
put GCP_WORKLOAD_IDENTITY_PROVIDER "projects/${PN}/locations/global/workloadIdentityPools/github/providers/fracktal-ops"
put CLOUDFLARE_ACCOUNT_ID "$CF_ACCOUNT_ID"

svc_json=$(gcloud run services describe backend --region "$REGION" --project "$P" --format=json)
for name in DATABASE_URL DIRECT_URL; do
  value=$(printf '%s' "$svc_json" | python -c "
import sys, json
env = {e['name']: e.get('value', '') for e in json.load(sys.stdin)['spec']['template']['spec']['containers'][0]['env']}
sys.stdout.write(env['$name'])")
  [ -n "$value" ] || { echo "could not read $name from the backend's Cloud Run config" >&2; exit 1; }
  put "PROD_${name}" "$value"
done

echo
echo "Paste the Cloudflare API token (input hidden):"
gh secret set CLOUDFLARE_API_TOKEN --repo "$REPO"

echo
echo "Secrets now on the repo (names only):"
gh secret list --repo "$REPO"
