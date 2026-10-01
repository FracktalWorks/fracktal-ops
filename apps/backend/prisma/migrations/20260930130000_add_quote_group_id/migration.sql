-- #298: one staff quote = every line created by one POST /api/quotes/, so a
-- multi-file order is quoted, sent, accepted and paid as ONE quote.
ALTER TABLE "quote_line_items" ADD COLUMN "quoteGroupId" UUID;

CREATE INDEX "quote_line_items_quoteGroupId_idx" ON "quote_line_items"("quoteGroupId");

-- Every existing line becomes a one-line group addressed by its own id, so a
-- quote sent before this release still opens and can still be accepted
-- through the group endpoints (the customer quote page only uses those).
UPDATE "quote_line_items" SET "quoteGroupId" = "id" WHERE "quoteGroupId" IS NULL;
