-- Migration: add_uploaded_file_fk_to_quote_line_and_order_item
-- Pre-launch audit 2026-09-18 (Data Integrity domain)
--
-- Adds direct FK columns to resolve QuoteLineItem → UploadedFile and
-- OrderItem → UploadedFile without a non-unique geometryHash lookup.
-- All columns are nullable: legacy rows created before this migration
-- keep NULL and are handled by the existing folderPath fallback path.
-- No rows are modified — this is purely additive DDL.

ALTER TABLE "quote_line_items"
  ADD COLUMN "uploadedFileId" UUID;

ALTER TABLE "order_items"
  ADD COLUMN "uploadedFileId" UUID;

-- FK constraints — SET NULL on delete so removing an UploadedFile record
-- never blocks or cascades into quote/order rows.
ALTER TABLE "quote_line_items"
  ADD CONSTRAINT "quote_line_items_uploadedFileId_fkey"
  FOREIGN KEY ("uploadedFileId") REFERENCES "uploaded_files"("id")
  ON DELETE SET NULL ON UPDATE CASCADE;

ALTER TABLE "order_items"
  ADD CONSTRAINT "order_items_uploadedFileId_fkey"
  FOREIGN KEY ("uploadedFileId") REFERENCES "uploaded_files"("id")
  ON DELETE SET NULL ON UPDATE CASCADE;

-- Indexes to support FK traversal and the back-relations on UploadedFile.
CREATE INDEX "quote_line_items_uploadedFileId_idx"
  ON "quote_line_items"("uploadedFileId");

CREATE INDEX "order_items_uploadedFileId_idx"
  ON "order_items"("uploadedFileId");
