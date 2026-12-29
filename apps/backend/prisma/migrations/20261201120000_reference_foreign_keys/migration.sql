-- #449 M4: foreign keys for reference columns that had none.
--
-- Postgres refuses a foreign key while any row points at a missing parent, so
-- step 1 clears those first. Clearing is what ON DELETE SET NULL would have done
-- if the key had existed when the parent was deleted. Each step reports how many
-- rows it changed. activity_logs keeps the old id in "details" so the audit
-- trail still says which order or quote line the entry was about.
--
-- Left without a key on purpose (see schema.prisma): quote_line_items.statusActorId
-- (customers set it too; fixed with the staff/customer split, #396),
-- quote_line_items.quoteGroupId (no group table yet), project_items.fileId (a
-- browser id, not an uploaded_files id), order_items.infillOptionId /
-- precisionOptionId (never written; dropped in the prune).

-- 1. Clear dangling ids.
DO $$
DECLARE n integer;
BEGIN
  UPDATE "dfm_rules" r SET "surchargeId" = NULL
  WHERE r."surchargeId" IS NOT NULL
    AND NOT EXISTS (SELECT 1 FROM "post_processing_charges" c WHERE c."id" = r."surchargeId");
  GET DIAGNOSTICS n = ROW_COUNT; RAISE NOTICE 'dfm_rules.surchargeId cleared: %', n;

  UPDATE "order_items" i SET "actualsCapturedBy" = NULL
  WHERE i."actualsCapturedBy" IS NOT NULL
    AND NOT EXISTS (SELECT 1 FROM "users" u WHERE u."id" = i."actualsCapturedBy");
  GET DIAGNOSTICS n = ROW_COUNT; RAISE NOTICE 'order_items.actualsCapturedBy cleared: %', n;

  UPDATE "quote_line_items" q SET "sentById" = NULL
  WHERE q."sentById" IS NOT NULL
    AND NOT EXISTS (SELECT 1 FROM "users" u WHERE u."id" = q."sentById");
  GET DIAGNOSTICS n = ROW_COUNT; RAISE NOTICE 'quote_line_items.sentById cleared: %', n;

  UPDATE "project_items" p SET "quoteLineId" = NULL
  WHERE p."quoteLineId" IS NOT NULL
    AND NOT EXISTS (SELECT 1 FROM "quote_line_items" q WHERE q."id" = p."quoteLineId");
  GET DIAGNOSTICS n = ROW_COUNT; RAISE NOTICE 'project_items.quoteLineId cleared: %', n;

  UPDATE "activity_logs" a
  SET "details" = COALESCE(a."details", '{}'::jsonb) || jsonb_build_object('removedOrderId', a."orderId"::text),
      "orderId" = NULL
  WHERE a."orderId" IS NOT NULL
    AND NOT EXISTS (SELECT 1 FROM "orders" o WHERE o."id" = a."orderId");
  GET DIAGNOSTICS n = ROW_COUNT; RAISE NOTICE 'activity_logs.orderId cleared: %', n;

  UPDATE "activity_logs" a
  SET "details" = COALESCE(a."details", '{}'::jsonb) || jsonb_build_object('removedQuoteLineId', a."quoteLineId"::text),
      "quoteLineId" = NULL
  WHERE a."quoteLineId" IS NOT NULL
    AND NOT EXISTS (SELECT 1 FROM "quote_line_items" q WHERE q."id" = a."quoteLineId");
  GET DIAGNOSTICS n = ROW_COUNT; RAISE NOTICE 'activity_logs.quoteLineId cleared: %', n;
END $$;

-- 2. The keys (exactly what `prisma migrate diff` generates for the schema change).
-- AddForeignKey
ALTER TABLE "dfm_rules" ADD CONSTRAINT "dfm_rules_surchargeId_fkey" FOREIGN KEY ("surchargeId") REFERENCES "post_processing_charges"("id") ON DELETE RESTRICT ON UPDATE CASCADE;

-- AddForeignKey
ALTER TABLE "order_items" ADD CONSTRAINT "order_items_actualsCapturedBy_fkey" FOREIGN KEY ("actualsCapturedBy") REFERENCES "users"("id") ON DELETE SET NULL ON UPDATE CASCADE;

-- AddForeignKey
ALTER TABLE "quote_line_items" ADD CONSTRAINT "quote_line_items_sentById_fkey" FOREIGN KEY ("sentById") REFERENCES "users"("id") ON DELETE SET NULL ON UPDATE CASCADE;

-- AddForeignKey
ALTER TABLE "project_items" ADD CONSTRAINT "project_items_quoteLineId_fkey" FOREIGN KEY ("quoteLineId") REFERENCES "quote_line_items"("id") ON DELETE SET NULL ON UPDATE CASCADE;

-- AddForeignKey
ALTER TABLE "activity_logs" ADD CONSTRAINT "activity_logs_orderId_fkey" FOREIGN KEY ("orderId") REFERENCES "orders"("id") ON DELETE SET NULL ON UPDATE CASCADE;

-- AddForeignKey
ALTER TABLE "activity_logs" ADD CONSTRAINT "activity_logs_quoteLineId_fkey" FOREIGN KEY ("quoteLineId") REFERENCES "quote_line_items"("id") ON DELETE SET NULL ON UPDATE CASCADE;
