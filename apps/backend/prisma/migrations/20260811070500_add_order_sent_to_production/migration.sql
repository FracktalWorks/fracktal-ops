-- Hand-written (non-interactive environment). Purely additive: one
-- nullable column, no changes to anything else.

-- AlterTable
ALTER TABLE "orders" ADD COLUMN "sentToProductionAt" TIMESTAMP(3);
