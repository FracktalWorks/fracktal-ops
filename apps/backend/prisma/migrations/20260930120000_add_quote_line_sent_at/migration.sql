-- #297: record when (and by whom) staff sent a quote line to the customer.
-- My Quotes lists only lines with "sentAt" set; status alone can't tell a
-- staff quote from a customer's own self-checkout line, because placing an
-- order marks every consumed line "accepted" either way.
ALTER TABLE "quote_line_items" ADD COLUMN "sentAt" TIMESTAMP(3),
ADD COLUMN "sentById" UUID;

CREATE INDEX "quote_line_items_sentAt_idx" ON "quote_line_items"("sentAt");

-- Backfill, so quotes staff already sent don't vanish from My Quotes.
-- A line was staff-built when it has no "configJson" and no "geometryHash":
-- the customer's own Calculate (routes/pricing.py) always writes both, and no
-- staff path (routes/quotes.py) writes either. A staff-built line that ever
-- reached sent/accepted/rejected was sent (POST /quotes/{id}/send is the only
-- way out of draft for it). statusActorId is NOT the signal: once the customer
-- accepts, it holds the customer's id. sentById is kept only when the recorded
-- actor really is staff.
UPDATE "quote_line_items" q
SET "sentAt"   = COALESCE(q."statusUpdatedAt", q."createdAt"),
    "sentById" = CASE
        WHEN EXISTS (
            SELECT 1 FROM "users" u
            WHERE u.id = q."statusActorId" AND u.role IN ('internal', 'admin')
        ) THEN q."statusActorId"
        ELSE NULL
    END
WHERE q.status IN ('sent', 'accepted', 'rejected')
  AND q."configJson" IS NULL
  AND q."geometryHash" IS NULL
  AND q."sentAt" IS NULL;
