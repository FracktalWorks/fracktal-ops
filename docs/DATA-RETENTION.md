# Data Retention Policy

## 3D Models and Uploaded Files

When you upload a 3D model for quoting or production, we store it securely to evaluate manufacturability, calculate pricing, and fulfill orders. To protect customer data and minimize our storage footprint, we strictly enforce retention policies on these files based on their business context.

### Policy Overview

- **Quotes (Unordered):** Uploaded files that belong exclusively to an inactive, abandoned, or rejected quote are automatically deleted **35 days after their last relevant use** (creation or last update).
- **Active Quotes:** Files are protected from deletion as long as they are referenced by a quote that has not yet expired.
- **Projects:** Files uploaded into a Saved Project are protected only while the Project is genuinely active (e.g., actively updated or reviewed). Abandoned or auto-created inactive projects do not retain files permanently; they will eventually follow the standard 35-day quote retention policy.
- **Active Orders:** Files belonging to a confirmed, pending, or in-production order are never deleted.
- **Delivered Orders:** Once an order is delivered, the related files are retained for **21 days** (by default) after delivery (`Order.deliveredAt + 21 days`) to facilitate support, reprints, and quality assurance. After 21 days, they are eligible for deletion. This duration is configurable through `AppSetting`.
- **Cancelled/Refunded Orders:** Files belonging to cancelled or refunded orders are deleted 35 days after the order was created, falling back to the standard quote-retention window.

### Storage Infrastructure and De-duplication

To save space and bandwidth, our platform may automatically de-duplicate identical models. If you upload the exact same file twice (e.g., for a quote and a saved project), they will share the same underlying storage object.

- A file is only deleted when **every** context it is used in has expired. If a model was used for both an abandoned quote (expired) and a delivered order (retained for 21 days), the file is protected until the order retention window closes.
- Deletion is typically asynchronous. Our scheduled cleanup jobs evaluate retention windows daily, and the underlying cloud storage acts as an automated safety net to clear expired files.

### Manual Deletion Requests

If you need a file removed immediately before its automated retention window closes, please contact support. We can manually erase the physical file and its database references.

---

## Operations and Deployment

*Note for internal operators/deployments:*

### The Role of the Cloud Run Cleanup Job
- The `run_retention_cleanup.py` script runs as a scheduled Cloud Run Job.
- It identifies rows in the `UploadedFile` table and applies the rules in `retention_policy.py` to decide if a storage object can be safely dropped.
- **Storage Deletion Responsibility:** The cleanup job is responsible for explicitly deleting all `order/` storage objects, as well as `quote/` storage objects linked to expired items. It preserves `uploadedAt` audit trails and uses `retentionCheckedAt` for deterministic pagination.

### The Role of the GCS Lifecycle Rule
- GCS bucket lifecycle rules (`scripts/gcs/lifecycle.json`) serve as a fallback. 
- **Which objects it deletes:** It applies a 35-day `customTime` rule strictly to **`quote/` objects**.
- **What it does NOT delete:** The GCS lifecycle rule does **not** delete `order/` objects. It will not prematurely delete active/promoted customer files since `customTime` is bumped during promotion.

### How to Run a Dry Run
To see what the cleanup job would delete without mutating state, execute the job with `--dry-run` against production:
```bash
gcloud run jobs execute retention-cleanup --args="--dry-run"
```
Review the logs in Cloud Logging for the `DRY RUN:` structured log entries. Verify candidate counts, retained files, skipped reasons, and ensure no active customer files are selected incorrectly.

### How to Run a Real Cleanup
After verifying the dry run, perform a controlled real cleanup run:
```bash
gcloud run jobs execute retention-cleanup
```
Verify the storage object is removed, the DB row is removed, dependent metadata (`DfmShadowResult`) is removed, and logs show the expected result.

### How to Configure Cloud Scheduler
To run the job automatically on a safe recurring schedule:
```bash
gcloud scheduler jobs create http retention-cleanup-trigger \
  --location=asia-south1 \
  --schedule="0 3 * * *" \
  --uri="https://asia-south1-run.googleapis.com/apis/run.googleapis.com/v1/namespaces/<project>/jobs/retention-cleanup:run" \
  --http-method=POST \
  --oauth-service-account-email=<service-account-email>
```

### How to Verify Production Execution
1. Open Google Cloud Logging.
2. Filter for the `retention-cleanup` Cloud Run Job logs.
3. Review the execution summary dictionary reporting `processed`, `retained`, `deleted_objects`, `deleted_rows`, `failed_storage_deletes`, and `failed_database_deletes`.

### How to Recover from a Failed Storage Deletion
Storage deletion failures are idempotent and safe. If storage deletion fails (e.g., GCS timeout or IAM permission error):
- The script will skip deleting the database row and log a `failed_storage_deletes` warning.
- The failure is retryable. Subsequent executions of the cleanup job will re-attempt deletion. No manual recovery is typically required unless it's a permanent permission issue, which should be resolved in IAM.

### How to Update Retention Settings Safely
Retention durations are driven by `AppSetting` (keys: `quote_retention_days` and `delivered_order_retention_days`).
- To adjust durations, update the `AppSetting` row in the database.
- Settings apply dynamically on the next execution.
- Lowering durations drastically could cause immediate mass deletion during the next cleanup sweep. Always run a `--dry-run` after altering retention settings to verify the new eligibility bounds before allowing the real job to run.
