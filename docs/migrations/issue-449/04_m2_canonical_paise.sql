-- ==============================================================================
-- 04_m2_canonical_paise.sql — Canonical Paise Representation & Backfill (Issue #449 M2)
-- ==============================================================================

BEGIN;

-- 1. Backfill missing paise amounts in orders
UPDATE orders
SET
  "subtotalPaise"     = COALESCE("subtotalPaise", ROUND(subtotal * 100)::integer),
  "taxAmountPaise"    = COALESCE("taxAmountPaise", ROUND("taxAmount" * 100)::integer),
  "deliveryCostPaise" = COALESCE("deliveryCostPaise", ROUND("deliveryCost" * 100)::integer),
  "totalAmountPaise"  = COALESCE("totalAmountPaise", ROUND("totalAmount" * 100)::integer)
WHERE "totalAmountPaise" IS NULL
   OR "subtotalPaise" IS NULL
   OR "taxAmountPaise" IS NULL
   OR "deliveryCostPaise" IS NULL;

-- 2. Backfill missing paise amounts in order_items
UPDATE order_items
SET
  "unitPricePaise"  = COALESCE("unitPricePaise", ROUND("unitPrice" * 100)::integer),
  "totalPricePaise" = COALESCE("totalPricePaise", ROUND("totalPrice" * 100)::integer)
WHERE "totalPricePaise" IS NULL
   OR "unitPricePaise" IS NULL;

-- 3. Backfill missing paise amounts in quote_line_items
UPDATE quote_line_items
SET
  "materialCostPaise"    = COALESCE("materialCostPaise", CASE WHEN "materialCost" IS NOT NULL THEN ROUND("materialCost" * 100)::integer END),
  "machineTimeCostPaise" = COALESCE("machineTimeCostPaise", CASE WHEN "machineTimeCost" IS NOT NULL THEN ROUND("machineTimeCost" * 100)::integer END),
  "supportCostPaise"     = COALESCE("supportCostPaise", CASE WHEN "supportCost" IS NOT NULL THEN ROUND("supportCost" * 100)::integer END),
  "laborCostPaise"       = COALESCE("laborCostPaise", CASE WHEN "laborCost" IS NOT NULL THEN ROUND("laborCost" * 100)::integer END),
  "calculatedPricePaise" = COALESCE("calculatedPricePaise", ROUND("calculatedPrice" * 100)::integer),
  "taxAmountPaise"       = COALESCE("taxAmountPaise", CASE WHEN "taxAmount" IS NOT NULL THEN ROUND("taxAmount" * 100)::integer END),
  "shippingPricePaise"   = COALESCE("shippingPricePaise", CASE WHEN "shippingPrice" IS NOT NULL THEN ROUND("shippingPrice" * 100)::integer END)
WHERE "calculatedPricePaise" IS NULL;

-- 4. Backfill missing paise amounts in project_items
UPDATE project_items
SET
  "unitPricePaise"  = COALESCE("unitPricePaise", CASE WHEN "unitPrice" IS NOT NULL THEN ROUND("unitPrice" * 100)::integer END),
  "totalPricePaise" = COALESCE("totalPricePaise", CASE WHEN "totalPrice" IS NOT NULL THEN ROUND("totalPrice" * 100)::integer END)
WHERE "totalPricePaise" IS NULL AND "totalPrice" IS NOT NULL;

-- 5. Backfill missing paise in projects
UPDATE projects
SET
  "totalPricePaise" = COALESCE("totalPricePaise", CASE WHEN "totalPrice" IS NOT NULL THEN ROUND("totalPrice" * 100)::integer END)
WHERE "totalPricePaise" IS NULL AND "totalPrice" IS NOT NULL;

-- 6. Tighten NOT NULL constraints on essential Category A/B order amounts
-- (Only executed after backfill verifies 0 nulls remain)
ALTER TABLE orders
  ALTER COLUMN "totalAmountPaise" SET NOT NULL,
  ALTER COLUMN "subtotalPaise" SET NOT NULL,
  ALTER COLUMN "taxAmountPaise" SET NOT NULL,
  ALTER COLUMN "deliveryCostPaise" SET NOT NULL;

ALTER TABLE order_items
  ALTER COLUMN "unitPricePaise" SET NOT NULL,
  ALTER COLUMN "totalPricePaise" SET NOT NULL;

COMMIT;

