# Fracktal OPS — Team Task Breakdown

**Status:** pending-only tactical board. Restructured 2026-08-10,
reconciled against real code/deploy state 2026-08-20, **reorganized
2026-08-20 (evening) around per-person clarity** now that agent-crew wave
1 closed out a large batch of open items, **swept for staleness/duplication
2026-09-11** (closed PRs/issues, resolved decisions, and superseded testing
plans moved out or removed — see `docs/PROGRESS.md` for their full
history) — the per-person section below is now the authoritative "what's
open" view; everything else in this doc is supporting detail/evidence.
**All resolved-item history lives in `docs/PROGRESS.md`, not here** — if
you want to know what already shipped or why a decision was made, go
there.

**Rule for every task:** done = subtasks checked + tests green (`unittest`
/ `tsc`) + verified live on the running stack + PR reviewed by one
teammate.

**Team**: Pavan, Sandhanam (@SandhanamK), Reeban (@ReebanAustrive),
Aniket (@aniketmukherjee-jpg), Naveen (@Naveenthesparrow).

---

## 🔴 NEW 2026-09-17 — FDM costing research: work ready to pick up

**Update 2026-10-16 (#391): the Tier 1 estimator (FC-4…FC-8) is retired and deleted — the real slice is the price. FC-1 still applies to the slicer.**

**Decided 2026-09-19 (Pavan): this is the plan — build it.** FC-1 is the
explicit machine-class settings record (not a formula evaluator), FC-3 and
FC-4 are decided, FC-5…FC-7 are go.

Source: [`docs/FDM-COSTING-RESEARCH.md`](./FDM-COSTING-RESEARCH.md)
(measured, not opinion — 25 real CuraEngine slices vs. three slicer-free
estimators, plus the slicer/literature/cost survey; scripts and numbers in
`docs/research/fdm-costing/`). Read its §0 (one page) before picking any
of these up. Ordered by value; FC-1 is a prerequisite for every accuracy
item after it.

| # | Task | Owner (suggested) | Effort | Acceptance criteria |
|---|---|---|---|---|
| **FC-1** | **Machine-class settings record — decided 2026-09-19 (Pavan), replaces the formula-evaluator idea.** Headless CuraEngine never evaluates Cura's Python `"value"` formulas, so every slice today runs on stock `fdmprinter` defaults (outer wall 30 mm/s not 34, skin 30 not 48, **8 top + 6 bottom skin layers not 4 + 4**, normal not tree supports). Instead of evaluating the profile chain, drive the engine from one explicit generic record per machine class × quality tier (+ material multiplier): the ~15 fields in the research doc's Decision block, emitted as `-s` overrides on top of stock defaults by `cura_command.py`, and handed unchanged to Tier 1 as the estimate contract's `machine`/`parameters` blocks. Seed file in `apps/slicer-service/resources/machine_classes/`; admin-editable JSON column on `Machine` later (Track A schema). | Reeban (owns slicer profiles) | 1–2 d | (a) seed JSON for `julia_250` Normal/High/Ultra with the Decision-block values, confirmed against one settings dump from the Fracktory app (diff the ~15 fields, record the diff in PROGRESS); (b) `cura_command.py` emits every field as `-s`, with a unit test asserting the exact args for one class/tier; (c) the flattened def is no longer consulted for any field in the record; (d) settings echo: parse the G-code header/`;TIME:` and the engine's `-p` dump to assert the values took effect (ties into `TRACK-B` B1-10); (e) re-run the 2026-08-04 three-file comparison vs the Fracktory app and record the new ratio; (f) re-baseline `docs/research/fdm-costing/results.csv`. |
| **FC-2** | **Slim the slicer image + bound the cost tail.** Dockerfile copies the whole 1.3 GB extracted Cura GUI; `ldd` shows CuraEngine needs only `libArcus.so`, `libpolyclipping.so.22`, `libssl.so.3`, `libcrypto.so.3` (9.4 MB). Also: pass `-m 2` (CuraEngine 5 sizes its own thread pool to `hardware_concurrency()-1`, not OpenMP), drop the 180 s timeout to 60 s, and add a pre-gate (non-watertight / boundary-edge count from DFM, triangle cap) that returns a clear 4xx instead of a 50–83 s stitch (measured on a 43k-triangle dirty mesh). | Reeban or Naveen | 0.5–1 d | image runtime payload ≤ ~50 MB; byte-identical G-code on the research corpus before/after; a known-dirty mesh is rejected in <1 s with an actionable message. |
| **FC-3** | **`--min-instances=1` on `slicer-service` — decided 2026-09-19 (Pavan, with the recommended plan): drop it and replace with a Cloud Scheduler ping every ~10 min ($0).** It costs ~$38.88/month at 2 vCPU / 4 GiB, more than all slicing compute at ≤10k slices/month (research §3.2); the ~5–10 s cold start is Python import time, not image pull. Once Tier 1 (FC-5) answers the interactive path, the warm instance has no remaining purpose. | Naveen (Cloud Run) | 0.5 d | `--min-instances` unset; scheduler job hitting `/health` every 10 min; `GCP-CLOUD-RUN-DEPLOY.md` §4 updated; first-request latency after 15 min idle recorded. |
| **FC-4** | **Ship Tier 1 — decided 2026-09-19 (Pavan): go.** Data: the per-layer cross-section prototype is at 6.9 % time / 3.1 % material vs CuraEngine without supports, 16 % / 8 % with; bulk volume/bbox formulas are 23–50 % off and cannot be calibrated into shape. Reasons to ship are interactive latency and slicer independence, **not** compute cost (the pure-Python prototype is currently slower than Cura). Unblocks FC-5 – FC-7. | — | decided | — |
| **FC-5** | **Build Tier 1 from the prototype** (`docs/research/fdm-costing/estimator.py` + `robust_sections.py`) into `apps/estimator` per `ESTIMATION-ENGINE.md` with the **eight amendments in research §7.2** (exact polygon offsets, wall material from the band area, Cura's `infill_line_distance` multipliers, Cura's exact min-layer-time rule, contour stitching as a hard prerequisite, no plane sampling, support via Cura's layer recursion, stitching stats in `confidence.warnings`). Performance target needs vectorised z-bucketed slicing + `shapely.set_precision` + single-layer skin comparisons. | Track B (whoever takes `apps/estimator`; maps onto `TRACK-B-ENGINES.md` B1-2…B1-5) | 8–10 d | corpus regression in CI: ≤10 % time, ≤5 % material vs Tier 2 on every no-support part; ≤2 s at 300k triangles; 100 %-infill self-check within 2 % of mesh volume; stitched bunny within 5 % on material. |
| **FC-6** | **Support model = CuraEngine's own layer recursion** (`support.cpp::computeBasicAndFullOverhang`: overhang = layer − offset(layer below, tan(angle)·h), joined top-down, minus xy-distance; interface layers; `support_infill_rate`). The ray-cast projection recovers only 40–100 % of Cura's support material and 25–60 % of its support time. | Track B | 2 d | support material within ±20 % on the 7 support slices in the corpus. |
| **FC-7** | **Calibration loop.** Log every Tier 2 slice as a Tier 1 sample (same geometry hash + parameters); fit `a, b` per machine × material; the research corpus becomes `test_estimator_corpus.py`. Report residual scatter as `expectedErrorPercent`. Alert when Tier 1 vs Tier 2 disagree beyond the band — it is also a QA signal on the slicer (FC-1 is proof the slice can be the wrong one). | Track B | 2 d | the −5.5 % measured bias disappears after fit; the band is a monitored number in admin. |
| **FC-8** | *(optional)* **Firmware-level G-code time simulation** (`gcodestat`-style, Julia planner constants). The simulator and CLI validation workflow have been implemented (`gcode_time_simulator.py`). However, **FC-8 is explicitly deferred pending a physical three-print measurement protocol** (small print, 4h print, support-heavy print). Until measured physical durations prove that CuraEngine is outside 5% error and that FC-7 linear calibration cannot fix it, the simulator should not be expanded or integrated. | Reeban (needs machine access) | 2–3 d | matches measured print time within 5 % on 3 real prints. |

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

## 🟢 Closed/merged, 2026-09-07 to 09-10 — full history in `docs/PROGRESS.md`

Issues **#154/#156/#158/#159** (infinite render loop, "My Quotes" never
updating, checkout missing-field messaging, checkout state lost on
navigation) fixed directly on `main`, tested, deployed. **PR #161**
(#157, guest order leakage) merged. **PR #160** and **PR #162** (both
alternate fixes for #156) closed as superseded — #162's
`statusActorId IS NULL` heuristic is worth remembering if that endpoint
is revisited. **PR #152** (single-item confirm) merged — its real,
now-quantified shipping-cost concern lives on as **issue #170** below,
and the upload-concurrency finding it surfaced lives on as **issue #167**
in the Cross-Cutting/Infra testing section. Also fixed this window: a
process gap where 8 commits were deployed from local build artifacts
without ever reaching `origin/main` (caught, pushed, no recurrence
since); a pointless 403-retry storm on two admin queries
(`retryUnlessForbidden`); slicer-service/dfm Cloud Run capacity bump
(`--max-instances` 2→4 on both, `--min-instances=1` on slicer-service)
after a log audit traced 62-151s `/analyze` calls to container
contention, not redundant compute.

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

## 🔴 PROD END-TO-END TESTING v2 — Naveen, Reeban, Aniket & Pavan, due 2026-09-15/16

**Supersedes the original 2026-09-02/09-04 testing push** (assignment
detail removed from this doc 2026-09-11 as stale — it predates the
payment gateway, the DFM rotation fix, and PRs #152/#163/#173/#174). This
is the current, current-code-grounded breakdown, also
mirrored into ClickUp (5 imported lists — Customer Portal, Internal/Admin
Portal, Public Tools, Cross-Cutting/Infra, Open Decisions) so it can be
tracked/assigned there instead of only as checkboxes in this file. Every
item below cites the real commit/issue it's regression-testing — this
isn't a generic smoke-test pass.

### Naveen — Customer Portal, due 2026-09-15
- [ ] **Guest auth gate (PR #173/#174 regression)** — AuthModal correctly
  blocks + resumes Calculate/Get Help for a guest, preserves part config,
  never shows for a logged-in customer. Fold in the two-tab
  session-hijack re-test (fixed `725bc36`, 2026-08-18, never re-verified
  live) since this PR replaced the auth flow it touches.
- [ ] **Upload & first-pass DFM** — single/multi-file upload, bad-file
  rejection, 50MB boundary. Multi-file is a regression check for issue
  #167 (intermittent 500 — still open, not yet fixed).
- [ ] **DFM orientation (regression for #176, fixed 2026-09-10)** —
  applying/reverting the recommended pose must change the actual
  score/verdicts, not just the 3D viewer's rotation. **Due 2026-09-13**,
  ahead of the rest — this just shipped and needs fast confirmation.
- [ ] **Configuration wizard & pricing** — material/infill/precision/
  quantity steps, DFM-verdict-gated Confirm (block/consult/pass).
- [ ] **Confirm order, individual vs. entire project** — per-part confirm,
  triple-click dedup, the ready/help split dialog (PR #174). Log the real
  shipping-cost gap from issue #170 while testing this.
- [ ] **Get Help scoping (issue #172)** — document current bundling
  behavior post-merge; this is a known open bug, not expected to pass.
- [ ] **Checkout & payment** — bank transfer, card/UPI via Pine Labs test
  mode (webhook must flip status to `paid`), guest checkout.
- [ ] **My Quotes / My Orders / tracking** — issue #156 regression, and
  specifically **verify a paid card order sent to production shows
  "In Production," not stuck at "Order Placed"** (regression for #169,
  fixed 2026-09-10).
- [ ] **Support Requests page** (new, PR #173/#174) — ticket list + badge
  count accuracy.

### Reeban — Public Tools, due 2026-09-13 (fast turnaround, smaller surface)
- [ ] **`/dfm-check` (regression for #176)** — default view already shows
  the recommended-pose score; toggling is instant after the first fetch;
  material change invalidates both cached poses; rate-limit 429 behavior.
- [ ] **Cross-check `/dfm-check` vs. customer portal's Full DFM Report**
  on the same file/material — surfaces whether issue #177's score
  mismatch is still live; document precisely if scores diverge.

### Aniket — Internal/Admin Portal, due 2026-09-15
- [ ] **Internal navigation (regression for #166, fixed)** — Home no
  longer switches to the customer session.
- [ ] **Quote builder & pricing sync (PR #163)** — multi-part revision
  correctly sums revised + untouched parts; accept-quote status
  transition; isolated Calculate/Send loading states.
- [ ] **Orders & fulfillment** — confirm→placed transition; **Send to
  Production hard-blocked on an unpaid card/UPI order** (regression for
  the 2026-09-09 payment gate); full fulfillment-pipeline status walk.
- [ ] **Projects / Get Help leads** — guest contact info now always
  populated; DFM<30 auto-routing still forces `needs_help`.
- [ ] **Admin settings** — new Email Identities panel (live edit, no
  redeploy); Materials/Machines/Processes/Precision/Infill CRUD; Pricing
  Engine live edits.
- [ ] **Admin console against the real deployed backend** — re-run the
  above against Cloud Run + Supabase, not localhost.

### Pavan — Cross-Cutting/Infra, due 2026-09-12 (do first — gates confidence in everything else)
- [ ] **Slicer-service memory fix (issue #168, deployed)** — real complex
  STL at 40-55% infill through the live flow succeeds with no 500; any
  failure now logs a real cause, not a bare 500.
- [ ] **Upload concurrency (issue #167, still open)** — reproduce and
  document the current failure rate; diagnostic only, not yet fixed.
- [ ] **Payment webhook end to end** — successful AND deliberately-failed
  Pine Labs test payments both land on the correct order status.
- [ ] **Deployment sanity** — every Cloud Run service on its latest
  revision at 100% traffic; Cloudflare Pages frontend matches `main`.

### Open decisions this pass will surface — need Pavan's call, due 2026-09-16
- [ ] **Issue #170** — shipping cost per individually-confirmed part vs.
  per order. Testing above will hand you the real ₹ figure again.
- [ ] **Issue #172** — Get Help scope (whole job vs. clicked part only).
- [ ] **Issue #177** — DFM score mismatch between the displayed report and
  the pricing gate.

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
  `--min-instances=1` on both to remove cold-start tax. The
  async-ingestion/queue redesign remains explicitly gated on Pavan's
  budget sign-off, not silently built.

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
- [x] **2026-08-28 — `Get Help` guest contact info — superseded by the
  auth gate.** Was a genuine open decision (a true anonymous guest had no
  contact info anywhere in client state); moot since PR #173/#174 (issue
  #171, 2026-09-10) now requires login/signup before Get Help or
  Calculate at all — every Get Help submission now has a real account
  behind it.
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
- [ ] **User/Customer identity model** — see the dedicated OPEN DECISION
  section right below for full detail (schema archaeology, the
  recommendation on the table, what's blocking it).
- [ ] **2026-09-01 — `SENTRY_DSN` is not set on the live backend
  (Cloud Run, formerly Render).** Sentry integration code exists
  (agent-crew wave 2) but is fully inactive in production; the only way
  to see a real backend error today is manually reading raw logs after
  the fact. Needs a real DSN (existing Sentry project, or a quick
  free-tier signup) — Pavan's call, was due 2026-09-03, overdue.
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
- [ ] **2026-09-17 — Precision/quality-tier resolution: 2 real bugs + a
  design gap, found investigating "no price variation when changing
  precision."** All verified directly against code + a direct in-process
  probe of `build_cura_command()` (no live CuraEngine binary available in
  the investigating environment — `apps/slicer-service/bin/` absent — so
  the probe calls the exact same Python code path a real request would,
  short of the actual subprocess).
  1. **Wrong seed value.** `seed_catalog.py`'s `PrecisionOption` seeds
     Draft=0.3mm, Standard=0.2mm, **High=0.12mm**. The real Cura/Fracktory
     reference (confirmed against `slicer-service/nozzle_selector.py`'s
     own canonical `QUALITY_TO_LAYER_HEIGHT` table, and matching a
     Fracktory desktop app screenshot) is Ultra=0.10, High=**0.15**,
     Normal=0.20, Low=0.30 — our High is simply wrong, and we don't offer
     an Ultra tier at all.
  2. **Landmine — do not fix #1 alone.** `pricing.py:515-518`'s
     `resolved_quality_type` guesses the CuraEngine tier from a magic
     threshold on the raw mm value (`< 0.15` → "high", `> 0.25` → "low",
     else "normal") instead of passing through the PrecisionOption's own
     real tier identity. This only classifies "High" correctly *today*
     because of the wrong 0.12mm value — probed directly: correcting the
     seed to the real 0.15mm flips the classification to "normal" tier
     (`0.15 < 0.15` is false), silently downgrading every "High" quote's
     internal quality tier the moment the seed-data bug is fixed alone.
     **Fix both together, or fix #2 first.** Same fragile threshold
     pattern is duplicated as dead/unused code in
     `InlinePartCard.tsx:883-889` (`resolvedLayerHeight`/
     `resolvedQualityType` are computed but never referenced again in the
     file — confirmed via grep — safe to delete outright).
  3. **Design gap, not a regression:** even with tier classification
     fixed, quality tiers carry almost no real differentiation today.
     Dumped `resolve_fracktal_material_quality()`'s actual settings for
     PLA @ 0.4mm across all 4 tiers — every tier's vendored `.inst.cfg`
     contains *only* `layer_height` (0 material-specific settings), and
     `layer_height` itself is excluded from re-application in
     `cura_command.py` (already set explicitly from the DB value). So
     Draft/Standard/High/Ultra differ *only* in the raw layer-height
     number — no speed, wall-count, or top/bottom changes the way a real
     Cura quality preset implies. Extends the already-known "real
     per-material quality profiles... never read" gap in the
     `slicer-service` skill.
  - **Infill checked in the same pass — confirmed still working, no
    action needed.** The 2026-08-03 H1 fix (`docs/PROGRESS.md`) — Cura
    computing `infill_sparse_density` → `infill_line_distance` itself,
    ignoring `-s` overrides — is still live: `cura_command.py` still
    computes `infill_line_distance` directly in Python
    (`calculate_infill_line_distance()`) rather than trusting CuraEngine
    to derive it. Not re-broken.
- [x] **2026-09-17 — Auto machine selection can't optimize on cost (#198).** Resolved:
  - **Differentiated Machine Rates**: `seed_catalog.py` now uses structured machine
    definitions with tiered staging rates in INR/hour:
    - **Julia 250** (Basic desktop FDM, 250×250×300 mm): **₹120.0/hr**
    - **Volterra 300 ALF** (High-temp heated chamber, 300×300×400 mm, 450°C): **₹220.0/hr**
    - **Twin Dragon 600** (Large-format dual extruder, 700×600×400 mm): **₹320.0/hr**
    Can be configured via environment variables (`MACHINE_RATE_JULIA_250`,
    `MACHINE_RATE_VOLTERRA_300_ALF`, `MACHINE_RATE_TWIN_DRAGON_600`).
  - **Validation**: `validate_machine_rates()` rejects missing, non-positive, non-finite,
    undifferentiated, or placeholder (100.0/hr) rates, failing loudly with actionable errors.
  - **Admin Safety & Backfill**: Seeder preserves idempotency. An explicit command
    `uv run python seed_catalog.py --backfill-placeholders` updates existing database rows
    sitting at the placeholder rate (₹100.0/hr) while strictly preserving admin-configured rates.
    Run `uv run python seed_catalog.py --check-placeholders` to inspect current rates.
  - **MachineMaterial Overrides**: `machine_selection.select_machine()` now accepts `material_id`
    and optimizes using the effective rate (`costPerHourOverride` if active), keeping selection
    and pricing breakdown synchronized.
  - **Testing**: Added unit tests in `test_machine_selection.py` (selection across differentiated
    costs, volume constraints, high-temp gating, cost inversion, tie-breaker, and overrides)
    and `test_seed_catalog.py` (rate validation, insert, backfill, admin preservation, idempotency).
    Verify with `uv run --with pytest pytest test_machine_selection.py test_seed_catalog.py`.
  - **Pre-deployment Requirement**: Final production rates must be reviewed and confirmed
    with shop/finance owners before deploying to live production.
  - **Remaining note (sub-item b/c)**: Geometry used during machine selection remains the
    upload-time bounding box per current architecture; post-rotation recalculation is tracked in #267
    (as is the still-unrun live check that CF-Nylon/PC or oversized parts resolve to Volterra/Twin Dragon).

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
that section below for full detail on what landed. **Staleness note,
2026-09-11**: the specific due-dates below are from the 2026-09-02
buffer-deadline push and are all now overdue by a week+ — kept as-written
since nobody has confirmed live status on most of them, but read them as
priority order/backlog, not live deadlines, until reconfirmed. Anything
this session verified as done or superseded is marked inline. The
customer/internal/admin e2e testing items that used to live here are now
superseded by the **PROD END-TO-END TESTING v2** section above — not
duplicated in this section anymore.)*

### Pavan

**Founder-access-gated (not delegated), status needs reconfirming:**

| Task | Originally due |
|---|---|
| **Razorpay keys** — confirmed missing from the live backend as of 2026-09-02 (`RAZORPAY_KEY_ID`/`_KEY_SECRET`/`_WEBHOOK_SECRET`); `payments.py` 503s without them. If still unset, every real payment-intent request is still failing. Once set, the Razorpay dashboard's webhook URL needs to point at the live Cloud Run backend host. | 2026-09-02 |
| Mailtrap SMTP sandbox signup (free, no KYC) — unblocks real email testing + the Email OTP/verification items above | 2026-09-02 |
| Rotate the Supabase `service_role` key (go-ahead only — Aniket executes) | 2026-09-03 |
| Confirm the Supabase `service_role` rotation was already done once before — no record confirms it | 2026-09-03 |
| Decide whether the local `apps/backend/.env` with real Supabase credentials found on this machine (never committed, properly `.gitignore`d) is intentional/expected | 2026-09-03 |

**Product/business decisions** (each blocks a piece of engineering work until decided):

| Task | Originally due |
|---|---|
| 67.2MB upload cap — is 50MB right, given ground-truth testing showed a legitimate file can hit it | 2026-09-03 |
| Disconnected quote lines: is "every `/pricing/calculate` call creates a new `QuoteLineItem`" a bug worth fixing or acceptable as-is | 2026-09-03 |
| CI branch-protection plan upgrade decision | 2026-09-03 |
| Real pricing numbers (materials/machines/process params/datasheets) — blocks Reeban's material-coverage work and Reeban's process-param tuning | 2026-09-04 |
| ~~Ship-or-defer call on the Tier-1 estimator service~~ — **decided 2026-09-19: ship** (FC-4 at the top of this doc) | done |
| ~~`--min-instances=1` on `slicer-service`~~ — **decided 2026-09-19: drop, replace with a scheduler ping** (FC-3) | done |
| Material coverage: which of Fracktory-5's `abs+`/`cf-abs`/`cf-pc`/`cf-petg`/`peek`/`plapluss`/`ultem9085` to support, and whether `fracktal_aquatek-bvoh`/`fracktal_cpe` stay | 2026-09-04 |
| "CPE" material has zero real physics data — source it or retire the row | 2026-09-04 |
| Send-to-production email handoff — who receives it, what details, email vs. shared drive/queue | 2026-09-04 |
| Quote/order lifecycle Phase 2 sign-off — ✅ payment-confirmation gate before production handoff done 2026-09-09 (hard gate on card/UPI orders); "send to factory for manual price confirmation" escalation path still open | 2026-09-04 |

**Plus the three DFM/shipping/Get-Help decisions in the Open Decisions
part of the PROD END-TO-END TESTING v2 section above, due 2026-09-16.**

- [ ] Tie-breaker for any bug-bash finding severe enough to pause testing — as-needed, no fixed date

---

### Sandhanam (@SandhanamK)

Monitoring/observability and backend-correctness backlog fully closed as
of agent-crew wave 2, 2026-08-24 (Sentry wiring, structured logging,
incident alerting, circuit breaker, request-ID correlation, CDN/
`Cache-Control`, code-splitting — full detail in `PROGRESS.md`). Remaining
backlog was reassigned 2026-09-02 across Naveen/Reeban/Aniket below by
domain fit — nothing stands in this section anymore.

---

### Reeban (@ReebanAustrive)

**Your technical backlog shrank a lot as of agent-crew wave 2,
2026-08-24** — both DFM priority fixes, DFM per-process Phase 1, the
`.3mf` decision, and nearly the entire `apps/slicer-service` and
`apps/dfm` audit lists are done (the auto-orient fix alone measured a
real 42-BVH-builds-to-1, 3.56s-to-1.63s improvement — full detail in
`PROGRESS.md`). What's left is mostly blocked on real-world data you
have to source, not more code:

- [ ] **FC-1 — machine-class settings record** (see the FDM costing
  section at the top of this doc; decided 2026-09-19). Do this *before*
  the quality-profile item below: the vendored profiles' speeds/skin/
  support formulas are never evaluated headless, so the 2026-08-04
  1.3–3× print-time gap vs the Fracktory app is most likely this, not
  the profiles themselves — and the decision is to bypass the profile
  chain with one explicit record, not to fix the evaluator.
  **Status 2026-09-21 — verified on the real CuraEngine binary (raw data:
  `docs/research/fdm-costing/fc1-real-binary-check.csv`), and the merged
  PR #228 was BROKEN in three ways, now fixed on branch
  `worktree-agent-a02dd3024f2215065` (not yet merged):**
  (1) the Docker image could not start slicing — `machine_classes.py` was
  missing from the Dockerfile COPY list (`ModuleNotFoundError` on every
  `/analyze`); (2) criterion (d) *failed*: 32 of 35 settings-echo checks
  did not take effect — the ~19 "inferred-global" fields all have zero
  effect at global scope, because the flattened extruder definition's stock
  defaults shadow a global `-s` (outer wall stayed 30 mm/s, skin 30,
  first layer 30, 6+8 skin layers not 4+4, infill grid not triangles,
  **infill % changed nothing, and `support_enable=true` generated no
  supports at all**); (3) once scoped correctly, tree supports abort with
  `min_wall_line_width` unset, zigzag/lines/concentric/gyroid infill had the
  wrong line-distance multiplier (100 % infill printed ~50 %), and the
  engine-read child settings (`initial_bottom_layers`,
  `retraction_retract/prime_speed`, `speed_print_layer_0`/`skirt_brim_speed`,
  `speed_support_infill/roof/bottom`, `support_roof/bottom_enable`, line-width
  children) still had stock values. Fix: scope rule + derived children +
  `min_wall_line_width` + multiplier table in `cura_command.py`, a
  Dockerfile guard test, a `speed_print`→print-speed multiplier, and a
  support-aware slice timeout (60 s / 180 s with supports, env-tunable,
  `slicer.py`). **Verified after the fix:** 35/35 echo checks PASS
  (34/45/48/60 mm/s, first layer 24, retraction 1.2 mm @ 60/45, 4+4 skin
  layers, triangles infill, tree supports 3995 vs 7290 mm³ normal); infill
  10/20/50/100 % and normal/high/ultra respond monotonically; dual-extruder
  `twin_dragon_600`/`volterra_dual`/`julia_pro_dual` slice cleanly.
  **(a) done 2026-09-25** — `sourceVerifiedAt` diffed against the real
  installed Fracktory 5.9.13 app (`docs/PROGRESS.md`'s 2026-09-25 entry
  has the full diff). One real bug found (`speeds.supportMmS` 48→42, all
  3 tiers) and High/Ultra's `initialLayerHeightMm`/`topLayers`/
  `bottomLayers` corrected against the app's real values; every other
  previously-placeholder field confirmed tier-independent and verified.
  `nozzleDiameterMm`/`lineWidthMm` stay flagged placeholder at High/Ultra
  on purpose — those tiers really do resolve to a 0.25mm nozzle by
  default (`nozzle_selector.py`), not the 0.4mm variant this diff
  checked, and the existing nozzle-resolved fallback in `cura_command.py`
  is already correct for that case. `materialClasses.default.printTempC`
  has an open plain-PLA-vs-PLA+ naming ambiguity, left for a product call
  rather than changed unilaterally — see the JSON's own comment.
  **Still open:** (b) price impact vs pre-FC-1 (18
  no-support parts, julia_250/normal/PLA/20 %): print time median −20 %
  (−45…−2 %), material median −6.5 % (−33…+13 %); support-carrying parts
  (4 that finish inside 60 s): time −12…−29 %, material 0…−31 %. FC-1 *as
  merged* was the opposite direction, +19 % time / +32 % material median
  (up to +49 / +65 %), because infill and skin were stuck at stock values —
  founder decision on rollout (see the CSV; the `delta` rows); (c) tree supports cost ~3× the slice wall
  time of normal supports (82k-triangle organic mesh: 59 s tree vs 20 s
  normal, locally) — #232: a support-complexity pre-gate shipped in shadow
  only; production telemetry (2026-12-01) shows its score does not predict
  slow slices, so it stays in shadow as a known gap (`FDM-COSTING-RESEARCH.md`
  §3.1.1, "Production shadow results"). The pre-gate as designed lives in
  `geometry.py` / `main.py` using composite heuristics (triangles, overhang
  faces, boundary edges, roughness, area, score) with configurable rollout
  (`SUPPORT_COMPLEXITY_MODE=shadow|provisional|enforce`), bypassing CuraEngine
  for predictable slow cases and routing to manual review (HTTP 422 `TOO_COMPLEX_MESSAGE`)
  while keeping 180s support timeout as a backstop; (d) `support_angle` only affects `normal` supports (tree uses
  `support_tree_angle`, not in the record), `brim_width` from the vendored
  breakaway quality file is inert (the engine reads `brim_line_count`, which
  the material XML pins to 6), the unset `material_flow` (profile intends
  95 % for ≥0.3 mm nozzles) is outside the record, and bridge speeds stay at
  stock; (e) issue #227's premise was *not* reproduced as a wrong G-code on
  dual printers (the mesh inherits from the last extruder train, so an
  override there still took effect) — overrides are now emitted per extruder
  anyway; (f) `machine_acceleration`/jerk are proven global-scope only via
  time-estimate change (no G-code M204 is emitted).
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
- [ ] **`check_cavities` (`cavity.py`) has an uncapped O(C²) pairwise
  component loop** — the one DFM check without an explicit ceiling on its
  dominant loop variable, unlike every sibling check's 20,000-edge cap. A
  real prior incident saw the component count reach 479 on one bad file.
- [ ] **`warping.py`'s `face_indices` field has no cap**, unlike every
  sibling check's `MAX_FACE_INDICES` slice — a large, legitimately
  flat-bottomed part could return several MB in this one field.
- [ ] **Triangle-count ceiling and `RLIMIT_AS` parent-process gap** — see
  the "GCP Cloud Run — open scaling follow-ups" section above (this is
  the same open item, not a separate one).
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

*(Slicer/DFM prod e2e spot-check now tracked under "PROD END-TO-END
TESTING v2" above, due 2026-09-13 — not duplicated here.)*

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

*(Internal portal + admin console prod e2e testing now tracked under
"PROD END-TO-END TESTING v2" above, due 2026-09-15 — not duplicated here.)*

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
  watch specifically for Cloud Run proxy/gateway timeout ceilings. Due:
  **2026-09-04**.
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
  Pavan says go, execute the rotation and update the live Cloud Run
  backend's env vars. Due: **2026-09-04**, contingent on Pavan's
  go-ahead landing first.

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

*(Customer-journey prod e2e testing now tracked under "PROD END-TO-END
TESTING v2" above, due 2026-09-15 — not duplicated here.)*

**Reassigned from Sandhanam, 2026-09-02** (lighter cluster):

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
Pavan: real pricing numbers ──► unblocks Reeban's process-param tuning
                             ──► unblocks Reeban's material-coverage decision follow-through

Pavan: Razorpay test-mode key signup ──► unblocks Aniket exercising the real checkout-to-paid flow

Reeban: split-plan for oversize parts ──► needed before Phase 3's larger multi-process
                                           pricing work can assume every part fits one machine
```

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
real). Documented backup/disaster-recovery story and rehearsal procedures established in `docs/DATABASE-BACKUP-DISASTER-RECOVERY.md` with verification tooling in `apps/backend/scripts/verify_db_restore.py` and template in `docs/operations/database-restore-rehearsal-template.md`; Supabase tier confirmation and live restore rehearsal into scratch project pending operator execution.
