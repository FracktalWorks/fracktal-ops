# Order/Quote Flow Audit — 2026-09-02

**Method**: live, authenticated testing directly against the deployed production
backend (`https://fracktal-backend.onrender.com` — that Render service is
now deleted; `backend` has since migrated to Cloud Run, see CLAUDE.md) —
real login as both a
customer (`pavan.siddapuram@fracktal.in`) and internal staff
(`internal-test@fracktal.in`), driving the actual API calls the frontend
makes at each step, not code-reading alone. No browser automation tool was
available, so this is API-level, not click-by-click — but that's actually
better suited to the specific questions asked (exact price breakdowns,
exact data linkage), since it shows the real JSON at every stage instead of
inferring from rendered UI.

**Test data created** (clearly named, safe to delete):
- `UploadedFile` `9a441e1b-031e-48dd-b0c3-df04c9b15edd` — `CLAUDE_INVESTIGATION_TEST_CUBE.stl` (synthetic 20mm cube)
- `Project` `3d1a3011-bee8-469d-8004-cd0fa250df86` — `CLAUDE_INVESTIGATION_TEST_PROJECT`
- `QuoteLineItem` `22f9731f-fb5b-4544-84e5-e828c86cbf65` — orphaned (see Finding 3)
- `QuoteLineItem` `f9edb086-801f-4558-8809-69edf7cec0d6` — accepted
- `Order` `31f4ddbd-b925-43db-aa2f-bbd2ea305958` (`FW-1A0612F1819`) — `pending_payment`
- `Customer` `d6592d84-56bd-4b8b-80bf-e870d0344495` (pre-existing from earlier session testing, not created by this pass)

The DB's order/quote/project tables were empty going into this (confirmed
intentional reset). One note on the test geometry: a couple of DFM/geometry
fields on the synthetic cube (`volumeMm3: -8000`) are artifacts of my
quick synthetic mesh having inconsistent triangle winding, not a real app
bug — flagged so it isn't mistaken for one.

---

## Finding 1 — "My Quotes" and "My Orders" are the same data, and neither shows the real internal-staff quote

**This is the root cause of most of the confusion described.** There are
two entirely separate, parallel "quote" concepts in this app that share
vocabulary but share almost no code:

**Pipeline A — direct customer flow**: customer configures a part →
clicks "Confirm Order" → creates an `Order` at `status=confirmed` → shows
up on the customer portal's **"My Quotes" page**
(`CustomerQuotesPage.tsx`) → customer clicks "Proceed to Checkout" → pays
→ order becomes `placed`/`pending_payment`.

**Pipeline B — staff-assisted flow** (what "internal approve and create
quote" actually refers to, and what I tested end-to-end here): customer
uploads something needing help → creates a `Project` → internal staff
reviews it in the internal portal → creates + sends a real `QuoteLineItem`
→ customer can only view it via a **direct link** (`/quote/{id}`,
`QuoteDetailPage.tsx`) → customer accepts → creates a **new, separate**
`Order` at `pending_payment`.

**The bug**: `CustomerQuotesPage.tsx` (titled "My Quotes" in the nav) does
not query `QuoteLineItem` at all — it calls
`GET /api/customers/orders/all?status_filter=confirmed`, the exact same
endpoint "My Orders" uses, just filtered to one status. Verified directly:
`GET /api/quotes/` (the only endpoint that lists real `QuoteLineItem`
rows) is hard-gated `require_role(["internal","admin"])` — a customer
calling it gets a flat 403. **There is no backend endpoint a logged-in
customer can call to list their own staff-sent quotes.** The quote I sent
in this test never appeared anywhere browsable in the customer portal —
only reachable if the customer had the direct link (from the email, which
also isn't confirmed to actually deliver — see Finding 6).

So, precisely:
- **"My Quotes" vs. "My Orders"**: no meaningful conceptual difference —
  both read `Order` rows, "My Quotes" is just pre-payment orders from the
  *old* direct-checkout flow, mislabeled. It has nothing to do with
  staff-sent quotes.
- **"Why doesn't a sent quote show up in My Quotes"**: because that page
  was never wired to the `QuoteLineItem` pipeline at all. It's not a bug
  in the sense of broken code — it's two features that happen to share a
  name, one of which was built and never connected to the other.

**Recommendation** (product decision, not a quick fix): either (a) build
a real customer-facing quote list backed by `GET /api/quotes/?customerId=X`
with proper ownership scoping (the endpoint would need a customer-safe
variant — right now it's staff-only outright), or (b) rename "My Quotes"
to something accurate ("Saved Configurations" or similar) and decide
separately whether staff-sent quotes need their own list view at all,
given today a customer reaches theirs via a direct link/email.

---

## Finding 2 — A customer's Project is never linked to their own account

`POST /api/projects/` (`create_project`, `projects.py:117`) takes **no
`current_user` dependency at all** — confirmed by reading the route
signature and by testing live: I called it fully authenticated as the
customer, and the created `Project` came back with `"userId": null`. It
trusts only the client-supplied `customerEmail` string, never checks who's
actually logged in.

This means the `Project` (and therefore the whole staff-assisted quote
pipeline that starts from it) has no reliable link back to the customer's
account — consistent with, and compounding, the already-tracked
Customer/User identity gap (`docs/TEAM-TASKS.md`'s OPEN DECISION section).
Even if Finding 1's "My Quotes" page were fixed to query real quotes, a
`userId`-based lookup would still miss any project-based quote, since the
project itself was never tied to the account.

**Contrast**: `Order.userId` *is* set correctly — confirmed live, the
`Order` created when the customer accepted the quote correctly carries
`"userId": "a115d4ee-..."`, matching the logged-in customer
(`quotes.py`'s accept-path already does this right, per `user_id =
current_user.get("id") if user_role == "customer"`). The gap is
specifically at `Project` creation, not orders.

**Fix scope**: add `current_user: Optional[dict] = Depends(get_current_user_optional)`
to `create_project` and set `userId` when the caller is a logged-in
customer — small, targeted, same pattern already used correctly elsewhere
in this codebase.

---

## Finding 3 — Confirmed live: every `/pricing/calculate` call creates a new, orphaned `QuoteLineItem`

Already documented as an open item ("disconnected quote lines" /
`ProjectItem` gap), but this test reproduces it with real, concrete
evidence instead of just the theoretical description:

1. Called `/pricing/calculate` as the **customer** for the test cube →
   got `quoteLineId: 22f9731f-fb5b-4544-84e5-e828c86cbf65`. Took 14.3s
   (cold Cloud Run start).
2. Called `/pricing/calculate` again as **internal staff**, identical
   file, identical config (simulating what `InternalQuoteBuilder.tsx`
   does unconditionally when staff opens a project) → got a **brand-new**
   `quoteLineId: f9edb086-801f-4558-8809-69edf7cec0d6`. Took another
   13.4s.

The first `QuoteLineItem` (`22f9731f...`) is now permanently orphaned —
nothing ever references it again, it just sits in the table. **~28
seconds of duplicate compute for opening one part twice**, and a second
real DB row for what should conceptually be one quote. This is the
literal answer to "why do we need to run reanalyse after approve and
create quote" — because nothing links the internal quote-builder's view
of a project back to any pricing the customer already got; every open
re-derives from scratch.

At real production scale (a project with 5 parts, opened and re-opened a
few times during review) this compounds directly — matching the
already-tracked estimate of 5-16s/part on cold Cloud Run.

**Fix**: already scoped in `docs/TEAM-TASKS.md` — extend `ProjectItem`
with the same `slicerJson`/`configJson`/`dfmAnalysisJson` snapshot fields
`QuoteLineItem` has, populate them at project-creation time, give the
project-loading path the same "reuse if present" short-circuit the
`?orderId=X` path already has. Not started.

**Addendum, 2026-09-02 (later) — this is worse than "internal re-open
duplicates it," it's unconditional on every call from anyone.** Reported
independently by Pavan as two symptoms: a "duplicate/invalid order" shows
up at the internal portal before the customer ever places a real order,
and the model/price visibly "wipes and re-figures" every time
Recalculate is clicked. Traced to the same root cause, confirmed in code
(`pricing.py:816`): `db.quotelineitem.create(...)` is unconditional —
there is no dedup, no update-in-place, and no supersede/expire-previous
logic anywhere in `/pricing/calculate`, for ANY caller. Specifically:
- The customer's **own** session already does this to itself:
  `InlinePartCard.tsx`'s orientation-apply effect
  (`InlinePartCard.tsx:355-360`) auto-fires a real `handleCalculate()`
  every time `appliedOrientation` changes, and Mode A can auto-apply a
  DFM-recommended orientation once on its own
  (`InlinePartCard.tsx:320-339`) — so a single customer can rack up
  several orphaned draft `QuoteLineItem` rows for the same physical part
  before checkout, with no click-driven intent behind some of them at
  all.
- Each of those calls also synchronously clears `calcResult`/
  `slicerResult` (`InlinePartCard.tsx:803-804`) at the *start* of
  `handleCalculate`, before the new (also-duplicate) row's response
  comes back — this is the literal "wipes, then goes off figuring it
  out" on every single recalculation, not an infinite loop in the strict
  sense, but a real, repeated full-price-flash on every click.
- Every row is `status: "draft"` with a 30-day `expiresAt` and nothing
  ever marks a superseded row as such — any internal-facing list that
  surfaces `QuoteLineItem` rows without filtering to "most recent per
  part/session" will show one entry per recalculation, which reads as
  duplicate/invalid orders to staff.

This sharpens Finding 3's fix: it isn't only about giving `ProjectItem` a
reuse-if-present snapshot for internal re-opens — the customer-facing
`/pricing/calculate` call itself needs either (a) a short real debounce +
"did the config actually change since the last calculation for this
part" check client-side, so an auto-triggered recalculation with
unchanged inputs doesn't re-hit the server at all, or (b) server-side
upsert-by-(customerId/sessionId + geometryHash + configJson) semantics
that update the existing draft row instead of inserting a new one, or
both. Not fixed — documented for prioritization, same as the rest of
this audit.

---

## Finding 4 — The price breakdown genuinely does change between quote and order, in two specific, precise ways

Captured the exact numbers at each stage for the same real part:

| Stage | Subtotal | Tax | Shipping/Delivery | Total |
|---|---|---|---|---|
| Quote (`QuoteLineItem`, staff-sent) | ₹250.64 | **₹0.00** | ₹40.00 (shown) | — |
| Order (after customer accepts) | ₹250.64 | **₹45.12** | **₹0.00** (delivery) | ₹295.76 |

Two separate, precise causes, not one vague "pricing is different":

**4a. GST (18%) is completely absent from the quote, appears for the
first time at Order creation.** The `QuoteLineItem` the customer reviews
and accepts shows `taxAmount: 0.0` — no tax line, nothing. The `Order`
created immediately after acceptance applies `GST_RATE` (18%) to the same
subtotal, producing `taxAmount: 45.12` — **a ₹45.12 (18%) jump the
customer never saw before clicking Accept.** This isn't a calculation
bug — the arithmetic is internally consistent (250.64 × 1.18 = 295.76 ✓)
— it's a transparency gap: tax should be shown on the quote, not
introduced silently after commitment.

**4b. The quote's shown "shipping" figure is never actually charged.**
The `QuoteLineItem` shows `shippingPrice: 40.0` — a real number the
customer sees. But the accept-a-quote path
(`create_order_from_quote_lines`, called from `quotes.py`'s accept
transition) hardcodes `delivery_method: str = "pickup"` as its default
with no customer input at accept time — so the resulting `Order` gets
`deliveryCost: 0.0` (pickup is free), completely independent of the ₹40
figure just shown. The customer is never asked to choose a delivery
method when accepting a quote; the ₹40 on the quote is effectively
decorative.

**Separately, deliberately not a bug**: `margin_price`/`marginPercent`
are redacted to `null` for customer callers by design
(`pricing.py:836-842`, "don't reveal margin vs. the price we're
charging"). Confirmed the underlying math is exactly a 25% margin
(₹200.51 line-item sum × 1.25 = ₹250.64) — correct and intentional, but
it means a customer looking at Material + Machine + Support + Finishing
will find those don't sum to the total shown, with zero explanation
anywhere. Legitimate business reason, but it's a real contributor to "the
numbers don't add up" the way Finding 4a is.

**Recommendation**: (a) compute and show real GST on the quote itself,
before the customer commits — not just on the resulting order; (b) either
ask for a real delivery-method choice at accept time, or drop the
`shippingPrice` field from the quote view entirely if it's never going to
be the number actually charged, since showing it today is actively
misleading.

---

## Finding 5 — "Quote ID splitting" in the internal orders view, explained

Confirmed via the real `Order` object: each `OrderItem` carries its own
`quoteLineId` (`orderItem.quoteLineId → f9edb086-...` in this test), and
the `Order` also has a `quoteLineItems` relation listing the full
`QuoteLineItem` rows behind it. This is architecturally reasonable on its
own — production needs to trace each physical part back to the exact
priced/DFM'd configuration it came from.

The actual UX problem is Finding 3 compounding this: because every
recalculation spawns a *new* `QuoteLineItem`, a multi-part order where
staff recalculated a part once or twice before final send can end up
referencing several distinct Quote IDs for what a human would think of as
"one order, one review pass" — reading as fragmented/split in the internal
UI even though it's one order. Fixing Finding 3 (stop the redundant
recalculation) directly reduces how often this fragmentation actually
occurs; it doesn't need a separate fix on its own.

---

## Finding 6 — Email notification status unconfirmed

`POST /api/quotes/{id}/send` returned `"emailSent": true,
"recipientEmail": "pavan.siddapuram@fracktal.in"` in this test. Per
earlier session findings, no SMTP provider was configured in production
(`docs/TEAM-TASKS.md`'s Mailtrap item, still open, still unconfirmed done).
**`emailSent: true` may only mean "an attempt was made," not "an email
was actually delivered"** — I don't have inbox access to confirm either
way. This needs verifying directly (check `send_email_async`'s actual
behavior when no SMTP creds are set — does it silently log-and-return-true,
or does it genuinely fail?) before trusting this field. Flagged, not yet
resolved — ties directly into the user's own next request ("after this,
will fix the mail notification").

---

## Summary — direct answers to what was asked

- **"Where do customer-placed orders go, how does internal handle them"**
  — two separate pipelines exist (direct-checkout `Order`s at `confirmed`,
  and staff-assisted `Project`→`QuoteLineItem`→`Order`). Internal
  currently only has real tooling for the second one.
- **"Why re-analyse after approve and create quote"** — Finding 3, live-
  reproduced: nothing links a re-opened project back to any prior pricing,
  so every open re-derives from scratch. Already scoped, not yet fixed.
- **"Sent quote not going to My Quotes"** — Finding 1: "My Quotes" was
  never wired to the real quote pipeline at all; it's a different feature
  with an overlapping name.
- **"Difference between My Orders and My Quotes"** — Finding 1: none,
  structurally — same data, different status filter.
- **"Orders splitting with an assigned Quote ID"** — Finding 5: real and
  expected per-part traceability, made worse by Finding 3's duplicate
  QuoteLineItem creation.
- **"Price breakdown differs between customer time and internal/order
  time"** — Finding 4, precisely quantified: GST (18%) appears only at
  Order creation, and the quote's shown shipping figure is discarded in
  favor of a hardcoded pickup default.
- **Payment**: confirmed not yet live (matches the already-tracked
  missing Razorpay keys finding) — treating as manual for now, per your
  instruction.

**Nothing in this document was silently fixed** — these are all real,
reproduced findings awaiting your prioritization call, consistent with
how the rest of this session's audits have worked.
