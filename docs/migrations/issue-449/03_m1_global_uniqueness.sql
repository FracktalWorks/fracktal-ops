-- ==============================================================================
-- 03_m1_global_uniqueness.sql — Global Config Uniqueness with NULLs (Issue #449 M1)
-- ==============================================================================

BEGIN;

-- ------------------------------------------------------------------------------
-- 1. Deduplication (Deterministic: Keep most recently updated row if duplicates exist)
-- ------------------------------------------------------------------------------
-- Deduplicate process_parameters (processId IS NULL)
DELETE FROM process_parameters
WHERE id IN (
  SELECT id
  FROM (
    SELECT id,
           ROW_NUMBER() OVER (
             PARTITION BY "processFamily", key
             ORDER BY "updatedAt" DESC, id DESC
           ) AS rn
    FROM process_parameters
    WHERE "processId" IS NULL
  ) ranked
  WHERE ranked.rn > 1
);

-- Deduplicate dfm_rules (processId IS NULL AND materialId IS NULL)
DELETE FROM dfm_rules
WHERE id IN (
  SELECT id
  FROM (
    SELECT id,
           ROW_NUMBER() OVER (
             PARTITION BY "processFamily", "check"
             ORDER BY "updatedAt" DESC, id DESC
           ) AS rn
    FROM dfm_rules
    WHERE "processId" IS NULL AND "materialId" IS NULL
  ) ranked
  WHERE ranked.rn > 1
);

-- ------------------------------------------------------------------------------
-- 2. Enforce Uniqueness
-- Strategy: Compatible partial unique indexes (works across Postgres 12-16+)
-- ------------------------------------------------------------------------------

-- process_parameters global rows
CREATE UNIQUE INDEX IF NOT EXISTS process_parameters_global_unique
ON process_parameters ("processFamily", key)
WHERE "processId" IS NULL;

-- dfm_rules global rows (material and process both NULL)
CREATE UNIQUE INDEX IF NOT EXISTS dfm_rules_family_global_check_unique
ON dfm_rules ("processFamily", "check")
WHERE "processId" IS NULL AND "materialId" IS NULL;

-- dfm_rules material override (process IS NULL, material IS NOT NULL)
CREATE UNIQUE INDEX IF NOT EXISTS dfm_rules_family_material_check_unique
ON dfm_rules ("processFamily", "materialId", "check")
WHERE "processId" IS NULL AND "materialId" IS NOT NULL;

-- dfm_rules process override (process IS NOT NULL, material IS NULL)
CREATE UNIQUE INDEX IF NOT EXISTS dfm_rules_family_process_check_unique
ON dfm_rules ("processFamily", "processId", "check")
WHERE "processId" IS NOT NULL AND "materialId" IS NULL;

-- ------------------------------------------------------------------------------
-- Optional Alternative: Postgres 15+ NULLS NOT DISTINCT index syntax:
-- CREATE UNIQUE INDEX IF NOT EXISTS process_parameters_nulls_not_distinct
-- ON process_parameters ("processFamily", "processId", key) NULLS NOT DISTINCT;
--
-- CREATE UNIQUE INDEX IF NOT EXISTS dfm_rules_nulls_not_distinct
-- ON dfm_rules ("processFamily", "processId", "materialId", "check") NULLS NOT DISTINCT;
-- ------------------------------------------------------------------------------

COMMIT;

