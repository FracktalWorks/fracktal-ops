-- ==============================================================================
-- 02_h2_m5_payments.sql — Payment Model & Reference Uniqueness (Issue #449 H2 & M5)
-- ==============================================================================

BEGIN;

-- 1. Add paidAt column to orders
ALTER TABLE orders
ADD COLUMN IF NOT EXISTS "paidAt" TIMESTAMP(3);

-- 2. Backfill paidAt from the oldest succeeded Payment row for each order
UPDATE orders o
SET "paidAt" = sub.earliest_payment
FROM (
  SELECT "orderId", MIN("createdAt") AS earliest_payment
  FROM payments
  WHERE status = 'succeeded'
  GROUP BY "orderId"
) sub
WHERE o.id = sub."orderId"
  AND o."paidAt" IS NULL;

-- 3. Enforce uniqueness on payments(gateway, intentId)
-- Prior to creating this index, ensure 01_diagnostics.sql confirms no duplicates exist.
CREATE UNIQUE INDEX IF NOT EXISTS payments_gateway_intent_id_key
ON payments (gateway, "intentId");

COMMIT;

