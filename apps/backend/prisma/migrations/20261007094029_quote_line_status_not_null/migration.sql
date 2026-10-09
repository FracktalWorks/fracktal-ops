/*
  Warnings:

  - Made the column `status` on table `quote_line_items` required. This step will fail if there are existing NULL values in that column.

*/
-- Backfill existing NULL statuses to 'draft' (Fixes #320 schema drift)
UPDATE "quote_line_items" SET "status" = 'draft' WHERE "status" IS NULL;

-- AlterTable
ALTER TABLE "quote_line_items" ALTER COLUMN "status" SET NOT NULL;
