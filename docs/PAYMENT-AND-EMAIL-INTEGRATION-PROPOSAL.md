# Payment gateway (Pine Labs test mode) + SMTP (support@/no-reply@) — proposal

**Status:** PROPOSAL — for review before implementation. Written in response
to Pavan's request to test Pine Labs (test mode, already has an account)
ahead of committing to a live Razorpay integration, and to wire real
`support@fracktal.in` (two-way) / `no-reply@fracktal.in` (system-only)
email identities. No code changed to produce this doc.

---

## Part 1 — Payment gateway: add Pine Labs behind a real provider interface

### What exists today (verified against code, not assumed)

`apps/backend/app/services/payments.py` is a 174-line module written
directly against the `razorpay` Python SDK — `_client()` builds a
`razorpay.Client`, `create_payment_intent()` calls
`client.order.create(...)` and returns Razorpay's own response shape,
`handle_webhook()` verifies signatures via Razorpay's own
`verify_webhook_signature()` helper and branches on Razorpay's own
`payment.captured`/`payment.failed` event names. There is **no
`PaymentProvider` abstraction anywhere** — grep confirms zero hits for
any such interface. The route layer (`payments.py` routes) and the
`Payment` Prisma model, however, already are gateway-neutral:
`Payment.gateway` is a plain `String` column (not an enum locked to
Razorpay), and the webhook handler's actual business logic — look up
`Payment` by `intentId`, dedupe on `Payment.eventId`, flip status,
where-guarded idempotent `Order` update — is a pattern any gateway's
webhook can follow, just not factored out into shared code yet.

**What this means concretely**: adding Pine Labs today, the way the
codebase is structured, means writing a second `payments.py`-shaped
module from scratch with its own duplicated route/webhook/idempotency
logic — not swapping an implementation behind an existing seam. That's
avoidable, and this is exactly the right moment to avoid it, since a
second gateway is being added anyway.

### Recommendation: extract the interface now, implement Pine Labs against it

```
app/services/payments/
  __init__.py          # get_provider() -> reads PAYMENT_PROVIDER env var,
                        # returns the active provider instance
  base.py              # PaymentProvider ABC:
                        #   create_intent(order) -> IntentResult
                        #   verify_and_parse_webhook(raw_body, headers) -> WebhookEvent
  razorpay_provider.py # today's payments.py logic, moved behind the interface,
                        # unchanged behavior -- a refactor, not a rewrite
  pinelabs_provider.py # new, test-mode first
```

- `IntentResult`/`WebhookEvent` are small dataclasses covering the fields
  the ROUTE layer actually needs (`intentId`, `amount`, `currency`,
  provider-specific `clientConfig` blob the frontend widget needs
  verbatim, and for webhooks: `intentId`, `outcome: succeeded|failed`,
  `eventId` for the existing dedupe column). Everything downstream of
  that (the `Payment`/`Order` update logic in the route) stays exactly
  as it is today — it already only cares about outcome + ids, not
  gateway-specific shape.
- `PAYMENT_PROVIDER=razorpay|pinelabs` env var selects the active
  provider at startup. One active provider at a time is enough for
  now — this isn't proposing per-order gateway choice, just making the
  *next* switch (test → live, or provider A → B) a config change instead
  of a rewrite.
- Two webhook routes, not one: `/api/webhooks/payment/razorpay` and
  `/api/webhooks/payment/pinelabs` (each gateway signs its own payload
  differently and posts to its own configured URL on its own dashboard
  anyway — trying to share one URL and sniff the gateway from the
  payload is more fragile than just having two routes, each fully
  trusting only its own signature scheme).
- Frontend: `apps/frontend/src/lib/razorpay.ts` stays as-is (Razorpay's
  Checkout.js widget is genuinely gateway-specific, nothing to
  abstract there yet with only one live widget); a
  `apps/frontend/src/lib/pinelabs.ts` sibling gets written against
  whatever widget/redirect flow Pine Labs' integration actually uses.

### The one thing I can't spec without your input

Razorpay's exact request/response/webhook shapes were traced directly
from its Python SDK in this codebase — I have those cold. **I don't have
equivalent first-hand certainty on Pine Labs' current API surface**
(their online-payment product has been rebranded/restructured a few
times, and auth schemes/webhook signing differ across their product
lines — POS-terminal integration vs. hosted-checkout/online gateway are
genuinely different products with different docs). Rather than guess at
signature-verification specifics for something that moves real money —
where getting it wrong either silently accepts a forged webhook or
silently rejects real payments — I'd want your Pine Labs dashboard
access (or their integration PDF/API docs) in hand before writing
`pinelabs_provider.py`'s signature verification and intent-creation
calls specifically. Everything else above (the interface shape, the
route split, the Razorpay-side refactor) doesn't depend on that and can
start immediately if this approach looks right to you.

### Sequencing

1. Extract `PaymentProvider`, move Razorpay behind it (pure refactor,
   verified with the existing payment test suite — zero behavior change,
   safe to do before Pine Labs credentials even arrive).
2. Once you share Pine Labs API docs/dashboard access: implement
   `pinelabs_provider.py`, wire its test-mode credentials, add its
   webhook route.
3. Test the full order → intent → widget/redirect → webhook → paid loop
   against Pine Labs test mode.
4. Real Razorpay production keys land later, independently, as their own
   config change (`PAYMENT_PROVIDER=razorpay` + live keys) — already
   unblocked by step 1 regardless of how step 2/3 go.

---

## Part 2 — SMTP: `support@fracktal.in` (two-way) + `no-reply@fracktal.in` (system-only)

### What exists today

`apps/backend/app/services/email.py` is genuinely minimal: one
`send_email()` function, no SMTP configured in production at all today
(`SMTP_HOST` unset → every email just logs and never sends — confirmed
live in earlier flow-audit testing this session). Exactly **one** From
address is used across the entire codebase (`SMTP_FROM`, defaulting to
`noreply@fracktal.in`), computed once and never overridden — the
function signature has no per-call from-address parameter at all. Three
call sites total: order-confirmation (customer.py), the internal
"Send to Production" handoff (customer.py, goes to staff not customers),
and "quote is ready" (quotes.py). **There is zero inbound-email
infrastructure anywhere** — no IMAP/POP client, no inbound webhook, no
Reply-To header set anywhere. This was expected going in, worth
confirming rather than assuming.

### What "two-way" actually requires — and what it doesn't

Two separable things hide under "two-way support@ mailbox":

1. **A real, monitored mailbox** a human on your team actually reads —
   this is infrastructure at whatever hosts `fracktal.in`'s email
   (Google Workspace / Microsoft 365 / Zoho, etc.), **not** something
   built in this repo. Once `support@fracktal.in` exists as a real
   mailbox, a customer's reply lands there and a person answers from
   their normal email client — no code involved. This is genuinely the
   whole "two-way" requirement for a human-staffed support address.
2. **The app *reading* replies programmatically** (e.g. auto-updating an
   order/ticket from a customer's reply) — a real feature, but a much
   bigger one (inbound email parsing, a ticket/thread data model, none
   of which exists today), and nothing in your message asked for this.
   **Not proposing this now** — flagging the distinction so "two-way"
   doesn't silently balloon into a support-ticket system nobody asked
   for yet.

So the code-level ask is actually small: **which From/Reply-To identity
each existing email uses**, not a new subsystem.

### Recommended mapping

| Email | From today | Recommended |
|---|---|---|
| Order confirmation (customer.py) | `noreply@fracktal.in` | `support@fracktal.in` — a customer with a question about their order should be able to just hit reply. |
| Quote is ready (quotes.py) | `noreply@fracktal.in` | `support@fracktal.in` — same reasoning; this is the email most likely to get a "can you adjust X" reply. |
| Send-to-Production handoff (customer.py, internal) | `noreply@fracktal.in` | `support@fracktal.in` — internal, but if a staffer wants to reply-all "hold off," it should reach a real inbox, not a black hole. |
| Future: OTP / email verification (`docs/TEAM-TASKS.md`'s still-open item) | not built yet | `no-reply@fracktal.in` — genuinely no reply expected, worth the explicit signal. |

Small code change to support this: give `send_email()`/`send_email_async()`
an optional `from_address`/`from_name` parameter (default falls back to
today's `SMTP_FROM`, so nothing breaks if a caller omits it), and set
`Reply-To` explicitly to match From on the `support@` sends (belt-and-
suspenders — some clients honor Reply-To over From when both are
present and differ). Each of the 3 current call sites gets one extra
argument; no new files, no schema change.

### Infrastructure you'll need to set up (outside this repo, your call)

1. **Provision both mailboxes** at Fracktal's actual email host. `support@`
   needs to be a real, monitored inbox. `no-reply@` should still exist as
   a valid address (a mailbox that nobody reads is fine, but a
   non-existent address hurts deliverability/reputation and bounces).
2. **SPF/DKIM/DMARC for `fracktal.in`** — matters far more for
   `no-reply@` (transactional/verification mail is exactly what spam
   filters scrutinize hardest) but helps both. If these records don't
   already exist for the domain, this is worth doing before real OTP
   email volume starts.
3. **Pick the actual SMTP relay** — two real options, genuinely different
   tradeoffs:
   - **If Fracktal already uses Google Workspace/Microsoft 365 for
     `fracktal.in`**: use its SMTP relay directly (an app password per
     mailbox, or one relay account authorized to send as both
     addresses). Fastest — no new vendor, and this session's existing
     `SMTP_HOST`/`PORT`/`USER`/`PASSWORD` shape already fits this
     exactly. Lower daily send-volume ceiling and no bounce/complaint
     dashboard, but plenty for current order/quote volume.
   - **A dedicated transactional provider** (SendGrid, Postmark, Amazon
     SES, Resend) — better deliverability at real volume, a real
     bounce/complaint/open dashboard, but a new account/vendor
     relationship and (for most of these) an API-based send path rather
     than raw SMTP, which would mean a slightly bigger change to
     `email.py` than the from-address parameter above.
   - **Mailtrap** (already flagged in `docs/TEAM-TASKS.md`) is sandbox-only
     — it captures mail for inspection, it does not deliver to real
     inboxes. Worth keeping for local dev (so a developer's test run
     never emails a real customer) but it is **not** a production option
     for either address — flagging this since it's still sitting as an
     open TEAM-TASKS.md item and could otherwise get mistaken for the
     production answer.
4. Update `.env`/Cloud Run env vars once real credentials exist:
   `SMTP_HOST`/`PORT`/`USER`/`PASSWORD` (the authenticating account) plus
   whichever From-address env vars the code change above introduces.

### Sequencing

1. Small code change (from-address parameter) — safe to do now,
   independent of which SMTP relay you pick.
2. You provision the two mailboxes + decide the relay (Workspace vs. a
   dedicated provider) + DNS records.
3. Wire the real credentials into Cloud Run's backend env vars, verify
   one real send end-to-end (order confirmation is the natural first
   test, already wired for a PDF attachment).
4. OTP/email-verification (separate, already-tracked TEAM-TASKS.md item)
   becomes buildable once this lands, using the `no-reply@` identity.

---

## What I need from you to move either of these past the proposal stage

- **Payments**: your Pine Labs dashboard access or their integration
  docs (which product — hosted checkout vs. something POS-oriented —
  and its auth/webhook-signing scheme).
- **Email**: confirmation of which email host `fracktal.in` actually
  uses today (Workspace/365/Zoho/other), and whether you'd rather stay
  on that relay for now or move to a dedicated transactional provider.

Everything else in both sections (the payment-provider refactor, the
email from-address change) can start as soon as you say go — neither
touches functionality that isn't already fully working today.
