-- #559: order_adjustments (quote discounts and Additional Services on an order).
-- Generated offline with prisma migrate diff (schema on main -> schema on the PR branch),
-- 2026-12-23. Only adds; touches no existing row. Not run against any database.

-- CreateTable
CREATE TABLE "order_adjustments" (
    "id" UUID NOT NULL,
    "orderId" UUID NOT NULL,
    "type" TEXT NOT NULL,
    "description" TEXT NOT NULL,
    "amount" DOUBLE PRECISION NOT NULL,
    "amountPaise" INTEGER NOT NULL,
    "taxable" BOOLEAN NOT NULL DEFAULT true,
    "createdAt" TIMESTAMP(3) NOT NULL DEFAULT CURRENT_TIMESTAMP,

    CONSTRAINT "order_adjustments_pkey" PRIMARY KEY ("id")
);

-- CreateIndex
CREATE INDEX "order_adjustments_orderId_idx" ON "order_adjustments"("orderId");

-- AddForeignKey
ALTER TABLE "order_adjustments" ADD CONSTRAINT "order_adjustments_orderId_fkey" FOREIGN KEY ("orderId") REFERENCES "orders"("id") ON DELETE CASCADE ON UPDATE CASCADE;

