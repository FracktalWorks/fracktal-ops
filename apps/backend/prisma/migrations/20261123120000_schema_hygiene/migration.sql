-- #449 schema hygiene: M1 (config unique keys ignore NULL scopes),
-- M5 (one payment reference = one payment), L2 (indexes).
-- Hand-written: Prisma can't express NULLS NOT DISTINCT. The index part is
-- exactly what `prisma migrate diff` generates from schema.prisma.
-- Runs in one transaction: if any step fails, nothing is applied.

-- ── M1. Config rows: at most one per scope, NULL scopes included ─────────────
-- Remove duplicates first, keeping the row pricing uses today: config.py
-- sorts by updatedAt and the most recent row wins; for DFM rules only active
-- rows are loaded, so an active row wins over an inactive one. Nothing
-- references these two tables, so deleting a duplicate breaks no link.
DELETE FROM "process_parameters" p
USING (
  SELECT id, row_number() OVER (
           PARTITION BY "processFamily", "processId", "key"
           ORDER BY "updatedAt" DESC, id DESC) AS rn
  FROM "process_parameters"
) d
WHERE p.id = d.id AND d.rn > 1;

DELETE FROM "dfm_rules" r
USING (
  SELECT id, row_number() OVER (
           PARTITION BY "processFamily", "processId", "check", "materialId"
           ORDER BY "isActive" DESC, "updatedAt" DESC, id DESC) AS rn
  FROM "dfm_rules"
) d
WHERE r.id = d.id AND d.rn > 1;

-- Same index names Prisma uses, now NULLS NOT DISTINCT (Postgres 15+).
DROP INDEX "process_parameters_processFamily_processId_key_key";
CREATE UNIQUE INDEX "process_parameters_processFamily_processId_key_key"
  ON "process_parameters"("processFamily", "processId", "key") NULLS NOT DISTINCT;

DROP INDEX "dfm_rules_processFamily_processId_check_materialId_key";
CREATE UNIQUE INDEX "dfm_rules_processFamily_processId_check_materialId_key"
  ON "dfm_rules"("processFamily", "processId", "check", "materialId") NULLS NOT DISTINCT;

-- ── M5. One gateway intent / bank, UPI or cheque reference = one payment ─────
-- Cash has no real reference, so its intentId is scoped. New rows are written
-- as cash:<orderId>:<reference> by record_manual_payment; existing rows also
-- get their own payment id, so two old cash rows on one order with the same
-- reference can't collide here. Nothing reads a cash intentId: the order
-- page reads the reference from activity_logs.
UPDATE "payments"
SET "intentId" = 'cash:' || "orderId"::text || ':' || "intentId" || ':' || "id"::text
WHERE "gateway" = 'manual:cash' AND "intentId" NOT LIKE 'cash:%';

-- A real duplicate (the same bank/UPI/cheque reference on two payments) is
-- never deleted automatically: stop and let a person decide.
DO $$
BEGIN
  IF EXISTS (SELECT 1 FROM "payments" GROUP BY "gateway", "intentId" HAVING count(*) > 1) THEN
    RAISE EXCEPTION '#449 M5: a payment reference is recorded more than once. List them with: SELECT gateway, "intentId", array_agg("orderId") FROM payments GROUP BY 1, 2 HAVING count(*) > 1; fix them by hand, then deploy again.';
  END IF;
END $$;

CREATE UNIQUE INDEX "payments_gateway_intentId_key" ON "payments"("gateway", "intentId");

-- ── L2. Indexes for filters the app uses; drop one redundant index ───────────
-- IF [NOT] EXISTS: harmless if a database already has one of these from an
-- old `db push`, instead of failing the whole migration.
CREATE INDEX IF NOT EXISTS "orders_status_createdAt_idx" ON "orders"("status", "createdAt");
CREATE INDEX IF NOT EXISTS "quote_line_items_status_idx" ON "quote_line_items"("status");
CREATE INDEX IF NOT EXISTS "quote_line_items_createdAt_idx" ON "quote_line_items"("createdAt");
CREATE INDEX IF NOT EXISTS "projects_userId_idx" ON "projects"("userId");
CREATE INDEX IF NOT EXISTS "projects_status_idx" ON "projects"("status");
CREATE INDEX IF NOT EXISTS "slice_cache_lastAccessedAt_idx" ON "slice_cache"("lastAccessedAt");
-- Covered by uploaded_files_fileUrl_originalName_idx, which starts with fileUrl.
DROP INDEX IF EXISTS "uploaded_files_fileUrl_idx";
