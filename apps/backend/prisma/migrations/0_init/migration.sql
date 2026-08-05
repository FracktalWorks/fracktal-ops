-- CreateEnum
CREATE TYPE "UserRole" AS ENUM ('admin', 'user', 'customer', 'internal');

-- CreateEnum
CREATE TYPE "OrderStatus" AS ENUM ('placed', 'confirmed', 'in_production', 'quality_check', 'ready', 'shipped', 'delivered');

-- CreateEnum
CREATE TYPE "DeliveryMethod" AS ENUM ('standard', 'express', 'pickup');

-- CreateEnum
CREATE TYPE "PaymentMethod" AS ENUM ('pay_later', 'upi', 'card', 'bank_transfer');

-- CreateEnum
CREATE TYPE "SupportType" AS ENUM ('none', 'normal', 'tree', 'organic');

-- CreateEnum
CREATE TYPE "AnalysisStatus" AS ENUM ('pending', 'analyzing', 'ready', 'error');

-- CreateEnum
CREATE TYPE "ProcessFamily" AS ENUM ('fdm', 'sla', 'dlp', 'sls', 'mjf', 'polyjet', 'vacuum_casting', 'dmls');

-- CreateEnum
CREATE TYPE "ProjectStatus" AS ENUM ('configuring', 'needs_help', 'in_review', 'quoted', 'ordered');

-- CreateTable
CREATE TABLE "materials" (
    "id" UUID NOT NULL,
    "name" TEXT NOT NULL,
    "description" TEXT,
    "pricePerGram" DOUBLE PRECISION NOT NULL,
    "colors" TEXT[],
    "isActive" BOOLEAN NOT NULL DEFAULT true,
    "createdAt" TIMESTAMP(3) NOT NULL DEFAULT CURRENT_TIMESTAMP,
    "updatedAt" TIMESTAMP(3) NOT NULL,
    "density" DOUBLE PRECISION,
    "marginPercent" DOUBLE PRECISION,
    "pricePerArea" DOUBLE PRECISION,
    "startupCostBase" DOUBLE PRECISION,
    "machineCostPerHour" DOUBLE PRECISION,
    "family" "ProcessFamily" NOT NULL DEFAULT 'fdm',

    CONSTRAINT "materials_pkey" PRIMARY KEY ("id")
);

-- CreateTable
CREATE TABLE "processes" (
    "id" UUID NOT NULL,
    "name" TEXT NOT NULL,
    "description" TEXT,
    "family" "ProcessFamily" NOT NULL,
    "multiplier" DOUBLE PRECISION NOT NULL DEFAULT 1.0,
    "isActive" BOOLEAN NOT NULL DEFAULT true,
    "createdAt" TIMESTAMP(3) NOT NULL DEFAULT CURRENT_TIMESTAMP,
    "updatedAt" TIMESTAMP(3) NOT NULL,

    CONSTRAINT "processes_pkey" PRIMARY KEY ("id")
);

-- CreateTable
CREATE TABLE "engine_settings" (
    "id" UUID NOT NULL,
    "key" TEXT NOT NULL,
    "value" DOUBLE PRECISION NOT NULL,
    "unit" TEXT,
    "minValue" DOUBLE PRECISION,
    "maxValue" DOUBLE PRECISION,
    "description" TEXT NOT NULL,
    "updatedAt" TIMESTAMP(3) NOT NULL,

    CONSTRAINT "engine_settings_pkey" PRIMARY KEY ("id")
);

-- CreateTable
CREATE TABLE "process_parameters" (
    "id" UUID NOT NULL,
    "processFamily" "ProcessFamily",
    "key" TEXT NOT NULL,
    "value" DOUBLE PRECISION NOT NULL,
    "unit" TEXT,
    "minValue" DOUBLE PRECISION,
    "maxValue" DOUBLE PRECISION,
    "description" TEXT NOT NULL,
    "updatedAt" TIMESTAMP(3) NOT NULL,

    CONSTRAINT "process_parameters_pkey" PRIMARY KEY ("id")
);

-- CreateTable
CREATE TABLE "dfm_rules" (
    "id" UUID NOT NULL,
    "processFamily" "ProcessFamily",
    "check" TEXT NOT NULL,
    "threshold" DOUBLE PRECISION,
    "severity" TEXT NOT NULL,
    "action" TEXT NOT NULL,
    "surchargeId" UUID,
    "materialId" UUID,
    "isActive" BOOLEAN NOT NULL DEFAULT true,
    "updatedAt" TIMESTAMP(3) NOT NULL,

    CONSTRAINT "dfm_rules_pkey" PRIMARY KEY ("id")
);

-- CreateTable
CREATE TABLE "post_processing_charges" (
    "id" UUID NOT NULL,
    "name" TEXT NOT NULL,
    "processFamily" "ProcessFamily",
    "trigger" TEXT NOT NULL,
    "chargeType" TEXT NOT NULL,
    "amount" DOUBLE PRECISION NOT NULL,
    "description" TEXT,
    "isActive" BOOLEAN NOT NULL DEFAULT true,

    CONSTRAINT "post_processing_charges_pkey" PRIMARY KEY ("id")
);

-- CreateTable
CREATE TABLE "machines" (
    "id" UUID NOT NULL,
    "name" TEXT NOT NULL,
    "model" TEXT NOT NULL,
    "buildVolumeX" DOUBLE PRECISION NOT NULL,
    "buildVolumeY" DOUBLE PRECISION NOT NULL,
    "buildVolumeZ" DOUBLE PRECISION NOT NULL,
    "nozzleSizeMm" DOUBLE PRECISION NOT NULL,
    "costPerHour" DOUBLE PRECISION NOT NULL,
    "isAvailable" BOOLEAN NOT NULL DEFAULT true,
    "family" "ProcessFamily" NOT NULL DEFAULT 'fdm',
    "processId" UUID NOT NULL,
    "createdAt" TIMESTAMP(3) NOT NULL DEFAULT CURRENT_TIMESTAMP,
    "updatedAt" TIMESTAMP(3) NOT NULL,

    CONSTRAINT "machines_pkey" PRIMARY KEY ("id")
);

-- CreateTable
CREATE TABLE "machine_materials" (
    "id" UUID NOT NULL,
    "machineId" UUID NOT NULL,
    "materialId" UUID NOT NULL,
    "costPerHourOverride" DOUBLE PRECISION,
    "isActive" BOOLEAN NOT NULL DEFAULT true,
    "createdAt" TIMESTAMP(3) NOT NULL DEFAULT CURRENT_TIMESTAMP,
    "updatedAt" TIMESTAMP(3) NOT NULL,

    CONSTRAINT "machine_materials_pkey" PRIMARY KEY ("id")
);

-- CreateTable
CREATE TABLE "infill_options" (
    "id" UUID NOT NULL,
    "label" TEXT NOT NULL,
    "description" TEXT,
    "percent" INTEGER NOT NULL,
    "isActive" BOOLEAN NOT NULL DEFAULT true,
    "createdAt" TIMESTAMP(3) NOT NULL DEFAULT CURRENT_TIMESTAMP,
    "updatedAt" TIMESTAMP(3) NOT NULL,

    CONSTRAINT "infill_options_pkey" PRIMARY KEY ("id")
);

-- CreateTable
CREATE TABLE "precision_options" (
    "id" UUID NOT NULL,
    "label" TEXT NOT NULL,
    "description" TEXT,
    "layerHeightMm" DOUBLE PRECISION NOT NULL,
    "multiplier" DOUBLE PRECISION NOT NULL DEFAULT 1.0,
    "isActive" BOOLEAN NOT NULL DEFAULT true,
    "createdAt" TIMESTAMP(3) NOT NULL DEFAULT CURRENT_TIMESTAMP,
    "updatedAt" TIMESTAMP(3) NOT NULL,

    CONSTRAINT "precision_options_pkey" PRIMARY KEY ("id")
);

-- CreateTable
CREATE TABLE "users" (
    "id" UUID NOT NULL,
    "name" TEXT NOT NULL,
    "email" TEXT NOT NULL,
    "passwordHash" TEXT,
    "phone" TEXT,
    "company" TEXT,
    "role" "UserRole" NOT NULL DEFAULT 'user',
    "createdAt" TIMESTAMP(3) NOT NULL DEFAULT CURRENT_TIMESTAMP,
    "updatedAt" TIMESTAMP(3) NOT NULL,

    CONSTRAINT "users_pkey" PRIMARY KEY ("id")
);

-- CreateTable
CREATE TABLE "customers" (
    "id" UUID NOT NULL,
    "userId" UUID,
    "name" TEXT NOT NULL,
    "email" TEXT NOT NULL,
    "phone" TEXT,
    "company" TEXT,
    "address" TEXT,
    "city" TEXT,
    "state" TEXT,
    "pincode" TEXT,
    "createdAt" TIMESTAMP(3) NOT NULL DEFAULT CURRENT_TIMESTAMP,
    "updatedAt" TIMESTAMP(3) NOT NULL,

    CONSTRAINT "customers_pkey" PRIMARY KEY ("id")
);

-- CreateTable
CREATE TABLE "uploaded_files" (
    "id" UUID NOT NULL,
    "originalName" TEXT NOT NULL,
    "fileUrl" TEXT NOT NULL,
    "fileSizeBytes" INTEGER NOT NULL,
    "fileType" TEXT NOT NULL,
    "geometryHash" TEXT NOT NULL,
    "volumeMm3" DOUBLE PRECISION,
    "surfaceAreaMm2" DOUBLE PRECISION,
    "boundingBoxX" DOUBLE PRECISION,
    "boundingBoxY" DOUBLE PRECISION,
    "boundingBoxZ" DOUBLE PRECISION,
    "triangleCount" INTEGER,
    "isManifold" BOOLEAN,
    "analysisStatus" "AnalysisStatus" NOT NULL DEFAULT 'pending',
    "uploadedAt" TIMESTAMP(3) NOT NULL DEFAULT CURRENT_TIMESTAMP,

    CONSTRAINT "uploaded_files_pkey" PRIMARY KEY ("id")
);

-- CreateTable
CREATE TABLE "dfm_shadow_results" (
    "id" UUID NOT NULL,
    "uploadedFileId" UUID,
    "verdict" TEXT NOT NULL,
    "score" INTEGER NOT NULL,
    "checksJson" JSONB NOT NULL,
    "agreesWithLive" BOOLEAN NOT NULL,
    "liveDfmJson" JSONB,
    "error" TEXT,
    "createdAt" TIMESTAMP(3) NOT NULL DEFAULT CURRENT_TIMESTAMP,

    CONSTRAINT "dfm_shadow_results_pkey" PRIMARY KEY ("id")
);

-- CreateTable
CREATE TABLE "orders" (
    "id" UUID NOT NULL,
    "orderNumber" TEXT NOT NULL,
    "customerId" UUID,
    "userId" UUID,
    "status" "OrderStatus" NOT NULL DEFAULT 'confirmed',
    "deliveryMethod" "DeliveryMethod" NOT NULL,
    "deliveryCost" DOUBLE PRECISION NOT NULL,
    "estimatedDays" INTEGER NOT NULL,
    "paymentMethod" "PaymentMethod" NOT NULL,
    "subtotal" DOUBLE PRECISION NOT NULL,
    "taxAmount" DOUBLE PRECISION NOT NULL,
    "totalAmount" DOUBLE PRECISION NOT NULL,
    "estimatedDelivery" TIMESTAMP(3),
    "trackingNumber" TEXT,
    "notes" TEXT,
    "createdAt" TIMESTAMP(3) NOT NULL DEFAULT CURRENT_TIMESTAMP,
    "updatedAt" TIMESTAMP(3) NOT NULL,
    "projectId" UUID,
    "projectName" TEXT,

    CONSTRAINT "orders_pkey" PRIMARY KEY ("id")
);

-- CreateTable
CREATE TABLE "order_items" (
    "id" UUID NOT NULL,
    "orderId" UUID NOT NULL,
    "quantity" INTEGER NOT NULL,
    "unitPrice" DOUBLE PRECISION NOT NULL,
    "totalPrice" DOUBLE PRECISION NOT NULL,
    "folderPath" TEXT,
    "fileName" TEXT,
    "materialName" TEXT,
    "color" TEXT,
    "processName" TEXT,
    "infillLabel" TEXT,
    "infillOptionId" UUID,
    "precisionLabel" TEXT,
    "precisionOptionId" UUID,
    "actualMachineTimeSeconds" INTEGER,
    "actualMaterialGrams" DOUBLE PRECISION,
    "failedPartsCount" INTEGER NOT NULL DEFAULT 0,
    "reworkCount" INTEGER NOT NULL DEFAULT 0,
    "operatorNotes" TEXT,
    "actualsCapturedAt" TIMESTAMP(3),
    "actualsCapturedBy" UUID,

    CONSTRAINT "order_items_pkey" PRIMARY KEY ("id")
);

-- CreateTable
CREATE TABLE "quote_line_items" (
    "id" UUID NOT NULL,
    "customerId" UUID,
    "orderId" UUID,
    "materialId" UUID,
    "processId" UUID,
    "machineId" UUID,
    "color" TEXT,
    "quantity" INTEGER NOT NULL DEFAULT 1,
    "supportType" "SupportType" NOT NULL DEFAULT 'none',
    "supportDensity" DOUBLE PRECISION,
    "printTimeSeconds" INTEGER,
    "filamentGrams" DOUBLE PRECISION,
    "layers" INTEGER,
    "supportVolumeMm3" DOUBLE PRECISION,
    "infillVolumeMm3" DOUBLE PRECISION,
    "shellVolumeMm3" DOUBLE PRECISION,
    "folderPath" TEXT,
    "materialCost" DOUBLE PRECISION,
    "machineTimeCost" DOUBLE PRECISION,
    "supportCost" DOUBLE PRECISION,
    "laborCost" DOUBLE PRECISION,
    "calculatedPrice" DOUBLE PRECISION NOT NULL,
    "taxAmount" DOUBLE PRECISION NOT NULL DEFAULT 0,
    "shippingPrice" DOUBLE PRECISION NOT NULL DEFAULT 150,
    "internalNotes" TEXT,
    "createdAt" TIMESTAMP(3) NOT NULL DEFAULT CURRENT_TIMESTAMP,
    "projectId" UUID,
    "status" TEXT DEFAULT 'draft',

    CONSTRAINT "quote_line_items_pkey" PRIMARY KEY ("id")
);

-- CreateTable
CREATE TABLE "projects" (
    "id" UUID NOT NULL,
    "userId" UUID,
    "name" TEXT NOT NULL,
    "customerEmail" TEXT,
    "status" "ProjectStatus" NOT NULL DEFAULT 'needs_help',
    "totalPrice" DOUBLE PRECISION,
    "notes" TEXT,
    "createdAt" TIMESTAMP(3) NOT NULL DEFAULT CURRENT_TIMESTAMP,
    "updatedAt" TIMESTAMP(3) NOT NULL,

    CONSTRAINT "projects_pkey" PRIMARY KEY ("id")
);

-- CreateTable
CREATE TABLE "project_items" (
    "id" UUID NOT NULL,
    "projectId" UUID NOT NULL,
    "fileName" TEXT NOT NULL,
    "fileUrl" TEXT,
    "materialName" TEXT,
    "processName" TEXT,
    "applicationCategory" TEXT,
    "subApplication" TEXT,
    "color" TEXT,
    "infillPercent" INTEGER,
    "quantity" INTEGER NOT NULL DEFAULT 1,
    "unitPrice" DOUBLE PRECISION,
    "totalPrice" DOUBLE PRECISION,
    "dfmScore" INTEGER,
    "dfmVerdict" TEXT,
    "dfmCheckedAt" TIMESTAMP(3),

    CONSTRAINT "project_items_pkey" PRIMARY KEY ("id")
);

-- CreateIndex
CREATE UNIQUE INDEX "materials_name_key" ON "materials"("name");

-- CreateIndex
CREATE UNIQUE INDEX "processes_name_key" ON "processes"("name");

-- CreateIndex
CREATE UNIQUE INDEX "engine_settings_key_key" ON "engine_settings"("key");

-- CreateIndex
CREATE UNIQUE INDEX "process_parameters_processFamily_key_key" ON "process_parameters"("processFamily", "key");

-- CreateIndex
CREATE UNIQUE INDEX "dfm_rules_processFamily_check_materialId_key" ON "dfm_rules"("processFamily", "check", "materialId");

-- CreateIndex
CREATE UNIQUE INDEX "machine_materials_machineId_materialId_key" ON "machine_materials"("machineId", "materialId");

-- CreateIndex
CREATE UNIQUE INDEX "infill_options_label_key" ON "infill_options"("label");

-- CreateIndex
CREATE UNIQUE INDEX "precision_options_label_key" ON "precision_options"("label");

-- CreateIndex
CREATE UNIQUE INDEX "users_email_key" ON "users"("email");

-- CreateIndex
CREATE UNIQUE INDEX "customers_userId_key" ON "customers"("userId");

-- CreateIndex
CREATE UNIQUE INDEX "customers_email_key" ON "customers"("email");

-- CreateIndex
CREATE UNIQUE INDEX "orders_orderNumber_key" ON "orders"("orderNumber");

-- AddForeignKey
ALTER TABLE "dfm_rules" ADD CONSTRAINT "dfm_rules_materialId_fkey" FOREIGN KEY ("materialId") REFERENCES "materials"("id") ON DELETE SET NULL ON UPDATE CASCADE;

-- AddForeignKey
ALTER TABLE "machines" ADD CONSTRAINT "machines_processId_fkey" FOREIGN KEY ("processId") REFERENCES "processes"("id") ON DELETE RESTRICT ON UPDATE CASCADE;

-- AddForeignKey
ALTER TABLE "machine_materials" ADD CONSTRAINT "machine_materials_machineId_fkey" FOREIGN KEY ("machineId") REFERENCES "machines"("id") ON DELETE RESTRICT ON UPDATE CASCADE;

-- AddForeignKey
ALTER TABLE "machine_materials" ADD CONSTRAINT "machine_materials_materialId_fkey" FOREIGN KEY ("materialId") REFERENCES "materials"("id") ON DELETE RESTRICT ON UPDATE CASCADE;

-- AddForeignKey
ALTER TABLE "customers" ADD CONSTRAINT "customers_userId_fkey" FOREIGN KEY ("userId") REFERENCES "users"("id") ON DELETE SET NULL ON UPDATE CASCADE;

-- AddForeignKey
ALTER TABLE "dfm_shadow_results" ADD CONSTRAINT "dfm_shadow_results_uploadedFileId_fkey" FOREIGN KEY ("uploadedFileId") REFERENCES "uploaded_files"("id") ON DELETE SET NULL ON UPDATE CASCADE;

-- AddForeignKey
ALTER TABLE "orders" ADD CONSTRAINT "orders_customerId_fkey" FOREIGN KEY ("customerId") REFERENCES "customers"("id") ON DELETE SET NULL ON UPDATE CASCADE;

-- AddForeignKey
ALTER TABLE "orders" ADD CONSTRAINT "orders_userId_fkey" FOREIGN KEY ("userId") REFERENCES "users"("id") ON DELETE SET NULL ON UPDATE CASCADE;

-- AddForeignKey
ALTER TABLE "orders" ADD CONSTRAINT "orders_projectId_fkey" FOREIGN KEY ("projectId") REFERENCES "projects"("id") ON DELETE SET NULL ON UPDATE CASCADE;

-- AddForeignKey
ALTER TABLE "order_items" ADD CONSTRAINT "order_items_orderId_fkey" FOREIGN KEY ("orderId") REFERENCES "orders"("id") ON DELETE RESTRICT ON UPDATE CASCADE;

-- AddForeignKey
ALTER TABLE "quote_line_items" ADD CONSTRAINT "quote_line_items_customerId_fkey" FOREIGN KEY ("customerId") REFERENCES "customers"("id") ON DELETE SET NULL ON UPDATE CASCADE;

-- AddForeignKey
ALTER TABLE "quote_line_items" ADD CONSTRAINT "quote_line_items_materialId_fkey" FOREIGN KEY ("materialId") REFERENCES "materials"("id") ON DELETE SET NULL ON UPDATE CASCADE;

-- AddForeignKey
ALTER TABLE "quote_line_items" ADD CONSTRAINT "quote_line_items_orderId_fkey" FOREIGN KEY ("orderId") REFERENCES "orders"("id") ON DELETE SET NULL ON UPDATE CASCADE;

-- AddForeignKey
ALTER TABLE "quote_line_items" ADD CONSTRAINT "quote_line_items_machineId_fkey" FOREIGN KEY ("machineId") REFERENCES "machines"("id") ON DELETE SET NULL ON UPDATE CASCADE;

-- AddForeignKey
ALTER TABLE "quote_line_items" ADD CONSTRAINT "quote_line_items_processId_fkey" FOREIGN KEY ("processId") REFERENCES "processes"("id") ON DELETE SET NULL ON UPDATE CASCADE;

-- AddForeignKey
ALTER TABLE "quote_line_items" ADD CONSTRAINT "quote_line_items_projectId_fkey" FOREIGN KEY ("projectId") REFERENCES "projects"("id") ON DELETE SET NULL ON UPDATE CASCADE;

-- AddForeignKey
ALTER TABLE "projects" ADD CONSTRAINT "projects_userId_fkey" FOREIGN KEY ("userId") REFERENCES "users"("id") ON DELETE SET NULL ON UPDATE CASCADE;

-- AddForeignKey
ALTER TABLE "project_items" ADD CONSTRAINT "project_items_projectId_fkey" FOREIGN KEY ("projectId") REFERENCES "projects"("id") ON DELETE CASCADE ON UPDATE CASCADE;

