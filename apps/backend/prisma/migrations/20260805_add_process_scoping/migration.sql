-- DropIndex
DROP INDEX "dfm_rules_processFamily_check_materialId_key";

-- DropIndex
DROP INDEX "process_parameters_processFamily_key_key";

-- AlterTable
ALTER TABLE "dfm_rules" ADD COLUMN     "processId" UUID;

-- AlterTable
ALTER TABLE "post_processing_charges" ADD COLUMN     "processId" UUID;

-- AlterTable
ALTER TABLE "process_parameters" ADD COLUMN     "processId" UUID;

-- CreateIndex
CREATE UNIQUE INDEX "dfm_rules_processFamily_processId_check_materialId_key" ON "dfm_rules"("processFamily", "processId", "check", "materialId");

-- CreateIndex
CREATE UNIQUE INDEX "process_parameters_processFamily_processId_key_key" ON "process_parameters"("processFamily", "processId", "key");

-- AddForeignKey
ALTER TABLE "process_parameters" ADD CONSTRAINT "process_parameters_processId_fkey" FOREIGN KEY ("processId") REFERENCES "processes"("id") ON DELETE SET NULL ON UPDATE CASCADE;

-- AddForeignKey
ALTER TABLE "dfm_rules" ADD CONSTRAINT "dfm_rules_processId_fkey" FOREIGN KEY ("processId") REFERENCES "processes"("id") ON DELETE SET NULL ON UPDATE CASCADE;

-- AddForeignKey
ALTER TABLE "post_processing_charges" ADD CONSTRAINT "post_processing_charges_processId_fkey" FOREIGN KEY ("processId") REFERENCES "processes"("id") ON DELETE SET NULL ON UPDATE CASCADE;
