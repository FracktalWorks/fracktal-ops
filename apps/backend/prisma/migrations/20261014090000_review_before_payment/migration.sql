-- Review before payment (2026-10-14): an order submitted for engineer review
-- is quoted by staff and paid before production. Parts that could not be
-- priced automatically carry the reason on their order line.
ALTER TABLE "orders" ADD COLUMN "reviewBeforePayment" BOOLEAN NOT NULL DEFAULT false;
ALTER TABLE "order_items" ADD COLUMN "reviewReason" TEXT;
