# Fracktal OPS — Team Task Breakdown

**Status:** pending-only tactical board. Restructured 2026-08-10,
reconciled against real code/deploy state 2026-08-20, **reorganized
2026-08-20 (evening) around per-person clarity** now that agent-crew wave
1 closed out a large batch of open items — the per-person section below
is now the authoritative "what's open" view; everything else in this
doc is supporting detail/evidence. **All resolved-item history lives in
`docs/PROGRESS.md`, not here** — if you want to know what already
shipped or why a decision was made, go there.

**Rule for every task:** done = subtasks checked + tests green (`unittest`
/ `tsc`) + verified live on the running stack + PR reviewed by one
teammate.

**Team**: Pavan, Sandhanam (@SandhanamK), Reeban (@ReebanAustrive),
Aniket (@aniketmukherjee-jpg), Naveen (@Naveenthesparrow).

---

## 🔴 NEW 2026-09-17 — FDM costing research: work ready to pick up

Source: [`docs/FDM-COSTING-RESEARCH.md`](./FDM-COSTING-RESEARCH.md)
(measured, not opinion — 25 real CuraEngine slices vs. three slicer-free
estimators, plus the slicer/literature/cost survey; scripts and numbers in
`docs/research/fdm-costing/`). Read its §0 (one page) before picking any
of these up. Ordered by value; FC-1 is a prerequisite for every accuracy
item after it.

| # | Task | Owner (suggested) | Effort | Acceptance criteria |
|---|---|---|---|---|
| **FC-1** | **Formula evaluator in `apps/slicer-service/def_json_resolver.py`.** Headless CuraEngine never evaluates Cura's Python `"value"` formulas, so every slice today runs on stock `fdmprinter` defaults (outer wall 30 mm/s not 34, skin 30 not 48, **8 top + 6 bottom skin layers not 4 + 4**, `support_structure=normal` not tree). Evaluate the formula chain in Python (restricted `eval` over the merged settings with Cura's helpers `math/min/max/round/resolveOrValue/extruderValue(s)/defaultExtruderPosition`, iterate to a fixed point) and emit numeric `default_value`s. Research doc §4 has the table of intended-vs-actual values. | Reeban (owns slicer profiles, §B0.5/B0.6) | 1–2 d | (a) for `julia_250`/normal the flattened def carries `speed_wall_0=34`, `speed_topbottom=48`, `top_layers=4`, `bottom_layers=4`, `support_structure=tree`; (b) unit test asserting those from the real vendored defs; (c) re-run the 2026-08-04 three-file comparison against the Fracktory app (`PROGRESS.md`) and record the new ratio — expected to close most of the 1.3–3× gap; (d) re-baseline `docs/research/fdm-costing/results.csv` (its Cura numbers will change on purpose). |
| **FC-2** | **Slim the slicer image + bound the cost tail.** Dockerfile copies the whole 1.3 GB extracted Cura GUI; `ldd` shows CuraEngine needs only `libArcus.so`, `libpolyclipping.so.22`, `libssl.so.3`, `libcrypto.so.3` (9.4 MB). Also: pass `-m 2` (CuraEngine 5 sizes its own thread pool to `hardware_concurrency()-1`, not OpenMP), drop the 180 s timeout to 60 s, and add a pre-gate (non-watertight / boundary-edge count from DFM, triangle cap) that returns a clear 4xx instead of a 50–83 s stitch (measured on a 43k-triangle dirty mesh). | Reeban or Naveen | 0.5–1 d | image runtime payload ≤ ~50 MB; byte-identical G-code on the research corpus before/after; a known-dirty mesh is rejected in <1 s with an actionable message. |
| **FC-3** | **Decision — `--min-instances=1` on `slicer-service`.** It costs ~$38.88/month at 2 vCPU / 4 GiB, more than all slicing compute at ≤10k slices/month (research §3.2). Options: keep (latency), drop (cold start ~5–10 s of Python imports, not image pull), or replace with a Cloud Scheduler ping every ~10 min ($0). | Pavan | decision | recorded here + `GCP-CLOUD-RUN-DEPLOY.md` updated. |
| **FC-4** | **Decision — ship Tier 1 (the slicer-free estimator).** The 2026-09-04 "ship-or-defer" row below now has data: the per-layer cross-section prototype is at 6.9 % time / 3.1 % material vs CuraEngine without supports, 16 % / 8 % with; bulk volume/bbox formulas are 23–50 % off and cannot be calibrated into shape. Reasons to ship are interactive latency and slicer independence, **not** compute cost (the pure-Python prototype is currently slower than Cura). | Pavan | decision | go / no-go on FC-5 – FC-7. |
| **FC-5** | **Build Tier 1 from the prototype** (`docs/research/fdm-costing/estimator.py` + `robust_sections.py`) into `apps/estimator` per `ESTIMATION-ENGINE.md` with the **eight amendments in research §7.2** (exact polygon offsets, wall material from the band area, Cura's `infill_line_distance` multipliers, Cura's exact min-layer-time rule, contour stitching as a hard prerequisite, no plane sampling, support via Cura's layer recursion, stitching stats in `confidence.warnings`). Performance target needs vectorised z-bucketed slicing + `shapely.set_precision` + single-layer skin comparisons. | Track B (whoever takes `apps/estimator`; maps onto `TRACK-B-ENGINES.md` B1-2…B1-5) | 8–10 d | corpus regression in CI: ≤10 % time, ≤5 % material vs Tier 2 on every no-support part; ≤2 s at 300k triangles; 100 %-infill self-check within 2 % of mesh volume; stitched bunny within 5 % on material. |
| **FC-6** | **Support model = CuraEngine's own layer recursion** (`support.cpp::computeBasicAndFullOverhang`: overhang = layer − offset(layer below, tan(angle)·h), joined top-down, minus xy-distance; interface layers; `support_infill_rate`). The ray-cast projection recovers only 40–100 % of Cura's support material and 25–60 % of its support time. | Track B | 2 d | support material within ±20 % on the 7 support slices in the corpus. |
| **FC-7** | **Calibration loop.** Log every Tier 2 slice as a Tier 1 sample (same geometry hash + parameters); fit `a, b` per machine × material; the research corpus becomes `test_estimator_corpus.py`. Report residual scatter as `expectedErrorPercent`. Alert when Tier 1 vs Tier 2 disagree beyond the band — it is also a QA signal on the slicer (FC-1 is proof the slice can be the wrong one). | Track B | 2 d | the −5.5 % measured bias disappears after fit; the band is a monitored number in admin. |
| **FC-8** | *(optional)* **Firmware-level G-code time simulation** (`gcodestat`-style, Julia planner constants) on Tier 2's G-code — the literature's only route below ~5 % vs a stopwatch, independent of which slicer runs. Needs real Julia acceleration/jerk values from the firmware (M503). | Reeban (needs machine access) | 2–3 d | matches measured print time within 5 % on 3 real prints. |

**Explicitly not recommended by the research** (so nobody re-opens
them): swapping to PrusaSlicer/Orca/SuperSlicer (same Marlin-planner
time model, months of profile re-authoring, no accuracy gain), WASM or
browser slicing (3× slower; already closed by
`CLIENT-SIDE-RENDERING-RESEARCH.md`), any price computed from bounding
box / volume / aspect ratio alone, and any calibration work before FC-1
(every sample collected today is against the wrong settings).

---

## 📎 Folded in from deleted proposal docs, 2026-09-08

Per Pavan's explicit call to stop letting every proposal become a
permanent standalone file — these are the still-open fragments worth
keeping from 4 docs that were otherwise fully superseded/completed;
the docs themselves are deleted, this is now the only record.

**From `PRICING-ENGINE-V2-PROPOSAL.md` §B10 (open reviewer questions,
2026-07-10) — only B10.1 is still genuinely open**, the other four
questions were settled by later work (SliceCache is Postgres, re-slice
is explicit-click, etc.):
- [ ] **B10.1 — Split-plan UX for oversize parts**: auto-quote with
  charges by default, or always route to consult? Proposal's own
  default was consult (protects against uncalibrated joining rates,
  flip to surcharge later via the rule row). This is the same open
  question Reeban's "split-plan for oversize parts" item depends on.

**From `SLICER-PRICING-ARCHITECTURE.md` §3 (machine tiers, real data
pulled from Fracktory-5.9, not invented) — reference table for whenever
new machine tiers actually get vendored:**

| | Basic — Julia 250 | High-Temp — Volterra 300 ALF | Large — Twin Dragon 600 |
|---|---|---|---|
| Status | ready to vendor | ready to vendor | deferred, needs physical confirm |
| Build volume | 250×250×300 | 300×300×400 | Upstream 700×600×400 / vendored 700×260×390 (drifted) |
| Nozzle | 0.4mm | 0.4mm | 0.6mm (intentional) |
| Heated chamber | no | yes + ring heater, 450°C ceiling | — |

Volterra 300 ALF already has a real material override waiting
(`fracktal_cf-nylon_175.xml.fdm_material`'s `<machine>` block) — inert
only because this printer definition was never vendored. Twin Dragon
600 needs someone who knows the physical unit to confirm its
dimensions before touching them — the 0.6mm nozzle looks like a
deliberate shop customization, not an error.

**From the same doc's §7 (`profiles/` reachability audit) — still true,
not yet acted on:** of 10 vendored printer defs, only `julia_basic` is
ever reachable (no caller varies `printerId`); of 42 material XML
profiles, 0 are reachable (`materialKey` never reaches the real pricing
call — this is the long-standing "wire materialKey into the live
analyze calls" item elsewhere in this doc). One genuine prune candidate
found and still unpruned: 7 loose `.inst.cfg` files sitting directly in
`quality/` (not inside any machine-family subdirectory) are
unreachable *by construction*, regardless of any future printerId
wiring — reads like an abandoned earlier layout, safe to delete
whenever someone's touching that folder anyway.

**From `DB-SCHEMA-REVIEW-AND-PROPOSAL-2026-09-02.md`'s proposal
section — items #1 and #3 (item #2 already tracked above under the
QuoteLineItem/duplicate-recalculation items; item #4 duplicates the
existing Customer↔User identity-model decision):**
- [ ] **#1 — Store a `UploadedFile.storageKey` instead of a baked-in
  absolute URL**, resolved to a real URL at read time against whatever
  the *current* backend host is (mirroring what `getCleanModelUrl`
  already does client-side). Additive column, not breaking — old rows
  keep their absolute `fileUrl` as a fallback. Closes the file-URL
  fragility at the source instead of relying on the frontend pattern-
  match alone. Not urgent — today's actual break from the Cloud Run
  cutover is already mitigated.
- [ ] **#3 — A real `Quote` parent entity**, if/when the QuoteLineItem
  insert-only problem (item 2, tracked above) gets its server-side fix:
  a thin `Quote { id, customerId, sentAt, status }` header with
  `QuoteLineItem.quoteId` FK turns "Quote ID splitting" from an
  inferred pattern into a real one-to-many relationship. Only build
  this alongside the insert-only fix, not before it — a parent header
  without fixing the duplication just gives duplicate rows a parent to
  duplicate under.

**From `PAYMENT-AND-EMAIL-INTEGRATION-PROPOSAL.md` (written and folded
in the same session, 2026-09-08) — two open decisions:**
- [x] **Payment provider abstraction — done 2026-09-08.**
  `app/services/payments/` is now a real `PaymentProvider` interface
  (`base.py`), Razorpay moved behind it unchanged (`razorpay_provider.py`,
  pure refactor — same SDK calls/dedupe behavior), Pine Labs added as a
  second, test-mode-only provider (`pinelabs_provider.py`), orchestration
  (DB writes, eventId dedupe, idempotent Order update) factored into
  `service.py`, depending only on the interface. `PAYMENT_PROVIDER` env
  var selects the active one (defaults to `razorpay`, the real production
  plan). Webhook route is now `/api/webhooks/payment/{provider}` —
  **if/when real Razorpay keys go live, its dashboard webhook URL needs
  updating from the old `/api/webhooks/payment` to
  `/api/webhooks/payment/razorpay`.** Test suite rewritten to test each
  layer in isolation, 12→24 tests, full suite 141/141 green.
- [x] **Pine Labs — rebuilt on the real, verified API surface, done
  2026-09-08.** The earlier scaffold's every guess was wrong (wrong base
  domain, wrong token endpoint, wrong webhook header/scheme) — replaced
  by actually installing the real `pinelabs-python` SDK, reading its
  source directly, and verifying every call LIVE against Pine Labs' real
  UAT sandbox with the real credentials (installed their official CLI,
  logged in, created a real sandbox order, cross-checked the webhook
  HMAC byte-for-byte against `pinelabs webhooks sign`'s real output).
  Real UAT base URL: `https://pluraluat.v2.pinepg.in`; production:
  `https://api.pluralpay.in`. Uses the real SDK (`AsyncPinelabsApi`) for
  order creation, matching how `razorpay_provider.py` already uses the
  real `razorpay` SDK. One found-and-worked-around SDK quirk: its own
  `authentication.generate_token()` unconditionally attaches a Bearer
  header even to the token-bootstrap call itself, which the auth server
  401s — bootstrapped via a direct call to the confirmed real endpoint
  instead, then the real SDK for everything after. One thing still
  genuinely unconfirmed (flagged in the module's own docstring, fails
  safe either way): the exact top-level JSON key for a webhook event's
  type. 24→29 payment tests, full suite 146/146 green. **Redirect-based
  checkout, not a widget** — unlike Razorpay's in-page Checkout.js, Pine
  Labs returns a `redirectUrl` the customer's browser must navigate to;
  a frontend integration (`pinelabs.ts`, not yet built) needs to account
  for this UX difference, not reuse `razorpay.ts`'s widget pattern.
- [x] **`support@fracktal.in` (two-way) / `no-reply@fracktal.in`
  (system-only) email identities — code done 2026-09-09, relay config
  still pending.** Pavan confirmed 2026-09-09: real host is Google
  Workspace or Microsoft 365 (whichever `fracktal.in` already runs on).
  `send_email()`/`send_email_async()` (`app/services/email.py`) now take
  optional `from_address`/`from_name`/`reply_to`, all defaulting to
  today's single `SMTP_FROM` so no existing behavior changed until
  configured. `app/services/email_identity.py` centralizes the two
  identities (`SMTP_SUPPORT_EMAIL`/`SMTP_NO_REPLY_EMAIL` env vars, both
  optional) — order-confirmation (`customer.py`) and quote-sent
  (`quotes.py`) now send `From: support@` with a matching `Reply-To`
  once that env var is set. **Still open, Pavan's action item, outside
  this repo**: create the actual relay credentials in the Workspace/365
  admin console (an app password or a dedicated relay/service account
  under `support@fracktal.in`) and set `SMTP_HOST` (`smtp-relay.gmail.com`
  or `smtp.office365.com`)/`SMTP_USER`/`SMTP_PASSWORD`/`SMTP_SUPPORT_EMAIL`
  on the deployed Cloud Run backend — the relay account must be allowed to
  send *as* `support@fracktal.in`, or Workspace/365 will reject the send
  regardless of what `from_address` says. `no-reply@` is defined but
  unused — nothing sends through it yet (see the email-verification
  question below).
- [ ] **Email verification via link at signup — proposed 2026-09-09, not
  built.** Recommendation: yes, but *flag not gate* — same pattern as the
  DFM score and payment status elsewhere in this app. Add
  `User.emailVerifiedAt` (nullable, additive migration), a short-lived
  signed token (reuse `JWT_SECRET_KEY`, a `purpose: "verify_email"` claim,
  no new token table), send it via `no-reply@` on `/register`, a new
  `GET /api/auth/verify-email?token=` to consume it. Deliberately do
  **not** block login or ordering on an unverified email at launch — this
  app's guest-checkout path already lets someone order with zero account
  at all, so gating account-holder actions on verification would be new
  friction inconsistent with that, and would lock out every existing
  User row (none are verified today, retroactively). Revisit gating login
  specifically if fake/typo'd signup emails become a real support burden.
  Not implemented yet — needs a schema migration against the live shared
  Supabase instance (no per-engineer local DB exists), which is worth a
  deliberate pass on its own, not bundled into this SMTP change.

---

## 🟢 Closed 2026-09-07 — issues #154, #156, #158, #159 (fixed, tested, deployed)

All four fixed directly on `main` (not via PR — same pattern as this
session's other live fixes), verified with real automated tests (not just
manually eyeballed), deployed, confirmed live, then closed with a
comment on each explaining the fix. Full detail in `docs/PROGRESS.md`'s
"2026-09-07" entry.

- **#154** (infinite-render loop) — `useAllReferenceData()`'s `data || []`
  fallback wasn't referentially stable while a query was still loading,
  causing an unbounded render/effect cycle in `CustomerHomePage.tsx`.
  Fixed with a shared `EMPTY_ARRAY` reference.
- **#156** ("My Quotes" never updates) — real fix, **supersedes PR #160**
  (recommended against merging — see PR comment: its approach reads quote
  status through an Order's own relation, but every QuoteLineItem gets
  marked "accepted" unconditionally the moment ANY order is created,
  including a plain direct checkout, so it can't actually distinguish a
  staff-reviewed quote from an ordinary order). Added a real
  `GET /api/customers/quotes`, scoped by the same ownership rule
  `quotes.py` already uses, and rewired `CustomerQuotesPage.tsx` to the
  existing `/quote/:id` review/approve/pay flow (which already worked,
  just had no list pointing at it).
- **#158** (checkout doesn't say which field is missing) — the per-field
  messages already existed in `validateForm()`, they just weren't
  rendered. Added inline errors + red borders + a toast naming the
  specific field.
- **#159** (checkout state lost navigating home) — `customer`/`delivery`/
  `payment`/`notes` were plain `useState`, wiped on every unmount. Moved
  into a new persisted `checkoutFormStore.ts`.

## 🔴 OPEN DECISION — PR #152 (single-item confirm button)

Full detail: `docs/PROGRESS.md`'s 2026-09-07 entries. The core fix (wiring
`InlinePartCard`'s dead `onPlaceOrder` no-op — closes issue **#155**) is
correct, and the request-level mechanics are now verified with real tests
against the actual merged result (merged into current `main` in a
disposable worktree, zero conflicts): confirming one part sends exactly
one scoped request, a rapid triple-click still only fires one, and
confirming two different parts sends two genuinely separate single-item
requests.

**2026-09-09 — the shipping-cost concern below is now empirically
quantified, not theoretical.** Stood up the actual PR branch merged onto
`main` (full 4-service stack, a real Dockerized CuraEngine slice — not a
mock — against the real Supabase DB) and drove the literal customer-flow
API calls: upload → `/api/pricing/calculate` → `/api/customers/
confirm-order` → `/api/customers/checkout`, for a real 2-part order, both
ways. Result: confirming both parts together (`createNewOrder: false`,
same project) merges into one Order and one courier checkout charges
**₹150 shipping once**. Confirming them individually (`createNewOrder:
true`, what this PR wires the button to send) produces two separate
Orders, each requiring its own checkout — courier delivery on both charges
**₹150 + ₹150 = ₹300** for the identical two parts. Scales linearly with
part count. (Test data — 2 orders, 1 project, 1 customer, upload records —
was created against the live shared Supabase instance and deleted
immediately after verification; nothing left behind.)

- [ ] Confirming parts individually now creates one separate Order per
  part (no merging into one) — meaning separate shipping charges per
  part too, confirmed above at ₹150/part for courier. Deliberate per the
  PR's own description, but a real checkout/shipping-cost policy change,
  not just a bug fix — needs an explicit yes from you, not an assumption.
  Recommendation: don't ship as-is without at least a "combine into one
  shipment" step at checkout, or every multi-part customer pays N
  shipping charges instead of one.
- [ ] (Minor, non-blocking) Test coverage gap: the `!calcResult`
  (never-calculated) disabled branch lost its dedicated test; the new
  `createNewOrder` backend field has no test of its own beyond the
  pre-existing one for checkout's unrelated use of the same flag.

**Unrelated finding surfaced while testing** — `POST /api/files/upload`
with 2+ files in one request intermittently 500s
(`httpx.RemoteProtocolError: Server disconnected` from the Supabase
Storage call). `upload.py`'s `process_single_file` calls run concurrently
via `asyncio.gather`, each doing a synchronous `supabase-py` upload
offloaded to the threadpool — this doesn't look reliably safe under real
concurrency. Uploading one file at a time always worked. Worth a look
before a customer's routine "drop 3 files at once" becomes a real support
ticket.
- [ ] Link the PR to issue #155 (no "Fixes #155" today).

## 🟢 PR #161 (fixes #157, guest order leakage) — merged 2026-09-07

Verified correct, then merged with your explicit go-ahead. Rebuilt and
redeployed. Surfaced an unrelated, independently-pushed direct-to-main
commit (`98850025`) that also fixes the CustomerHomePage infinite-loop
class of bug — confirmed it coexists cleanly with the earlier
`useAllReferenceData` fix (full suite green on the merged result).

## 🔴 PR #160 (fixes #156) — closed, superseded

## 🔴 PR #162 (fixes #156, opened after #156 was already closed) — closed

Independently arrived at a similar real fix, but its branch was based on
a stale pre-push commit (see the "commits were never pushed" note below)
and would produce real merge conflicts against current `main`. Closed
with an explanation; its `statusActorId IS NULL` heuristic is a
reasonable alternative worth remembering if this endpoint is ever
revisited.

## ⚠️ Process note — this session's commits weren't reaching GitHub

Found 2026-09-07: 8 commits from earlier this session were only ever
committed locally and deployed from local build artifacts, never pushed
to `origin/main`. This is exactly why PR #162 collided with an
already-shipped fix — it was branched from the last state GitHub
actually had. Pushed everything immediately; every commit since has been
pushed right after. Worth double-checking `git status`'s ahead/behind
count stays at 0 going forward.

## 🟢 Fixed 2026-09-07 (later) — pointless retries on a 403/401

Found via a real production log audit (Pavan pasted live Cloud Run logs
and asked specifically about duplicate requests): the backend's
`/api/admin/machines/`/`/api/admin/processes/` 403-storm from the
already-diagnosed stale-staff-role bug was React Query's own default
retry behavior (3x exponential backoff) hammering an error that can
never resolve by retrying — confirmed via real trace IDs (each 403 was a
genuinely separate, sequential request, not concurrent duplicates).
Fixed with a `retryUnlessForbidden` guard on all three staff-gated
queries, independent of and complementary to PR #152's `isStaffRoute`
fix. Deployed.

## 🟢 Fixed 2026-09-08 — slicer-service/dfm latency (scaling, with Pavan's sign-off)

Root cause confirmed via the 2026-09-07 log audit: 7 `/analyze` calls
measured 62-151 seconds each, all genuinely distinct requests (no
duplication) — explained by `containerConcurrency=2` on slicer-service's
2-vCPU container, where several overlapping requests' CPU-bound
CuraEngine slices contended for the same 2 vCPUs, roughly doubling each
one's wall-clock time. Checked first whether this was actually redundant
recomputation (it wasn't — `def_json_resolver.py`'s definition-flattening
and `material_quality.py`'s quality-profile resolution are both already
`@lru_cache`d from an earlier pass; the "Generated flattened definition"
log line just fires on cache hits too, which is what made it look
uncached in the raw logs). The remaining per-request cost (the actual
CuraEngine subprocess, trimesh's geometry analysis) is genuinely
file-specific and can't be cached away — the fix had to be capacity, not
code.

Applied, with Pavan's explicit go-ahead on the cost tradeoff:
- `slicer-service`: `--max-instances` 2→4 (per `docs/GCP-CLOUD-RUN-COST-
  ANALYSIS.md`'s own point — Cloud Run's request-based billing doesn't
  charge extra for a higher ceiling itself, only for actual request-
  handling time, so this reduces contention at no real added cost) +
  `--min-instances=1` (eliminates cold starts on the service that was
  actually slow; real ongoing cost, one idle instance 24/7 — accepted).
  `--concurrency` left at 2, matching vCPU count, per the existing
  scaling proposal — the fix is more instances, not more contention per
  instance.
- `dfm`: `--max-instances` 2→4 only (its own steady-state latency was
  already sub-1s in the same log audit; no `min-instances` change since
  cold starts were a smaller share of its pain).

Verified live: `gcloud run services describe` confirms `maxScale=4`
(both) and `minScale=1` (slicer-service only), revisions
`slicer-service-00003-jm6`/`dfm-00003-fnh` serving 100% of traffic,
startup probe succeeded.

---

## 🔴 OPEN DECISION, 2026-09-02 — Order/Quote flow audit findings

Full detail, live evidence, and exact numbers: `docs/ORDER-QUOTE-FLOW-AUDIT-2026-09-02.md`.
Live-tested end to end (real login as both a customer and internal
staff, real API calls, not just code reading) in response to "the
internal portal flow is very complex/messy." Six real findings, none
fixed yet — all need a call on scope/priority:

- [ ] **"My Quotes" and "My Orders" are the same data** — `CustomerQuotesPage.tsx`
  queries the exact same `Order` endpoint as My Orders, just filtered to
  `status=confirmed`. The real internal-staff-sent `QuoteLineItem` pipeline
  has **no customer-facing list view at all** — `GET /api/quotes/` 403s
  for a customer role outright. This is the direct root cause of "sent
  quote doesn't show up in My Quotes." Needs a product decision: build a
  real customer-scoped quote list, or rename/retire "My Quotes" and
  accept quotes are direct-link-only.
- [ ] **`create_project` never links the project to the logged-in
  customer's account** (`projects.py:117` has no `current_user`
  dependency at all — verified live, an authenticated request still came
  back `userId: null`). Small, scoped fix — add the dependency, set
  `userId` when the caller is a logged-in customer, same pattern already
  correct on the Order-accept path.
- [ ] **Live-reproduced, not just theoretical**: opening a project in the
  internal quote builder creates a brand-new `QuoteLineItem` every time
  (confirmed: two real, different `quoteLineId`s from identical
  file+config, ~28s of duplicate compute) — same root cause as the
  already-scoped `ProjectItem` snapshot-fields fix, now with hard
  evidence it's really happening.
- [ ] **Quote vs. Order price breakdown, precisely quantified**: GST
  (18%) is completely absent from the quote the customer accepts, then
  silently appears at Order creation (a real ₹45.12 jump on the test
  case) — needs to be shown on the quote itself. Separately, the quote's
  displayed shipping price is never actually charged — the accept path
  hardcodes pickup/free delivery regardless, with no customer input.
  Needs a product call on both.
- [ ] **"Orders splitting with an assigned Quote ID" explained**: expected
  per-part traceability (each `OrderItem.quoteLineId` traces back to its
  origin), made worse by the duplicate-QuoteLineItem issue above — fixing
  that item directly reduces this.
- [ ] **Email delivery status unconfirmed** — `POST /quotes/{id}/send`
  reports `emailSent: true` even though no SMTP provider is confirmed
  configured in production; unclear if this means "delivered" or just
  "attempted." Needs verifying directly before trusting it. Ties into the
  next item below.

---

## 🔴 PROD END-TO-END TESTING — Naveen, Reeban & Aniket, due 2026-09-04

**Buffer-deadline push, assigned 2026-09-02.** Consolidates the four
functional-testing checklists into one joint push against the **real
deployed stack**, not localhost, split by each person's natural ownership
area rather than the old single-driver model. **Deliberately not
Sandhanam** — his existing backlog (see his section below) stays as-is,
nothing new added there. Every "done" line below still needs Pavan's
written acceptance checklist (see his section — due 2026-09-02,
deliberately earlier than this deadline so it exists before testing starts).

### Naveen — due 2026-09-04
- [ ] **Customer journey, end to end**: upload → DFM analysis → material/
  infill/precision selection → price calculation → orientation apply/reset
  → DFM gate (both the pass path and the hard-block path) → checkout
  (guest AND logged-in) → order confirmation → order history/tracking.
  **Cross-device/mobile viewport required.** Fold in the two-tab
  session-hijack re-test (fixed `725bc36`, never re-verified live — see
  the 2026-08-17/18 incidents section below). Your original ownership
  area — same scope as before, just no longer coordinating the other
  three checklists solo.

### Reeban — due 2026-09-04
- [ ] **Slicer/DFM correctness spot-check** against the deployed
  `slicer-service`/`dfm` URLs — mostly already covered by the 2026-08-18
  QA sweep (68/~128 combos under 1.1% divergence); PETG is the one
  genuinely untested gap left, needs real Fracktory hardware if available
  in this window, otherwise flag as still-blocked rather than skip
  silently.

### Aniket — due 2026-09-04
- [ ] **Internal portal, end to end** against the deployed staff
  dashboard (re-run of the localhost pass, confirm nothing broke crossing
  a real network boundary): quote builder overrides, quote lifecycle
  status transitions, order list/detail views, DFM fail-filter routing.
- [ ] **Admin console, end to end** against the deployed backend +
  Supabase: materials/machines/processes CRUD, Pricing Engine tabs,
  confirm an engine-config edit is reflected in the very next real quote,
  `MachineMaterial` CRUD.

**Explicitly blocked, not on any of you to unblock**: payment/checkout
edge-case testing needs real Razorpay keys landing first (Pavan's item,
due 2026-09-02) — nothing to test there until that lands. All three: log
every finding directly in this doc (new dated entries, same pattern as
the rest of it) rather than a side channel, so nothing gets lost before
the deadline.

---

## 🟡 GCP Cloud Run — open scaling follow-ups (decision + migration done, see `docs/PROGRESS.md`'s 2026-08-26 entry)

- [ ] **2026-08-27 — read `docs/COMPUTE-SCALING-ARCHITECTURE.md`
  before scaling either Cloud Run service up.** Founder asked what it
  takes to handle 50-100 concurrent users bulk-uploading mid-to-large
  STLs. Audit found the real bottleneck is `apps/backend` itself, not
  Cloud Run: `upload.py` already accepts up to 50 files/request and fans
  every one out **unthrottled** via `asyncio.gather` (one file = one
  concurrent slicer + one concurrent dfm call), while `backend` reads
  each file's full bytes into memory before forwarding them anywhere —
  that saturates around single-digit concurrent requests regardless of
  the two services doing the actual slicing/DFM work, since neither of
  those is stressed yet at that volume. (Written when `backend` was
  still single-instance on Render's Free 512MB tier — it's since fully
  migrated to Cloud Run, but this bottleneck is in `backend`'s own code,
  not the platform underneath it, so the finding is unchanged.) Proposal:
  async ingestion (backend returns 202 immediately) + a Cloud Tasks queue
  in front of `slicer-service`/`dfm` (native per-queue dispatch-rate caps
  double as the "concurrency-limit guard" already flagged below as
  deferred), plus the triangle-ceiling/byte-bounded-cache-eviction
  guardrails this doc already calls out. Also reconciles the tension with
  the $5 GCP spend-guard — even a modest real-traffic scenario needs it
  resized. Proposal-stage only, nothing built yet — needs founder sign-off
  before any of it gets built.

**Still needed regardless of the platform** — the tier decision was
never the whole fix:
A full-stack complexity audit (`docs/SCALING-AND-COMPLEXITY-ANALYSIS.md`)
found neither DFM nor slicer-service caps triangle count before doing
expensive work — only the 50MB byte cap exists. A legitimate (not
adversarial) 50MB STL is plausibly ~1,000,000 triangles, which can
plausibly consume several hundred MB to low-single-digit GB **per
request** once DFM's derived structures (face adjacency, ray-cast BVH)
are populated — this is G-3's original prediction, confirmed still
unmitigated by anything shipped this session. Worse: DFM's analysis
cache is bounded by **entry count (50), not bytes** — several
large-but-legitimate uploads landing within its 15-minute window can
push cumulative memory past 2GB even without any single request being
pathological. **Whichever tier gets chosen, a triangle-count ceiling
(reject/flag above N triangles, NOT silently decimate-then-score — see
`docs/SCALING-AND-COMPLEXITY-ANALYSIS.md`'s 2026-08-25 correction on
why decimating before DFM's real checks run distorts the result exactly
like running them on a spoofed geometry would, wherever the decimation
happens) or a byte-bounded cache eviction policy is still needed** —
this was always G-3's own prescription, and moving to Cloud Run doesn't
close it — more headroom per request just makes the wall further away,
not gone. Also found: `RLIMIT_AS` (the
350MB memory cap added 2026-08-24) protects only the forked CuraEngine
child process, not the Python/uvicorn parent loading the mesh — a large
mesh can OOM the container inside Python before CuraEngine ever runs.
Narrower, cheaper fix than the full ceiling — worth doing regardless.

- [ ] **Cloud Run `--min-instances=1`** on `slicer-service`/`dfm` — would
  remove the remaining 5.7s/9.5s cold start, but has real idle-billing
  cost. Not yet applied — Pavan's call. (`--concurrency` tuning for both
  services was already applied 2026-09-01, see `docs/PROGRESS.md`.)
- [ ] **Not yet done, flagged not built** (as of 2026-08-28, re-check
  against the 2026-09-01 concurrency fix before treating as still
  accurate): `docs/COMPUTE-SCALING-ARCHITECTURE.md`'s two safe, no-new-cost
  Cloud Run tuning items — `--concurrency=2` for `slicer-service`/
  `--concurrency=4` for `dfm` (down from the live default of 80) and
  `--min-instances=1` on both to remove cold-start tax. Render backend
  tier upgrade and the async-ingestion/queue redesign remain explicitly
  gated on Pavan's budget sign-off, not silently built.

---

## 🟡 Small open items surfaced during recent fix passes

*(Each of these came up as a residual "still open" thread while fixing
something else — full context for each is in the matching dated entry in
`docs/PROGRESS.md`.)*

- [ ] **2026-08-27** — how long was the anonymous-customer-401 bug (fixed
  same day, see `docs/PROGRESS.md`) actually live, and did it predate
  this session? The old `adminStore.fetchConfigurations()` path (replaced
  earlier that session) called the exact same wrong `/admin/...`
  endpoints, so it looks pre-existing, not introduced that day — but
  nobody has confirmed exactly when, or whether it explains any of the
  "why didn't a customer complain about an empty material list" gap in
  past QA passes. Worth a deliberate look, not urgent.
- [ ] **2026-08-28 — `Get Help` guest contact info, genuine product
  decision.** Fixed for authenticated customers (they now get their
  email attached automatically), but a true anonymous guest still has no
  contact info anywhere in client state to send — block Get Help until
  they enter one, let it through with a caveat, or add a small inline
  email field right in that flow. Needs Pavan's call on how much friction
  belongs at that moment.
- [ ] **2026-08-28 — real schema gap, needs a migration.** Opening a
  `?projectId=X` quote always re-runs a fresh slice+DFM analysis, unlike
  the `?orderId=X` path (fixed 2026-08-19) which correctly reuses the
  customer's stored slice. Root cause: `ProjectItem` has no
  `slicerJson`/`configJson`/`dfmAnalysisJson` snapshot fields the way
  `QuoteLineItem` does — there's genuinely nothing richer to fall back
  to today. Real, scoped ticket: extend `ProjectItem` to match, populate
  it when a Get Help project is created, give the project-loading path
  the same `hasRealSlice` short-circuit the order path already has.
  **Same gap, restated 2026-08-29**: the internal quote builder wastes
  compute and can silently diverge from what the customer saw — opening a
  `?projectId=X` quote unconditionally re-slices + re-runs DFM for every
  part (`InternalQuoteBuilder.tsx:339`) instead of reusing the customer's
  already-computed estimate, for the same root-cause reason. Real cost is
  mostly latency (5-16s/part on cold Cloud Run) but the real risk is a
  re-slice matching a different material/producing a different number
  than what the customer's own estimate showed, with nothing surfacing
  the mismatch.
- [ ] **2026-08-28 — flagged, not actionable from this repo alone.**
  `apps/dfm` returned a 413 on a real upload that didn't look like its
  own clean JSON error response — likely something in front of it (a
  platform/proxy body-size cap) intercepting before FastAPI's handler
  runs. `backend`/`dfm`/`slicer-service` have all since moved to Cloud
  Run (Render fully decommissioned 2026-09-09) — worth re-checking
  whether Cloud Run's own proxy has the same behavior on a real upload,
  not assumed fixed by the platform change alone.
- [ ] **2026-08-28 — cosmetic only.** The `"PLA "`/`"ABS "` material rows
  still have a trailing space in the DB (shows in admin dropdowns) —
  `resolve_by_id_or_label`'s `.strip()` fix (2026-08-28) means matching
  works regardless now, but worth a quick admin-panel rename when
  convenient.
- [ ] **2026-08-29 — Email OTP signup verification — requested, still
  blocked on the same prerequisite as of 2026-09-09.** No real SMTP host
  is configured on the live Cloud Run backend — every transactional email
  (order-confirmation, quote-sent, send-to-production) still silently
  logs instead of sending. The support@/no-reply@ sender-identity code
  (`app/services/email_identity.py`, admin-editable from Admin → Settings
  → Email Identities) is done and live, and Pavan confirmed 2026-09-09
  the real host will be Google Workspace or Microsoft 365 (whichever
  `fracktal.in` already runs on) — but the actual relay credentials
  (`SMTP_HOST`/`SMTP_USER`/`SMTP_PASSWORD`) still need creating in that
  admin console and setting on the deployed backend before anything sends
  for real, OTP included. See the payment/email section above for full
  detail.
- [ ] **2026-08-29 — User/Customer identity model, earlier framing of the
  same question tracked in the OPEN DECISION section below.** Every
  signup creates only a `User` row (role defaults `"customer"`); a
  `Customer` row is created only at checkout, matched to nothing but a
  raw email string — no FK exists between them (deliberately removed
  2026-08-18). Most signups never buy, so `users` naturally dwarfs
  `customers`; worse, 6 separate places across `auth.py`/`customer.py`/
  `quotes.py` decide "is this the same person" via an inconsistent,
  unnormalized email-string comparison — the exact bug class
  (whitespace/case) already hit once on the PLA material bug. Three
  options, all needing a product call: re-add a nullable `Customer.userId`
  FK populated at checkout, collapse the two models into one, or add a
  normalized identity-resolution layer.
- [ ] **2026-09-01 — `SENTRY_DSN` is not set on the Render backend.**
  Sentry integration code exists (agent-crew wave 2) but is fully inactive
  in production; the only way to see a real backend error today is
  manually reading raw logs after the fact. Needs a real DSN (existing
  Sentry project, or a quick free-tier signup) — Pavan's call.
- [ ] **2026-09-01 — `support_burn` is hardcoded to `0`** in
  `InlinePartCard.tsx:856` — the DFM signal that's supposed to tell
  `dfm_policy.py`'s pricing gate "this part structurally needs support
  material" is a stubbed placeholder, not a real measurement (already
  known/documented, see the 2026-08-08 DFM-policy-wiring entry in
  `docs/PROGRESS.md`). Concretely: a customer can disable the Support
  Structures checkbox on a part with genuine unsupported overhangs today
  and nothing warns or blocks them. Real fix needs wiring a genuine
  overhang measurement through from the DFM report — scoped, not
  started.

---

## 🔴 OPEN DECISION, 2026-09-01 — Customer/User identity model

Founder noticed customer signups all landing in the `users` table and
asked why two tables exist at all. Traced via git archaeology, not
guesswork: the schema didn't start as today's disconnected pair — it
started as **three** models (`Customer` guest/billing, `User` customer
logins, `InternalUser` staff logins, added `0a2ae115` Jun 22), properly
linked (`Customer.userId → User.id`, a real 1:1 unique FK). `InternalUser`
was folded into `User` via a new `role` column on `fefea5dd` (Jul 1,
filed under an unrelated "fix:pricing config" commit message — no
indication this identity-model change was a deliberate call). The
`Customer.userId` FK itself was then dropped entirely on 2026-08-18
("never populated by any live write path," confirmed 0/9 rows had it
set at the time) rather than fixed.

**Recommendation on the table, not yet approved**: restore the FK
(`Customer.userId`, nullable, unique) rather than re-split `User` back
into three tables — re-splitting touches `auth.py`'s JWT claims, every
`require_role` check across ~15 route files, and all three frontend auth
stores, for what's fundamentally a data-linkage gap, not an
auth-architecture one. Plan: additive schema migration → a **dry-run,
read-only backfill report** (surfacing ambiguous/duplicate email matches
for a human decision, never auto-resolving them) → real backfill only
after review → `customer.py`'s checkout sets `userId` going forward →
`quotes.py`/`customer.py`'s ownership checks try `userId` first, keep
email-match only as the guest fallback. Fully reversible (nullable/
additive column). **Waiting on Pavan's go-ahead** on this approach
specifically, and on whether the dry-run report should land before or
after the schema migration itself.

---

## 👤 Per-person — what's open right now

*(The single source of truth for "what do I still have to do." Detail/
evidence for each item lives in the topic sections further down, or in
`PROGRESS.md` for anything already fixed. Reeban's and Sandhanam's
technical backlog shrank a lot after agent-crew wave 2, 2026-08-24 — see
that section below for full detail on what landed.)*

### Pavan

*(Every item below is now dated — buffer-deadline push, assigned
2026-09-02, nothing past 2026-09-04. Quick/founder-access-only items
front-loaded to today so they don't block anyone else's deadline.)*

**Direct execution (founder-access-gated, not delegated):**

| Task | Due |
|---|---|
| **Razorpay keys — confirmed missing from the live backend entirely.** `RAZORPAY_KEY_ID`/`RAZORPAY_KEY_SECRET`/`RAZORPAY_WEBHOOK_SECRET` are not set on whichever backend is live (now Cloud Run, see below — checked its env vars directly, still missing, carried over faithfully from Render's own gap). `payments.py` correctly 503s without them — **every real payment-intent request in production has been failing**, including the "pay for an accepted quote" flow shipped 2026-08-29. Once the real keys exist, the Razorpay dashboard's webhook URL also needs updating to point at the new Cloud Run backend host, not the old (now suspended) Render one. Blocks Aniket's invoice/payment work and the entire payment/checkout-edge-cases testing checklist. | **2026-09-02 (today)** |
| ~~Decide + execute the Render tier upgrade~~ — **moot, 2026-09-02**: `backend` migrated off Render to Cloud Run entirely (see below), no Render tier to upgrade anymore. | — |
| Mailtrap SMTP sandbox signup (free, no KYC) — unblocks real email testing + the Email OTP item | 2026-09-02 |
| Write down what "done" means for the product functional testing pass — Reeban/Aniket's e2e push above needs this to exist before they can call anything finished | **2026-09-02 (blocks their 09-04 deadline)** |
| Rotate the Supabase `service_role` key (go-ahead only — Sandhanam executes) | 2026-09-03 |
| `SENTRY_DSN` for the Render/Cloud Run backend — existing Sentry project, or a quick free-tier signup | 2026-09-03 |
| Confirm the Supabase `service_role` rotation was already done once before — no record confirms it | 2026-09-03 |
| Decide whether the local `apps/backend/.env` with real Supabase credentials found on this machine (never committed, properly `.gitignore`d) is intentional/expected | 2026-09-03 |

**Product/business decisions** (each blocks a piece of engineering work until decided):

| Task | Due |
|---|---|
| 67.2MB upload cap — is 50MB right, given ground-truth testing showed a legitimate file can hit it | 2026-09-03 |
| Disconnected quote lines: is "every `/pricing/calculate` call creates a new `QuoteLineItem`" a bug worth fixing or acceptable as-is | 2026-09-03 |
| CI branch-protection plan upgrade decision | 2026-09-03 |
| Real pricing numbers (materials/machines/process params/datasheets) — blocks Sandhanam's tuning and Reeban's material-coverage work | 2026-09-04 |
| Ship-or-defer call on the Tier-1 estimator service — largest unstarted chunk of the codebase. **Data now exists (2026-09-17)**: see FC-4 in the FDM costing section at the top of this doc and `docs/FDM-COSTING-RESEARCH.md` §0 | 2026-09-04 → re-decide with the data |
| `--min-instances=1` on `slicer-service` — keep, drop, or scheduler ping (FC-3 at the top of this doc; ~$39/month, more than all slicing compute at current traffic) | new 2026-09-17 |
| Material coverage: which of Fracktory-5's `abs+`/`cf-abs`/`cf-pc`/`cf-petg`/`peek`/`plapluss`/`ultem9085` to support, and whether `fracktal_aquatek-bvoh`/`fracktal_cpe` stay | 2026-09-04 |
| "CPE" material has zero real physics data — source it or retire the row | 2026-09-04 |
| Send-to-production email handoff — who receives it, what details, email vs. shared drive/queue | 2026-09-04 |
| Quote/order lifecycle Phase 2 sign-off — ~~payment-confirmation gate before production handoff~~ (done 2026-09-09, hard gate on card/UPI orders), "send to factory for manual price confirmation" escalation path still open | 2026-09-04 |

**Post-deployment bug bash** (sequenced after the Razorpay keys land above):
- [ ] A real Razorpay test-mode payment end to end (card + UPI) through the deployed checkout — 2026-09-04
- [ ] Admin console CRUD against the real deployed backend + Supabase — 2026-09-04 (or fold into Aniket's admin-console e2e pass above)
- [ ] Tie-breaker for any bug-bash finding severe enough to pause testing — as-needed, no fixed date

---

### Sandhanam (@SandhanamK)

**Most of your monitoring/observability and backend-correctness backlog
is done as of agent-crew wave 2, 2026-08-24** — Sentry, structured
logging, the two incident-alerting items, the circuit breaker, request-ID
correlation, `SliceCache` hit-rate logging (already existed), CDN/
`Cache-Control`, code-splitting, the sync-call offloads, the shared
resolver, and both the DFM-double-call and `get_current_user`
investigations (both correctly closed as "no change needed," with a real
reason each). Full detail in `PROGRESS.md`.

**Reassigned 2026-09-02**: your remaining backlog (14 items) has been
split across Naveen, Reeban, and Aniket below, grouped by domain fit,
each with its own clear task/description/deadline. Nothing left in this
section — see their sections for the detail.

---

### Reeban (@ReebanAustrive)

**Your technical backlog shrank a lot as of agent-crew wave 2,
2026-08-24** — both DFM priority fixes, DFM per-process Phase 1, the
`.3mf` decision, and nearly the entire `apps/slicer-service` and
`apps/dfm` audit lists are done (the auto-orient fix alone measured a
real 42-BVH-builds-to-1, 3.56s-to-1.63s improvement — full detail in
`PROGRESS.md`). What's left is mostly blocked on real-world data you
have to source, not more code:

- [ ] **FC-1 — formula evaluator in `def_json_resolver.py`** (see the
  FDM costing section at the top of this doc). Do this *before* the
  quality-profile item below: the vendored profiles' speeds/skin/support
  formulas are currently never evaluated headless, so the 2026-08-04
  1.3–3× print-time gap vs the Fracktory app is most likely this, not
  the profiles themselves.
- [ ] **FC-2 — slim the slicer image, `-m 2`, 60 s timeout, dirty-mesh
  pre-gate** (same section).
- [ ] Real per-variant quality profiles for `julia_250`/`volterra_300_alf`
  (needs physical printer-speed data, not something to fabricate) — fold
  in the material-temp reconciliation from the print-time investigation
- [ ] Split-plan for oversize parts — the bbox-fit/dispatch half is done;
  the ceil-division split-plan into segments/seams still needs a
  schema/UX decision before it can be built
- [ ] Seed real per-material DFM thresholds — blocked on Pavan's shop
  calibration numbers; the admin-entry plumbing is ready for them
- [ ] Support-mesh/slice pre-warming (exploratory) — same "upload once,
  toggle options" pattern `analysis_cache.py` already optimizes on the
  DFM side; worth investigating an equivalent on the slicer side
- [ ] PETG is the one genuinely untested material in the ground-truth
  slicer comparison — needs a real ground-truth run against actual
  Fracktory hardware, not something an agent can do
- [ ] `apps/slicer-service`'s concurrency-limit guard — **stale premise
  found 2026-09-01**: this was waiting on a Render tier decision, but
  `slicer-service` moved to GCP Cloud Run entirely on 2026-08-27 (see
  `PROGRESS.md`), so that blocker no longer applies. The guard itself is
  now folded into the bigger async-ingestion + Cloud Tasks queue
  proposal at the top of this doc — a queue's native per-queue
  dispatch-rate cap doubles as this guard. Still proposal-stage, still
  needs founder sign-off, just not blocked on Render anymore.
- [ ] The `DFM_INTERNAL_KEY` exemption still skips the per-IP rate limit
  entirely for all real customer/internal traffic, with nothing else
  bounding concurrent expensive analyses from that trusted caller — not
  covered by wave 2
- [ ] **New, 2026-08-24 (full-stack complexity audit,
  `docs/SCALING-AND-COMPLEXITY-ANALYSIS.md`) — `check_cavities`
  (`cavity.py`) has an uncapped O(C²) pairwise component loop.** The one
  check in the whole DFM suite without an explicit ceiling on its
  dominant loop variable, unlike every sibling check's 20,000-edge cap. A
  real prior incident already saw the component count reach 479 on one
  bad file. Needs the same class of cap the other checks already have.
- [ ] **New, 2026-08-24 — `warping.py`'s `face_indices` field has no
  cap**, unlike every sibling check's explicit `MAX_FACE_INDICES` slice —
  on a large, legitimately flat-bottomed part (not pathological), this
  response field alone could be several MB. Quick, isolated fix.
- [ ] **New, 2026-08-24 — the real triangle-count ceiling G-3 has always
  called for is still genuinely unmitigated.** A legitimate sub-50MB STL
  is plausibly ~1M triangles and can plausibly exceed 512MB-2GB per
  request once DFM's derived structures populate — confirmed, not
  theoretical. See the GCP Cloud Run scaling follow-ups section at the
  top of this doc — a triangle-count ceiling (reject/flag above N
  triangles, not silent decimate-then-score — decimating before the real
  checks run distorts the result the same way regardless of where it
  happens, see `docs/SCALING-AND-COMPLEXITY-ANALYSIS.md`'s 2026-08-25
  correction) or a byte-bounded cache eviction on `analysis_cache.py`
  (currently bounded by entry count, not bytes) is needed regardless of
  which platform runs the service.
- [ ] **New, 2026-08-24 — `RLIMIT_AS` (slicer-service's 350MB memory cap)
  only protects the forked CuraEngine child**, not the Python/uvicorn
  parent process loading the mesh (`main.py`'s `load_mesh()`,
  `_rotate_stl`'s copy+transform+export) — a large mesh can OOM the
  container inside Python before CuraEngine ever runs. Narrower, cheaper
  fix than the triangle-count ceiling above — worth doing regardless.
- [ ] **Issue #151 (split from the now-closed Issue #140, see
  `docs/PROGRESS.md`'s 2026-08-27 entry) — two pieces still open:**
  - [ ] Intent profiles (`_eng`/`_visual`/`_quick`) — the files are
    already vendored in-repo (`resources/base-configs/...`), so "blocked
    on data" was imprecise — the real blocker is that those files' values
    use Cura relative-value formulas (`=default_material_print_temperature
    + 10`, etc.) that only Cura's own Python layer evaluates; this
    codebase calls `CuraEngine -s key=value` directly with no formula
    evaluator, so naively merging them would emit invalid settings, not a
    no-op. Needs a small formula resolver plus a new `intent` parameter
    end-to-end — a scoped feature.
  - [ ] Quality-before-material inheritance order — confirmed unchanged
    (`cura_command.py`), confirmed still deliberate, confirmed still
    untested either way. Still needs the real-Fracktory ground-truth
    comparison re-run with the order flipped before anyone reverses it.

*(Slicer/DFM prod e2e spot-check now tracked under the "PROD END-TO-END
TESTING" section at the top of this doc, due 2026-09-04 — not duplicated
here.)*

**Reassigned from Sandhanam, 2026-09-02** (pricing/DFM-adjacent, grouped
with your existing domain):

- [ ] **Task: confirm the `DFM-Engine` submodule pin-bump discipline holds
  going forward.** Description: the pin was bumped to `30413a8` as part
  of wave 2 (see `PROGRESS.md`) — confirm the team's actual workflow
  (edit in `apps/dfm`, commit/push there, then bump the pin here) is
  being followed on every subsequent `DFM-Engine` change, not just that
  one. Due: **2026-09-03**.
- [ ] **Task: tune process parameters with real shop numbers.**
  Description: blocked on Pavan/finance supplying invoices/utilization/
  recoat times (same blocker as your existing "seed real per-material DFM
  thresholds" item above) — build the plumbing against placeholders now
  so it's a data-drop-in once the numbers land, not a code change. Due:
  **2026-09-04** for the placeholder plumbing; the real tuning itself is
  blocked on Pavan's data, no fixed date.
- [ ] **Task: cap `resolve_by_id_or_label`'s full-table scan.**
  Description: the 5 material/machine/process/precision resolution
  lookups in `pricing.py` fetch the entire active-rows table and filter
  in Python, not pushed into SQL — invisible today (dozens of rows),
  becomes 5 full-table transfers-and-scans per `/pricing/calculate` call
  if the catalog grows into the thousands (e.g. per-color/per-batch
  material SKUs). Due: **watch-and-raise, no fixed deadline** — not
  urgent at today's catalog size, revisit if row counts climb.
- [ ] **Task: compare DFM engine checks against real pricing/order
  outcomes.** Description: once there's enough real order volume to
  trust the comparison, check whether DFM's pass/warn/block verdicts
  actually correlate with real production outcomes (rework, failed
  parts, customer complaints). Due: **watch-and-raise, no fixed
  deadline** — blocked on real order volume existing yet.
- [ ] **Task: raise the synchronous-slicing design question once traffic
  justifies it.** Description: every slice still runs synchronously
  inside the HTTP request — fine at today's traffic, but raise it once
  concurrent uploads become common or slices regularly exceed ~10-15s
  (ties into the async-ingestion/Cloud Tasks queue proposal at the top
  of this doc). Due: **watch-and-raise, no fixed deadline**.

---

### Aniket (@aniketmukherjee-jpg)

**Invoice PDF generation is done** (agent-crew wave 2, 2026-08-24 —
real itemized PDFs via reportlab, attached to the order-confirmation
email, see `PROGRESS.md`). That closes out the entire P1-4 remainder.

*(Internal portal + admin console prod e2e testing now tracked under the
"PROD END-TO-END TESTING" section at the top of this doc, due 2026-09-04
— not duplicated here.)*

**Reassigned from Sandhanam, 2026-09-02** (infra/deployment-verification,
grouped with your admin-console prod testing above):

- [ ] **Task: post-deployment infra bug bash.** Description: confirm
  every env var actually took effect on whichever backend is live (watch
  the Cloud Run cutover above — verify against the right one), CORS
  works from the real Cloudflare origin, the Razorpay webhook fires
  (once Pavan's keys land), SMTP sends (once Mailtrap creds land). Due:
  **2026-09-04**, same window as your admin-console e2e pass — fold it
  into the same testing session rather than a separate pass.
- [ ] **Task: wire a scheduled uptime/health check.** Description:
  Sentry catches errors when they happen, but nothing proactively pings
  the 4 live services — `scripts/smoke.py` still only runs on-demand.
  Due: **2026-09-04**.
- [ ] **Task: latency/performance test against the real deployed
  services** (not localhost). Description: genuinely untracked so far —
  watch specifically for proxy/gateway timeout ceilings on Cloud
  Run/Render. Due: **2026-09-04**.
- [ ] **Task: deployment architecture review, with Pavan.** Description:
  confirm 4 independently-deployed services with no staging/rollback
  story is the intended shape, now that `backend` is mid-migration to
  Cloud Run too. Due: **2026-09-04** (schedule the conversation with
  Pavan by then, doesn't have to conclude by then).
- [ ] **Task: Redis-only-if-scaled decision** (tied to the deployment
  review above, not standalone). Description: already audited
  (`docs/BACKEND-CACHING-ARCHITECTURE.md`) — proposes an in-process
  TTL+invalidation cache (same shape as `app/services/config.py`,
  already built and shipped 2026-08-28 for exactly this), explicitly
  **not** Redis, since `backend` is single-instance; re-open specifically
  when it goes multi-instance, not before. Due: **no fixed deadline**,
  decide alongside the architecture review above.
- [ ] **Task: rotate the Supabase `service_role` key** (execution only —
  needs Pavan's go-ahead first, due 2026-09-03 on his list). Description:
  the key was flagged compromised since the original deploy plan; once
  Pavan says go, execute the rotation and update every backend's env
  vars (Render + the new Cloud Run service). Due: **2026-09-04**,
  contingent on Pavan's go-ahead landing first.

---

### Naveen (@Naveenthesparrow)

**`useReferenceData.ts` adoption is now fully done** —
`InternalQuoteBuilder.tsx` was migrated in wave 2 (2026-08-24, with real
care taken around a few reads that need live, not stale, values — see
`PROGRESS.md`); the "Generic Materials" tab stays on `adminStore.ts`
permanently since no backend route exists for it to migrate to. The 5
"New, 2026-08-24" full-stack-complexity-audit findings assigned to you
(IndexedDB eviction, DFM re-check re-upload, adminStore/React-Query
duplicate ownership, `createObjectURL` leaks, `stlAnalyzer.ts` allocation)
are also all fixed now — see `PROGRESS.md`'s 2026-08-26/27 entry for
full detail (PRs #141/#147/#148/#149/#150).

- [ ] **Customer-journey prod e2e testing, due 2026-09-04** — see the
  "PROD END-TO-END TESTING" section at the top of this doc for the full
  scope (upload through order history, cross-device/mobile, the two-tab
  session re-test). Same ownership area as before; the difference is
  you're no longer also coordinating the other three checklists solo —
  Reeban and Aniket now own theirs directly.

**Reassigned from Sandhanam, 2026-09-02** (lighter cluster, given your
main deadline above):

- [ ] **Task: check in with the `backend` branch's author.** Description:
  ~10-minute conversation to confirm whether that branch's
  `pricing_configurations` table is still relevant, or safe to drop as
  dead schema. Due: **2026-09-03**.
- [ ] **Task: flag the login rate limiter/circuit breaker's
  single-instance-only assumption before any horizontal scaling.**
  Description: both explicitly assume one backend replica (own code
  comments say so) — a lockout becomes "5 attempts × N replicas," and the
  circuit breaker becomes "3 failures × N replicas" before it stops
  hammering a dead dependency, the exact thing it exists to prevent. Not
  urgent at today's 1 replica. Due: **watch-and-raise, no fixed
  deadline** — re-check specifically before the Cloud Run backend
  migration above ever goes past `--max-instances=1`.
- [ ] **Task: design around the 7×-file-transfer inefficiency before
  volume grows.** Description: one real customer flow (upload + one
  `/pricing/calculate` call) sends the same file over the network 7
  times (browser→backend, backend→Supabase, backend→slicer-service ×2,
  backend→DFM ×2, Supabase→backend) — 4 of those hops are avoidable
  multipart re-POSTs a shared object-store reference could eliminate.
  Due: **watch-and-raise, no fixed deadline** — not urgent at current
  traffic.

---

## 📋 Dependency map

```
Pavan: real pricing numbers ──► unblocks Sandhanam's D2/P4-7 tuning
                             ──► unblocks Reeban's material-coverage decision follow-through

Pavan: Razorpay test-mode key signup ──► unblocks Aniket exercising the real checkout-to-paid flow

Reeban: split-plan for oversize parts ──► needed before Phase 3's larger multi-process
                                           pricing work can assume every part fits one machine
```

---

<!-- The old "Render reliability incidents" open-decision detail (the
2026-08-19 OOM crashes that triggered the Cloud Run migration) was removed
2026-09-09 -- fully resolved, fully superseded (Render is deleted
entirely), and already recorded as history in docs/PROGRESS.md's
2026-08-26 entry, per this doc's own header rule that resolved-item
history belongs there, not here. -->

---

## 🔴 Real incidents, 2026-08-17/18 — for the record, mostly no open action

**Auth session hijacked across browser tabs (fixed `725bc36`,
2026-08-18)**: a single shared `localStorage` key across customer/
internal/admin portals meant logging into any one portal in one tab
silently hijacked every other open tab's session. Fixed with two
independently-persisted auth stores. **Still needs a live two-tab
browser re-test to fully close out** — not yet done as of the fix
landing, worth folding into the product functional testing pass.

**`default_margin_percent` sat at 0% in the live DB for ~5 days
(2026-08-12 to 2026-08-17)**: every real quote in that window priced at
bare cost, zero markup — root cause was almost certainly incidental live
testing of admin config earlier in a session. Fixed by resetting to the
documented 25% value. **No audit trail exists to confirm who/what was
affected** — if any real orders were placed in that window, they were
undercharged and worth a manual review. This is the exact gap an
`EngineConfigAudit` table (schema exists, nothing reads/writes it yet)
is meant to close.

**Near-miss, 2026-08-17**: a PR briefly reverted this entire file to a
much older state when merged, wiping several days of sections. Caught
and restored same-day — noted here as a reminder that a doc revert
inside a code PR is easy to miss during a code-focused review.

---

## 🧪 Product functional testing — the four checklists

*(Full detail — scope, ownership, deadline — now lives in the "PROD
END-TO-END TESTING" section at the top of this doc, assigned 2026-09-02,
due 2026-09-04. Kept as a one-line index here since other sections link
down to this heading.)*

---

## 🟡 Phase 2 — needs schema change + product sign-off, not started

From the 2026-08-13 quote/order lifecycle investigation. Phase 1 (no
schema change) is fully fixed — see `PROGRESS.md`. These four still need
Pavan's product call before anyone builds them (also listed in his
section above):

- **No parent `Quote` entity** — multi-part quotes fragment into
  unrelated `QuoteLineItem` rows with nothing linking them. Needs a real
  `Quote` header row + migration.
- **Quote email is a bare status ping, not an invoice** — no PDF, no
  itemized breakdown, no payment link. Needs real invoice generation
  (ties into Aniket's invoice-PDF item — note invoice PDF generation
  itself now exists as of wave 2, see `PROGRESS.md`, but it's only wired
  to the order-confirmation email, not the quote email specifically) + a
  payment-request flow.
- ✅ **Fixed 2026-09-09 (partial).** Founder confirmed: hard-gate, not
  just a flagged note. `send_order_to_production` (`customer.py`) now
  400s for a card/UPI order whose `status` isn't genuinely `"paid"` (set
  only by the Razorpay/Pine Labs webhook — no staff override exists for
  this gate). `bank_transfer`/`pay_later` orders still get the pre-
  existing informational note only, since those methods have no
  automated payment status to gate on at all. Still open: this is a hard
  gate on the *existing* ad-hoc "Send to Production" button, not the
  real `Quote`-entity/escalation-path redesign below — those two items
  are unaffected.
- **No "send to factory for manual price confirmation" escalation
  path** — net-new UI/workflow, doesn't exist at all today.

---

## 🟢 Deliberately deferred, listed for completeness only

Nothing here is urgent given the above isn't fully staffed: P1-5
notifications (bundle scoping with the send-to-production handoff
question, Pavan's section above), the P1-2 `ownerRef`/session-cookie
redesign (narrowed in scope now that guest-checkout account linkage is
fixed — the only remaining case is a guest who never registers at all
and clears `localStorage`), the Tier-1 estimator service (P2-1/2/3,
awaiting Pavan's ship-or-defer call), and the Phase 3/4 roadmap items
(SLA/DLP/SLS/MJF/DMLS volume-based pricing, STEP/IGES ingestion, etc. —
sequenced behind Phase 1/2 closing).

**Doc-staleness items found in the 2026-08-19 cross-cutting audit, no
owner yet** (small fixes, low urgency, listed here so they aren't lost):
`docs/AUDIT-2026-07-30.md` is stale on 4 of its own P0 findings with no
fix annotations; `docs/WORKFLOW.md` still describes the DFM gate as
UI-only/bypassable, contradicted by CLAUDE.md's own record of it being
fixed; `docs/PRICING-ENGINE-SPEC.md`'s stated launch scope contradicts
the actual FDM-only seeded DB; CLAUDE.md's PRICING-ENGINE-SPEC
reconciliation still claims `ParameterSet`/`EngineConfigAudit` don't
exist in the schema (they do, since 2026-08-11 — only the functional gap
it's really describing, that nothing reads/writes them yet, is still
real). No documented backup/disaster-recovery story for the single
Supabase instance backing all 4 services, despite real traffic now
flowing.
