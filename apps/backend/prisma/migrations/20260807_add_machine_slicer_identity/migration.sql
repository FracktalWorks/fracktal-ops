-- AlterTable: Machine gains a real link to a slicer-service printer
-- definition, plus the fields the new machine-selection filter needs.
ALTER TABLE "machines" ADD COLUMN "slicerPrinterId" TEXT;
ALTER TABLE "machines" ADD COLUMN "qualityDirName" TEXT;
ALTER TABLE "machines" ADD COLUMN "heatedChamber" BOOLEAN NOT NULL DEFAULT false;
ALTER TABLE "machines" ADD COLUMN "maxNozzleTempC" DOUBLE PRECISION;

-- AlterTable: Material gains a real link to a slicer-service material key,
-- plus a real print temperature for the machine-selection compatibility
-- filter (admin-curated, not read live from the vendored XML).
ALTER TABLE "materials" ADD COLUMN "slicerMaterialKey" TEXT;
ALTER TABLE "materials" ADD COLUMN "printTemperatureC" DOUBLE PRECISION;
