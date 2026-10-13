-- AlterTable
ALTER TABLE "project_items" ADD COLUMN IF NOT EXISTS "fileId" UUID;
ALTER TABLE "project_items" ADD COLUMN IF NOT EXISTS "quoteLineId" UUID;
ALTER TABLE "project_items" ADD COLUMN IF NOT EXISTS "helpRequested" BOOLEAN NOT NULL DEFAULT false;
ALTER TABLE "project_items" ADD COLUMN IF NOT EXISTS "helpRequestedAt" TIMESTAMP(3);
ALTER TABLE "project_items" ADD COLUMN IF NOT EXISTS "configuration" JSONB;
ALTER TABLE "project_items" ADD COLUMN IF NOT EXISTS "dfmReasons" JSONB;
ALTER TABLE "project_items" ADD COLUMN IF NOT EXISTS "reviewStatus" TEXT;
ALTER TABLE "project_items" ADD COLUMN IF NOT EXISTS "staffDecision" TEXT;
ALTER TABLE "project_items" ADD COLUMN IF NOT EXISTS "staffDecisionReason" TEXT;

-- CreateIndex
CREATE INDEX IF NOT EXISTS "project_items_quoteLineId_idx" ON "project_items"("quoteLineId");
