-- Migration: add_uploaded_file_lookup_indexes
-- Issue #344: Index fileUrl and (fileUrl, originalName) on uploaded_files
-- Supports deterministic metadata deduplication lookup, filename isolation queries,
-- and live quote reference checks without full table scans.

CREATE INDEX IF NOT EXISTS "uploaded_files_fileUrl_idx"
  ON "uploaded_files"("fileUrl");

CREATE INDEX IF NOT EXISTS "uploaded_files_fileUrl_originalName_idx"
  ON "uploaded_files"("fileUrl", "originalName");
