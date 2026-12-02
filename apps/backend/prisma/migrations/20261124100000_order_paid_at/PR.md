Part of #449 (H2). **Stacked on #499**: merge #499 first; this PR's base is its branch. Code and schema only; **a person adds the migration file** (`prisma/migrations/` is human-only for agents).

## The problem
"Paid" was read from `orders.status`, which says `paid` only until the order moves on (Confirmed, In Production…). So:
- the production handoff email printed `Payment status: CONFIRMED` for an order paid by bank transfer, and asked the factory to confirm a payment staff had already recorded;
- the gate needed an extra query (`has_succeeded_payment`) on every order page and send, to work around the status.

## What changes
- **`orders.paidAt`**, written in the same transaction as the succeeded payment:
  - gateway webhook: the payment update and the order update are now one transaction. Before, a failure between them left the event claimed (a redelivery stops at the `eventId` check) and the order never marked paid;
  - Record payment (bank transfer / UPI / cheque / cash).
- `production_gate.is_paid(order)`: `paidAt` set, or status `paid`. Used by the gate, the order page's `productionBlockedReason` and the handoff email (`Payment status: PAID on 20 Oct 2026` / `NOT PAID`).
- Staff order page: a gateway-paid order shows "Paid online · <date>" (recorded payments still show method, reference, amount, who).
- Frontend retry-payment check treats `paidAt` as paid.

**Not changed: who may go to production.** Unpaid bank transfer / Pay Later orders still pass with the flagged note. That is #479, an open decision.

**Why it can't be faked:** the status menu has not offered "paid" since 2026-10-23 (`workflow_service.py:106`); only the webhook and Record payment set it, and both now write `paidAt`.

## Migration (a person adds it)
Copy `20261124100000_order_paid_at` (prepared outside the repo) into `apps/backend/prisma/migrations/`:
```sql
ALTER TABLE "orders" ADD COLUMN "paidAt" TIMESTAMP(3);
-- backfill from payments that already succeeded
UPDATE "orders" o SET "paidAt" = p."firstPaidAt"
FROM (SELECT "orderId", min("updatedAt") AS "firstPaidAt" FROM "payments"
      WHERE "status" = 'succeeded' GROUP BY "orderId") p
WHERE o."id" = p."orderId" AND o."paidAt" IS NULL;
```
- The `ALTER` is exactly what Prisma's schema diff generates from #499's schema to this one.
- The backfill means an order already paid and moved on stays paid, same as `main` today. Not run against a database here (Docker is off); the deploy applies it to staging first.

## Tests
- Backend suite as CI runs it: **866 passed, 37 skipped** (the skipped ones need a local database), no `.env` present.
- The new tests fail against the old code (checked by restoring it): the webhook writing `paidAt` once, the handoff email for a paid-then-moved-on order, a paid review order moved on from Paid can still be sent.
- `npx tsc -b` clean; `orderPayment.test.ts` 7/7.

## Merge
Adds a migration, so a person merges it, after #499.

🤖 Generated with [Claude Code](https://claude.com/claude-code)
