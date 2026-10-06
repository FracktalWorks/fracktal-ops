-- #321: reclassify existing 'confirmed' orders where the data proves the
-- meaning; anything ambiguous stays 'confirmed' and displays as before.

-- The customer approved a quote staff actually sent (sentAt is only set on
-- staff-sent quotes, see 20260930120000_add_quote_line_sent_at).
UPDATE "orders" o
SET "status" = 'quote_approved'
WHERE o."status" = 'confirmed'
  AND EXISTS (
    SELECT 1 FROM "quote_line_items" q
    WHERE q."orderId" = o."id"
      AND q."status" = 'accepted'
      AND q."sentAt" IS NOT NULL
  );

-- Never checked out (checkout always sets customerId), so this can only be
-- a customer's configuration confirmation.
UPDATE "orders"
SET "status" = 'model_confirmed'
WHERE "status" = 'confirmed'
  AND "customerId" IS NULL;

ALTER TABLE "orders" ALTER COLUMN "status" SET DEFAULT 'model_confirmed';
