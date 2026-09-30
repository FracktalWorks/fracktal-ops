-- CreateTable
CREATE TABLE "calibration_samples" (
    "id" UUID NOT NULL,
    "machineKey" TEXT NOT NULL,
    "materialKey" TEXT NOT NULL,
    "process" TEXT NOT NULL,
    "geometryHash" TEXT NOT NULL,
    "settingsHash" TEXT NOT NULL,
    "orientation" TEXT,
    "scale" DOUBLE PRECISION,
    "modelTimeSeconds" DOUBLE PRECISION NOT NULL,
    "actualTimeSeconds" DOUBLE PRECISION NOT NULL,
    "modelMassGrams" DOUBLE PRECISION NOT NULL,
    "actualMassGrams" DOUBLE PRECISION NOT NULL,
    "heightMm" DOUBLE PRECISION NOT NULL,
    "volumeMm3" DOUBLE PRECISION NOT NULL,
    "supportVolumeMm3" DOUBLE PRECISION,
    "estimatorParameters" JSONB NOT NULL,
    "estimatorVersion" TEXT,
    "slicerVersion" TEXT,
    "source" TEXT NOT NULL DEFAULT 'tier2',
    "requestId" TEXT,
    "createdAt" TIMESTAMP(3) NOT NULL DEFAULT CURRENT_TIMESTAMP,

    CONSTRAINT "calibration_samples_pkey" PRIMARY KEY ("id")
);

-- CreateTable
CREATE TABLE "disagreement_alerts" (
    "id" UUID NOT NULL,
    "machineKey" TEXT NOT NULL,
    "materialKey" TEXT NOT NULL,
    "geometryHash" TEXT NOT NULL,
    "settingsHash" TEXT NOT NULL,
    "timeDeltaPercent" DOUBLE PRECISION NOT NULL,
    "massDeltaPercent" DOUBLE PRECISION NOT NULL,
    "expectedErrorBand" DOUBLE PRECISION NOT NULL,
    "timeIsOut" BOOLEAN NOT NULL,
    "massIsOut" BOOLEAN NOT NULL,
    "reason" TEXT NOT NULL,
    "estimatorVersion" TEXT,
    "slicerVersion" TEXT,
    "createdAt" TIMESTAMP(3) NOT NULL DEFAULT CURRENT_TIMESTAMP,

    CONSTRAINT "disagreement_alerts_pkey" PRIMARY KEY ("id")
);

-- CreateIndex
CREATE UNIQUE INDEX "calibration_samples_machineKey_materialKey_geometryHash_set_key" ON "calibration_samples"("machineKey", "materialKey", "geometryHash", "settingsHash");

