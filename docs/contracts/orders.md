# Contract — Commerce API

**Version:** 1.0 · **Producer:** Track A · **Consumer:** Track C

Projects, sessions, orders, payments. The rule that governs all of it:
**the client never asserts a price.**

> **[Annotation, `fix/architecture-beta`, 2026-07-31] This entire file is
> target state — none of `/api/session*`, `/api/orders`, `/api/webhooks/
> payment`, or `/api/quotes/*` exist yet.** Worth being blunt about how far
> live code is from "the client never asserts a price": today's real
> commerce routes (`apps/backend/app/api/routes/customer.py`'s
> `/confirm-order` and `/checkout`) accept `unitPrice`/`totalPrice` directly
> in the request body and persist them verbatim — there is no session/
> `ownerRef` model, no idempotency key anywhere in the backend, and prices
> are `Float`, not integer paise. This isn't a partially-built version of
> this contract, it's the exact P0-1 hole this contract exists to close,
> still fully open.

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
POST /api/orders/:id/payment-intent   → gateway intent
POST /api/webhooks/payment            → gateway → us; MUST be idempotent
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

A margin override requires a reason and is audited — who, when, from, to. That
audit trail is the highest-value input to pricing calibration you will ever get:
it is a record of exactly where the engine is systematically wrong.

---

## 7. Statuses

```
Order:   pending_payment → paid → in_production → quality_check
                         → ready → shipped → delivered
                         ↘ cancelled   ↘ refunded
Quote:   draft → sent → accepted | rejected | expired
Project: configuring → needs_help → in_review → quoted → ordered
```

Every transition that a customer cares about emits exactly one notification.
`PATCH /api/orders/:id/status` is internal/admin only.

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
