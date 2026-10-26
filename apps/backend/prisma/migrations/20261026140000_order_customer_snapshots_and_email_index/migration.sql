-- Issue #448: Immutable order customer snapshots and safe guest checkout
-- 1. Add immutable customer and delivery snapshot columns to orders
ALTER TABLE "orders" ADD COLUMN "billingName" TEXT;
ALTER TABLE "orders" ADD COLUMN "billingCompany" TEXT;
ALTER TABLE "orders" ADD COLUMN "contactEmail" TEXT;
ALTER TABLE "orders" ADD COLUMN "contactPhone" TEXT;
ALTER TABLE "orders" ADD COLUMN "deliveryLine1" TEXT;
ALTER TABLE "orders" ADD COLUMN "deliveryLine2" TEXT;
ALTER TABLE "orders" ADD COLUMN "deliveryCity" TEXT;
ALTER TABLE "orders" ADD COLUMN "deliveryState" TEXT;
ALTER TABLE "orders" ADD COLUMN "deliveryPincode" TEXT;
ALTER TABLE "orders" ADD COLUMN "deliveryCountry" TEXT;

-- 2. Best-effort backfill for historical orders from currently linked customer records.
-- NOTE: Newly created orders snapshot checkout inputs at time of creation.
-- This backfill is best-effort for historical rows and cannot reconstruct original
-- checkout inputs if customer profile was subsequently modified.
UPDATE "orders" o
SET
    "billingName"     = COALESCE(o."billingName", c."name"),
    "billingCompany"  = COALESCE(o."billingCompany", c."company"),
    "contactEmail"    = COALESCE(o."contactEmail", lower(trim(c."email"))),
    "contactPhone"    = COALESCE(o."contactPhone", c."phone"),
    "deliveryLine1"   = COALESCE(o."deliveryLine1", c."address"),
    "deliveryCity"    = COALESCE(o."deliveryCity", c."city"),
    "deliveryState"   = COALESCE(o."deliveryState", c."state"),
    "deliveryPincode" = COALESCE(o."deliveryPincode", c."pincode")
FROM "customers" c
WHERE o."customerId" = c."id"
  AND (
    o."billingName" IS NULL OR
    o."contactEmail" IS NULL OR
    o."deliveryLine1" IS NULL
  );

-- 3. Case-insensitive customer email uniqueness guard.
-- Fail with an actionable error message if case-insensitive duplicate customer records exist,
-- directing human DBA to resolve them manually via scripts/report_duplicate_customer_emails.py.
DO $$
DECLARE
    dup_count INTEGER;
    dup_list TEXT;
BEGIN
    SELECT COUNT(*), string_agg(dup_info, E'\n')
    INTO dup_count, dup_list
    FROM (
        SELECT lower(trim(email)) || ' (variants: ' || string_agg(email, ', ') || ', count: ' || count(*) || ')' AS dup_info
        FROM "customers"
        GROUP BY lower(trim(email))
        HAVING count(*) > 1
        LIMIT 10
    ) sub;

    IF dup_count > 0 THEN
        RAISE EXCEPTION 'Cannot create unique index on LOWER(email): % duplicate normalized customer email groups exist. Please inspect and resolve duplicates manually using apps/backend/scripts/report_duplicate_customer_emails.py before reapplying this migration. Sample duplicates:%', dup_count, E'\n' || dup_list;
    END IF;
END $$;

-- 4. Create case-insensitive unique expression index on LOWER(email)
CREATE UNIQUE INDEX "customers_email_lower_idx" ON "customers" (LOWER("email"));
