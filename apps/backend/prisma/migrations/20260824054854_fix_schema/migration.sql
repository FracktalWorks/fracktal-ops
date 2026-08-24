/*
  Warnings:

  - Made the column `status` on table `quote_line_items` required. This step will fail if there are existing NULL values in that column.

*/
-- AlterTable
ALTER TABLE "quote_line_items" ALTER COLUMN "status" SET NOT NULL;
