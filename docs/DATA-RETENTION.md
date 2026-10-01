# Data Retention Policy

## 3D Models and Uploaded Files

When you upload a 3D model for quoting or production, we store it securely to evaluate manufacturability, calculate pricing, and fulfill orders. To protect customer data and minimize our storage footprint, we strictly enforce retention policies on these files based on their business context.

### Policy Overview

- **Quotes (Unordered):** Uploaded files that belong exclusively to an inactive, abandoned, or rejected quote are automatically deleted 35 days after the quote's creation or last update.
- **Active Quotes:** Files are protected from deletion as long as they are referenced by a quote that has not yet expired.
- **Projects:** Files uploaded into a Saved Project are retained indefinitely as long as the project remains active.
- **Active Orders:** Files belonging to a confirmed, pending, or in-production order are never deleted.
- **Delivered Orders:** Once an order is delivered, the related files are retained for 365 days to facilitate support, reprints, and quality assurance. After 365 days, they are eligible for deletion.
- **Cancelled/Refunded Orders:** Files belonging to cancelled or refunded orders are deleted 35 days after the order was created, aligning with the standard quote-retention window.

### Storage Infrastructure and De-duplication

To save space and bandwidth, our platform may automatically de-duplicate identical models. If you upload the exact same file twice (e.g., for a quote and a saved project), they will share the same underlying storage object.

- A file is only deleted when **every** context it is used in has expired. If a model was used for both an abandoned quote (expired) and a delivered order (retained for 365 days), the file is protected until the order retention window closes.
- Deletion is typically asynchronous. Our scheduled cleanup jobs evaluate retention windows daily, and the underlying cloud storage acts as an automated safety net to clear expired files.

### Manual Deletion Requests

If you need a file removed immediately before its automated retention window closes, please contact support. We can manually erase the physical file and its database references.

### Operations and Deployment

*Note for internal operators/deployments:*

- The `run_retention_cleanup.py` script runs as a scheduled Cloud Run Job.
- It identifies rows in the `UploadedFile` table and applies the rules in `retention_policy.py` to decide if a storage object can be safely dropped.
- GCS bucket lifecycle rules (`scripts/gcs/lifecycle.json`) are synchronized to act as a fallback, expiring `quote/` objects after 35 days and `order/` objects after 365 days.
- **Dry-run**: You can run the script with `--dry-run` to output a structured log report of what would be deleted without affecting any actual data.
