-- ==============================================================================
-- 06_l1_l2_enums_indexes.sql — Indexes & Free-Text Enum Governance (Issue #449 L1 & L2)
-- ==============================================================================

BEGIN;

-- ------------------------------------------------------------------------------
-- 1. Performance Indexes (L2)
-- ------------------------------------------------------------------------------

-- quote_line_items filtering and sorting
CREATE INDEX IF NOT EXISTS quote_line_items_created_at_idx
ON quote_line_items ("createdAt");

CREATE INDEX IF NOT EXISTS quote_line_items_status_idx
ON quote_line_items (status);

-- orders dashboard filtering and sorting
CREATE INDEX IF NOT EXISTS orders_status_created_at_idx
ON orders (status, "createdAt" DESC);

-- projects ownership and status queries
CREATE INDEX IF NOT EXISTS projects_user_id_idx
ON projects ("userId");

CREATE INDEX IF NOT EXISTS projects_status_idx
ON projects (status);

CREATE INDEX IF NOT EXISTS projects_customer_email_idx
ON projects ("customerEmail");

-- slice_cache LRU retention pruning
CREATE INDEX IF NOT EXISTS slice_cache_last_accessed_at_idx
ON slice_cache ("lastAccessedAt");

-- ------------------------------------------------------------------------------
-- 2. Drop Redundant Indexes (L2)
-- ------------------------------------------------------------------------------
-- uploaded_files(fileUrl) is fully covered by (fileUrl, originalName)
DROP INDEX IF EXISTS uploaded_files_fileUrl_idx;

-- ------------------------------------------------------------------------------
-- 3. Stable Enum Types (L1)
-- ------------------------------------------------------------------------------

-- Create PostgreSQL enums for verified closed domains
DO $$ BEGIN
    CREATE TYPE "DfmSeverity" AS ENUM ('info', 'warning', 'critical');
EXCEPTION
    WHEN duplicate_object THEN null;
END $$;

DO $$ BEGIN
    CREATE TYPE "DfmAction" AS ENUM ('pass', 'warn', 'surcharge', 'consult', 'block');
EXCEPTION
    WHEN duplicate_object THEN null;
END $$;

DO $$ BEGIN
    CREATE TYPE "ChargeTrigger" AS ENUM ('oversize_split', 'dfm_rule', 'manual');
EXCEPTION
    WHEN duplicate_object THEN null;
END $$;

DO $$ BEGIN
    CREATE TYPE "ChargeType" AS ENUM ('flat', 'per_seam', 'per_cm2', 'per_hour');
EXCEPTION
    WHEN duplicate_object THEN null;
END $$;

DO $$ BEGIN
    CREATE TYPE "DfmVerdict" AS ENUM ('pass', 'warn', 'fail');
EXCEPTION
    WHEN duplicate_object THEN null;
END $$;

-- Alter table columns using explicit casts
ALTER TABLE dfm_rules
  ALTER COLUMN severity TYPE "DfmSeverity" USING severity::"DfmSeverity",
  ALTER COLUMN action TYPE "DfmAction" USING action::"DfmAction";

ALTER TABLE post_processing_charges
  ALTER COLUMN trigger TYPE "ChargeTrigger" USING trigger::"ChargeTrigger",
  ALTER COLUMN "chargeType" TYPE "ChargeType" USING "chargeType"::"ChargeType";

ALTER TABLE project_items
  ALTER COLUMN "dfmVerdict" TYPE "DfmVerdict" USING "dfmVerdict"::"DfmVerdict";

COMMIT;

