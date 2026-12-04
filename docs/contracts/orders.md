# Contract — Commerce API

**Version:** 1.0 · **Producer:** Track A · **Consumer:** Track C

Projects, sessions, orders, payments. The rule that governs all of it:
**the client never asserts a price.**

> **[Annotation, `fix/architecture-beta`, 2026-07-31, corrected 2026-08-10]
> This entire file is still target state — none of `/api/session*`,
> `/api/orders`, `/api/webhooks/payment`, or `/api/quotes/*` exist under
> those exact shapes yet.** The specific claim this annotation made in
> July — that live `/confirm-order`/`checkout` accept `unitPrice`/
> `totalPrice` in the request body and persist them verbatim — **is no
> longer true, and hadn't been since P1-1/P1-3 landed 2026-08-08 (PR
> #110); this note just never got updated until a docs-vs-code audit
> caught it.** The old `CartItemPayload` (raw price fields) is now dead
> code, referenced nowhere. The real payload
> (`ConfirmOrderItemPayload` in `customer.py`) carries only
> `quoteLineId`/`quantity`/`ignoreDfm`/`overrideReason` — the server loads
> the price from the `QuoteLineItem` snapshot created by
> `/pricing/calculate`, rejects an expired or already-consumed quote line,
> and recomputes the order total itself. **Still genuinely missing**, and
> still the real gap this contract exists to close: no session/`ownerRef`
> model (guest ownership is still the `ids=` query-param stopgap), no
> idempotency key anywhere in the backend, and prices are `Float`, not
> integer paise (P0-3, unstaffed — see `docs/TEAM-TASKS.md`).

---

## 1. Identity & sessions

```http
POST /api/session          → issues a signed httpOnly anonymous session cookie
GET  /api/session/me       → { anonymousId | userId, role, claimable: bool }
POST /api/session/claim    → after register/login, rewrites anonymousId rows
POST /api/session/email-link  → mails a signed resume token (G-23)
```

Guest-first: uploading, configuring and pricing never require a login. But every
`Project`, `QuoteLine` and `Order` carries `ownerRef = { userId } | { anonymousId }`,
and **every read and write checks it.** Cross-session access returns `404`, never
`403` — a `403` confirms the resource exists.

`POST /api/session/email-link` exists because guest sessions are device-bound: a
customer who configures on a phone and checks out on a laptop otherwise loses
everything. It doubles as lead capture.

---

## 2. Projects

```http
POST   /api/projects                    → { projectId }
GET    /api/projects/:id
PATCH  /api/projects/:id
DELETE /api/projects/:id
GET    /api/projects                    → internal/admin only (list all)
POST   /api/projects/:id/items          → attach a priced QuoteLine
DELETE /api/projects/:id/items/:itemId
POST   /api/projects/:id/request-help   → the DFM/expert hand-off
```

`request-help` is the highest-intent lead in the product. It must, in one
transaction: set the project status, create the internal lead, **email the
customer an acknowledgement with the SLA**, and **page the internal team**. None
of those three notifications exist today (audit P0-5).

---

## 3. Orders — the price-integrity boundary

```http
POST /api/orders
```

```jsonc
{
  "projectId": "uuid",
  "items": [ { "quoteLineId": "uuid", "quantity": 2 } ],   // ← NO PRICE FIELDS
  "delivery": { "method": "courier",
                "address": { "line1": "…", "city": "…", "state": "KA",
                             "postalCode": "560001", "country": "India" } },
  "contact":  { "name": "…", "email": "…", "phone": "…",
                "company": "…", "gstin": "…" },
  "notes": "…",
  "idempotencyKey": "uuid"
}
```

**The server:**

1. Loads each `QuoteLine` and verifies it is owned by this session, not expired,
   not already consumed, and not `preview` / `review` / `blocked`.
2. **Recomputes every total from the persisted snapshot.** The request carries no
   money and the response's totals are the server's own.
3. Computes tax from place of supply (§4) and shipping from
   `max(actual, volumetric)` weight (G-16).
4. Marks each line consumed, creates the order, returns it.

Any inbound field that looks like a price is a `400`. This is the fix for the most
severe audit finding (P0-1), and it is worth a test that literally posts
`totalPrice: 1` and asserts rejection.

```jsonc
// 201
{ "orderId": "uuid", "orderNumber": "FW-1A2B3C", "status": "pending_payment",
  "subtotal": 259960, "shipping": 18000, "tax": 50033, "total": 327993,
  "estimatedDispatch": "2026-08-04", "payment": { "provider": "razorpay",
  "intentId": "…", "amount": 327993 } }
```

---

## 4. Tax

Not a constant (G-14). Resolved from:

- customer state vs. place of supply → **IGST** or **CGST + SGST**
- HSN code per material/process
- B2B (GSTIN supplied) vs B2C
- exports zero-rated with LUT handling
- sequential, gap-free invoice numbers per financial year

```jsonc
"tax": { "total": 50033,
         "components": [ { "type": "CGST", "rate": 9, "amount": 25016 },
                         { "type": "SGST", "rate": 9, "amount": 25017 } ],
         "placeOfSupply": "KA", "hsn": "8477" }
```

Get this reviewed by an accountant before launch.

---

## 5. Payments

```http
POST /api/orders/:id/payment-intent      → gateway intent (real, live — app/api/routes/payments.py)
POST /api/webhooks/payment/{provider}    → gateway → us; MUST be idempotent (real, live; {provider} = razorpay|pinelabs, 2026-09-08)
GET  /api/orders/:id/invoice          → GST invoice PDF
```

Webhook handling: verify the signature, dedupe on the provider's event id, and
make the state transition idempotent. A replayed webhook must not double-credit.
Handle failure, retry and abandonment explicitly — an order stuck in
`pending_payment` forever is a lost sale nobody sees.

---

## 6. Quotes (internal → customer)

```http
GET   /api/quotes                      → internal list
POST  /api/quotes                      → build from a project
PATCH /api/quotes/:id                  → edit lines; overrides need a reason
POST  /api/quotes/:id/send             → email the customer a link
POST  /api/quotes/:id/accept           → customer → creates an order
POST  /api/quotes/:id/reject           → captures a reason, routes to the team
```

### Rejecting a quote (#376, as built)

Endpoint: `PATCH /api/quotes/groups/{id}/status` with `{"status": "rejected", "reasonCode", "reason"}`
(or `/api/quotes/{id}/status` for an ungrouped line).

| Question | Answer |
|---|---|
| Who can reject | The customer who owns the quote, or staff on their behalf (recorded as "staff"). |
| Reason | Required. One of: price too high, lead time too long, requirements changed, ordered elsewhere, other. Free text is optional, except for "other" where it's required (max 1,000 characters). No reason → 400. |
| Quote state | Every line in the group → `rejected`, which is final for that quote. |
| Order state | Unchanged. A review-before-payment order stays `placed`. Staff send a revised quote (a new quote group, via Approve & Create Quote) or cancel the order. Nothing is charged in between. |
| Notifications | The team gets an email at the support address (`email_support_address` app setting) with the reason. Best-effort; it needs SMTP (#395). |
| Audit | Each line's internal notes get "Rejected by customer — <reason>: <text>". An `activity_logs` row (`quote_rejected`) keeps who, when, why, and the order/project/quote ids. The order detail returns the latest one as `quoteRejection`, shown to staff at the top of the order. |

```mermaid
stateDiagram-v2
    [*] --> draft
    draft --> sent: staff send
    sent --> viewed
    sent --> accepted: customer accepts → order paid next
    viewed --> accepted
    sent --> rejected: reason required
    viewed --> rejected: reason required
    sent --> expired
    rejected --> [*]
    note right of rejected: the order stays open;\nstaff send a new quote
```

A margin override requires a reason and is audited — who, when, from, to. That
audit trail is the highest-value input to pricing calibration you will ever get:
it is a record of exactly where the engine is systematically wrong.

---

## 7. Statuses

The order lifecycle is enforced, not advisory (#377). The single source of
truth is `VALID_ORDER_TRANSITIONS` in `apps/backend/app/services/workflow_service.py`;
`PATCH /api/customers/orders/{id}/status` (internal/admin only) refuses any
other move with a 409, and the order detail returns `allowedNextStatuses` so
the staff status menu offers only valid moves.

```mermaid
stateDiagram-v2
    [*] --> model_confirmed: customer confirms parts
    model_confirmed --> placed: checkout (review before payment)
    model_confirmed --> pending_payment: checkout (card / UPI)
    placed --> quote_approved: customer accepts the staff quote (automatic, quotes.py)
    placed --> pending_payment
    quote_approved --> pending_payment
    pending_payment --> paid: payment confirmed
    placed --> paid
    quote_approved --> paid
    paid --> confirmed
    paid --> in_production
    placed --> confirmed: once paid, for review and card/UPI orders
    placed --> in_production: once paid, for review and card/UPI orders
    model_confirmed --> paid
    quote_approved --> confirmed: once paid, for review and card/UPI orders
    confirmed --> in_production: once paid, for review and card/UPI orders
    in_production --> quality_check
    quality_check --> in_production: rework
    quality_check --> ready
    ready --> shipped
    shipped --> delivered
    delivered --> [*]
    paid --> refunded
    confirmed --> refunded
    in_production --> refunded
```

Any state before `shipped` can also move to `cancelled`; `delivered`,
`cancelled` and `refunded` are final.

**Payment before production** (#390, #535, #545): a review-before-payment
order (`orders.reviewBeforePayment`) or a card/UPI order can't move to
`confirmed` or `in_production` from `placed`, `quote_approved`,
`model_confirmed` or `confirmed` until it is paid (`orders.paidAt` is set).
Send to Production applies the same rule (`production_block_reason`), so a
paid order may go forward from any of those states without passing through
`paid`, and an order already sent is never held back. Bank transfer and pay
later orders are not held (owner decision, 2026-09-09).

Staff record money received outside the gateway with
`POST /api/customers/orders/{id}/payments/manual`, never from the status menu.
It moves the order to `paid`, except at `confirmed`, which comes after `paid`:
there it sets `paidAt` and the status stays `confirmed` (#545).

```
Quote:   draft → sent → viewed → accepted | rejected | expired   (any open → cancelled)
Project: configuring → needs_help → in_review → quoted → quote_accepted → ordered
```

Every transition that a customer cares about emits exactly one notification.

---

## 8. Cross-cutting rules

| Rule | Why |
|---|---|
| `Idempotency-Key` required on every creating POST | double-click creates two orders (G-19) |
| Money is integer paise everywhere | float currency accumulates error (G-15) |
| Cross-session access returns `404` | `403` confirms existence |
| Rate limits on upload, quote, order | slicing is expensive and uploads are unauthenticated (G-22) |
| All list endpoints paginate | no unbounded queries |
| Errors: `{ code, message, detail?, field? }` | the UI must be able to render them |
