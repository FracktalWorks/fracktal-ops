# Fracktal OPS — Team Task Breakdown

**Status:** pending-only tactical board, restructured 2026-08-10. Wave 1
(the launch gate) is fully merged — P1-1/P1-3 (PR #110), Reeban's slicer
integration (PR #123), P1-6 (PR #117), P1-7/P1-8 (PR #109/#107) — and the
pre-handoff live-flow testing pass that followed (CRIT-8 through CRIT-12,
admin bootstrap, auto machine-selection visibility) is also closed. **All
of that history now lives in `docs/PROGRESS.md`, not here** — this file
only lists what's still open, each with a named owner. If you're looking
for what already shipped, or why a decision was made, go there.

**Rule for every task:** done = subtasks checked + tests green (`unittest`
/ `tsc`) + verified live on the running stack + PR reviewed by one
teammate.

**Team**: Pavan, Sandhanam (@SandhanamK), Reeban
(@ReebanAustrive), Aniket (@aniketmukherjee-jpg), Naveen
(@Naveenthesparrow). Every item below has one of these five names next to
it — if you don't see your name anywhere, you have nothing currently
assigned; check with Pavan rather than picking up someone else's line.

**We are at the final stage of product implementation — the priority
order for the next push is:** (1) product functional testing across all
three portals, (2) monitoring/observability so failures are visible
instead of silent, (3) cloud deployment hardening, (4) the
caching/performance pass, (5) everything else below in the order listed.
A handful of items throughout still need a founder call or credential
(DB access, Razorpay KYC, real pricing numbers, Render's GitHub App
authorization, a GitHub secret) — each is flagged inline where it comes
up rather than collected in one place, so it doesn't block picking up
everything else.

**🔴 Real bug, found and fixed 2026-08-18 — one shared auth session hijacked
across browser tabs/portals.** Found by Pavan live: a guest completed
checkout in one tab, staff logged into the internal dashboard in a second
tab and approved the quote, and the first tab's customer view silently
became the staff dashboard — the approved quote never showed up under
"my orders" because that tab's session had been hijacked to the staff
account. Root cause: a single Zustand store (`store/authStore.ts`)
persisted the JWT to one `localStorage` key (`'fracktal-auth'`), shared
identically by the customer portal, internal portal, and admin dashboard
— `localStorage` is shared across every tab of the same origin, so
logging into any one portal in one tab silently overwrote the exact key
every other open tab was reading from, and `ProtectedRoute.tsx` (which
reads the store fresh on every render) then bounced the customer tab
straight into `/dashboard` the moment it next checked auth state. Fixed
(`725bc36`): two independently-persisted stores (`useCustomerAuthStore`/
`useStaffAuthStore`, distinct `localStorage` keys), 16 files updated to
read the correct one, the two shared HTTP-helper call sites
(`lib/api.ts`'s `apiClient`/`getAuthHeaders`) resolve by URL prefix so
callers elsewhere didn't need to change. `tsc -b` clean, 38/38 frontend
tests green. **Still needs a live two-tab browser re-test of the exact
original repro to fully close out** — not yet done as of this fix
landing.

**🔴 Real incident, found and fixed 2026-08-17 — `default_margin_percent`
sat at 0% in the live DB for ~5 days.** Every real quote from
2026-08-12 12:41 onward was priced at bare cost (material + machine time
+ support + post-processing, zero markup) — the pricing *formula* was
never broken, the *input* was. Root cause: almost certainly my own live
EngineSetting testing earlier in this session (verifying "does every
admin-configurable setting actually change a real price" — the same pass
that also touched `minimum_unit_price`, which *was* correctly restored
afterward and documented as such; this one wasn't). Found while
investigating a founder report that app-level prices looked "drastically
irrelevant" compared to direct CuraEngine/Fracktory-5 comparisons — the
slice numbers matched perfectly (confirming slicing was never the
problem); the *price* for the same file was exactly `cost_base × 1.0`
instead of `× 1.25`. Fixed: reset to `25.0` (the code-level
`DEFAULT_MARGIN_PERCENT` fallback in `pricing_engine.py`, the documented
intended value) via the real admin API, verified live against the same
file/config — total price recomputed to exactly `cost_base × 1.25`.
**No audit trail exists to confirm the exact window or who/what else was
affected** (this is the precise gap `docs/contracts/admin-config.md` §7
and the `EngineConfigAudit` gap elsewhere in this doc already call out as
"non-negotiable once more than one person can change pricing") — if any
real orders were placed between 2026-08-12 12:41 and 2026-08-17 07:54,
they were undercharged by the full margin amount and worth a manual
review.

**⚠️ Near-miss, 2026-08-17**: PR #134 had reverted this entire file back
to its pre-2026-08-10 (pre-restructure) state — its own commit history
literally says "revert TEAM-TASKS" — and merging it briefly put that
stale version on `main`, wiping the 2026-08-13/14 sections below along
with a leftover unresolved conflict marker from an unrelated earlier
merge. Caught and restored same-day; noted here since it's exactly the
kind of silent-data-loss incident this doc exists to catch, and because
a doc revert inside a code PR is easy to miss during a code-focused
review (this one was).

---

## 🔴 End-to-end QA sweep — critical bugs found 2026-08-18 (5-agent product validation + independent verifier)

First deliberate, structured QA pass across the full stack (the kind
"Product functional testing" below has been waiting on an owner for) —
5 agents each covering a domain (slicer ground-truth vs. the real
Fracktory 5.9.13 install, DFM→pricing rotation pass-through, customer
param persistence, order lifecycle/payments, admin config→price
backtest), then a 6th verifier agent independently re-derived the 8
highest-stakes claims straight from the live code/services rather than
trusting the first agents' prose — **no hallucination found on any
checked claim.** Investigation-only, per this sweep's own ground rules —
nothing below is fixed yet, each needs an owner. Two of the agents were
interrupted by session limits/environment resets mid-run, so coverage is
real but partial where noted — flagged per item, not glossed over.

**🔴 P0 — double-order race condition on quote acceptance, confirmed by
code trace (live reproduction blocked only because the backend process
had stopped between sessions, not because it doesn't happen).**
`quotes.py::update_quote_status` reads `item.status` and branches with no
row lock; `orders.py::create_order_from_quote_lines`'s "already consumed"
guard (`db.orderitem.find_first(where={"quoteLineId": quote_id})`) runs
*before* the actual `OrderItem` insert, much later in the same function —
a textbook TOCTOU gap. Nothing at the schema level backstops it either:
`OrderItem.quoteLineId` has no `@unique` constraint. First agent through
this actually reproduced it live with two genuinely concurrent
`PATCH .../status {"accepted"}` calls (`threading.Barrier`-synced) on one
`QuoteLineItem` — both returned `200`, both created a real, separate
`Order` + `OrderItem` billing the same part at the same price, and the
quote line's own `orderId` FK only ever points at one of the two,
orphaning the other. Needs a transaction + a unique constraint on
`OrderItem.quoteLineId`, or equivalent locking, before this can be
trusted with real concurrent staff/customer usage.
✅ **Fixed 2026-08-18** (`5246a515`). `OrderItem.quoteLineId` is now
`@unique` — migrated via the create-only-file + `migrate deploy` pattern
(not `migrate dev`, which refuses to run non-interactively anyway and is
the exact command implicated in the 2026-08-07 full-reset incident above;
`deploy` only applies pending forward migrations, never diffs/resets).
Verified zero existing duplicates before migrating, row count unchanged
after (purely additive). `orders.py` now catches the resulting
`UniqueViolationError` and returns a clean `409` instead of a raw `500`.
Live-verified end to end with the same concurrent-request repro shape
that found this bug: one request succeeded with a real order, the other
got `409`, DB confirms exactly one `OrderItem`/`Order` exists for the
quote afterward. 88/88 backend tests green.
**Known residual gap, not fixed in this pass**: `customer.py`'s
`place_order`/`checkout` "legacy flow" has its own separate inline copy
of the same check-then-create logic instead of delegating to
`create_order_from_quote_lines` — the DB constraint still protects it (a
race there 500s instead of duplicating), but it won't get the same clean
`409` until that path is refactored to use the shared function too.

**🔴 P0 — payments are 0% implemented; "in production" status has zero
gating including no payment check.** Repo-wide grep for
`razorpay|Razorpay|RAZORPAY` hits only docs and a schema comment — zero
lines of real integration code anywhere, no webhook route, `Payment`
table exists but `db.payment` is never referenced. `OrderStatus`'s
payment-related enum values (`pending_payment`/`paid`/`cancelled`/
`refunded`) are dead — `update_order_status`'s `valid_statuses` set
structurally excludes all four, so they're unreachable through any live
endpoint. `in_production` **is** live and staff-settable via a plain
`<select>` dropdown with no precondition of any kind — any of the 7 live
statuses can follow any other, including going straight to
`in_production` with nothing paid. This is the P1-4 gap already flagged
below as unstaffed/blocked on Razorpay KYC — this sweep just confirms the
current state is genuinely zero, not partially built.
✅ **Test-mode integration built 2026-08-18** (`b0fdfa24`) — a full
Razorpay TEST-mode flow now exists end to end, deliberately scoped to
route around the KYC wait rather than depend on it: `app/services/
payments.py` (payment-intent creation, webhook signature verification,
event-id dedup, idempotent `pending_payment → paid` transition),
`POST /api/orders/{id}/payment-intent` + `POST /api/webhooks/payment`,
`place_order` now creates the `Order` at `pending_payment` for card/upi
(bank_transfer/pay_later unchanged), the 4 dead `OrderStatus` values are
unlocked in `update_order_status`, and `CheckoutPage.tsx` opens
Razorpay's Checkout.js widget and polls for webhook confirmation before
declaring success. Same code ships to production later — swapping
`RAZORPAY_KEY_ID`/`_KEY_SECRET`/`_WEBHOOK_SECRET` from test to live
values is the only change needed once KYC clears. 99/99 backend tests
green (10 new, fully mocked), routes verified live to fail cleanly
(`503`, not a crash) with no credentials configured.
**Still blocked, needs Pavan**: real GST/place-of-supply tax logic
(kept as the existing hardcoded flat 18%), invoice PDF generation, "pay
later" admin-flag gating, and — separately — **actual test-mode Razorpay
API keys** (free signup, no KYC required for test mode specifically) to
exercise the live checkout-to-paid flow for real; the code is finished
but unexercised beyond the mocked test suite. Real production KYC-gated
live-mode keys remain blocked exactly as before. — *unassigned*

**🟢 SMTP — code was already complete, just never configured.**
`app/services/email.py`'s `send_email()` has a full real-send path (3
real call sites: quote-sent, order-confirmation, send-to-production) with
a safe log-only fallback — the only gap was that no `.env` existed in
`apps/backend` at all, so every send silently fell back to log-only.
**This is a credentials task, not a code task — need someone to sign up
for a free Mailtrap Email Sandbox** (instant, no KYC, gives a fake inbox
that captures sends without delivering to real recipients — mailtrap.io
→ Email Testing → default inbox → SMTP Settings) and hand over the
Host/Port/Username/Password so `apps/backend/.env`'s `SMTP_*` values can
actually be filled in. — *unassigned, blocked on Mailtrap signup*

**🟠 P1 — guest checkout → real account is a permanent orphan, confirmed
live.** Full guest flow (upload → project → price → confirm-order →
checkout, zero auth header) works end-to-end and produces a real,
correctly-priced order — verified live. But `Customer.userId` (the schema
field that exists specifically to link a guest `Customer` row to a real
`User`) is never written anywhere — `auth.py`'s register/login/
internal_login/admin_login never reference `db.customer` at all. Live-
tested the exact scenario: registered a new account with the identical
email used at guest checkout — `GET /api/customers/orders/all` for that
new account returns zero orders. The guest's `Order`/`Project`/`Customer`
rows stay permanently disconnected from any account created later, even
with a matching email. — *unassigned*

**🟠 P1 — `InternalOrderDetail.tsx` reads a dead field, so staff can't see
a customer's selected infill% or precision tier when preparing a real
print.** `orders.py::create_order_from_quote_lines` correctly derives and
persists `infillLabel`/`precisionLabel` on `OrderItem`, but
`InternalOrderDetail.tsx:369` reads `item.jobItem?.infillOption?.percent`
instead — `jobItem` is the legacy `Job`/`JobItem` relation CLAUDE.md's own
P1 backlog already documents as dead/unused by the live app, so this is
always `undefined` and the infill% never renders, for every real order.
`precisionLabel` isn't read at all on this screen. Backend/DB side is
fully correct; this is a frontend-only fix (read `item.infillLabel` /
`item.precisionLabel` instead). ✅ **Fixed 2026-08-18** (`9b805a80`) —
`tsc -b` clean.

**🟠 P1 — two real admin-API bugs found during the pricing backtest
(otherwise a clean pass — see below).** (1) `PATCH /api/admin/materials/
{id}` can never clear a per-material override back to "no override": a
`null` value for `marginPercent`/`pricePerArea`/`startupCostBase`/
`machineCostPerHour` gets stripped by `exclude_none=True` before the
"empty body" check fires, so the request 400s instead of unsetting the
field — the only way to revert an override today is a direct DB write.
(2) `POST /api/admin/materials/` (material *creation*) reproducibly 500s:
`materials.py`'s create handler does `"colors": json.dumps(body.colors)`
against a schema column typed `colors String[]` (native Postgres array,
not a JSON string) — a structural type mismatch, not a typo (the
GET/PATCH response paths both have defensive `json.loads()` calls that
only make sense if `colors` were stored as a string, confirming this was
written against a stale assumption about the schema). Every live
material's `colors` was seeded directly into the DB, which is the only
reason this has gone uncaught — **no material has ever been successfully
created through the real admin UI.** ✅ **Both fixed 2026-08-18**
(`9b805a80`) — live-verified against the real backend: create now
returns `201` with `colors` correctly typed as a list; clearing
`marginPercent` now returns `200` instead of `400`. 88/88 backend tests
still green.

**🟡 P2 — DFM's recommended orientation is wired correctly but opt-in,
not automatic.** Live-verified the full pipeline is real: applying a DFM
recommendation produces a genuinely different, correctly-directional
price (a forced 90° rotation on `boomerang.stl` jumped price +21% from
new overhang/support; DFM's actual recommendation on
`strong_universal_wall_hook_vcd.stl` correctly nudged price down,
matching DFM's own small predicted improvement). But
`orientationUtils.ts`'s `DEFAULT_ORIENTATION_MODE = 'manual'` means a
customer who never notices the recommendation card and clicks "Apply"
still prices at rotation `(0,0,0)` regardless of what DFM found — a
product/UX decision (one constant flips it to auto-apply), not a wiring
bug. Worth a deliberate call on whether this should default to `'auto'`.
— *unassigned, product decision needed*

**🟡 P2 — `.3mf` accepted at upload, always fails at pricing.** Both
the customer and internal file pickers list `.3mf` as accepted, and
`upload.py` stores it successfully — but `slicer-service`'s `/analyze`
hard-rejects anything that isn't `.stl` (`400 "Only STL files are
supported"`), which `pricing.py`'s `/calculate` turns into an
unconditional `500`. A customer can upload a `.3mf` and believe it
worked; it can never be priced. Also: `upload.py`'s DFM step silently
returns `(None, None)` on the same rejection with no error surfaced at
all (worse than the slicer path, which does report `analysisError`). —
*unassigned*

**🟢 Doc correction, no action needed** — `slicer.py`'s own comment (and
CLAUDE.md/this doc citing it) says our vendored CuraEngine is 5.5.0; the
live container actually reports `5.9.0` (Fracktory 5.9.13's real
installed engine is `5.9.2`) — confirmed by directly running both
binaries, twice, by two different agents. The comment is stale; someone
upgraded the vendored binary at some point without updating it. This is
good news, not a gap — a 2-patch-version delta is a much smaller
divergence risk than the documented 4-minor-version one, and matches what
was actually measured (see below).

**🟢 Reassurance — the core pricing pipeline checked out clean.** Live-
verified, down to the literal CuraEngine CLI invocation: material,
infill%, precision/quality tier, color, machine/printer selection
(including IDEX dual-extruder routing and auto-select), and quantity all
genuinely reach the real slice and persist correctly end to end — this
directly re-confirms `f43d99c4`'s `Machine.slicerPrinterId`/
`Precision.qualityType` fix holds live, not just in the diff. Separately,
all 5 admin pricing knobs tested (`default_margin_percent`,
`minimum_unit_price` floor, a `Material.marginPercent` override, a
`Process.multiplier`, and a `ProcessParameter` on a temporary SLA
scaffold) moved the live price by exactly the formula-predicted amount on
the very next request — zero cache-staleness observed anywhere.
`default_margin_percent` re-confirmed healthy at 25% (the 2026-08-17
incident above stayed fixed).

**⚠️ Partial coverage, not full — flagging honestly rather than
overclaiming.** The slicer ground-truth agent was interrupted twice
(session limit, then a scratch-directory reset) but ultimately completed
**68 of a planned ~128 material/infill/quality combos, across 6 of the 8
test files** (full 16-combo matrix on `boomerang`,
`psubb-pruned-enclosure-cover`, `psubb-enclosure-part-2`,
`strong_universal_wall_hook_vcd`; a reduced 2-combo matrix on
`Stanford_Bunny` and `tooltrace-export`, covering PLA and CF-Nylon).
**Every one of the 68 completed combos stayed under a real Fracktory
5.9.13 CuraEngine.exe ground-truth slice by less than 1.1%** — mean
deviation ~0.03% time / ~0.01% volume, single largest outlier 1.05%
(`strong_universal_wall_hook_vcd | pla | high | 15%`), nowhere near the
10% bar that would warrant investigation. `the-loftyo-figure.3mf` isn't a
slicing gap — it's the separately-reported `.3mf` rejection above.
`obj_1_Ninja Pen Holder` (67.2MB) also isn't a slicing-accuracy gap:
ground truth sliced it fine (Fracktory's `CuraEngine.exe` has no size
cap), but our own `slicer-service` correctly rejected it with
`413 "File exceeds the 50MB limit."` — `MAX_UPLOAD_BYTES` is an
intentional cap matching the documented Supabase bucket limit, not a bug.
Real, separate implication worth flagging on its own: **a legitimate
67.2MB customer file can never be quoted through the real pipeline at
all**, capped size or not — whether that's the right ceiling for a
manufacturing quoting tool is a product question, not something this
sweep should resolve unilaterally. The only genuinely untested gap left
is **PETG** (CF-Nylon was tested, covering the one materially-different
engineering-material physics profile). Vendored `fdmprinter.def.json` is
also missing 4 real CuraEngine settings present in Fracktory's copy
(`max_volumetric_flow_rate`, `machine_visual_print_speed`,
`machine_max_print_speed`, `strengthen_tree_support` — confirmed via
direct grep, zero matches on our side), with `julia_250.def.json` itself
setting overrides for two of them that have no base declaration to attach
to. Behavioral impact unconfirmed — none of the measured combos happened
to stress a flow-rate-limited scenario. **A PETG pass is what's left on
the accuracy side** — folds into the "Slicer/DFM correctness spot-check"
line below; the 50MB cap question is a separate product decision (see
above), not a testing gap.

---

## 🔴 Quote/order lifecycle — critical bugs found 2026-08-13 (Pavan's live 3-file quote test)

Found by tracing a real internal quote-builder session end to end, not
from a bug report — a 3-part quote (`Q-2608-XN10`, PLA+TPU+PLA) split
into three unrelated rows in "All Quotes" with none of them summing to
the on-screen total. Pulling that thread surfaced that the entire
quote→customer→approval→production pipeline has no working handoff at
several points. Phase 1 = fix now, no schema change, working solo this
session, verifying live after each. Phase 2 = needs a schema change
(`Quote` header entity) and product sign-off on the approval state
machine — scoped separately, not started here.

**Phase 1 (this session, one at a time, live-verified after each):**
- [x] **Internal "Save & Send to Customer" never emails the customer.**
  `InternalQuoteBuilder.tsx`'s `handleSend()` → `saveQuoteToBackend('sent')`
  POSTs straight to `POST /api/quotes/` (plain create) with
  `status: "sent"` baked into the payload — it never calls
  `POST /api/quotes/{id}/send`, the only endpoint that actually sends the
  email. Zero customers have been notified via this button. Fix: after
  create, call `/send` per created item id. This also fixes
  `statusActorId` never being set, which is what `reviewedByStaff` (below)
  depends on. ✅ Fixed and verified live 2026-08-13 — 3 items created,
  3 `/send` calls fired, `statusActorId` now set on all 3, real email
  attempted (SMTP not configured in this dev environment, logged not
  thrown, matching the endpoint's existing best-effort design).
- [x] **"Approve & Create Quote" / repeat-approval with no visible
  change — root cause identified, not a separate bug.** `reviewedByStaff`
  (`customer.py:705`) is correctly derived from
  `any(QuoteLineItem.statusActorId)`, and `statusActorId` is only ever set
  by the real `/send` endpoint (`quotes.py:402`) — which the item above
  confirms was never being called. Fixing that item makes the "Not yet
  reviewed" banner and Send-to-Production gate start working correctly
  with zero additional backend change needed. Verified live: order's
  `reviewedByStaff` flips `false → true` immediately after a real `/send`
  call fires.
- [x] **Editing the aggregate Cost Breakdown panel corrupts multi-part
  quotes.** `handleUpdateBreakdown` (`InternalQuoteBuilder.tsx:544`)
  dumps the entire delta from an edited aggregate field onto
  `items[0]` only, regardless of which part the number was "supposed" to
  belong to — the on-screen total looks right, one arbitrary part's
  numbers are silently wrong underneath. Fix: disable direct editing of
  the blended fields for multi-part quotes (or distribute proportionally
  by each item's current share) — single-part quotes are unaffected
  either way. Fixed 2026-08-13: aggregate fields are now read-only
  once `items.length > 1`, with an inline note explaining why; unchanged
  (still editable) for the `length === 1` case, where "apply the whole
  delta to item[0]" is unambiguous since it's the only item. Known gap
  left open by this fix, not solved here: there is currently no per-part
  cost-override UI at all (`InternalJobCard.tsx`'s own breakdown display
  is read-only) — a multi-part quote has zero way to adjust one part's
  cost until Phase 2 or a small follow-up adds real per-item editing.
- [x] **Internal re-analyze silently drops the customer's DFM
  orientation.** `handleAnalyzeItem` (`InternalQuoteBuilder.tsx:259`)
  calls the slicer with material/infill/layer-height/nozzle but never
  passes `rotationXDeg/YDeg/ZDeg` — always re-slices in the raw upload
  orientation regardless of what DFM recommended/the customer applied.
  Confirmed this session (separate investigation, same day) that
  orientation alone can change print time 3x or send it to zero — so a
  re-analyzed price can diverge from the customer's for reasons that have
  nothing to do with the model. Fix: persist the applied rotation on the
  `QuoteLineItem`/`Order` snapshot and thread it into re-analyze calls.
  ✅ Fixed 2026-08-13 — rotation now read from the item's stored
  `configJson`/slicer snapshot and passed through to `analyzeFile()`.

**Phase 2 (needs schema change + product sign-off — not started):**
- [ ] **No parent `Quote` entity — multi-part quotes fragment into
  unrelated `QuoteLineItem` rows.** The old `Quote` header model was
  deliberately deleted as dead code 2026-07-07 (see P1 item 7 above in
  this doc's history) back when nothing used it; now something does. The
  in-progress "Q-XXXX-XXXX" id shown in the New Quote builder is
  frontend-only and never persisted — `POST /api/quotes/` creates N
  independent rows with nothing linking them, which is exactly what
  produced 3 unrelated entries in "All Quotes" for one 3-part session.
  Needs: a `Quote` header row (customer, createdBy, status, computed
  total) with `QuoteLineItem.quoteId` FK, migration via `prisma migrate
  dev` per this repo's own rule, "All Quotes" grouped by it instead of
  listing raw line items.
- [x] **Customer-side quote Approve/Reject was a local-only mock —
  and the page itself couldn't have loaded a real quote at all.**
  Found deeper than originally scoped: `GET /api/quotes/{id}` (the real
  destination of the quote-sent email's link) was staff-only —
  a customer clicking that link would have hit a 403 even before the
  mock-button issue mattered. Fixed 2026-08-14: opened `GET
  /api/quotes/{id}` to the `customer` role with the same ownership check
  the `PATCH .../status` endpoint already used (`_assert_quote_owner`,
  keyed on `Customer.userId`); rewrote `QuoteDetailPage.tsx` to fetch the
  real `QuoteLineItem` and call the real `PATCH /api/quotes/{id}/status`
  endpoint instead of `customerJobStore`'s mock `approveQuote`/
  `rejectQuote`. Adapted the UI to show one priced part per quote id
  (matching the real data model — no parent `Quote` entity yet, see the
  item above) rather than the fabricated multi-item shape the mock used.
  Verified live end-to-end: real owner GET → 200, no-auth GET → 401,
  a different real customer GET → 403, approve → real `Order` created
  (confirmed `orderId` populated on the response). 86/86 backend tests
  green.
  ✅ **Limitation fully closed 2026-08-18** (`fd848f2f`) — the ownership
  check no longer depends on `Customer.userId` at all. Per the founder's
  direction, `User`/`Customer` are now deliberately decoupled (no FK
  between them); `_assert_quote_owner` matches by
  `current_user.email == Customer.email` (case-insensitive) instead,
  computed at check time rather than stored. `Customer.userId` and the
  `User.customer` relation were removed from the schema entirely
  (migration `20260818085304`, 0/9 rows had ever been populated, zero
  data loss). Live-verified for real this time, no manual linking:
  registered a real customer account, staff sent a quote to a `Customer`
  row sharing that email, and the customer's own JWT alone got `200` on
  both the view and the approve (with a real `Order` created) — the exact
  scenario this note used to say required faking. 89/89 backend tests
  green.
- [ ] **Quote email is a bare status ping, not an invoice.** No PDF, no
  itemized breakdown, no payment link/request — just "a new quote is
  ready, here's a link." Needs a real invoice generation step and a
  payment-request flow (Razorpay per the payments backlog elsewhere in
  this doc) attached to the send.
- [ ] **No payment-confirmation gate before production handoff.** Founder
  explicitly does not want automatic "customer submitted proof" trust —
  payment confirmation should be a manual internal action, only after
  which files move to production with a description of
  material/infill/resolution attached. Needs a real state transition
  (`payment_confirmed` or similar) gating `send-to-production`, distinct
  from today's soft `reviewedByStaff` warning.
- [ ] **No "send to factory for manual price confirmation" escalation
  path.** When internal is unsure of a price even after re-analyzing
  (complex geometry, unusual material), founder wants a way to download
  the file and hand it to the factory team for a human quote, with the
  ability to add additional charges on return. Currently no UI/workflow
  exists for this at all — net-new.
- [ ] **"Projects" sidebar item is unlabeled/confusing.** It's the
  `needs_help` lead queue (DFM-failed or consult-flagged uploads before
  becoming a real `Order`) — not obvious from the nav alone. Cheap fix,
  bundle with any of the above: rename or add a tooltip ("Projects" →
  "Leads / Needs Help", or similar).

---

## 🔧 Slicer/pricing config-linkage gaps found 2026-08-14 (same investigation)

Two of these are already fixed; the DFM one is a real, not-yet-started gap.

- [x] **`Machine.slicerPrinterId` had no write path anywhere.** Same
  pattern as `Material.slicerMaterialKey` — pricing.py's `resolved_machine`
  already correctly read it (both the explicit-`machineId` and auto-select
  paths), but nothing could ever set it: `MachineCreate`/`MachineUpdate`
  (`machines.py`) didn't accept the field, and `AdminMachines.tsx`'s form
  didn't expose it. Every machine silently sliced against `julia_250`'s
  real printer definition regardless of which one was actually
  selected — zero UI surface, unlike the material case which was at least
  readable. Fixed 2026-08-14: added `slicerPrinterId`/`qualityDirName`/
  `heatedChamber`/`maxNozzleTempC` to the Machine create/update schemas
  and the admin form (a dropdown of the 17 real vendored printer ids
  confirmed against `apps/slicer-service/resources/profiles/*/Definition/`
  on disk, not free text). Verified live: created a machine pinned to
  `volterra_300_alf`, ran a real `/pricing/calculate` against it, and
  confirmed via the slicer-service container's own log that CuraEngine
  actually flattened `Volterra/Definition/volterra_300_alf.def.json` —
  not `julia_250` — with Volterra's real 240°C/0.25mm-nozzle physics.
- [x] **`qualityType` was never sent to slicer-service from the real
  pricing call.** `pricing.py` correctly sent the numeric `layerHeight`
  from the DB `PrecisionOption` (0.3/0.2/0.12mm), but never sent
  `qualityType` — so slicer-service's own default (`"normal"`,
  `main.py:48`) was always what nozzle selection reasoned about,
  regardless of whether the customer picked Draft or High. The number was
  right; the tier context around it wasn't. Fixed 2026-08-14: derive
  `qualityType` from the same layer-height thresholds the frontend already
  uses (`<0.15 → high`, `>0.25 → low`, else `normal`) and send it
  alongside `layerHeight`. Checked `nozzle_selector.py`'s validation path
  first to confirm this couldn't newly fail a request that used to
  succeed — when both are given, the explicit layer height is used
  directly as the target and the tier only affects which matching nozzle
  is *preferred*, never a hard rejection.
- [ ] **DFM engine has zero process-family awareness — checks FDM physics
  for every part regardless of destination process.** Confirmed via grep:
  no process-family branching anywhere in `apps/dfm`'s 10 checks.
  Overhang / Trapped Overhang / Bridge Span / Warping Risk are genuinely
  FDM-specific (layer-by-layer thermoplastic deposition + support sag +
  cooling shrinkage) — SLS/MJF have no overhang concept at all (loose
  powder supports every surface), SLA is layer-based too but with
  different angle thresholds and no thermal-warping mechanism. Wall
  Thickness needs a different minimum per process (FDM ~0.8–1.2mm nozzle-
  dependent, SLA down to ~0.5mm, SLS/MJF ~0.7–1mm). Trapped Cavities /
  Cavity Access is actually *more* relevant for SLS/MJF than FDM (trapped
  loose powder can't be evacuated) — `dfm_policy.py` already has
  `trapped_volume`/`powder_escape`/`clearance` fields as groundwork for
  this, but nothing in `apps/dfm` itself computes a real powder-aware
  measurement yet, so those fields only ever carry FDM-context defaults
  today. Compounding this: `CustomerHomePage.tsx:375` fires the automatic
  background DFM check the instant a file is uploaded — before the
  customer has reached the process-selection step in `InlinePartCard`'s
  wizard — so every part is scored under FDM assumptions regardless of
  what process it'll actually end up ordered under. Not urgent today
  (FDM is the only live orderable process), but needs solving *before*
  SLA/SLS become real options, not after — extends the already-documented
  backlog item 8/23 in this doc's history. No owner assigned yet.

---

## 🧪 Product functional testing — final push before launch

No owner has ever run a structured pass across all three portals as a
single exercise — this has all been incidental bug-finding during other
work, not a deliberate QA sweep. Given "final stage, close fast," this
needs to happen as its own tracked effort, not left to accumulate more
incidentally.

- [ ] **Full customer-journey checklist** · **Naveen** (owns test
  coverage already, P1-8/E4) **as the driver, everyone tests their own
  area.** Upload → geometry/DFM analysis → material/infill/precision
  selection → price calculation → orientation apply/reset → DFM gate
  (both pass and hard-block-below-30 paths) → add to cart → checkout
  (guest and logged-in) → order confirmation → order history/tracking.
  Cross-browser not required yet; cross-device (mobile viewport) is,
  since nothing in this repo's history confirms it's been checked.
- [x] **Internal portal checklist** · **Aniket.** Quote builder (manual
  machine/material override), quote lifecycle status transitions
  (draft→sent→accepted/rejected, his own P1-6 work), internal order list
  and detail views, DFM fail-filter routing.
- [ ] **Admin console checklist** · **Sandhanam.**
  **Correction, 2026-08-18**: the "zero admin accounts" blocker below is
  stale — live DB check confirms 1 real `admin` and 1 real `internal`
  user already exist, so `/admin/login`/`/internal/login` are reachable
  today; `seed_admin.py` is no longer a hard blocker for starting this
  checklist. Materials/Machines/Processes CRUD, Pricing Engine tabs (4),
  Engine Config edits reflected in a real next quote, `MachineMaterial`
  CRUD.
- [ ] **Slicer/DFM correctness spot-check** · **Reeban.** Re-run the
  6-config × 3-machine support/no-support matrix that verified CRIT-12,
  plus a handful of real customer-shaped files (not synthetic cubes) end
  to end through `/pricing/calculate`, confirming price sensitivity to
  material/infill/precision/orientation all still holds post-merge.
  **Mostly covered by the 2026-08-18 QA sweep above** (material/infill/
  precision/orientation/machine sensitivity confirmed live on real files;
  Fracktory-ground-truth comparison completed 68/~128 planned combos
  across 6 of 8 files, all under 1.1% divergence — the 68MB file hit an
  intentional 50MB upload cap, not a slicing gap; only PETG is still
  genuinely untested, see that section's "partial coverage" note).
- [ ] **Payment/checkout edge cases** — deferred until P1-4 is staffed
  (Wave 2, unassigned below); flagged here so it isn't forgotten once
  that work starts. **Confirmed by the 2026-08-18 QA sweep: currently 0%
  implemented** (no Razorpay code anywhere, `Payment` table never
  written, payment-related `OrderStatus` values unreachable through any
  live endpoint) — not partially built, genuinely nothing to edge-case
  test yet.
- [ ] **Write down what "done" means for this pass** · **Pavan** — a
  short acceptance checklist (what must work, in what browsers/devices,
  before this is considered launch-ready) so the four checklists above
  have a real finish line instead of running indefinitely.

---

## 📈 Monitoring & observability — currently zero visibility into failures

Confirmed by grep: no Sentry (or any error-tracking SDK) anywhere across
all 4 services — the only "sentry" hits in the whole repo are inside the
vendored Cura AppImage, unrelated. This means every silent failure this
session found (the `NameError`/`AttributeError`s, the malformed-cache-hit
500s, the rotation-field mismatch) was found by manually reading logs or
poking the live app — none of it would have surfaced on its own in
production.

- [ ] **P0-4 · Error tracking (Sentry or equivalent)** · **Sandhanam**,
  bundled with deploy env hardening below (same infra-ownership area).
  Wire into all 4 services (frontend, backend, slicer-service, DFM). At
  minimum: unhandled exceptions, and the specific failure classes this
  session hit repeatedly — CuraEngine subprocess non-zero exit, malformed
  slicer-service response shape reaching the frontend, DB connection pool
  drops mid-migration (the exact failure that silently dropped 9 real
  columns during PR #110).
- [ ] **Structured logging pass** · **Sandhanam.** `upload.py` already
  moved off bare `print()` (P1 item, done earlier) — extend the same
  discipline to `pricing.py`'s slice/DFM calls and `machine_selection.py`'s
  `explain_no_fit()` path, so a "nothing fits" 400 in production leaves a
  traceable log line, not just a customer-facing message.
- [ ] **Alert on the two things that have already caused real incidents**
  · **Sandhanam.** (1) A `migrate dev` run against the shared dev DB host
  (the 2026-08-07 full-reset incident) — at minimum a pre-flight guard
  that refuses `migrate dev` against a URL matching the team's known
  shared host, ideally a Slack/email ping if it's ever attempted. (2) A
  Supabase file-storage upload failure (the exact silent-fallback-to-disk
  bug P1-7 fixed) — the current fix fails loudly in the response, but
  nothing pages anyone when it happens.
- [ ] **Basic uptime/health check on all 4 deployed services** · **Sandhanam**
  — `scripts/smoke.py` already exists for manual runs; wire it (or a
  simpler ping) into a scheduled check against staging/production once
  deployed, not just run-on-demand.

---

## ☁️ Cloud deployment & architecture

**Platform decision, revised 2026-08-19**: `frontend` deploys on
**Cloudflare Pages** (free static hosting, no cold start). `backend`/
`slicer-service`/`dfm` were originally planned for Railway (real private
networking, no fixed memory ceiling), but Railway's free trial credit
ran out before that could happen — creating anything new there now
requires committing to the $5/mo Hobby floor immediately. Switched to
**Render's free tier** instead to keep this a genuinely $0 deploy.
**2026-08-19**: all Railway-specific config removed from the repo
(`apps/*/railway.json`, `docs/RAILWAY-DEPLOY.md`) — Render is the actual
deploy target now, not a fallback among options; revisit from scratch if
Railway billing ever gets sorted rather than trying to resurrect the
deleted doc. Real tradeoffs accepted for this test-mode deploy: fixed
512MB RAM per service (a genuine risk for `dfm` specifically, see
`RENDER-DEPLOY.md` §1 / G-3 below), no private networking, sleep after
15 min idle.

Two runbooks now exist: `docs/RENDER-DEPLOY.md` (backend/slicer-service/
dfm) and `docs/CLOUDFLARE-PAGES-DEPLOY.md` (frontend). Execution in
progress as of this note: Render + Cloudflare CLIs installed and
authenticated, Render's GitHub App authorization for the two private
repos (`fracktal-ops`, `FracktalWorks/DFM-Engine`) in progress.
**`apps/dfm`'s own `railway.json`** (inside the separate `DFM-Engine`
repo, not this one) was deliberately left untouched — that's a different
repo with its own ownership; flag to whoever owns that repo if it should
go too, not something to delete unilaterally from here.

**Pre-deploy checklist, compiled 2026-08-18** — genuinely blocking vs.
safe-to-defer for this specific test-mode deploy, so it isn't confused
with the full production launch checklist elsewhere in this doc:

*Blocking (do before or during the deploy itself):*
- [ ] **Rotate the Supabase `service_role` key** — flagged as
  compromised/transited a chat (E3.4). Do this before wiring any
  Supabase credential into a new deploy target.
- [x] **Deploy env hardening** — done 2026-08-19, see the item directly
  below for the full verification pass and the real bug it found.
- [ ] **Confirm the `DFM-Engine` submodule pin is current, not stale**
  before connecting Render to it — `git -C apps/dfm log -1` locally vs.
  what's actually pinned in `fracktal-ops`'s `.gitmodules`/git index;
  bump-and-commit if they've drifted (see submodule mechanics in
  `CLAUDE.md`).
- [ ] **Latency/performance test against the real deployed services, not
  localhost — genuinely untracked anywhere until now.** The known risk:
  a real slice runs synchronously inside the HTTP request and a modest
  file already takes 20-30+ seconds *on localhost* (`TEAM-TASKS.md`'s own
  "Async job queue for slicing" note below); a real network hop
  (frontend on Cloudflare's edge → backend/slicer-service/dfm on Render,
  wherever their region is) adds real latency on top of that, and
  nothing has measured what the actual end-to-end wall-clock time for a
  real customer flow becomes once the services aren't all on one machine
  anymore. Do a real timed pass (upload → DFM check → Calculate →
  checkout) against the deployed URLs before treating this as
  representative of anything, and specifically watch whether any step
  gets close to a proxy/gateway timeout ceiling (Cloudflare/Render both
  have their own request-timeout defaults, not yet checked against this
  app's slowest real path).

*Recommended, not blocking (do soon after, in parallel with QA starting):*
- [ ] Error tracking (Sentry) — helps debug whatever QA finds, worth
  having on from day one of real deployed testing rather than added
  reactively.
- [ ] SMTP test credentials (Mailtrap) — see the SMTP item above; QA can
  proceed without it (emails just log instead of sending) but real email
  confirmation is a better test of the actual customer experience.
- [ ] Razorpay test-mode keys — needed to actually exercise the payment
  flow built this session; checkout still works without them (falls
  back to bank_transfer/pay_later paths), just can't test card/UPI.

*Explicitly deferred, already documented as such elsewhere — not
re-litigating here:* real GST/tax logic, the full P1-2 session/`ownerRef`
redesign, payments live-mode/KYC, the estimator service (P2-1/2/3),
CDN/cache tuning, Redis, and the **Render → AWS production migration**
(planned, not started — see `docs/AWS-MIGRATION-PLAN.md`; explicitly
gated on this test-mode deploy proving stable through a full bug-bash
round first, not started preemptively).

- [x] **Deploy env hardening (E3.1–E3.5)** · done 2026-08-19. All 4
  services live: `fracktal-backend`/`fracktal-slicer-service`/
  `fracktal-dfm` on Render, `fracktal-frontend` on Cloudflare Pages.
  `CORS_ALLOWED_ORIGINS`/`SLICER_SERVICE_URL`/`DFM_SERVICE_URL` wired and
  verified (real `Origin`-header curl test against the live backend).
  **`scripts/smoke.py` run end-to-end against the real deployed stack —
  21/21 checks pass** (5 admin-gated checks + the not-yet-seeded SLS
  process check SKIP cleanly rather than fail; see below). One real bug
  found and fixed live: `customer.py`'s checkout order-item builder did a
  raw `find_unique(where={"id": precisionId})` against
  `PrecisionOption.id`, a native Postgres `@db.Uuid` column — but a
  quote's stored `precisionId` can legitimately be a keyword like
  `"standard"` (`pricing.py`'s own resolution deliberately accepts "UUID,
  label, or keyword"). A non-UUID string crashed checkout with an
  unhandled 500 for the *normal* keyword-precisionId path, not an edge
  case. Fixed to mirror `pricing.py`'s existing safe `find_many` +
  Python-side match (commit `b1deac6f`), 98/98 backend tests green,
  redeployed and re-verified live. `scripts/smoke.py` itself had several
  stale assumptions predating this deploy pass, also fixed in the same
  commit: the retired `julia_basic` printer id, `/pricing/calculate`'s
  current `uploadedFileId`+`config` contract (was sending raw
  `geometry`/`slicer` blobs), `marginPercent` being deliberately null for
  non-staff callers, `DFM_LEAD_THRESHOLD` 50→30, and checkout's
  `quoteLineId`-based cart contract (was sending fabricated
  `unitPrice`/`totalPrice` — the exact shape the P0-1 server-authoritative
  pricing fix retired). Admin-gated checks (config, internal projects
  list, quotes, order status) need a real admin credential —
  `POST /auth/admin/register` intentionally requires an existing admin's
  token, no open self-registration — so they now skip via optional
  `SMOKE_ADMIN_EMAIL`/`SMOKE_ADMIN_PASSWORD` env vars instead of
  cascading FAILs; not yet run with real credentials against the deploy.
  **Confirmed by design, not a bug**: `seed_catalog.py` seeds only the
  FDM `Process` row ("SLA/DLP/SLS/MJF/PolyJet/VacuumCasting deliberately
  [excluded]", its own comment) — multi-process pricing code exists
  (`process_models.py`) but has no process data on the deployed DB yet;
  ties into backlog #21 (auto process/machine selection) whenever
  multi-process launches for real.
- [x] **Slicer-service reliability incidents** · found + partially fixed
  live 2026-08-19. Two distinct real incidents during the post-deploy bug
  bash, both causing a full slicer-service outage (not just the one
  triggering request — the whole service went unresponsive, including
  `/health`, until Render force-restarted the container):
  1. `subprocess.run()` calling CuraEngine had **no timeout at all**
     (`apps/slicer-service/slicer.py`) — a hang on a pathological geometry
     blocked the single-worker service indefinitely. **Fixed**: 180s
     timeout, clean 504 on expiry instead of an indefinite hang (commit
     `c52190ca`). Also fixed the same day: `pricing.py`/`slicer.py`/
     `dfm_engine.py` were passing a failed HTTP response's raw body
     straight through as the error message — fine for a real JSON error,
     but a platform-level 502 (Render's own proxy page) dumped megabytes
     of raw HTML + base64 font data into the customer-facing UI. All three
     now parse for a real `detail` field first.
  2. **A second, different incident happened *after* that fix deployed** —
     a genuine memory spike (Render's metrics: ~72MB → 139MB, likely
     undercounted given 1-minute sampling granularity) during an actual
     CuraEngine slice, crashing the container in ~74s — well under the new
     180s timeout, confirming this is a **real memory-pressure crash on
     Render's free 512MB tier**, not a hang, and not something the timeout
     fix addresses. Same risk category `RISKS-AND-GOTCHAS.md`'s G-3
     documents for the DFM service (undersized free tier vs. real part
     complexity) — now confirmed to also apply to slicer-service, not just
     DFM. **Decision, Pavan, 2026-08-19: accept this risk for now during
     test-mode QA** (free, auto-recovers in well under a minute) rather
     than upgrade to Render Standard ($25/mo, 2GB) or build a pre-slice
     complexity/triangle-count safeguard. Revisit if this becomes frequent
     enough to disrupt real QA testing — the upgrade path is documented in
     `docs/RENDER-DEPLOY.md`'s own escalation section.
  Also fixed the same day: `InlinePartCard.tsx`'s "Slicer Estimates
  Unavailable / Only STL files support full slicer estimates" message
  fires for ANY upload-time slicer failure (this incident included), not
  specifically non-STL formats — it was confidently blaming file format
  for what was actually a service crash. Reworded to describe what's
  actually known (commit `8cb48e47`).
  **Same day, DFM hit the identical pattern**: restarted at 10:08 (log gap
  before it), which surfaced in the browser as a confusing DFM CORS error
  ("No 'Access-Control-Allow-Origin' header") plus a 502 from the
  backend's `/api/dfm/analyze` proxy. Confirmed **not** a CORS
  misconfiguration — `apps/dfm/main.py` already sets
  `allow_origins=["*"]` — Render's own platform-level 502 page (not the
  FastAPI app) has no CORS headers at all since the request never
  reached the app while it was down. This is the exact, already-known G-3
  risk `RISKS-AND-GOTCHAS.md` documented for DFM before this session
  (trimesh memory spikes on complex parts, same 512MB free-tier ceiling)
  — not a new bug, just the first time it's actually fired live. The
  accept-for-now decision above covers this too; no separate action taken.
- [ ] **Deployment architecture review** · **Sandhanam + Pavan.** Today's
  shape: `docker-compose.yml` wires backend+slicer-service only for local
  dev (frontend and DFM deploy independently — DFM as a submodule
  pinned to `FracktalWorks/DFM-Engine`, its own repo/Dockerfile, deployed
  to Render alongside backend/slicer-service per `docs/RENDER-DEPLOY.md`,
  not bundled into this repo's own deploy). Confirm this is the intended
  production topology (4 independently-deployed services, no shared
  orchestration layer) or whether a real staging/production separation
  and a documented rollback procedure is needed before real traffic —
  neither currently exists.
- [x] **CI test gate** (P0-2), the actionable half · unassigned, picked
  up 2026-08-14. Added `.github/workflows/{backend,slicer-service,
  frontend}-tests.yml` — path-filtered (only runs when that app's own
  files change), each running the exact suites documented in this repo's
  own CLAUDE.md (`uv run python -m unittest <suites>` for backend/
  slicer-service, `npx tsc -b` + `npm test` for frontend). Verified every
  included suite is genuinely pure/local first (no DB connection, no
  live JWT secret, no CuraEngine subprocess) so none of these jobs need
  secrets or service containers. `apps/dfm`'s equivalent workflow needs
  to be added to the `FracktalWorks/DFM-Engine` repo directly (it's a
  separate repo, pinned by SHA here, not something committed from this
  side) — drafted, not yet pushed there.
  **Correction, 2026-08-18**: these workflows had never actually run
  before today (added 2026-08-14, first real push containing `apps/**`
  changes since was 2026-08-18) — both backend and frontend jobs failed
  on that first real run. Backend: `test_routes_integration.py` needs a
  generated `prisma` client, which doesn't exist on a fresh checkout
  (works locally only because every dev machine already has it cached) —
  fixed by adding a `prisma generate` step. Frontend: `npm ci` failed
  under CI's Node 20 (npm ~10.8.2) with "Missing esbuild@0.28.2 from lock
  file" while succeeding locally under npm 11.13.0 — a real
  npm-major-version lockfile-consistency difference, reproduced locally
  with `npx npm@10 ci` and fixed by regenerating the lock with `npx
  npm@10 install` (matching CI's actual npm major). Both jobs verified
  green on `main` after the fix.
  **Still open, needs Pavan**: this reports status on every PR but can't
  yet *block* a merge — the current GitHub plan 403s on requiring green
  CI before merge (`Upgrade to GitHub Pro or make this repository
  public`), so branch protection needs a plan decision first.
- [ ] **Confirm DFM-Engine submodule deploy story** · **Sandhanam.** It's
  pinned by commit SHA in `.gitmodules` and deployed independently — make
  sure the staging/production deploy process actually bumps that pin
  deliberately (not accidentally stale, not accidentally auto-tracking
  `main`) as part of the same deploy-architecture review above.

---

## 🧭 Post-deployment bug bash — team assignments

**Trigger: once the Render + Cloudflare Pages deploy from the section
above is live and passes its own verify steps.** This is deliberately
scoped to the deployed *test-mode* instance (internal QA, no real
Razorpay live-mode traffic) — not a production launch bug bash, since
this deploy isn't production yet. Purpose: everyone drives the real
deployed app (not localhost — a real network hop, real Render cold
starts, real Cloudflare edge caching) in their own domain, files a real
GitHub issue for anything found (matching the standard Reeban already
set with #140 — specific, evidence-backed, with a proposed fix if one's
obvious), and either fixes it directly or hands it to whoever owns that
area below. Don't fix silently without an issue — the point of this pass
is to leave a paper trail of what broke and why, not just a working app.

**How to file a finding:** `gh issue create` (or the GitHub UI) — title
prefixed with the affected service in brackets (`[Backend]`,
`[Frontend]`, `[Slicer-Service]`, `[DFM]`, `[Deploy]`), a clear repro
against the *deployed* URL (not localhost), and expected vs. actual
behavior. Tag `@Pavan` if it's severe enough to block continued testing
(data loss, security, payment double-charge — anything in that class);
otherwise it queues normally.

**Assignments** (building on each person's existing domain from the
per-person sections below — this isn't new ownership, it's "go stress
your own area on the real deployed thing"):

- [ ] **Reeban** — `slicer-service` + `dfm` end to end against the
  deployed URLs: real files through `/analyze` and DFM checks, confirm
  the material/quality/rotation pipeline behaves the same as it did in
  this session's localhost ground-truth comparisons (`TEAM-TASKS.md`'s
  QA sweep section above) once a real network hop and Render's actual
  container resources are in the loop — this is also the natural place
  to close the loop on issue #140 (intent profiles / `<machine>` blocks
  / inheritance order) against the real deployed service, not just
  local. Watch specifically for `dfm`'s documented 512MB OOM risk (G-3)
  on any real large/complex customer file.
- [ ] **Sandhanam** — the deploy itself: confirm every env var actually
  took effect on the deployed services (not just "set in the dashboard"
  — a real response proving it, same discipline as the slicer
  `materials.py` file-presence check already in the deploy doc), CORS
  genuinely works from the real Cloudflare Pages origin, the Razorpay
  webhook fires and is reachable, SMTP (once Mailtrap creds land) sends
  a real email, and the latency-test item from the checklist above.
  Owns triaging anything infra/deploy-shaped that others find.
- [ ] **Naveen** — drives the full customer-journey checklist (already
  his P1-8/E4 ownership) against the *deployed* frontend specifically —
  the version of this task that's been open since the "Product
  functional testing" section above, now finally testable against a
  real URL instead of localhost. Cross-device/mobile viewport check
  included, same as that item always required.
- [ ] **Aniket** — re-run his already-completed internal portal checklist
  (quote builder, status transitions, order views, DFM fail-filter
  routing) against the deployed staff dashboard specifically — confirm
  nothing that worked on localhost silently broke crossing a real
  network boundary (auth headers, CORS, the cross-tab session-store fix
  from 2026-08-18 under real multi-tab conditions this time, not just
  `tsc`/unit tests).
- [ ] **Pavan** — the two things only founder-level access can verify:
  a real Razorpay test-mode payment end to end (card + UPI, using
  Razorpay's own published test numbers) through the deployed checkout,
  and admin console CRUD against the real deployed backend + real
  Supabase instance (materials/machines/pricing engine tabs). Also the
  designated tie-breaker for any issue filed as severe enough to pause
  testing.

**Explicitly out of scope for this pass** (already-known, already-tracked
gaps — don't re-file these as "new" findings, they're already itemized
elsewhere in this doc): the guest→account-linkage permanent-orphan gap,
GST/tax being a hardcoded flat 18%, the missing P1-2 session/`ownerRef`
redesign, `dfm`'s process-family-awareness gap. Findings from *this*
bug bash should be things that are new, or things that only surface once
the app is genuinely deployed (not reachable by localhost testing alone).

---

## ⚡ Caching & performance strategy — reducing server cost, improving response speed

Grounded in what actually exists today (checked directly, not assumed):
**no Redis anywhere** in the stack (confirmed by grep across
`pyproject.toml`/`package.json`/`docker-compose.yml`); two real caches
already exist and work (below); **zero React Query usage** despite being
installed and mounted in the frontend; **no CDN or `Cache-Control`
configuration** anywhere for the built frontend's static assets.

**What's already working — extend, don't replace:**
- `SliceCache` (Prisma model, `apps/backend`) — DB-backed, keyed by
  SHA256(file hash + sorted config JSON), skips re-invoking CuraEngine
  (by far the most expensive operation in the whole stack, seconds of
  CPU per real part) on an exact repeat request. This is already the
  single highest-leverage cache in the system, since it targets the one
  genuinely expensive operation directly.
- `apps/backend/app/services/config.py` — in-process TTL cache (60s) for
  engine config settings, with explicit write-invalidation. Correct for a
  single backend replica; **will not correctly invalidate across multiple
  replicas** if the backend is ever scaled horizontally (each replica
  keeps its own stale copy for up to 60s after a config write elsewhere).
  Not urgent at today's single-instance deploy — flagged so it's a known
  limitation before anyone scales replicas expecting instant config
  propagation.
- `apps/dfm/analysis_cache.py` — same in-memory, TTL+size-bounded pattern,
  keyed by uploaded-file SHA-256, for DFM auto-orient/analysis results.
  Same single-instance caveat as above.

**Concrete next steps, in priority order:**
- [ ] **Measure `SliceCache` hit rate** · **Sandhanam.** No instrumentation
  exists today to know if this cache is actually earning its keep in
  practice — add a simple hit/miss counter (log line or metric) before
  deciding whether it needs tuning (e.g., a looser cache key that
  survives cosmetic config differences that don't actually change the
  slice output).
- [x] **Quick win landed 2026-08-10**: `adminStore.ts`'s `fetchConfigurations()`
  (materials/machines/processes/machine-materials/infill/precision — 6 GET
  requests) was firing twice in immediate succession on every customer
  home page load — once from `App.tsx`'s root mount, again from
  `CustomerHomePage.tsx`'s own mount. Added a module-level in-flight/
  settled-promise cache so every caller within one SPA session shares a
  single real fetch, and removed the now-redundant call in
  `CustomerHomePage.tsx`. Cuts 6 redundant requests off every home page
  load immediately, no framework change. Verified: `tsc -b` clean, 21/21
  frontend tests pass.
- [x] **P0-7 · Adopt React Query on the frontend — done 2026-08-11**
  (`61af6b05`, pushed directly to `main` by **Naveen**). Real
  `useQuery`-backed `useReferenceData.ts` hook now covers the reference-data
  set (materials, machines, processes, precision/infill options), with its
  own test coverage (`useReferenceData.test.tsx`). The dedup stopgap above
  is superseded by this for that data set — worth checking whether any
  other fetch-once-per-session Zustand reads should migrate next, but the
  ticket itself is closed.
- [ ] **CDN / `Cache-Control` for the built frontend static assets** ·
  **Sandhanam**, as part of the deployment-architecture review above.
  No CDN or cache-header strategy exists today for the Vite production
  build — a static SPA build served with long-lived immutable
  `Cache-Control` (content-hashed filenames already support this)
  materially cuts both load time for repeat visitors and origin server
  load, at effectively zero engineering cost relative to the win.
- [ ] **Consider Redis only if/when the backend scales to multiple
  replicas** · **Sandhanam**, tie this decision to the deployment-
  architecture review, not a standalone task. The two in-process caches
  above are correct and sufficient for a single instance; don't add
  infrastructure complexity ahead of an actual scaling need.
- [ ] **Support-mesh/slice pre-warming, exploratory** · **Reeban.** Not
  scoped yet — worth investigating whether the common
  "upload once, toggle through material/infill options" customer pattern
  (the same one `analysis_cache.py` already optimizes for on the DFM
  side) has an equivalent cheap win on the slicer side beyond what
  `SliceCache`'s exact-match key already covers.
- [ ] **Async job queue for slicing** · **unassigned, watch-and-raise.**
  Found 2026-08-10: every slice this session ran synchronously inside the
  HTTP request — a modest test file took 20-30+ seconds end to end,
  blocking the FastAPI worker handling it for the full duration. Not
  urgent at current traffic, but the concrete trigger to watch for:
  concurrent uploads becoming common, or slices regularly exceeding
  ~10-15s. Cheapest first step needs no new infrastructure — FastAPI
  `BackgroundTasks` + a poll endpoint; a real queue (Redis + RQ/Celery)
  is the right long-term shape once volume justifies the operational
  cost.
- [x] **Confirm whether the deploy platform sleeps the backend on idle**
  · **Sandhanam** — resolved by the 2026-08-19 platform switch: Render's
  free tier sleeps after 15 min idle by design (documented in
  `RENDER-DEPLOY.md`, not something to verify, a known constraint of the
  tier). If this becomes a real QA annoyance, the mitigation is already
  written down in `RENDER-DEPLOY.md`'s upgrade path (Render Starter,
  $7/mo, same 512MB but no sleep) rather than an uptime-ping workaround.

---

## 🟠 Phase 0 — foundation (cheap, compounding, currently unstaffed)

- [x] **P0-3 · Money as integers** · **Aniket** · ~2d. Every price field
  is still `Float`. Cheap now, expensive once `orders` has real volume —
  worth doing before real payments (P1-4) land on top of it.
- [ ] **P0-4 · Error tracking** — see Monitoring section above (Sandhanam).
- [x] **P0-7 · React Query** — done, see Caching section above (Naveen).
- [ ] **P0-2 · CI correctness gates** — see Cloud Deployment section above
  (Pavan decision → Sandhanam implementation).
- [ ] **P0-6 remainder** · **Pavan.** Run `prisma db push
  --accept-data-loss` to actually drop the `jobs`/`job_items`/
  `cart_items` tables and `order_items.jobItemId` column. Confirmed live
  already: all three tables are 0 rows, zero `order_items` reference a
  `jobItemId` — a confirmed-safe cleanup, just needs someone with DB
  write access to run it.

---

## 🟡 Phase 1, Wave 2 — queued, not staffed

Wave 1 is fully closed (see `PROGRESS.md`). These were deliberately
queued behind it, not dropped.

- [ ] **P1-4 · Payments & invoicing** 🔒 · **unstaffed — needs an owner.**
  BE+FE, ~6d. Design already exists in real detail:
  `docs/contracts/orders.md` §5 (endpoint shapes, webhook idempotency,
  a worked GST tax-breakdown JSON), `docs/tracks/TRACK-A-PLATFORM.md`
  A1-7, `docs/RISKS-AND-GOTCHAS.md` G-14 (GST place-of-supply) and G-30
  (KYC lead time). P1-1 (its hard dependency) is done, so this is now
  fully unblocked from an engineering standpoint — only staffing and
  Pavan's Razorpay merchant KYC application (paperwork-bound, days to
  weeks, worth starting now regardless of the code timeline) remain.
  Recommend Sandhanam once the monitoring/cloud items above are stable,
  given his P1-1 context on the exact trust boundary this attaches to —
  confirm with Pavan before reassigning him again.
- [ ] **P1-2 · Real sessions & authorization** 🔒 · **unstaffed.** BE+FE,
  ~5d. Today's mechanism is the `ids=` query-param stopgap from CRIT-2 —
  works, but doesn't survive a cleared localStorage or work across
  devices.
  **Narrower sub-gap closed 2026-08-18** (`fd848f2f`): the specific
  `Customer.userId`-dependent quote-ownership bug (real customers 403'd
  on their own quotes) is fixed, via email-matching instead of a stored
  relation — see the Quote/order lifecycle section above. The bigger
  thing this ticket is actually about — a real `ownerRef`/session-cookie
  model spanning `Project`/`QuoteLine`/`Order` so a guest's work survives
  a cleared localStorage or a different device, per
  `docs/TARGET-ARCHITECTURE.md` §4 — is still fully open.
- [ ] **P1-5 · Notifications** 🔒 · **unstaffed.** BE, ~4d. No
  transactional email at all — no order confirmation, no lead alert.
- [ ] **Send-to-production email handoff — new, not previously tracked,
  confirmed absent from every architecture doc (not just unbuilt).**
  Found via a live workflow test 2026-08-10, then explicitly checked
  against every doc under `docs/` (`grep -i "hand-off"` across all of
  them): the docs *do* describe a "human hand-off" — but it's a
  *customer*-facing one, routing a customer whose part failed DFM or is
  low-confidence to chat/call/email support (`ROADMAP.md` P2-9,
  `PRICING-ENGINE-SPEC.md` §6.4, `contracts/orders.md`'s
  `POST /projects/:id/request-help`). Nothing anywhere describes
  *internal staff* sending a job's STL + config to Fracktory's actual
  production side. This isn't unimplemented spec — it's a real
  operational need nobody has designed yet. Needs product scoping from
  Pavan (who receives it, what details, is it really email or a
  different mechanism — e.g. a shared drive/folder, a printer-queue
  system) before this is even a sized ticket. Bundle the scoping
  conversation with P1-5 above, since both need the same underlying
  email-sending capability built first regardless of the answer.
- [ ] **Disconnected quote lines — structural finding, needs a decision**
  · unassigned. Every call to `/pricing/calculate` creates a brand-new
  `QuoteLineItem`, never updates an existing one — confirmed live
  2026-08-10: a customer's own checkout and an internal reanalysis of the
  identical file produced two unrelated quote-line rows, and "accepting"
  a quote via `PATCH /quotes/{id}/status` has no relationship to whether
  an order already exists for that same part. There's no "quote accepted
  → order automatically created" pipeline, unlike what the older written
  `docs/contracts/orders.md` describes. Whether this needs fixing (e.g. a
  real edit-in-place quote flow) or is fine as-is (the direct
  configure→price→checkout path already works standalone) is a product
  question, not obviously a bug — flagging for a deliberate call rather
  than assuming either way.

---

## 🟡 Phase 2 — real gaps inside the phase the team is working

- [ ] **P2-1/2/3 · Estimator service (Tier 1 geometry engine)** 🔒 ·
  **unstaffed — largest unstarted chunk of engineering in the codebase.**
  BE+AM, ~16d combined. `apps/estimator` doesn't exist at all yet. The
  "slicer demoted to pluggable Tier 2 backend" architecture in
  `ESTIMATION-ENGINE.md` is still just a spec. Given "final stage, close
  fast," recommend Pavan explicitly decide whether this ships before or
  after launch rather than it sitting unstaffed by default — it's large
  enough that starting it late in the cycle vs. deferring it are very
  different bets.
- [x] **P2-11 (dispatch half) · Auto machine selection — done.**
  `machine_selection.py`'s cheapest-fits-and-is-compatible dispatch logic
  is live and verified (see `PROGRESS.md`). Kept here only to close the
  ticket ID out — no action needed.
- [ ] **P2-5 (leftover) · Upload-preview slice's hardcoded 20%/0.2mm** —
  still blocked on P2-1/2/3 above (needs a fast geometry-only estimate to
  replace the eager real-CuraEngine preview slice; no per-part config
  exists yet at raw-upload time to substitute in). Not a standalone task.

---

## 🟢 Phase 3/4 — deliberately deferred, listed for completeness only

Nothing here is urgent given P1/P2 aren't fully staffed: P3-0
(SLA/DLP/SLS/MJF/DMLS volume-based pricing, ~13d), P3-8 (STEP/IGES
ingestion — the actual fix for "an inch STL quotes 16,387× wrong"),
P3-1/2/4/5/9, P3-7. Sequencing already assumes these wait until Phase 1/2
close.

---

## 👤 Reeban (@ReebanAustrive) — pending

1. [x] **Print-time overestimate investigation — substantially resolved,
   re-verified 2026-08-10.** The 2026-08-04 finding (our app overestimated
   print time 1.3×–3.06× vs. real Fracktory) used `julia_basic`, a
   placeholder printer id with no real upstream counterpart — retired the
   same week `julia_250` became the real default (see "Reeban's PR #112
   fixed and merged" above). Re-ran the same methodology today against 6
   fresh real customer files (not synthetic), `julia_250`/PLA/Normal/20%
   infill/supports-on, real Fracktory 5.9.13 (`CuraEngine.exe` 5.9.2)
   vs. our live slicer-service (Linux CuraEngine 5.9.0): **time agreed
   within 0.0%–2.1%, mass within 0.0%–0.7%, computed price within
   0.0%–0.7%** across every file — caliper, Stanford Bunny, a random STL,
   a small Czech-named part, an enclosure cover, and a 3MF (converted to
   STL via trimesh for both sides; came back non-manifold, worth a DFM
   look separately). Full methodology and raw numbers in `PROGRESS.md`'s
   2026-08-10 entry. **One real, small residual gap found in the same
   pass**: our `material_quality.py`'s hardcoded PLA print temperature
   (205°C) doesn't match the real vendored `fracktal_pla_175.xml.fdm_material`
   (190°C) — didn't move today's numbers meaningfully for PLA, but worth
   reconciling all 14 materials' hardcoded temps against their real XML
   files rather than trusting they still match (bundle into item 2 below,
   same "our defs vs. the real ones" reconciliation work).
2. [ ] **Real per-variant quality profiles** (B4 → P2-5). `julia_250`/
   `volterra_300_alf` need `base_fracktal_printer`'s 7 global quality
   tiers vendored in — currently borrowing another variant's speeds.
   Naming already decided: `Normal`/`High`/`Ultra`, don't relitigate.
   Fold in the still-open "`profiles/quality/` real per-material/
   per-nozzle-size profiles exist but are never read" gap in the same PR.
3. [ ] **Split-plan for oversize parts** (remaining half of C1, backend/
   service). The bbox-fit + cheapest-machine dispatch is done
   (`machine_selection.py`) — what's still missing is the ceil-division
   split-plan into segments/seams for a part too big for any single
   available machine. No schema/UX decision made yet for how a
   multi-segment order is represented or priced.
4. [ ] **Material coverage decision** — bring back to Pavan which of
   Fracktory-5's `abs+`/`cf-abs`/`cf-pc`/`cf-petg`/`peek`/`plapluss`/
   `ultem9085` to actually support, and whether our own
   `fracktal_aquatek-bvoh`/`fracktal_cpe` (not upstream) stay.
5. [ ] **Seed real per-material DFM thresholds** (F3.4) — blocked on
   Pavan supplying real shop calibration numbers; build the admin-entry
   plumbing now against placeholder values so it's ready the moment real
   numbers land, don't fabricate numbers yourself.
6. [ ] **Product functional testing — slicer/DFM spot-check** (see
   Testing section above).
7. [ ] **Caching, exploratory** — support-mesh/slice pre-warming (see
   Caching section above).

---

## 👤 Sandhanam (@SandhanamK) — pending

0. [x] **`ParameterSet` schema — done 2026-08-11.** Both `ParameterSet`
   and `EngineConfigAudit` are live in `schema.prisma` and the database.
   Found while reviewing PR #126 (`fra-ops`): the tables already existed
   in the shared dev DB, byte-identical to the intended design, from
   somewhere in that branch's history — just never committed. Reconciled
   git to match reality (`prisma migrate resolve --applied`) instead of
   re-running the DDL. Nothing reads/writes either table yet — wiring
   `ParameterSet` into `pricing_engine.py`'s resolution chain, and
   `EngineConfigAudit` into `engine_config.py`'s write endpoints, is
   still open, unassigned follow-up.
0.5. [ ] **Payment history schema — status upgraded from "not started" to
   "started, undocumented, needs reconciling."** Found 2026-08-11 while
   reviewing PR #126: the live dev DB already has a `payments` table, a
   `PaymentStatus` enum, and integer-paise money columns on
   `orders`/`order_items`/`project_items`/`projects`/`quote_line_items`
   — matching this item's own already-designed shape — but **none of it
   exists in git, on any of this repo's 43 branches** (checked). `payments`
   has 0 rows; `orders.totalAmountPaise` is null/zero on all 10 real
   orders — unused scaffolding, not live data, so nothing is at risk, but
   nobody else can currently reproduce this schema from a clean clone.
   Needs Sandhanam (or whoever started this) to either finish and commit
   it properly, or confirm it's abandoned so it can be rolled back —
   Pavan to check in directly. Left untouched pending that call.
1. [ ] **Check in on the `backend` branch** (E1.3). ~10-minute
   conversation: ask that branch's author whether its
   `pricing_configurations` table is still relevant now that `Machine`/
   `MachineMaterial`/`processId` shipped — may be entirely superseded, in
   which case the task is just closing it out.
2. [ ] **Per-process DFM rules** (D3 → P4-2). SLA/DLP/SLS/MJF/PolyJet each
   need their own min-wall/trapped-volume/powder-escape/clearance
   thresholds (today everything uses FDM's numbers). Wire through the
   already-existing `DfmRule` table — no new schema needed. In the
   separate `DFM-Engine` repo.
3. [ ] **Tune process parameters with real shop numbers** (D2 → P4-7) —
   blocked on Pavan/finance supplying invoices, machine utilization, and
   measured recoat times so this can be back-tested against 2–3 known
   past jobs. Build the plumbing now against placeholders.
   **Update, 2026-08-10**: PEEK and ULTEM 9085's material physics data
   turned out to already exist, real, in the vendored `.xml.fdm_material`
   library (density/print-temp/bed-temp/cost all present) — they were
   just never seeded into the DB at all (13 materials live today, not the
   full 19 the vendored files actually cover). Not added in this pass —
   whether to add them (and the 5 further Fracktory materials we don't
   carry at all: `abs+`/`cf-abs`/`cf-pc`/`cf-petg`/`plapluss`) is the
   existing material-coverage decision below, a catalog call for Pavan,
   not a data-availability gap anymore. PA6 specifically still has no
   real Fracktal-branded file under any name.
   **DMLS stays quote-on-request only** until this calibration lands —
   do not wire it to auto-price.
4. [ ] **CPE material, no real data anywhere — Pavan.** The live DB has a
   "CPE" material row with no corresponding `.xml.fdm_material` file in
   our vendored tree or the real Fracktory 5.9.13 install — found
   2026-08-10 while reconciling all materials against real data (every
   other material got its density/temp/price corrected against real
   values in the same pass; CPE was deliberately left untouched rather
   than inventing numbers). Needs a call: source real physics/pricing
   data for it, or retire the row — worth checking whether it's ever
   actually been quoted against before deciding.
5. [ ] **DFM engine checks into pricing** (F4.2) — not a today-task, a
   "watch and raise it" trigger once there's enough real order volume to
   trust the comparison. Don't build speculatively now.
6. [ ] **Monitoring & observability** — see dedicated section above
   (P0-4, structured logging, incident alerting, health checks).
7. [ ] **Cloud deployment & architecture** — see dedicated section above
   (deploy env hardening, deploy-architecture review, CI gate, submodule
   pin discipline).
8. [ ] **Caching & performance** — see dedicated section above
   (`SliceCache` hit-rate measurement, CDN/`Cache-Control`, Redis-if-scaled
   decision).
9. [ ] **Admin console functional testing** — see Testing section above.

---

## 👤 Aniket (@aniketmukherjee-jpg) — pending

*Status update (2026-08-11): All assigned pending items completed and merged to `main` via commit `dc5a388d`.*

1. [x] **P0-3 · Money as integers** — completed and merged to `main` (`dc5a388d`, 2026-08-11). Integer minor unit (`*Paise`) fields added across Prisma schema, backend pricing engine, and frontend money utilities.
2. [x] **Internal portal functional testing** — completed and merged (`dc5a388d`, 2026-08-11). Verified quote builder overrides, quote status transitions (`draft->sent->accepted/rejected`), internal order list/detail views, and DFM fail-filter routing (`score < 30`).
3. [x] **Product decisions confirmed with Pavan (2026-08-10)**:
   - **DFM orientation UX default**: manual by default, auto-orient available via toggle. Confirmed as intended behavior.
   - **A1.7 screen recording**: explicitly **waived by Pavan** — not required as acceptance evidence.
4. [x] **InlinePartCard orientation badge re-hydration follow-up** — completed and merged (`dc5a388d`, 2026-08-11). `InlinePartCard.tsx` re-hydrates `appliedOrientation` state from `item.config.rotationXDeg/YDeg/ZDeg` on component remount.

---

## 👤 Naveen (@Naveenthesparrow) — pending

1. [ ] **Own the product functional testing pass** — see dedicated
   section above (driver for the customer-journey checklist, coordinates
   the other three portal checklists). **Status, 2026-08-11**: PR #131
   added `apps/frontend/src/__tests__/customerJourney.test.tsx` and
   `docs/CUSTOMER-JOURNEY-TEST-REPORT.md` — real, passing unit-test
   coverage over hand-built mock data (upload/DFM-gate/cart/checkout
   logic in isolation), merged for that value. That is **not** the same
   thing as this item, which asks for a live pass driving the actual
   running app across all four checklists (including the explicitly
   required cross-device/mobile check, not touched at all). A same-day
   live E2E audit (`docs/E2E-LIVE-AUDIT-2026-08-11.md`) drove the real
   app instead and found real gaps the mock-based suite couldn't have
   caught (precision/supports/orientation not reaching the internal
   order view). PR #131's branch was also cut before several live
   checkout bugs were found and fixed the same day (auth headers,
   `quoteLineId` propagation), so its own report predates them. Still
   open — needs an actual browser-driven pass, not more unit tests.
2. [x] **P0-7 · Adopt React Query** — done 2026-08-11 on
   `feat/fe-react-query-adoption` (`61af6b05`), see Caching section above.

---

## Suggested order (not strict sequence — items without a dependency can start immediately)

| Priority | Item | Owner |
|---|---|---|
| 1 | Admin bootstrap (`seed_admin.py`) | Pavan |
| 1 | Real pricing numbers (materials/machines/process params/datasheets) | Pavan |
| 2 | Product functional testing (4 checklists) | Naveen (driver) + Aniket + Sandhanam + Reeban |
| 2 | Monitoring/observability (Sentry, structured logs, incident alerts) | Sandhanam |
| 2 | Deploy env hardening + deploy-architecture review | Sandhanam |
| 3 | React Query adoption | Naveen |
| 3 | CDN/Cache-Control for frontend build | Sandhanam |
| 3 | `SliceCache` hit-rate measurement | Sandhanam |
| 3 | Money-as-integers (P0-3) | Aniket |
| 4 | Real per-variant quality profiles (+ reconcile material temps) | Reeban |
| 4 | Split-plan for oversize parts | Reeban |
| 4 | Per-process DFM rules | Sandhanam |
| — | P1-4 Payments, P1-2 Sessions, P1-5 Notifications | unstaffed, pick up after the above |
| — | P2-1/2/3 Estimator service | unstaffed, needs a ship/defer call from Pavan |

## Dependency map

```
Pavan: seed_admin.py run ──► unblocks admin-console functional testing (Sandhanam)
                          ──► unblocks real admin-console usage generally

Pavan: real pricing numbers ──► unblocks Sandhanam's D2/P4-7 tuning
                             ──► unblocks Reeban's material-coverage decision follow-through

Render GitHub App authorization ──► unblocks Sandhanam's deploy env hardening
                                 ──► unblocks deploy-architecture review
                                 ──► unblocks Sentry/monitoring wiring (same infra area)

Pavan: Razorpay KYC application ──► runs independently, in parallel with everything else,
                                     unblocks P1-4 from a business (not engineering) standpoint

Sandhanam: SliceCache hit-rate measurement ──► informs whether cache-key tuning is worth doing

Naveen: React Query adoption ──► reduces redundant reference-data GETs (materials/machines/
                                  processes/precision/infill) across the whole frontend

Reeban: split-plan for oversize parts ──► needed before Phase 3's larger multi-process
                                           pricing work can assume every part fits one machine
```
