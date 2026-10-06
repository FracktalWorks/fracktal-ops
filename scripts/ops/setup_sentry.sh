#!/usr/bin/env bash
# Attach the Sentry DSNs to every Cloud Run service, production and staging (#201).
#
# Each service reads SENTRY_DSN from Secret Manager secret sentry-dsn-<service>
# (one Sentry project per service). Staging uses the same project, tagged
# environment=staging. Deploys only swap the image, so this is a one-time setup;
# re-running it is safe (idempotent). A missing secret or service is skipped.
#
# The frontend's DSN is not a secret (it ships in the browser bundle): set it
# as the GitHub repository variable SENTRY_DSN_FRONTEND, and deploy.yml bakes
# it into the staging and production builds.
#
# Usage: bash scripts/ops/setup_sentry.sh
set -euo pipefail

PROJECT=calm-segment-184114
REGION=asia-south1
PROJECT_NUMBER=$(gcloud projects describe "$PROJECT" --format='value(projectNumber)')

for svc in backend slicer-service dfm estimator; do
  secret="sentry-dsn-$svc"
  if ! gcloud secrets describe "$secret" --project "$PROJECT" >/dev/null 2>&1; then
    echo "skip $svc: Secret Manager secret $secret does not exist"
    continue
  fi
  for target in "$svc:production" "$svc-staging:staging"; do
    name=${target%%:*}
    env=${target##*:}
    if ! gcloud run services describe "$name" --project "$PROJECT" --region "$REGION" >/dev/null 2>&1; then
      echo "skip $name: no such Cloud Run service"
      continue
    fi
    sa=$(gcloud run services describe "$name" --project "$PROJECT" --region "$REGION" \
      --format='value(spec.template.spec.serviceAccountName)')
    sa=${sa:-"${PROJECT_NUMBER}-compute@developer.gserviceaccount.com"}
    gcloud secrets add-iam-policy-binding "$secret" --project "$PROJECT" \
      --member "serviceAccount:$sa" --role roles/secretmanager.secretAccessor \
      --condition=None >/dev/null
    gcloud run services update "$name" --project "$PROJECT" --region "$REGION" \
      --update-secrets "SENTRY_DSN=$secret:latest" \
      --update-env-vars "SENTRY_ENVIRONMENT=$env" --quiet
    echo "ok   $name -> $secret ($env)"
  done
done
