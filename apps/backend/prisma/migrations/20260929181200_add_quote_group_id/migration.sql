-- AlterTable
ALTER TABLE "quote_line_items" ADD COLUMN "quoteGroupId" UUID;

-- CreateIndex
CREATE INDEX "quote_line_items_quoteGroupId_idx" ON "quote_line_items"("quoteGroupId");
