-- ==============================================================================
-- 05_m4_foreign_keys.sql — Referential Integrity & Foreign Keys (Issue #449 M4)
-- ==============================================================================

BEGIN;

-- ------------------------------------------------------------------------------
-- 1. Pre-Constraint Orphan Resolution
-- (Safely sets invalid dangling UUIDs to NULL before adding constraints)
-- ------------------------------------------------------------------------------

-- 1.1 order_items.infillOptionId
UPDATE order_items oi
SET "infillOptionId" = NULL
WHERE "infillOptionId" IS NOT NULL
  AND NOT EXISTS (SELECT 1 FROM infill_options io WHERE io.id = oi."infillOptionId");

-- 1.2 order_items.precisionOptionId
UPDATE order_items oi
SET "precisionOptionId" = NULL
WHERE "precisionOptionId" IS NOT NULL
  AND NOT EXISTS (SELECT 1 FROM precision_options po WHERE po.id = oi."precisionOptionId");

-- 1.3 order_items.actualsCapturedBy
UPDATE order_items oi
SET "actualsCapturedBy" = NULL
WHERE "actualsCapturedBy" IS NOT NULL
  AND NOT EXISTS (SELECT 1 FROM users u WHERE u.id = oi."actualsCapturedBy");

-- 1.4 quote_line_items.statusActorId
UPDATE quote_line_items q
SET "statusActorId" = NULL
WHERE "statusActorId" IS NOT NULL
  AND NOT EXISTS (SELECT 1 FROM users u WHERE u.id = q."statusActorId");

-- 1.5 quote_line_items.sentById
UPDATE quote_line_items q
SET "sentById" = NULL
WHERE "sentById" IS NOT NULL
  AND NOT EXISTS (SELECT 1 FROM users u WHERE u.id = q."sentById");

-- 1.6 project_items.fileId
UPDATE project_items pi
SET "fileId" = NULL
WHERE "fileId" IS NOT NULL
  AND NOT EXISTS (SELECT 1 FROM uploaded_files f WHERE f.id = pi."fileId");

-- 1.7 project_items.quoteLineId
UPDATE project_items pi
SET "quoteLineId" = NULL
WHERE "quoteLineId" IS NOT NULL
  AND NOT EXISTS (SELECT 1 FROM quote_line_items q WHERE q.id = pi."quoteLineId");

-- 1.8 activity_logs.orderId
UPDATE activity_logs a
SET "orderId" = NULL
WHERE "orderId" IS NOT NULL
  AND NOT EXISTS (SELECT 1 FROM orders o WHERE o.id = a."orderId");

-- 1.9 activity_logs.quoteLineId
UPDATE activity_logs a
SET "quoteLineId" = NULL
WHERE "quoteLineId" IS NOT NULL
  AND NOT EXISTS (SELECT 1 FROM quote_line_items q WHERE q.id = a."quoteLineId");

-- 1.10 dfm_rules.surchargeId
UPDATE dfm_rules d
SET "surchargeId" = NULL
WHERE "surchargeId" IS NOT NULL
  AND NOT EXISTS (SELECT 1 FROM post_processing_charges c WHERE c.id = d."surchargeId");

-- ------------------------------------------------------------------------------
-- 2. Add Foreign Key Constraints with ON DELETE SET NULL
-- (Preserves audit history and prevents cascading deletions)
-- ------------------------------------------------------------------------------

ALTER TABLE order_items
  ADD CONSTRAINT fk_order_items_infill_option
    FOREIGN KEY ("infillOptionId") REFERENCES infill_options(id) ON DELETE SET NULL,
  ADD CONSTRAINT fk_order_items_precision_option
    FOREIGN KEY ("precisionOptionId") REFERENCES precision_options(id) ON DELETE SET NULL,
  ADD CONSTRAINT fk_order_items_actuals_captured_by
    FOREIGN KEY ("actualsCapturedBy") REFERENCES users(id) ON DELETE SET NULL;

ALTER TABLE quote_line_items
  ADD CONSTRAINT fk_quote_line_items_status_actor
    FOREIGN KEY ("statusActorId") REFERENCES users(id) ON DELETE SET NULL,
  ADD CONSTRAINT fk_quote_line_items_sent_by
    FOREIGN KEY ("sentById") REFERENCES users(id) ON DELETE SET NULL;

ALTER TABLE project_items
  ADD CONSTRAINT fk_project_items_file
    FOREIGN KEY ("fileId") REFERENCES uploaded_files(id) ON DELETE SET NULL,
  ADD CONSTRAINT fk_project_items_quote_line
    FOREIGN KEY ("quoteLineId") REFERENCES quote_line_items(id) ON DELETE SET NULL;

ALTER TABLE activity_logs
  ADD CONSTRAINT fk_activity_logs_order
    FOREIGN KEY ("orderId") REFERENCES orders(id) ON DELETE SET NULL,
  ADD CONSTRAINT fk_activity_logs_quote_line
    FOREIGN KEY ("quoteLineId") REFERENCES quote_line_items(id) ON DELETE SET NULL;

ALTER TABLE dfm_rules
  ADD CONSTRAINT fk_dfm_rules_surcharge
    FOREIGN KEY ("surchargeId") REFERENCES post_processing_charges(id) ON DELETE SET NULL;

COMMIT;

