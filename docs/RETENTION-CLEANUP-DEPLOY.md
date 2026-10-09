# Retention Cleanup Job Deployment

The retention cleanup job is a Cloud Run Job that executes `apps/backend/scripts/run_retention_cleanup.py`. It uses the existing backend container image and runs in the same environment, with access to the same database and storage buckets.

## Overview
- **Service Name**: `retention-cleanup`
- **Container Image**: Reuses the production backend image.
- **Service Account**: Reuses the backend's runtime service account.
- **Trigger**: Cloud Scheduler (runs daily).
- **Execution**: The script handles its own pagination and API calls securely. 
- **Monitoring**: Covered by `scripts/ops/setup_monitoring.py` to alert if the job fails or hasn't succeeded in 48 hours.

## Initial Setup & Dry Run

Before deploying the destructive job to run automatically, you should deploy it as a dry-run to verify the output.

### 1. Create the Cloud Run Job (Dry Run)

This creates the job configured to run with the `--dry-run` flag. It shares the `backend` environment variables and secrets (like `DATABASE_URL` and `GCS_BUCKET`).

```bash
# Ensure you are targeting the right project and region
PROJECT="calm-segment-184114"
REGION="asia-south1"
BACKEND_SA=$(gcloud run services describe backend --region=$REGION --format='value(spec.template.spec.serviceAccountName)')
BACKEND_IMAGE=$(gcloud run services describe backend --region=$REGION --format='value(spec.template.spec.containers[0].image)')

# Create the job with the --dry-run flag
gcloud run jobs create retention-cleanup \
  --project $PROJECT \
  --region $REGION \
  --image $BACKEND_IMAGE \
  --command "uv" \
  --args "run,python,scripts/run_retention_cleanup.py,--dry-run" \
  --service-account $BACKEND_SA \
  --set-secrets "DATABASE_URL=fracktal-ops-db-url:latest" \
  --set-env-vars "STORAGE_BACKEND=gcs,GCS_BUCKET=calm-segment-184114-uploads" \
  --max-retries 0 \
  --task-timeout 3600s
```

### 2. Execute and Review the Dry Run

Execute the job manually:

```bash
gcloud run jobs execute retention-cleanup --region $REGION --wait
```

Review the logs to see what files would be deleted:
```bash
gcloud beta run jobs logs tail retention-cleanup --region $REGION
```

You should see output similar to:
```
Retention cleanup dry-run
quote candidates inspected: 45
quote files eligible for deletion: 12
ordered files inspected: 0
ordered files eligible for deletion: 0
saved-project files skipped: 3
storage objects that would be deleted: 12
database rows that would be deleted: 12
errors: 0
```

## Destructive Deployment & Automation

Once the dry-run output is reviewed and confirmed to be correct, update the job to remove the `--dry-run` flag and attach a Cloud Scheduler trigger to run it daily.

### 1. Update the Job to Destructive Mode

```bash
gcloud run jobs update retention-cleanup \
  --region $REGION \
  --args "run,python,scripts/run_retention_cleanup.py"
```

### 2. Schedule the Job

Create a Cloud Scheduler job to trigger the Cloud Run Job every day at 3:00 AM IST (21:30 UTC).

```bash
gcloud scheduler jobs create http retention-cleanup-trigger \
  --location $REGION \
  --schedule "30 21 * * *" \
  --uri "https://${REGION}-run.googleapis.com/apis/run.googleapis.com/v1/namespaces/${PROJECT}/jobs/retention-cleanup:run" \
  --http-method POST \
  --oauth-service-account-email $BACKEND_SA
```

## Updating the Job Image

Whenever the backend image is updated, the Cloud Run Job image needs to be updated as well if you want the job to use the latest code. Since the cleanup script rarely changes, it doesn't need to be updated on every single backend deploy, but it is good practice to keep them in sync.

To update the image to the latest backend image:
```bash
gcloud run jobs update retention-cleanup \
  --region $REGION \
  --image $(gcloud run services describe backend --region=$REGION --format='value(spec.template.spec.containers[0].image)')
```

*(Note: If you automate this, you can add it as a step to `.github/workflows/deploy.yml` right after the backend is deployed).*
