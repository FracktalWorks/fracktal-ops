-- AlterTable
ALTER TABLE "orders" ADD COLUMN     "deliveredAt" TIMESTAMP(3);

-- Backfill existing delivered orders (use updatedAt as fallback)
UPDATE "orders"
SET "deliveredAt" = "updatedAt"
WHERE "status" = 'delivered' AND "deliveredAt" IS NULL;
