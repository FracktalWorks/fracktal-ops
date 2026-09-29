# Issue #213: Object-Storage Retention & Database Cleanup Policy Implementation

## Summary of Changes

1. **Storage Provider Delete Methods (`storage_service.py`)**
   - Added `delete()` to `_LocalProvider`, `_SupabaseProvider`, and `_GcsProvider`.
   - Idempotency is enforced: if an object is already missing (e.g. 404), it returns a success. This prevents race conditions where the GCS lifecycle rule deletes the file right before our DB cleanup job tries to do the same.

2. **Retention Policy Enforcement (`retention_service.py`)**
   - Created `RetentionService` which coordinates finding expired files and determining if they are safe to delete.
   - **Candidate Selection**: Finds `UploadedFile` records older than 35 days.
   - **Deduplication Safety**: Groups rows by their shared `fileUrl`. Ensures that **all** `UploadedFile` records sharing a storage key are expired, and that no active quotes or orders reference them before deleting the shared storage object.
   - **Database Hygiene**: Deletes orphaned `DfmShadowResult` rows and the `UploadedFile` rows only *after* the storage provider deletion succeeds.
   - **Legacy Compatibility**: Detects legacy flat keys (e.g., UUID-based keys) and safely skips them since they do not conform to the new GCS `quote/` or `order/` prefixes.

3. **Cloud Run Job Entry Point (`run_retention_cleanup.py`)**
   - Created a standalone Python script designed to be executed via Cloud Scheduler + Cloud Run Job.
   - Supports `--dry-run` and `--batch-size` for testing and gradual rollouts.

4. **Testing (`test_retention_service.py`)**
   - Implemented a complete suite of mock-based `unittest` covering:
     - Old unreferenced files are deleted.
     - Recent files are retained.
     - Files referenced by active quotes are retained.
     - Deduplicated files with mixed-age references are correctly retained.
     - Storage-layer failures properly block the deletion of the associated database metadata.

The solution ensures that database metadata and storage objects stay consistent, leaving GCS lifecycle rules intact as a safety net while actively managing database hygiene.
