-- AlterTable
ALTER TABLE "slice_cache" ADD COLUMN     "boundingBoxX" DOUBLE PRECISION,
ADD COLUMN     "boundingBoxY" DOUBLE PRECISION,
ADD COLUMN     "boundingBoxZ" DOUBLE PRECISION,
ADD COLUMN     "isManifold" BOOLEAN,
ADD COLUMN     "surfaceAreaMm2" DOUBLE PRECISION,
ADD COLUMN     "triangleCount" INTEGER,
ADD COLUMN     "volumeMm3" DOUBLE PRECISION;
