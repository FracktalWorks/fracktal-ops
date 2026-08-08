-- AlterTable
ALTER TABLE "order_items" ADD COLUMN     "quoteLineId" UUID;

-- AlterTable
ALTER TABLE "quote_line_items" ADD COLUMN     "configJson" JSONB,
ADD COLUMN     "dfmAnalysisJson" JSONB,
ADD COLUMN     "dfmScore" INTEGER,
ADD COLUMN     "dfmVerdict" TEXT,
ADD COLUMN     "engineSnapshotJson" JSONB,
ADD COLUMN     "engineVersion" TEXT,
ADD COLUMN     "expiresAt" TIMESTAMP(3),
ADD COLUMN     "geometryHash" TEXT,
ADD COLUMN     "slicerJson" JSONB;

-- AddForeignKey
ALTER TABLE "order_items" ADD CONSTRAINT "order_items_quoteLineId_fkey" FOREIGN KEY ("quoteLineId") REFERENCES "quote_line_items"("id") ON DELETE SET NULL ON UPDATE CASCADE;
