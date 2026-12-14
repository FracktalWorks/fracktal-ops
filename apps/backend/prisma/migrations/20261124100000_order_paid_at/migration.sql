-- #449 H2: when an order was paid, separate from its status.
-- The status says "paid" only until the order moves on; paidAt stays.

ALTER TABLE "orders" ADD COLUMN "paidAt" TIMESTAMP(3);

-- Backfill from payments that already succeeded (gateway webhook or
-- recorded by staff). A gateway payment's updatedAt is when it became
-- "succeeded"; a recorded one is created already succeeded. Approximate:
-- a later write to a payment row moves its updatedAt, so a backfilled date
-- can be later than the real one. New payments write paidAt exactly.
UPDATE "orders" o
SET "paidAt" = p."firstPaidAt"
FROM (
    SELECT "orderId", min("updatedAt") AS "firstPaidAt"
    FROM "payments"
    WHERE "status" = 'succeeded'
    GROUP BY "orderId"
) p
WHERE o."id" = p."orderId" AND o."paidAt" IS NULL;
