/*
  Warnings:

  - Made the column `status` on table `quote_line_items` required. This step will fail if there are existing NULL values in that column.

*/
-- AlterTable
UPDATE "quote_line_items" SET "status" = 'draft' WHERE "status" IS NULL;
ALTER TABLE "quote_line_items" ALTER COLUMN "status" SET NOT NULL;

-- CreateTable
CREATE TABLE "parameter_sets" (
    "id" UUID NOT NULL,
    "processId" UUID NOT NULL,
    "label" TEXT NOT NULL,
    "layerHeightMm" DOUBLE PRECISION NOT NULL,
    "speedMmS" DOUBLE PRECISION,
    "wallCount" INTEGER NOT NULL,
    "multiplier" DOUBLE PRECISION NOT NULL DEFAULT 1.0,
    "isActive" BOOLEAN NOT NULL DEFAULT true,
    "createdAt" TIMESTAMP(3) NOT NULL DEFAULT CURRENT_TIMESTAMP,
    "updatedAt" TIMESTAMP(3) NOT NULL,

    CONSTRAINT "parameter_sets_pkey" PRIMARY KEY ("id")
);

-- CreateTable
CREATE TABLE "engine_config_audits" (
    "id" UUID NOT NULL,
    "userId" UUID,
    "action" TEXT NOT NULL,
    "reason" TEXT,
    "changes" JSONB NOT NULL,
    "idempotencyKey" UUID,
    "createdAt" TIMESTAMP(3) NOT NULL DEFAULT CURRENT_TIMESTAMP,

    CONSTRAINT "engine_config_audits_pkey" PRIMARY KEY ("id")
);

-- CreateIndex
CREATE UNIQUE INDEX "parameter_sets_processId_label_key" ON "parameter_sets"("processId", "label");

-- CreateIndex
CREATE UNIQUE INDEX "engine_config_audits_idempotencyKey_key" ON "engine_config_audits"("idempotencyKey");

-- AddForeignKey
ALTER TABLE "parameter_sets" ADD CONSTRAINT "parameter_sets_processId_fkey" FOREIGN KEY ("processId") REFERENCES "processes"("id") ON DELETE RESTRICT ON UPDATE CASCADE;

-- AddForeignKey
ALTER TABLE "engine_config_audits" ADD CONSTRAINT "engine_config_audits_userId_fkey" FOREIGN KEY ("userId") REFERENCES "users"("id") ON DELETE SET NULL ON UPDATE CASCADE;
