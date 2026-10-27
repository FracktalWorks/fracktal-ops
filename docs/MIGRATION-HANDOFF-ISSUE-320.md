# Migration & Backfill Handoff — Issue #320

**Document for Human Database Administrator**  
**Issue:** #320 — Establish and Enforce a Nullable-vs-Required Data Policy  
**Target Environment:** Staging & Production PostgreSQL  
**Safety Classification:** Guarded Schema Migration with Pre-Backfill  

---

## 1. Executive Summary

This handoff outlines the exact schema migrations, SQL backfill procedures, verification queries, and deployment sequence required to enforce the data nullability policy established under Issue #320.

Per repository rules:
- **No agent runs migrations against production or shared cloud databases.**
- **All schema adjustments must be reviewed and executed by a human database owner.**
- **All backfill operations are deterministic and idempotent.**

---

## 2. Inventory of Proposed Schema Changes

### 2.1 Enforce `NOT NULL` on `order_items.fileName` (Category E Fix)
- **Current Definition:** `fileName String?` (nullable in `schema.prisma`).
- **Proposed Definition:** `fileName String` (`NOT NULL` in PostgreSQL).
- **Business Justification:** Every order item corresponds to a manufactured physical part. A null file name breaks operator production boards, invoice itemization, and customer tracking.
- **Precondition:** All legacy rows with `fileName IS NULL` must be backfilled first.

### 2.2 Comment Annotations in `schema.prisma`
- Annotate `schema.prisma` with explicit nullability category tags (`[Category A]`, `[Category B]`, `[Category C]`, `[Category D]`) for developer clarity.

---

## 3. SQL Backfill & Migration Script

Execute the following script in a single transaction on the target database:

```sql
BEGIN;

-- ============================================================================
-- 1. PRE-MIGRATION AUDIT QUERY
-- ============================================================================
-- Verify row counts and null counts before backfill
SELECT 
    COUNT(*) AS total_order_items,
    COUNT(*) FILTER (WHERE "fileName" IS NULL) AS null_file_name_count
FROM "order_items";

-- ============================================================================
-- 2. DETERMINISTIC BACKFILL FOR order_items.fileName
-- ============================================================================
-- Step A: Backfill from linked uploaded_files.originalName
UPDATE "order_items" oi
SET "fileName" = uf."originalName"
FROM "uploaded_files" uf
WHERE oi."uploadedFileId" = uf.id
  AND oi."fileName" IS NULL
  AND uf."originalName" IS NOT NULL
  AND TRIM(uf."originalName") != '';

-- Step B: Backfill remaining from linked quote_line_items.configJson->>'fileName'
UPDATE "order_items" oi
SET "fileName" = qli."configJson"->>'fileName'
FROM "quote_line_items" qli
WHERE oi."quoteLineId" = qli.id
  AND oi."fileName" IS NULL
  AND qli."configJson"->>'fileName' IS NOT NULL
  AND TRIM(qli."configJson"->>'fileName') != '';

-- Step C: Deterministic synthetic fallback for any orphan rows
UPDATE "order_items" oi
SET "fileName" = 'part_' || SUBSTRING(oi.id::text, 1, 8) || '.stl'
WHERE oi."fileName" IS NULL;

-- ============================================================================
-- 3. TRANSITIONAL PAISE FIELDS RECONCILIATION (Category D Backfill)
-- ============================================================================
-- Sync integer paise fields with their authoritative float currency counterparts
UPDATE "orders"
SET 
    "deliveryCostPaise" = ROUND("deliveryCost" * 100)::integer,
    "subtotalPaise"     = ROUND("subtotal" * 100)::integer,
    "taxAmountPaise"    = ROUND("taxAmount" * 100)::integer,
    "totalAmountPaise"  = ROUND("totalAmount" * 100)::integer
WHERE "totalAmountPaise" IS NULL
   OR "subtotalPaise" IS NULL;

UPDATE "order_items"
SET 
    "unitPricePaise"  = ROUND("unitPrice" * 100)::integer,
    "totalPricePaise" = ROUND("totalPrice" * 100)::integer
WHERE "totalPricePaise" IS NULL;

UPDATE "quote_line_items"
SET 
    "calculatedPricePaise" = ROUND("calculatedPrice" * 100)::integer,
    "taxAmountPaise"       = ROUND("taxAmount" * 100)::integer,
    "shippingPricePaise"   = ROUND("shippingPrice" * 100)::integer
WHERE "calculatedPricePaise" IS NULL;

-- ============================================================================
-- 4. APPLY SCHEMA CONSTRAINTS
-- ============================================================================
-- Set fileName NOT NULL on order_items
ALTER TABLE "order_items" ALTER COLUMN "fileName" SET NOT NULL;

-- ============================================================================
-- 5. POST-MIGRATION VERIFICATION
-- ============================================================================
-- Assert 0 nulls remain
DO $$
DECLARE
    null_count INTEGER;
BEGIN
    SELECT COUNT(*) INTO null_count FROM "order_items" WHERE "fileName" IS NULL;
    IF null_count > 0 THEN
        RAISE EXCEPTION 'Backfill failed: % order_items still have null fileName', null_count;
    END IF;
END $$;

COMMIT;
```

---

## 4. Rollback Strategy

If rollback is required:
```sql
BEGIN;
ALTER TABLE "order_items" ALTER COLUMN "fileName" DROP NOT NULL;
COMMIT;
```
The backfilled values are valid part names and do not need to be reverted.

---

## 5. Deployment Sequence

1. **Step 1:** Run `python scripts/audit_nullability.py` against the target database (read-only) to review current null distribution and capture baseline counts.
2. **Step 2:** Deploy application code updates containing lifecycle invariant validators and PATCH rejection guards.
3. **Step 3:** Execute the SQL backfill and schema migration script above during a maintenance window.
4. **Step 4:** Run `python scripts/audit_nullability.py` again to verify 0 invalid nulls across all tables.
5. **Step 5:** Run `prisma migrate resolve --applied <migration_name>` if tracking via Prisma migrations table.
