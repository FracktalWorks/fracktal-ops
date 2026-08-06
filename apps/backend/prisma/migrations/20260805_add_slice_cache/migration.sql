-- CreateTable
CREATE TABLE "slice_cache" (
    "id" UUID NOT NULL,
    "cacheKey" TEXT NOT NULL,
    "fileHash" TEXT NOT NULL,
    "configJson" JSONB NOT NULL,
    "printTimeSeconds" DOUBLE PRECISION NOT NULL,
    "filamentGrams" DOUBLE PRECISION NOT NULL,
    "filamentMeters" DOUBLE PRECISION NOT NULL,
    "filamentVolumeMm3" DOUBLE PRECISION,
    "layers" INTEGER NOT NULL,
    "supportVolumeMm3" DOUBLE PRECISION NOT NULL,
    "infillVolumeMm3" DOUBLE PRECISION NOT NULL,
    "shellVolumeMm3" DOUBLE PRECISION NOT NULL,
    "wallTimeS" DOUBLE PRECISION,
    "infillTimeS" DOUBLE PRECISION,
    "supportTimeS" DOUBLE PRECISION,
    "skirtTimeS" DOUBLE PRECISION,
    "createdAt" TIMESTAMP(3) NOT NULL DEFAULT CURRENT_TIMESTAMP,

    CONSTRAINT "slice_cache_pkey" PRIMARY KEY ("id")
);

-- CreateIndex
CREATE UNIQUE INDEX "slice_cache_cacheKey_key" ON "slice_cache"("cacheKey");
