-- ==============================================================================
-- 08_rollback.sql — Rollback Scripts for Database Audit Migrations (Issue #449)
-- ==============================================================================

BEGIN;

-- ------------------------------------------------------------------------------
-- 1. Rollback L4: TIMESTAMPTZ -> TIMESTAMP WITHOUT TIME ZONE
-- ------------------------------------------------------------------------------
ALTER TABLE orders
  ALTER COLUMN "createdAt" TYPE TIMESTAMP(3) USING "createdAt" AT TIME ZONE 'UTC',
  ALTER COLUMN "updatedAt" TYPE TIMESTAMP(3) USING "updatedAt" AT TIME ZONE 'UTC',
  ALTER COLUMN "estimatedDelivery" TYPE TIMESTAMP(3) USING "estimatedDelivery" AT TIME ZONE 'UTC',
  ALTER COLUMN "sentToProductionAt" TYPE TIMESTAMP(3) USING "sentToProductionAt" AT TIME ZONE 'UTC',
  ALTER COLUMN "deliveredAt" TYPE TIMESTAMP(3) USING "deliveredAt" AT TIME ZONE 'UTC',
  ALTER COLUMN "paidAt" TYPE TIMESTAMP(3) USING "paidAt" AT TIME ZONE 'UTC';

-- ------------------------------------------------------------------------------
-- 2. Rollback L1 & L2: Indexes and Enums
-- ------------------------------------------------------------------------------
DROP INDEX IF EXISTS quote_line_items_created_at_idx;
DROP INDEX IF EXISTS quote_line_items_status_idx;
DROP INDEX IF EXISTS orders_status_created_at_idx;
DROP INDEX IF EXISTS projects_user_id_idx;
DROP INDEX IF EXISTS projects_status_idx;
DROP INDEX IF EXISTS projects_customer_email_idx;
DROP INDEX IF EXISTS slice_cache_last_accessed_at_idx;

-- Re-create redundant index if needed for compatibility
CREATE INDEX IF NOT EXISTS uploaded_files_fileUrl_idx ON uploaded_files ("fileUrl");

-- Revert enums to text
ALTER TABLE dfm_rules
  ALTER COLUMN severity TYPE text USING severity::text,
  ALTER COLUMN action TYPE text USING action::text;

ALTER TABLE post_processing_charges
  ALTER COLUMN trigger TYPE text USING trigger::text,
  ALTER COLUMN "chargeType" TYPE text USING "chargeType"::text;

ALTER TABLE project_items
  ALTER COLUMN "dfmVerdict" TYPE text USING "dfmVerdict"::text;

DROP TYPE IF EXISTS "DfmSeverity";
DROP TYPE IF EXISTS "DfmAction";
DROP TYPE IF EXISTS "ChargeTrigger";
DROP TYPE IF EXISTS "ChargeType";
DROP TYPE IF EXISTS "DfmVerdict";

-- ------------------------------------------------------------------------------
-- 3. Rollback M4: Foreign Keys
-- ------------------------------------------------------------------------------
ALTER TABLE order_items
  DROP CONSTRAINT IF EXISTS fk_order_items_infill_option,
  DROP CONSTRAINT IF EXISTS fk_order_items_precision_option,
  DROP CONSTRAINT IF EXISTS fk_order_items_actuals_captured_by;

ALTER TABLE quote_line_items
  DROP CONSTRAINT IF EXISTS fk_quote_line_items_status_actor,
  DROP CONSTRAINT IF EXISTS fk_quote_line_items_sent_by;

ALTER TABLE project_items
  DROP CONSTRAINT IF EXISTS fk_project_items_file,
  DROP CONSTRAINT IF EXISTS fk_project_items_quote_line;

ALTER TABLE activity_logs
  DROP CONSTRAINT IF EXISTS fk_activity_logs_order,
  DROP CONSTRAINT IF EXISTS fk_activity_logs_quote_line;

ALTER TABLE dfm_rules
  DROP CONSTRAINT IF EXISTS fk_dfm_rules_surcharge;

-- ------------------------------------------------------------------------------
-- 4. Rollback M2: Drop NOT NULL on Paise columns
-- ------------------------------------------------------------------------------
ALTER TABLE orders
  ALTER COLUMN "totalAmountPaise" DROP NOT NULL,
  ALTER COLUMN "subtotalPaise" DROP NOT NULL,
  ALTER COLUMN "taxAmountPaise" DROP NOT NULL,
  ALTER COLUMN "deliveryCostPaise" DROP NOT NULL;

ALTER TABLE order_items
  ALTER COLUMN "unitPricePaise" DROP NOT NULL,
  ALTER COLUMN "totalPricePaise" DROP NOT NULL;

-- ------------------------------------------------------------------------------
-- 5. Rollback M1: Global Config Uniqueness Indexes
-- ------------------------------------------------------------------------------
DROP INDEX IF EXISTS process_parameters_global_unique;
DROP INDEX IF EXISTS dfm_rules_family_global_check_unique;
DROP INDEX IF EXISTS dfm_rules_family_material_check_unique;
DROP INDEX IF EXISTS dfm_rules_family_process_check_unique;

-- ------------------------------------------------------------------------------
-- 6. Rollback H2 & M5: Payment Model & Reference Uniqueness
-- ------------------------------------------------------------------------------
DROP INDEX IF EXISTS payments_gateway_intent_id_key;

-- Note: Dropping paidAt column removes payment timestamps:
-- ALTER TABLE orders DROP COLUMN IF EXISTS "paidAt";

COMMIT;

