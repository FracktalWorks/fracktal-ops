-- #449 M2: every price's paise is filled in, and the required ones can't be empty.
-- Deploy only after PR #513 is live: from then on every writer saves the
-- paise with the rupees (app/services/money.with_paise).
--
-- Order of steps: check first, write nothing until the check passes.

-- 1. Stop if a stored paise value disagrees with its rupees by more than one
--    paisa. Which one is right (the paise is what the card gateway charged,
--    the rupees are what screens showed) is a person's call, not this file's.
DO $$
DECLARE
    pair record;
    n bigint;
    bad text := '';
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
