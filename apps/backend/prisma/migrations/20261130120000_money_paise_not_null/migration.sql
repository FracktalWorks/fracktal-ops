-- #449 M2: every price's paise is filled in, and the required ones can't be empty.
-- Deploy only after PR #513 is live: from then on every writer saves the
-- paise with the rupees (app/services/money.with_paise).
--
-- Order of steps: check first, write nothing until the check passes.

-- 1. Correct the orders old code saved with delivery in rupees but not in
--    paise (found 2026-12-23: deliveryCost 40, deliveryCostPaise 0, and one
--    rupee total that included the 40 while the paise total didn't), then
--    stop if any stored paise value still disagrees with its rupees by more
--    than one paisa.
--    The correction only touches an order whose rupee figures add up
--    (subtotal + tax + delivery = total, within a paisa): its paise follow
--    its rupees, i.e. what the customer was shown. Never a paid order whose
--    paise total would change (that is what was charged). Anything else is a
--    person's call: the check below stops and names it.
--    One DO block: if the check stops, the corrections are rolled back too.
DO $$
DECLARE
    pair record;
    n bigint;
    bad text := '';
    fix record;
BEGIN
    FOR fix IN
        SELECT o.id, o."orderNumber",
               o."deliveryCostPaise" AS delivery_was, round(o."deliveryCost"::numeric * 100)::int AS delivery_now,
               o."totalAmountPaise"  AS total_was,    round(o."totalAmount"::numeric  * 100)::int AS total_now
        FROM orders o
        WHERE (abs(o."deliveryCostPaise" - round(o."deliveryCost"::numeric * 100)) > 1
            OR abs(o."totalAmountPaise"  - round(o."totalAmount"::numeric  * 100)) > 1)
          AND abs(o."subtotalPaise"  - round(o.subtotal::numeric * 100)) <= 1
          AND abs(o."taxAmountPaise" - round(o."taxAmount"::numeric * 100)) <= 1
          AND abs(round((o.subtotal + o."taxAmount" + o."deliveryCost")::numeric * 100)
                  - round(o."totalAmount"::numeric * 100)) <= 1
          AND NOT (
                (o."paidAt" IS NOT NULL OR EXISTS (
                    SELECT 1 FROM payments p WHERE p."orderId" = o.id AND p.status = 'succeeded'))
                AND abs(o."totalAmountPaise" - round(o."totalAmount"::numeric * 100)) > 1)
    LOOP
        UPDATE orders SET "deliveryCostPaise" = fix.delivery_now, "totalAmountPaise" = fix.total_now
        WHERE id = fix.id;
        RAISE NOTICE 'Order % (%): delivery paise % -> %, total paise % -> %',
            fix."orderNumber", fix.id, fix.delivery_was, fix.delivery_now, fix.total_was, fix.total_now;
    END LOOP;

    FOR pair IN SELECT * FROM (VALUES
        ('orders', 'deliveryCost'), ('orders', 'subtotal'), ('orders', 'taxAmount'), ('orders', 'totalAmount'),
        ('order_items', 'unitPrice'), ('order_items', 'totalPrice'),
        ('quote_line_items', 'calculatedPrice'), ('quote_line_items', 'taxAmount'), ('quote_line_items', 'shippingPrice'),
        ('quote_line_items', 'materialCost'), ('quote_line_items', 'machineTimeCost'),
        ('quote_line_items', 'supportCost'), ('quote_line_items', 'laborCost'),
        ('projects', 'totalPrice'), ('project_items', 'unitPrice'), ('project_items', 'totalPrice')
    ) AS t(tbl, col)
    LOOP
        EXECUTE format(
            'SELECT count(*) FROM %I WHERE abs(%I - round(%I::numeric * 100)) > 1',
            pair.tbl, pair.col || 'Paise', pair.col
        ) INTO n;
        IF n > 0 THEN
            bad := bad || format('%s.%s: %s rows; ', pair.tbl, pair.col, n);
        END IF;
    END LOOP;
    IF bad <> '' THEN
        RAISE EXCEPTION 'Paise and rupees disagree by more than one paisa (#449 M2): %', bad
            USING HINT = 'List them with SELECT id, "<col>", "<col>Paise" FROM <table> WHERE abs("<col>Paise" - round("<col>"::numeric * 100)) > 1; fix each row, then deploy again.';
    END IF;
END $$;

-- 2. Fill in: an empty paise from its rupees, an empty rupee value from its
--    paise, and a one-paisa float artefact (e.g. 1471.8899999999999) aligned
--    to the paise, which is the amount that was charged.
DO $$
DECLARE
    pair record;
BEGIN
    FOR pair IN SELECT * FROM (VALUES
        ('orders', 'deliveryCost'), ('orders', 'subtotal'), ('orders', 'taxAmount'), ('orders', 'totalAmount'),
        ('order_items', 'unitPrice'), ('order_items', 'totalPrice'),
        ('quote_line_items', 'calculatedPrice'), ('quote_line_items', 'taxAmount'), ('quote_line_items', 'shippingPrice'),
        ('quote_line_items', 'materialCost'), ('quote_line_items', 'machineTimeCost'),
        ('quote_line_items', 'supportCost'), ('quote_line_items', 'laborCost'),
        ('projects', 'totalPrice'), ('project_items', 'unitPrice'), ('project_items', 'totalPrice')
    ) AS t(tbl, col)
    LOOP
        EXECUTE format(
            'UPDATE %I SET %I = round(%I::numeric * 100) WHERE %I IS NULL AND %I IS NOT NULL',
            pair.tbl, pair.col || 'Paise', pair.col, pair.col || 'Paise', pair.col
        );
        EXECUTE format(
            'UPDATE %I SET %I = %I / 100.0 WHERE %I IS NULL AND %I IS NOT NULL',
            pair.tbl, pair.col, pair.col || 'Paise', pair.col, pair.col || 'Paise'
        );
        EXECUTE format(
            'UPDATE %I SET %I = %I / 100.0 WHERE abs(%I - round(%I::numeric * 100)) = 1',
            pair.tbl, pair.col, pair.col || 'Paise', pair.col || 'Paise', pair.col
        );
    END LOOP;
END $$;

-- 3. Required where the rupee column is required. The quote line defaults
--    mirror the rupee ones (taxAmount 0, shippingPrice 150), so a writer that
--    leaves both out still gets a matching pair.
ALTER TABLE "orders" ALTER COLUMN "deliveryCostPaise" SET NOT NULL,
ALTER COLUMN "subtotalPaise" SET NOT NULL,
ALTER COLUMN "taxAmountPaise" SET NOT NULL,
ALTER COLUMN "totalAmountPaise" SET NOT NULL;

ALTER TABLE "order_items" ALTER COLUMN "unitPricePaise" SET NOT NULL,
ALTER COLUMN "totalPricePaise" SET NOT NULL;

ALTER TABLE "quote_line_items" ALTER COLUMN "calculatedPricePaise" SET NOT NULL,
ALTER COLUMN "taxAmountPaise" SET NOT NULL,
ALTER COLUMN "taxAmountPaise" SET DEFAULT 0,
ALTER COLUMN "shippingPricePaise" SET NOT NULL,
ALTER COLUMN "shippingPricePaise" SET DEFAULT 15000;
