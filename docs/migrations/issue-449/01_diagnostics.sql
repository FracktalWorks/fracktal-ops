-- ==============================================================================
-- 01_diagnostics.sql — Pre-Flight Read-Only Integrity Diagnostics (Issue #449)
-- ==============================================================================
-- Run these queries prior to any schema migration. None of these mutate data.

-- ------------------------------------------------------------------------------
-- Finding M5: Duplicate payment references across multiple orders
-- ------------------------------------------------------------------------------
SELECT gateway, "intentId", count(DISTINCT "orderId") AS affected_orders, array_agg("orderId") AS order_ids
FROM payments
GROUP BY 1, 2
HAVING count(DISTINCT "orderId") > 1;

-- ------------------------------------------------------------------------------
-- Finding M1: Duplicate global configuration rows with NULL values
-- ------------------------------------------------------------------------------
-- 1. process_parameters global rows (processId IS NULL)
SELECT "processFamily", key, count(*) AS duplicate_count, array_agg(id) AS ids
FROM process_parameters
WHERE "processId" IS NULL
GROUP BY 1, 2
HAVING count(*) > 1;

-- 2. dfm_rules global rows (processId IS NULL AND materialId IS NULL)
SELECT "processFamily", "check", count(*) AS duplicate_count, array_agg(id) AS ids
FROM dfm_rules
WHERE "processId" IS NULL
  AND "materialId" IS NULL
GROUP BY 1, 2
HAVING count(*) > 1;

-- ------------------------------------------------------------------------------
-- Finding M2: Canonical money representation & rounding mismatch diagnostics
-- ------------------------------------------------------------------------------
-- 1. Orders missing totalAmountPaise or mismatched from round(totalAmount * 100)
SELECT
  count(*) FILTER (WHERE "totalAmountPaise" IS NULL) AS orders_no_paise,
  count(*) FILTER (
    "totalAmountPaise" IS NOT NULL AND "totalAmountPaise" <> round("totalAmount" * 100)::integer
  ) AS orders_mismatched
FROM orders;

-- 2. Order items missing unitPricePaise or totalPricePaise
SELECT
  count(*) FILTER (WHERE "unitPricePaise" IS NULL) AS items_no_unit_paise,
  count(*) FILTER (WHERE "totalPricePaise" IS NULL) AS items_no_total_paise,
  count(*) FILTER (
    "totalPricePaise" IS NOT NULL AND "totalPricePaise" <> round("totalPrice" * 100)::integer
  ) AS items_mismatched
FROM order_items;

-- 3. Quote line items missing paise fields
SELECT
  count(*) FILTER (WHERE "calculatedPricePaise" IS NULL) AS quotes_no_price_paise,
  count(*) FILTER (
    "calculatedPricePaise" IS NOT NULL AND "calculatedPricePaise" <> round("calculatedPrice" * 100)::integer
  ) AS quotes_mismatched
FROM quote_line_items;

-- ------------------------------------------------------------------------------
-- Finding M4: Orphan detection for reference columns without foreign keys
-- ------------------------------------------------------------------------------
-- 1. project_items -> uploaded_files (fileId)
SELECT count(*) AS orphaned_project_item_files
FROM project_items pi
LEFT JOIN uploaded_files f ON f.id = pi."fileId"
WHERE pi."fileId" IS NOT NULL AND f.id IS NULL;

-- 2. project_items -> quote_line_items (quoteLineId)
SELECT count(*) AS orphaned_project_item_quotes
FROM project_items pi
LEFT JOIN quote_line_items q ON q.id = pi."quoteLineId"
WHERE pi."quoteLineId" IS NOT NULL AND q.id IS NULL;

-- 3. activity_logs -> orders (orderId)
SELECT count(*) AS orphaned_activity_log_orders
FROM activity_logs a
LEFT JOIN orders o ON o.id = a."orderId"
WHERE a."orderId" IS NOT NULL AND o.id IS NULL;

-- 4. activity_logs -> quote_line_items (quoteLineId)
SELECT count(*) AS orphaned_activity_log_quotes
FROM activity_logs a
LEFT JOIN quote_line_items q ON q.id = a."quoteLineId"
WHERE a."quoteLineId" IS NOT NULL AND q.id IS NULL;

-- 5. order_items -> infill_options (infillOptionId)
SELECT count(*) AS orphaned_order_item_infills
FROM order_items oi
LEFT JOIN infill_options io ON io.id = oi."infillOptionId"
WHERE oi."infillOptionId" IS NOT NULL AND io.id IS NULL;

-- 6. order_items -> precision_options (precisionOptionId)
SELECT count(*) AS orphaned_order_item_precisions
FROM order_items oi
LEFT JOIN precision_options po ON po.id = oi."precisionOptionId"
WHERE oi."precisionOptionId" IS NOT NULL AND po.id IS NULL;

-- 7. order_items -> users (actualsCapturedBy)
SELECT count(*) AS orphaned_actuals_actors
FROM order_items oi
LEFT JOIN users u ON u.id = oi."actualsCapturedBy"
WHERE oi."actualsCapturedBy" IS NOT NULL AND u.id IS NULL;

-- 8. quote_line_items -> users (statusActorId)
SELECT count(*) AS orphaned_quote_status_actors
FROM quote_line_items q
LEFT JOIN users u ON u.id = q."statusActorId"
WHERE q."statusActorId" IS NOT NULL AND u.id IS NULL;

-- 9. quote_line_items -> users (sentById)
SELECT count(*) AS orphaned_quote_senders
FROM quote_line_items q
LEFT JOIN users u ON u.id = q."sentById"
WHERE q."sentById" IS NOT NULL AND u.id IS NULL;

-- 10. dfm_rules -> post_processing_charges (surchargeId)
SELECT count(*) AS orphaned_dfm_surcharges
FROM dfm_rules d
LEFT JOIN post_processing_charges ppc ON ppc.id = d."surchargeId"
WHERE d."surchargeId" IS NOT NULL AND ppc.id IS NULL;

-- ------------------------------------------------------------------------------
-- Finding L3: Row counts for potentially unused / dormant tables
-- ------------------------------------------------------------------------------
SELECT
  (SELECT count(*) FROM calibration_samples) AS calibration_count,
  (SELECT count(*) FROM disagreement_alerts) AS disagreement_count,
  (SELECT count(*) FROM dfm_shadow_results) AS dfm_shadow_count;

