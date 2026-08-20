# Fracktal OPS — Team Task Breakdown

**Status:** pending-only tactical board, restructured 2026-08-10,
**reconciled against real code/deploy state 2026-08-20** (every item
below re-checked against actual commits/live behavior — several that were
marked open were already fixed and undocumented, one was marked done but
only half-true; both classes corrected inline, with the confirmed-done
narrative moved into `PROGRESS.md`). Wave 1 (the launch gate) is fully
merged — P1-1/P1-3 (PR #110), Reeban's slicer integration (PR #123), P1-6
(PR #117), P1-7/P1-8 (PR #109/#107) — and the pre-handoff live-flow
testing pass that followed (CRIT-8 through CRIT-12, admin bootstrap, auto
machine-selection visibility) is also closed. **All of that history now
lives in `docs/PROGRESS.md`, not here** — this file only lists what's
still open, each with a named owner. If you're looking for what already
shipped, or why a decision was made, go there.

**Read the reliability decision below before assigning anything new** —
`slicer-service`/`dfm` crashed twice on Render's free tier 2026-08-19, the
$50/mo vs $75/mo Render Standard upgrade call is still open, and it
affects how confidently a couple of the audit findings further down
should be staffed.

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

## 🔴 OPEN DECISION — Render reliability, blocking confident delegation of several items below

**This is the single most important thing to read before assigning new
work from this doc.** Both `slicer-service` and `dfm` crashed for real on
Render's free 512MB tier on 2026-08-19 (see "Slicer-service reliability
incidents" in the Cloud Deployment section below for the full incident
detail) — genuine memory-pressure OOMs, not hangs, auto-recovering in
under a minute each time. **Pavan's call on 2026-08-19 was to accept the
risk for now during test-mode QA** rather than upgrade immediately. That
decision is under active reconsideration (as of 2026-08-20) and not yet
final — **do not staff work that assumes a specific outcome until this
resolves.**

**The decision itself**: upgrade `slicer-service` + `dfm` only to Render
Standard (~$50/mo total, 2GB RAM each) vs. upgrade all three services
including `backend` (~$75/mo total, since `backend` has had zero crashes
and no heavy in-process compute — the $75 option is defensible as
uniform-tier simplicity, not because `backend` shows any sign of needing
it). **Still open — Pavan is taking time on this**, deliberately not
being pushed to a snap decision.

**Client-side rendering was researched and rejected as an alternative
fix**, 2026-08-19/20 — two research agents independently concluded:
moving DFM/slicing compute into the browser doesn't fix the underlying
problem, because `docs/ESTIMATION-ENGINE.md`'s own two-tier design
requires the real CuraEngine slice (Tier 2) to stay server-side
permanently as the only source of a server-authoritative, non-spoofable
price (P0-1's founding rule: a customer can never supply their own
price). DFM's score gates a *routing* decision, not a dollar figure, so
client-side DFM computation carries a bounded, more-recoverable risk than
client-side pricing — but building a client-side DFM pre-check would be
new engineering work that doesn't address today's server-side crash
either way. **Conclusion: upgrading the Render tier is the correct fix,
not a stopgap** — cheaper and faster than any client-side migration or an
AWS move at this traffic level. Full research detail available on
request; not yet written into a doc of its own.

**What this blocks**: the full-codebase audit's `apps/slicer-service` and
`apps/dfm` "High/scaling" and "High/tradeoff" findings (async-offload the
blocking subprocess/sync-call pattern, add a concurrency guard, cap
auto-orient's ~42× ray-index-rebuild cost) are real and worth fixing
regardless of tier — but sizing the *concurrency guard* specifically
depends on how much headroom the eventual tier gives, so that one
sub-item should wait. Everything else in those two audit sections can
start now without waiting on this call.

**Also still blocked on credentials, unrelated to the tier decision**:
real Razorpay test-mode API keys and Mailtrap SMTP credentials. Both are
one signup away, not engineering work.

**Ownership note, 2026-08-20**: the Render tier upgrade itself and both
credential signups above all require founder-level account
access/billing authority — **Pavan is handling these three directly, not
delegating them** to the team assignments below. Full research backing
the tier-vs-client-side question now lives in
`docs/CLIENT-SIDE-RENDERING-RESEARCH.md` (recommendation: Render Standard
upgrade for `slicer-service`+`dfm`, $50/mo, client-side rendering
rejected as a fix). Nothing below is blocked on waiting for these three —
they're independent, parallel actions on Pavan's side while the team
picks up everything else.

---

## ✅ Live DFM double-gate bug — fixed 2026-08-20 (agent-crew wave 1)

Was a real, currently-live bug on ordinary FDM orders, not a future
multi-process concern — `InlinePartCard.tsx`'s Confirm button was gated
by both a stale upload-time DFM badge and the accurate Calculate-time
verdict. Fixed, and the investigating agent traced further than the
original scope: found `InlinePartCard`'s own "place order" button is
dead code — the real order-placing gate lives in `CustomerHomePage.tsx`
and had the identical bug, fixed alongside it (the first fix alone would
have changed nothing for a real order). A material-aware DFM re-check
after the material wizard step was also added, replacing the stale badge
with a real one instead of just hiding the old bug. Full trace in
`docs/DFM-SEQUENCING-AND-PROCESS-PLAN.md` Part 1–2, fix detail in
`PROGRESS.md`.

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
**✅ Residual gap fixed 2026-08-20 (agent-crew wave 1)**: `customer.py`'s
`place_order`/`checkout` "legacy flow" now delegates to the shared
`create_order_from_quote_lines` instead of its own inline copy — inherits
the clean `409` behavior. See `PROGRESS.md`.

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
**Two of three sub-items fixed 2026-08-20 (agent-crew wave 1)**: the
hardcoded flat-18% GST literal is now a single named constant on both
sides (`DEFAULT_GST_RATE` backend, a matching constant in `money.ts`
frontend) instead of 6 scattered copies — still a placeholder, not real
GST/place-of-supply logic, just no longer duplicated; "pay later"
admin-flag gating is live via a new `PAY_LATER_ENABLED` `EngineSetting`
(a single global flag — the roadmap doc's "admin-set account flag"
wording is genuinely ambiguous about whether it meant global vs.
per-customer, flagged explicitly rather than resolved unilaterally, see
`PROGRESS.md`). **Still open**: invoice PDF generation — held for wave 2,
needs a real template/library decision, not something to fabricate. —
**Aniket**. **Separately**: the Razorpay test-mode key signup remains
Pavan's directly (see the reliability-decision section above), same for
eventual live-mode KYC keys.

**🟢 SMTP — code was already complete, just never configured.**
`app/services/email.py`'s `send_email()` has a full real-send path (3
real call sites: quote-sent, order-confirmation, send-to-production) with
a safe log-only fallback — the only gap was that no `.env` existed in
`apps/backend` at all, so every send silently fell back to log-only.
**This is a credentials task, not a code task — Pavan is signing up for
a free Mailtrap Email Sandbox directly** (see the reliability-decision
ownership note above; instant, no KYC, gives a fake inbox that captures
sends without delivering to real recipients). Nothing for the team to do
here until those `SMTP_*` values land in `apps/backend/.env`.

**✅ P1 — guest checkout → real account permanent-orphan gap, fixed
2026-08-20 (agent-crew wave 1, see `PROGRESS.md`).** Full
guest flow (upload → project → price → confirm-order → checkout, zero
auth header) works end-to-end and produces a real, correctly-priced
order — verified live. But `Customer.userId` is never written anywhere,
so a customer who registers later with the same email sees zero past
orders (`GET /api/customers/orders/all` returns nothing). **Do not build
the full P1-2 session/`ownerRef` redesign for this** — a smaller,
already-proven pattern closes it: the same query-time, case-insensitive
email-matching approach already shipped live for quote ownership
(`fd848f2f`, 2026-08-18) extends cleanly to `customer.py`'s
`list_orders` — a single `OR` clause matching either `userId` or an
unlinked order's `Customer.email` against the caller's own email, no
schema change, no migration. Explicitly does NOT solve a guest who never
registers at all and clears `localStorage` — that stays the separate,
legitimately-bigger, still-unstaffed P1-2 ticket below. Extends cleanly
to `customer.py`'s `list_orders`, same file, matching pattern.

**✅ New, better complement to the fix above — optional account creation
at checkout, fixed 2026-08-20 (agent-crew wave 1).** An opt-in "create a
password to track your orders" checkbox now lives directly in the
checkout form, unchecked by default. If set, a real `User` account is
created in the same request as the order, `Order.userId` is set directly,
and the customer is auto-logged-in via a JWT in the response (matching
the app's existing `access_token`+`user` auth-response shape everywhere
else — a cross-agent contract mismatch on this exact point was caught and
fixed during integration review, see `PROGRESS.md`). If the checkout
email already belongs to a registered account, the response signals it
distinctly and the frontend prompts a login instead of erroring. The
email-matching fix above remains a safety net for anyone who skips this
and registers separately later.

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

**🟢 DFM's recommended orientation is wired correctly and opt-in by
deliberate product decision, not an open question.** Live-verified the
full pipeline is real: applying a DFM recommendation produces a
genuinely different, correctly-directional price (a forced 90° rotation
on `boomerang.stl` jumped price +21% from new overhang/support; DFM's
actual recommendation on `strong_universal_wall_hook_vcd.stl` correctly
nudged price down, matching DFM's own small predicted improvement).
`orientationUtils.ts`'s `DEFAULT_ORIENTATION_MODE = 'manual'` means a
customer who never notices the recommendation card and clicks "Apply"
still prices at rotation `(0,0,0)` — **but this is confirmed intended
behavior, not an unresolved wiring gap**: Pavan confirmed "manual by
default, auto-orient available via toggle" as a product decision
2026-08-10 (see Aniket's completed items below). No action needed unless
someone wants to reopen that call.

**🟡 P2 — `.3mf` accepted at upload, always fails at pricing.** Both
the customer and internal file pickers list `.3mf` as accepted, and
`upload.py` stores it successfully — but `slicer-service`'s `/analyze`
hard-rejects anything that isn't `.stl` (`400 "Only STL files are
supported"`), which `pricing.py`'s `/calculate` turns into an
unconditional `500`. A customer can upload a `.3mf` and believe it
worked; it can never be priced. Also: `upload.py`'s DFM step silently
returns `(None, None)` on the same rejection with no error surfaced at
all (worse than the slicer path, which does report `analysisError`). —
**Reeban**, assigned 2026-08-20 (slicer/upload domain)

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
manufacturing quoting tool is a product question for Pavan, not something
this sweep should resolve unilaterally. The only genuinely untested gap left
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
- [x] **"Projects" sidebar item was unlabeled/confusing.** ✅ Fixed
  2026-08-17 (`e4425a76`) — hover tooltip added. See `PROGRESS.md`.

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
  for every part regardless of destination process. Fully researched and
  scoped 2026-08-20** — see `docs/DFM-SEQUENCING-AND-PROCESS-PLAN.md` for
  the full per-check verdict table, a corrected architecture assumption
  (wiring the existing `DfmRule` table alone is NOT enough — `apps/dfm`
  itself has zero process concept, so the customer-visible score would
  stay FDM-shaped regardless of backend pricing-gate config), a real
  scoring-model trap found in the process (disabling FDM-only checks for
  SLS silently shrinks Support Risk's point ceiling from 30 to ~18 unless
  explicitly handled), and one confirmed-dead field (`clearance` is
  hardcoded to `999.0` and can never fire, for any process, today —
  ✅ **fixed 2026-08-20**: removed entirely rather than patched with a
  fabricated measurement, after confirming its only candidate data source
  is already fully used by a different check, `powder_escape` — see
  `PROGRESS.md`). Phased plan: Phase 1 (numbers-only, low effort) →
  Phase 1.5 (properly disable FDM-only checks with visible "N/A"
  reporting) → Phase 2 (real SLS/MJF powder-escape geometry logic,
  genuine new engineering). Not urgent today (FDM is the only live
  orderable process). **Still open**: Reeban owns the `apps/dfm`-side
  changes (Phase 1's `process_family` parameter + threshold table), in
  the `DFM-Engine` submodule — held back from the 2026-08-20 agent-crew
  wave since it's a separate repo.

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
- [~] **P0-7 · Adopt React Query on the frontend — correction, was marked
  done, actually half-adopted.** `useReferenceData.ts` (`61af6b05`,
  2026-08-11, Naveen) built a real `useQuery`-backed hook for reference
  data (materials/machines/processes/precision/infill) with its own test
  coverage — but the full-codebase audit (2026-08-19) confirmed it has
  **zero real consumers**: every customer/admin page still reads the same
  data through `adminStore`'s independent fetch + near-duplicate
  field-mapping + `localStorage` persistence, so a fix in one path has to
  be manually re-applied to the other. **Partially closed since**:
  `db150765` (2026-08-19) built a *separate* hook file,
  `useInternalData.ts`, and genuinely wired all 7 internal portal
  list/detail pages onto it (with real cache invalidation on mutation) —
  so the internal portal's own duplicate-fetch problem is now actually
  fixed. `useReferenceData.ts` itself (customer/admin side) is still
  unconsumed. — *owner: Naveen, finish wiring `useReferenceData.ts` into
  the customer/admin pages that still read `adminStore` directly.*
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
- [~] **P0-7 · React Query** — half-done, see Caching section above
  (Naveen; internal portal side done via `db150765`, customer/admin side
  still open).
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

- [x]/[ ] **P1-4 · Payments & invoicing — largely superseded, stale as
  written.** The core engineering work this ticket described is **done**:
  a full Razorpay TEST-mode integration shipped 2026-08-18 (`b0fdfa24`) —
  payment-intent creation, webhook signature verification + idempotent
  dedup, `pending_payment → paid` transition, `CheckoutPage.tsx`'s real
  Checkout.js widget — 99/99 backend tests green, verified live to fail
  cleanly (`503`, not a crash) with no credentials configured. Same code
  ships to production later; swapping test → live Razorpay keys is the
  only change needed once KYC clears. **Still genuinely open** (not
  staffing — the code exists): real GST/place-of-supply tax logic (kept
  as the existing hardcoded flat 18%), invoice PDF generation, "pay
  later" admin-flag gating, and — the one actual blocker — **real
  test-mode Razorpay API keys** (free signup, no KYC needed for test mode
  specifically) to exercise the live checkout-to-paid flow for real; the
  code is finished but unexercised beyond the mocked test suite. Real
  production KYC-gated live-mode keys remain blocked exactly as before,
  independent of the code. — *owner: whoever picks up the Razorpay
  signup + the 3 remaining code gaps; not the "6d unstaffed BE+FE" scope
  this line originally described.*
- [ ] **P1-2 · Real sessions & authorization** 🔒 · **unstaffed.** BE+FE,
  ~5d. Today's mechanism is the `ids=` query-param stopgap from CRIT-2 —
  works, but doesn't survive a cleared localStorage or work across
  devices.
  **Two narrower sub-gaps now closed/scoped, same email-matching
  pattern**: quote ownership (`fd848f2f`, 2026-08-18) and order
  ownership (scoped 2026-08-20, assigned to Sandhanam — see the guest
  checkout item above). **What's left in THIS ticket after both**: purely
  the case of a guest who never creates an account at all and clears
  `localStorage` or switches devices — no email exists to match against,
  so email-matching can't help; a real `ownerRef`/session-cookie model
  spanning `Project`/`QuoteLine`/`Order` (per `docs/TARGET-ARCHITECTURE.md`
  §4) is the only real fix for that narrower remaining case. Still fully
  open, still unstaffed — but smaller in scope than originally written,
  now that the two account-linkage sub-gaps are handled separately.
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
0.5. [x] **Payment history schema — resolved.** The 2026-08-11 finding
   (real `payments` table/`PaymentStatus` enum/paise columns live in the
   dev DB but committed nowhere) is now moot: both are confirmed present
   in `schema.prisma` on `main` today (`model Payment`, `enum
   PaymentStatus`, `totalAmountPaise` et al.), landed as part of the
   2026-08-11 money-as-integers work (`dc5a388d`) and the 2026-08-18
   Razorpay test-mode integration (`b0fdfa24`) that actually reads/writes
   `db.payment` now. No reconciliation action needed.
1. [ ] **Check in on the `backend` branch** (E1.3). ~10-minute
   conversation: ask that branch's author whether its
   `pricing_configurations` table is still relevant now that `Machine`/
   `MachineMaterial`/`processId` shipped — may be entirely superseded, in
   which case the task is just closing it out.
2. [x] **Per-process DFM rules** (D3 → P4-2) — your backend half is
   **done** (2026-08-20, agent-crew wave 1: the dead `clearance` field
   was removed). The `apps/dfm`-side changes (Phase 1's `process_family`
   parameter + threshold table, separate repo) are Reeban's, still open.
   See `docs/DFM-SEQUENCING-AND-PROCESS-PLAN.md`.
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

## 👤 Aniket (@aniketmukherjee-jpg) — no open items, check with Pavan

Everything previously assigned to Aniket was completed and merged
2026-08-11 (`dc5a388d`): P0-3 money-as-integers, internal portal
functional testing, the DFM-orientation-default and A1.7-screen-recording
product-decision confirmations, and the `InlinePartCard` orientation
badge re-hydration fix. Full detail in `PROGRESS.md`'s 2026-08-11 entry.

**Now assigned, 2026-08-20**: the P1-4 remainder (GST reconciliation,
invoice PDF, pay-later gating — see Wave 2 section above) and the new
optional "create password at checkout" feature (see guest-checkout item
above) — both touch the same checkout-adjacent files.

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
2. [~] **P0-7 · Adopt React Query** — hook built 2026-08-11 on
   `feat/fe-react-query-adoption` (`61af6b05`), but confirmed
   2026-08-19 to have zero real consumers on the customer/admin side
   (internal portal side separately fixed via `db150765`) — see Caching
   section above for the corrected status. Still open: wire
   `useReferenceData.ts` into the customer/admin pages that still read
   `adminStore` directly.

---

## Suggested order (not strict sequence — items without a dependency can start immediately)

| Priority | Item | Owner |
|---|---|---|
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

---

## 🤖 Agent-crew execution — wave 1 done, 2026-08-20

**Pavan's call, 2026-08-20**: engineering/code-level items were executed
directly via 5 parallel coding agents rather than queued for the human
team. **Functional testing, credential signups, the Render tier upgrade,
and anything needing a real product judgment call stayed with the team**
— those aren't things an agent can responsibly self-verify.

**Wave 1 complete and pushed to `main`.** Full detail — what each of the
5 agents covered, the git-worktree-isolation failure and the shared-
working-directory fallback that required, the cross-agent API-contract
bug found at integration review, and the final verification numbers
(160/160 backend tests, 45/45 frontend tests, `tsc -b` clean) — is in
`docs/PROGRESS.md`'s 2026-08-20 "agent-crew wave 1" entry. Every item
below that wave covered has been updated/removed from the open list
accordingly.

**Wave 2, still deliberately not launched** (either cross-repo (the
`DFM-Engine` submodule) or need real domain/product judgment a coding
agent shouldn't guess at): the DFM auto-orient/Trapped-Cavities fix and
DFM per-process Phase 1 (`apps/dfm`, separate repo — Reeban), the `.3mf`
upload bug and real per-variant quality profiles (needs physical
printer-speed data — Reeban), invoice PDF generation (Aniket's P1-4
remainder, now the only piece of it still open).

---

## 📋 Delegation plan — 2026-08-20, confirmed

**Ownership split, confirmed 2026-08-20**: the Render tier upgrade and
both credential signups (Razorpay test-mode, Mailtrap SMTP) require
founder-level account access — **Pavan is doing these three directly**,
not delegating them. Everything else below is assigned to the team and
is *not* blocked on Pavan's three items — start now.

**✅ Fixed 2026-08-20 via agent-crew wave 1** (was on this table, now in
`PROGRESS.md`): `useReferenceData.ts` adoption (partial, see
apps/frontend note above), the backend hardening batch, the frontend
cleanup batch, the live DFM double-gate Confirm bug, the guest-checkout
email-matching fix, the create-password-at-checkout feature, the
`DfmRule`/`clearance` backend half of the DFM per-process plan, and GST
+ pay-later gating (part of the P1-4 remainder).

**Still open:**

| Item | Owner | Notes |
|---|---|---|
| **Trapped Cavities severity fix + auto-orient ~42× ray-index-rebuild cost** | Reeban | This week's top priority — directly cuts DFM memory pressure regardless of tier. In the `DFM-Engine` submodule repo — held back from wave 1 for exactly this reason. |
| Code-splitting (single 1.8MB JS chunk) | Sandhanam | Bundle with his CDN/Cache-Control item |
| `.3mf` accepted-at-upload-always-fails-at-pricing bug | Reeban | Upload/slicer domain, held back from wave 1 (needs a product call on reject-vs-convert) |
| Real per-variant quality profiles + material temp reconciliation | Reeban | Already queued, needs physical printer-speed data |
| Invoice PDF generation (last piece of the P1-4 remainder) | Aniket | Held back from wave 1 — needs a template/library decision |
| Product functional testing — 4 checklists | Naveen (driver) + Aniket + Sandhanam + Reeban | Top stated priority — more relevant than ever now that wave 1's changes need a real browser-driven pass, not just green tests |
| Rotate Supabase `service_role` key | Sandhanam, needs Pavan's go-ahead | Flagged since the original deploy plan |
| DFM per-process plan — Phase 1 (`apps/dfm` process-family param + thresholds) | Reeban | In `DFM-Engine` submodule |

**Sequenced after Pavan's tier call, not before**: DFM/slicer-service
concurrency-guard sizing (right-sizing needs to know the RAM headroom),
any further infra spend decisions, deployment-architecture review
sign-off.

---

## 🔍 Full-codebase audit — 2026-08-19

Five agents ran in parallel (backend, frontend, slicer-service, DFM, and a
cross-cutting docs/architecture pass), each reading the relevant docs
first, then auditing actual code for tradeoffs, scaling issues, latency
issues, bugs, and engineering-principle violations **not already tracked
elsewhere in this file or in `RISKS-AND-GOTCHAS.md`**. Triggered by the
same day's real slicer-service/DFM production crashes — the two services
already known to have crashed got the deepest, most targeted passes.
Not yet triaged into the priority table above; pick items up by area,
most severe first within each. File:line references are from the
2026-08-19 audit pass — re-verify before acting, code moves.

### apps/backend

**✅ Fixed 2026-08-20 (agent-crew wave 1, see `PROGRESS.md`)**:
`create_dfm_rule`'s `processFamily` bug, the `dfm-rules` filter bug, the
admin CRUD `GET /` auth/redaction gap, the `Order.subtotal` lost-update
race, the DFM-threshold `EngineSetting` divergence, the dead `clearance`
field (removed, not patched), the sequential-DFM-slicer-calls latency
bug, `remove_item_from_order`'s missing Paise recompute, and the missing
login rate limiting. Each item below is left in place for the original
bug description/evidence; treat a struck item's checkbox below as
historical record, not an open task.

**Still open, not covered by wave 1** (not assigned yet): the synchronous
Supabase-client blocking-event-loop issue, zero `@@index` on FK columns,
synchronous SMTP/Razorpay blocking, the copy-pasted resolve-by-id/label/
keyword logic, DFM's analysis cache not being reused across the
upload/Calculate double-call, and `get_current_user`'s redundant DB
round-trip.

- [ ] **High/bug** `create_dfm_rule` computes the resolved `processFamily`
  but the actual `.create()` call re-derives a fresh `model_dump()` from
  the request body instead of using it — any DFM rule created with a
  `processId` but no explicit `processFamily` silently saves as
  `processFamily=None`, which `dfm_rules_for()` treats as the global
  catch-all, so the rule applies to every process instead of the one
  it was scoped to. `app/api/routes/engine_config.py:293-298` — compare
  the correct pattern in `create_process_parameter` two functions above.
- [ ] **High/bug (concurrency)** Lost-update race on `Order.subtotal`:
  `create_order_from_quote_lines` does an unguarded read-modify-write
  (`new_subtotal = existing_order.subtotal + subtotal`, then a separate
  `update()`) with no transaction/row lock — two concurrent confirms for
  the same project (double-click, or the guest-adds-more-parts flow)
  silently drop one addition, no error anywhere.
  `app/services/orders.py:103-124`.
- [ ] **High/bug+engineering-principle** The DFM pass/fail threshold is
  hardcoded as a literal in `pricing.py`'s `/calculate` gate and as a
  module constant in `projects.py`, but correctly read from
  `EngineSetting.DFM_MIN_SCORE` in `orders.py`/`customer.py`'s checkout
  path. All four agree only because the seeded default is 30 — editing
  `DFM_MIN_SCORE` via the admin console (which is fully supported) makes
  quote calculation and project-routing silently diverge from what
  checkout actually enforces. `app/api/routes/pricing.py:546-548`,
  `app/api/routes/projects.py:18` vs. `app/services/orders.py:64-79`.
- [ ] **High/scaling** `storage_service.py` and `pricing.py`'s direct
  Supabase download both use the **synchronous** `supabase-py` client
  with no `await`/threadpool offload — since uvicorn runs a single
  process, every upload and every price calculation blocks the entire
  event loop for the full network transfer of an up-to-50MB file,
  stalling unrelated customers' requests. `app/services/storage_service.py:40-71`,
  `app/api/routes/pricing.py:186-191`.
- [ ] **High/scaling** Zero `@@index` on any foreign-key/lookup column in
  the whole schema (`Order.projectId/userId`, `QuoteLineItem.customerId/
  orderId/projectId`, `UploadedFile.geometryHash`, `Payment.orderId`,
  etc.) — invisible at current volume, becomes full sequential scans on
  every order/checkout as tables grow. `prisma/schema.prisma`.
- [ ] **High/latency** The slicer and DFM calls inside `/pricing/calculate`
  are independent (DFM analyzes the same raw bytes, doesn't depend on the
  slicer's response) but run as two sequential `await`s instead of
  `asyncio.gather` — `upload.py`'s equivalent pair already does this
  correctly. Roughly doubles wall-clock latency on the single most
  latency-sensitive customer-facing endpoint. `app/api/routes/pricing.py:432-544`.
- [ ] **Medium/bug** `GET /api/admin/engine/dfm-rules?processId=` computes
  its `where` filter and never passes it to `find_many()` — always
  returns every rule for every process regardless of the query param.
  `app/api/routes/engine_config.py:250-257`.
- [ ] **Medium/bug (auth gap/info exposure)** Every admin CRUD router's
  `GET /` list endpoint requires no auth (only POST/PATCH/DELETE are
  role-gated) — `machines.py` leaks every machine's `costPerHour`,
  `materials.py`'s admin list leaks `marginPercent`/`pricePerArea`/
  `startupCostBase`/`machineCostPerHour` for every material, and its
  *public* catalog endpoint (meant only for the customer-facing dropdown)
  returns the same unredacted fields to anonymous visitors too — the
  redaction pattern `pricing.py`'s `PriceResponse` already applies for
  non-staff callers was never applied here.
  `materials.py:18-34,78-93`, `machines.py:84-97`, `processes.py:39-51`,
  `infill.py:55-56`, `precision.py:57-58`.
- [ ] **Medium/bug** `remove_item_from_order` recomputes `subtotal`/
  `taxAmount`/`totalAmount` but never their `*Paise` counterparts —
  `create_payment_intent` reads `totalAmountPaise` first, so a Razorpay
  intent can be created for the stale pre-removal amount while the
  displayed float total is correct and lower. `app/api/routes/customer.py:826-844`.
- [ ] **Medium/latency** Synchronous SMTP (`smtplib`) and the sync
  Razorpay SDK are both called with no `await`/offload from inside async
  route handlers — a slow/unreachable SMTP server or Razorpay API call
  blocks every other in-flight request for up to the timeout.
  `app/services/email.py:57-63`, `app/services/payments.py:62`.
- [ ] **Medium/engineering-principle+scaling** The same "resolve by id,
  label, or keyword" matching logic (fetch-all-then-Python-filter) is
  copy-pasted independently in `pricing.py` (5×), `customer.py`, and
  `orders.py` instead of shared — real scaling cost on the pricing hot
  path once these tables grow past a handful of rows.
  `app/api/routes/pricing.py:211,244,288,381,402`.
- [ ] **Medium/tradeoff+latency** The DFM engine is called twice per
  upload-to-quote lifecycle (upload preview, then price-calculate) with
  the full file re-transmitted both times — neither call takes advantage
  of `apps/dfm`'s own SHA-256-keyed analysis cache built for exactly this.
  `app/api/routes/upload.py:56-70` vs. `app/api/routes/pricing.py:503-544`.
- [ ] **Medium/bug (security, new gap not in G-22)** No rate limiting or
  lockout on `/api/auth/login`, `/internal/login`, or `/admin/login` —
  the one surface where a brute-forced account directly controls pricing
  config. `app/api/routes/auth.py:213-444`.
- [ ] **Low/tradeoff** `get_current_user` does a full DB round-trip on
  every authenticated request purely to re-derive fields already in the
  JWT (apart from `phone`/`company`). `app/api/routes/auth.py:85`.

### apps/frontend

**✅ Fixed 2026-08-20 (agent-crew wave 1, see `PROGRESS.md`)**: the
`CheckoutItemThumbnail` remount bug, the DFM auto-orient triple-fire
pricing calls, the `ModelViewer` stale-load race, the missing
ErrorBoundary (app root + a narrower one around the 3D viewer), the
blob-URL leaks in both `InlinePartCard.tsx` and `CheckoutPage.tsx`, and
the hardcoded GST duplication (now one shared constant). The
`useReferenceData.ts` zero-consumers gap is **partially closed** — 5
admin pages migrated (`AdminMachines`/`AdminMachineMaterials`/
`AdminMaterials`'s Fracktal tab/`AdminInfill`/`AdminEngine`), with a real
latent bug caught and fixed in the process (the query hook's mapper was
missing 4 machine fields the edit form needs). `InternalQuoteBuilder.tsx`
and the "Generic Materials" tab (no backend route exists for it) were
deliberately left on `adminStore.ts` — out of scope / not applicable.

**Still open, not covered by wave 1**: code-splitting (bundle with
Sandhanam's CDN/Cache-Control item), the missing Web Worker for large-STL
math, `internalQuoteStore`'s unbounded `localStorage` growth, inconsistent
API-calling patterns, `.backup_design` dead-code cleanup.

- [ ] **High/tradeoff+scaling** The entire `useReferenceData.ts`
  react-query layer (`useMaterialsQuery`/`useMachinesQuery`/
  `useProcessesQuery`/`useInfillOptionsQuery`/`usePrecisionOptionsQuery`/
  `useAllReferenceData`/`useMachineMaterialsQuery`) has **zero real
  consumers** — every page still reads the same data via `adminStore`'s
  independent fetch + near-duplicate field-mapping + localStorage
  persistence. A fix landed in one path has to be manually re-applied to
  the other. This is exactly the item already listed above as "Naveen:
  React Query adoption" — the hook layer was built but never wired in.
  `src/hooks/useReferenceData.ts` vs. `src/store/adminStore.ts:495-519`.
- [ ] **High/bug** `CheckoutItemThumbnail` is defined as a nested function
  inside `CheckoutPage`'s render body — a new component type on every
  render, so every keystroke in the checkout form unmounts/remounts every
  item thumbnail (re-resolving blob URLs/IndexedDB, tearing down and
  reinitializing each embedded WebGL canvas). `src/pages/customer/CheckoutPage.tsx:212-317,738`.
- [ ] **High/bug** Applying or reverting a DFM auto-orient recommendation
  can fire up to three independent, unguarded real `/pricing/calculate`
  slice calls for one click — `handleApplyOrientation`/
  `handleRevertOrientation` each call `onConfigChange` twice with
  identical args (literal copy-paste), and a separate `useEffect` on
  `appliedOrientation` change fires a third, independent
  `calculatePrice()` call. No in-flight dedup anywhere in the chain —
  directly the G-19 idempotency gap. `src/components/parts/InlinePartCard.tsx:297-326,574`,
  `src/store/customerJobStore.ts:315-345`.
- [ ] **High/scaling** `internalQuoteStore`'s `internalQuotes`/
  `internalOrders` arrays are read by nothing (the list pages moved to
  `useInternalData.ts`'s react-query hooks) but still grow on every
  `createQuote()` call and persist to `localStorage` unbounded.
  `src/store/internalQuoteStore.ts:170-203,727-731`.
- [ ] **High/bug+engineering-principle** No React ErrorBoundary exists
  anywhere in the app — a render exception in the 3D viewer (arbitrary
  user-uploaded geometry) or elsewhere takes the whole SPA to a blank
  white screen with no recovery, including on the public unauthenticated
  `/dfm-check` surface.
- [ ] **Medium/scaling (confirmed live, not stale)** `npm run build`
  still produces a single 1,837KB JS chunk (499KB gzip) — zero
  code-splitting anywhere in the router, so the public `/dfm-check` tool
  and login pages ship the entire admin console + three.js on first
  load. `src/App.tsx:19-56`.
- [ ] **Medium/latency** No Web Worker anywhere in the codebase —
  per-triangle surface-area/volume math in `stlAnalyzer.ts`/
  `ModelViewer.tsx` runs synchronously on the main thread with heavy
  per-triangle object allocation, guaranteed to freeze the UI on large
  files per G-3's own stated ~2M-triangle ceiling.
  `src/lib/stlAnalyzer.ts:104-129`, `src/components/quote/ModelViewer.tsx:560-568`.
- [ ] **Medium/bug** `ModelViewer`'s STL-load effect has no cancellation
  guard keyed to `fileUrl` — a slower stale load's callback can overwrite
  a newer, faster load's geometry/state if the file changes quickly,
  silently showing the wrong model. `src/components/quote/ModelViewer.tsx:523-612`.
- [ ] **Medium/engineering-principle** Hardcoded 18% GST duplicated in 4
  frontend locations on top of the backend's own hardcode (G-14) — the
  documented compliance fix now needs 5 coordinated edits instead of 1.
  `customerJobStore.ts:488,527`, `internalQuoteStore.ts:612`,
  `CheckoutPage.tsx:371`.
- [ ] **Medium/engineering-principle** At least four different
  backend-calling patterns coexist (the shared `apiClient`, ad hoc
  `axios.create()` instances re-implementing the same auth interceptor
  by hand, raw `axios.*` with manually-attached headers, raw `fetch()`
  with manually-attached headers), plus `VITE_BACKEND_URL ||
  'http://localhost:8001'` copy-pasted across 12+ files instead of
  living once — the exact failure mode `vite.config.ts` already
  documents having happened once (an env-var slip breaking half the
  app's requests).
- [ ] **Low-medium/bug** `URL.createObjectURL` blob URLs created with no
  matching `revokeObjectURL` in either call site — leaks on every
  recompute/remount (compounded by the `CheckoutItemThumbnail` finding
  above). `InlinePartCard.tsx:516-524`, `CheckoutPage.tsx:220-224,240`.
- [ ] **Low/doc-staleness** `apps/frontend/.backup_design/` — 176KB of
  committed, unused duplicate page/layout code, added the day *after*
  CLAUDE.md's documented P2 dead-code cleanup and never swept up since.

### apps/slicer-service

- [ ] **High/tradeoff (likely root cause of today's memory crash)** The
  `-v` (verbose) CuraEngine flag combined with `subprocess.run(...,
  capture_output=True, text=True)` fully materializes CuraEngine's entire
  verbose per-layer stdout as a Python string before returning — for a
  complex mesh this can be many MB, consumed on top of CuraEngine's own
  subprocess memory, inside the same budget Render already reported
  exceeding 512MB on. No `ulimit`/`setrlimit`/cgroup bound on the child
  process either. `cura_command.py:196`, `slicer.py:197`.
- [ ] **High/tradeoff** Single uvicorn worker (no `--workers` in the
  Dockerfile) with zero uses of `run_in_threadpool`/`asyncio.to_thread`
  anywhere — the synchronous `subprocess.run()` call blocks the *entire*
  process, including `/health`, for the full slice duration. The 180s
  timeout added earlier bounds duration but not the architecture: any
  legitimately slow (not hung) slice near that ceiling still reproduces
  the exact "/health goes dark" signature that triggers Render's forced
  restart. `main.py:107`, `slicer.py:197`, `Dockerfile:83`.
- [ ] **Medium-high/scaling** No concurrency limit anywhere — fixing the
  blocking-event-loop finding above the natural way (wrap in a
  threadpool) without also adding a `max_concurrent_slices` guard would
  unlock unbounded parallel CuraEngine processes, multiplying the exact
  per-slice memory footprint that already caused the observed OOM.
- [ ] **Medium-high/tradeoff** Every cleanup path lives in `try/finally`,
  which never runs on a hard crash (SIGKILL/OOM — the exact failure mode
  already observed) — repeated crashes leak the uploaded STL, rotated-STL
  copy, flattened printer/extruder temp defs, and gcode temp file per
  crashed request, accumulating disk debris between restarts.
  `main.py:135-140`, `slicer.py:221-234`, `cura_command.py:183-190`.
- [ ] **Medium/bug** A "successful" (exit 0) slice with effectively empty
  geometry is still accepted and priced — the team already fixed one
  specific trigger (a rotated mesh landing outside the printable region),
  but there's no general post-slice sanity check on
  `printTimeSeconds`/`filamentVolumeMm3`, so any other future cause of
  CuraEngine "succeeding" on near-zero geometry reproduces the same
  silent minimum-price-floor result. `main.py:123`.
- [ ] **Medium/latency+engineering-principle** `def_json_resolver.py`'s
  full inheritance-merge (printer + every extruder def) is redone from
  scratch on every `/analyze` call even though the source files are
  static — only the raw per-file JSON parse is cached
  (`@lru_cache(maxsize=8)`), not the much heavier merge/reconstruct
  step. `material_quality.py` already diagnosed and fixed the identical
  problem on a sibling module (`@lru_cache(maxsize=256)`, ~93ms/call
  measured) — the fix was never applied here.
- [ ] **Medium/latency+engineering-principle** `_rotate_stl` re-parses the
  STL from scratch via its own independent `trimesh.load()` instead of
  reusing the mesh `analyze_geometry` already loaded moments earlier in
  the same request. `slicer.py:113-114`.
- [ ] **Low/bug (latent)** A physically-correct per-infill-pattern
  multiplier table exists (`slicer.py:16-28`) but is referenced nowhere
  — `calculate_infill_line_distance` hardcodes the grid-only multiplier
  unconditionally. Currently inert (no caller passes `infillPattern`
  through yet) but will silently compute wrong mass/time for any
  non-grid pattern the moment pattern selection is wired through.
- [ ] **Low/bug (latent, conditional)** G-code extrusion parsing assumes
  absolute-E mode (`M82`) with no check for a possible `M83`
  (relative-extrusion) directive — currently benign only because no
  vendored profile is known to set it. `geometry.py:217-237`.
- [ ] **Low/doc-staleness** The slicer-service skill's nozzle-resolution
  description ("regex-parsed from `preferred_variant_name`") no longer
  matches the code, which now resolves nozzle size via a quality-tier/
  layer-height compatibility matrix and direct `.inst.cfg` filename
  matching.

### apps/dfm

**Owner, assigned 2026-08-20: Reeban** for the two findings below
(Trapped Cavities severity, auto-orient's ~42× ray-index-rebuild cost) —
flagged as this week's priority regardless of the Render tier decision,
since both directly reduce DFM's per-request memory pressure. This work
happens in the separate `FracktalWorks/DFM-Engine` repo (submodule),
remember to bump the pin in `fracktal-ops` after merging there, per
`CLAUDE.md`'s submodule mechanics. Rest of this subsection unassigned for
now.

- [ ] **High/bug** Trapped Cavities severity is still raw-count-based
  (`min(1.0, 0.4 + 0.1 * (cavity_count - 1))`) — the exact bug class the
  hardening pass fixed for Mesh Integrity and Trapped Overhang, but
  missed here. One cavity costs 16 of Structural's 40 points regardless
  of volume relative to the part; 7+ cavities saturate the entire
  category. A large sound part with several small deliberate/incidental
  sealed voids scores identically to a badly broken one. `scoring.py:165`.
- [ ] **High/scaling (likely major contributor to today's OOM)**
  Auto-orient's candidate loop evaluates up to ~43 candidate rotations
  (1 identity + 6 planar + 36 grid fallback), and each candidate is a
  fresh `mesh.copy()` that pays a **full fresh ray-intersection index
  build** (trimesh's `.ray` is a per-object cached property that doesn't
  survive `.copy()`) — multiplying G-3's per-analysis memory risk by up
  to ~42× in a single request whenever `autoOrient=true` (the normal
  default flow). `checks/orientation.py:160-194`.
- [ ] **High/bug+tradeoff** Every check endpoint is `async def` but calls
  fully synchronous, CPU-bound geometry functions directly — Starlette
  does not threadpool-offload sync work called from an async handler, so
  the single-worker process (no `--workers` in the Dockerfile) blocks
  entirely, including `/health`, for the full analysis duration. No
  code-level time/memory ceiling exists on a single analysis at all — a
  legitimately slow analysis can trigger the same forced-restart
  signature as an OOM. `main.py:101-186`, `Dockerfile:24`.
- [ ] **Medium-high/engineering-principle+scaling** `cavity.py`'s
  boundary-loop walk (used by `check_cavity_access`, which runs
  unconditionally on every upload) has no pathological-mesh safety
  valve — `mesh_integrity.py` and `sharp_corners.py` both added an
  identical `max_..._for_..._grouping = 20_000` cap to their structurally
  identical walks after finding this exact cost problem; `cavity.py`
  never got the equivalent cap, and unlike the other two it isn't gated
  behind any prior condition. `checks/cavity.py:137-180`.
- [ ] **Medium/bug+scaling** The analysis cache has no in-flight/stampede
  protection — two near-simultaneous uploads of the same file both pass
  the cache-miss check (real `await file.read()` I/O yields the event
  loop between them) before either finishes, so both independently pay
  the full expensive analysis instead of the second reusing the first's
  result. `analysis_cache.py:64-91`, `main.py:72-93`.
- [ ] **Medium/tradeoff** The `DFM_INTERNAL_KEY` exemption (used by every
  real backend call, i.e. all live customer/internal traffic) skips the
  per-IP rate limit entirely with nothing else bounding concurrent
  expensive analyses from that trusted caller — combined with the
  findings above, a burst of real customer uploads has no throttle at
  all on the traffic source that's actually live in the paid quoting
  flow. `rate_limit.py:58-59`.
- [ ] **Medium/doc-staleness (actively misleading for debugging)**
  `analysis_cache.py`'s own docstring and `HOW_IT_WORKS.md` §2 both claim
  auto-orient makes real network calls to slicer-service — directly
  contradicted by `orientation.py`'s own docstring and `HOW_IT_WORKS.md`
  §3.9 ("geometry-only, no slicer call"). Not cosmetic: someone debugging
  a memory/latency issue using the stale claim would look for a
  network/slicer-service angle that doesn't exist in this process, missing
  the real cost driver (the ~42× ray-index rebuild above).
- [ ] **Low/tradeoff+doc-staleness** The rate limiter's core
  single-replica safety assumption is documented as resting on
  `railway.json`'s `numReplicas: 1` — that file doesn't exist in this
  repo checkout at all (post-Railway-cleanup). The assumption isn't
  version-controlled or verifiable from code anymore; a replica-count
  change made only via the Render dashboard would silently invalidate
  the "global enough" per-IP limit with no code-level signal.
  `rate_limit.py:6-9`.

### Cross-cutting / docs / architecture

- [ ] **High/security-compliance** `docs/RENDER-DEPLOY.md` §0 requires
  rotating the Supabase `service_role` key (flagged as compromised)
  *before* wiring it into any new deploy target. `TEAM-TASKS.md`'s own
  pre-deploy checklist still lists this as blocking and unchecked, but
  the same file's "Deploy env hardening" entry confirms all 4 services
  are already live with `DATABASE_URL` wired. No entry anywhere confirms
  the rotation happened first. **Needs a direct answer from Pavan**, not
  just a doc fix.
- [ ] **High/cross-service-architecture** No circuit breaker, bulkhead,
  or retry/backoff on any backend→slicer-service or backend→DFM call —
  just a per-request timeout (120-300s). This isn't theoretical: it's
  the exact mechanism that turned today's slicer-service/DFM crashes
  into backend-visible failures, since any in-flight `/pricing/calculate`
  or `/api/dfm/analyze` call during either outage window hangs for up to
  the full timeout instead of failing fast.
- [ ] **High/doc-staleness** `docs/AUDIT-2026-07-30.md` — ranked as the
  #1 required read in `START-HERE.md` — is stale on 4 of its own P0
  findings (client-supplied prices, cosmetic DFM gate, no payment
  capture, no migration history) with zero fix annotations, unlike
  `RISKS-AND-GOTCHAS.md`/`TARGET-ARCHITECTURE.md` which both correctly
  mark these as resolved inline. A reader following the prescribed
  order forms an actively wrong picture of current risk.
- [ ] **High/contradiction** `docs/WORKFLOW.md` (marked "refreshed
  2026-07-31, should be reliable now" in CLAUDE.md) still states the DFM
  gate is UI-only and directly bypassable — directly contradicted by
  CLAUDE.md's own record of the gate being fixed and independently
  re-verified twice (2026-08-08, 2026-08-10).
- [ ] **Medium/scaling** `docs/RISKS-AND-GOTCHAS.md` G-22's rate-limiting/
  backpressure requirement is explicitly called non-deferrable ("required
  in Phase 1"), but `apps/backend`'s DFM proxy and upload endpoints remain
  unthrottled by design — no longer hypothetical, since the same class of
  unbounded-concurrent-load resource exhaustion already crashed
  slicer-service and DFM today from organic QA testing, not an attacker.
- [ ] **Medium/scaling** G-3's own "Required" section (triangle-count
  ceiling + decimation + concurrency cap) remains a pure paper
  requirement — the only real safeguard anywhere is a flat 50MB
  byte-size cap. The 2026-08-19 "accept the risk for now" decision
  (recorded above) is a decision to ship without the one mitigation the
  risk doc calls non-optional — worth revisiting given how quickly it
  fired twice in one day.
- [ ] **Medium/contradiction** CLAUDE.md's PRICING-ENGINE-SPEC
  reconciliation (dated 2026-08-08) still claims `ParameterSet` and
  `EngineConfigAudit` don't exist in the schema — both were added
  2026-08-11 per TEAM-TASKS's own record. The functional gap CLAUDE.md
  is really describing (nothing reads/writes either table yet) is still
  real; only the schema-existence claim is wrong.
- [ ] **Medium/cross-service-architecture** No cross-service
  observability (no request-ID correlation, no error tracking anywhere
  across all 4 services) — already cost real debugging time today, when
  the DFM outage surfaced as a confusing CORS error that took direct
  investigation to correctly attribute.
- [ ] **Medium/doc-staleness** `docs/PRICING-ENGINE-SPEC.md`'s stated
  launch scope (FDM + SLA/SLS/MJF/DMLS "at launch") contradicts
  `TEAM-TASKS.md`'s own Phase 3/4 deferral of all non-FDM pricing and the
  actual deployed DB, which deliberately seeds only FDM.
  `seed_catalog.py`'s own comment confirms this is by design.
- [ ] **Medium/cross-service-architecture** Four independently-deployed
  free/low-tier services with no staging environment, no private
  networking, and no documented rollback procedure — already flagged as
  an open item in this file, but empirically stress-tested within the
  first day of real deployment (3 outage incidents same day). Worth
  re-prioritizing given how fast it was validated as fragile.
- [ ] **Low/cross-service-architecture** No documented backup/
  disaster-recovery story for the single Supabase instance backing all
  data and file storage across all 4 services — listed only as a
  target-state item in `TARGET-ARCHITECTURE.md`, not in this file's live
  backlog, despite real (test-mode) traffic now flowing.
