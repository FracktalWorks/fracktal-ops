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

## 🔴 OPEN DECISION — Render reliability, read before assigning anything new

`slicer-service` and `dfm` both genuinely OOM-crashed on Render's free
512MB tier on 2026-08-19 (auto-recovered in under a minute each time).
**The $50/mo (`slicer-service`+`dfm` only) vs $75/mo (all three
services) Render Standard upgrade call is still open — Pavan is taking
deliberate time on this, not being pushed.** Client-side rendering was
researched and rejected as an alternative fix (`docs/
CLIENT-SIDE-RENDERING-RESEARCH.md` — pricing must stay
server-authoritative, upgrading the tier is cheaper and faster than any
migration). The Render upgrade itself, plus the Razorpay test-mode key
signup and the Mailtrap SMTP signup, all require founder-level
account/billing access — **Pavan is handling these three directly**, not
delegating them.

**What this blocks**: only the exact sizing of a `max_concurrent_slices`-
style guard on `slicer-service`/`dfm` (needs to know the eventual RAM
headroom) and any further infra spend decisions. Nothing else in this
doc is blocked on this call — everything below can proceed regardless.

---

## 👤 Per-person — what's open right now

*(The single source of truth for "what do I still have to do." Detail/
evidence for each item lives in the topic sections further down, or in
`PROGRESS.md` for anything already fixed.)*

### Pavan

**Direct execution (founder-access-gated, not delegated):**
- [ ] Decide + execute the Render tier upgrade ($50 vs $75/mo, see above)
- [ ] Razorpay test-mode API key signup (free, no KYC) — unblocks
  Aniket's invoice/payment-exercise work
- [ ] Mailtrap SMTP sandbox signup (free, no KYC) — unblocks real email
  testing across the board
- [ ] Rotate the Supabase `service_role` key (flagged compromised since
  the original deploy plan) — Sandhanam can execute once you say go
- [ ] Run `prisma db push --accept-data-loss` to actually drop the dead
  `jobs`/`job_items`/`cart_items` tables and `order_items.jobItemId`
  column — confirmed live-safe already (all three tables are 0 rows,
  zero `order_items` reference a `jobItemId`), just needs DB write access

**Product/business decisions needed** (each blocks a piece of engineering
work until decided):
- [ ] Real pricing numbers (materials/machines/process params/datasheets)
  — blocks Sandhanam's D2/P4-7 tuning and Reeban's material-coverage
  follow-through
- [ ] Ship-or-defer call on the Tier-1 estimator service (P2-1/2/3) —
  largest unstarted chunk of engineering in the codebase, worth a
  deliberate call given "final stage, close fast"
- [ ] Material coverage: which of Fracktory-5's `abs+`/`cf-abs`/`cf-pc`/
  `cf-petg`/`peek`/`plapluss`/`ultem9085` to actually support, and
  whether `fracktal_aquatek-bvoh`/`fracktal_cpe` (non-upstream) stay
- [ ] "CPE" material has zero real physics data anywhere — source it or
  retire the row
- [ ] 67.2MB upload cap — is the current 50MB ceiling right for a
  manufacturing quoting tool, given ground-truth testing showed a
  legitimate customer file can hit it
- [ ] Disconnected quote lines: is "every `/pricing/calculate` call
  creates a new `QuoteLineItem`, never edits in place" a bug worth
  fixing or acceptable as-is
- [ ] Send-to-production email handoff — who receives it, what details,
  is it even email vs. a shared drive/queue system (bundle this
  conversation with notifications work, P1-5)
- [ ] Quote/order lifecycle Phase 2 sign-off — payment-confirmation gate
  before production handoff, and the "send to factory for manual price
  confirmation" escalation path, both need your product call before
  anyone builds them
- [ ] Write down what "done" means for the product functional testing
  pass — a short acceptance checklist so the four portal checklists have
  a real finish line
- [ ] CI branch-protection: current GitHub plan 403s on requiring green
  CI before merge — needs a plan-upgrade-or-not decision
- [ ] Confirm the Supabase `service_role` rotation above actually
  happened before/during the original deploy — no record confirms it did

**Post-deployment bug bash** (once triggered):
- [ ] A real Razorpay test-mode payment end to end (card + UPI) through
  the deployed checkout
- [ ] Admin console CRUD against the real deployed backend + Supabase
- [ ] Tie-breaker for any bug-bash finding severe enough to pause testing

---

### Sandhanam (@SandhanamK)

**Monitoring & observability:**
- [ ] Error tracking (Sentry or equivalent) across all 4 services
- [ ] Structured logging pass — extend `pricing.py`'s slice/DFM calls and
  `machine_selection.py`'s `explain_no_fit()` path
- [ ] Alerting on the two failure classes that already caused real
  incidents: a `migrate dev` run against the shared dev DB host, and a
  Supabase file-storage upload failure
- [ ] Basic uptime/health check wired into a scheduled run (not just
  on-demand `scripts/smoke.py`)
- [ ] No circuit breaker/bulkhead/retry-backoff on backend→slicer-service
  or backend→DFM calls — a real gap that already turned two service
  crashes into backend-visible failures this session
- [ ] No cross-service observability (no request-ID correlation) —
  already cost real debugging time once (the DFM-outage-as-CORS-error
  confusion)

**Cloud deployment & architecture:**
- [ ] Rotate the Supabase `service_role` key (execution — needs Pavan's
  go-ahead first, see his section above)
- [ ] Confirm the `DFM-Engine` submodule pin is current before/while
  connecting Render to it
- [ ] Latency/performance test against the real deployed services (not
  localhost) — genuinely untracked so far; watch specifically for
  proxy/gateway timeout ceilings
- [ ] Deployment architecture review (with Pavan) — confirm 4
  independently-deployed services with no staging/rollback story is the
  intended shape
- [ ] Confirm the `DFM-Engine` submodule deploy story bumps the pin
  deliberately, not accidentally
- [ ] Post-deployment bug bash: confirm every env var actually took
  effect, CORS works from the real Cloudflare origin, the Razorpay
  webhook fires, SMTP sends (once Mailtrap creds land), plus the
  latency-test item above — own triaging anything infra-shaped others
  find

**Caching & performance:**
- [ ] Measure `SliceCache` hit rate (no instrumentation exists yet)
- [ ] CDN / `Cache-Control` for the built frontend static assets
- [ ] Code-splitting (single 1.8MB JS chunk today — bundle with the CDN
  item above)
- [ ] Redis-only-if-scaled decision, tied to the deployment-architecture
  review, not a standalone task

**Backend correctness (from the 2026-08-19 audit, not covered by wave
1):**
- [ ] Synchronous Supabase-client calls block the event loop on every
  upload/price-calculation (`storage_service.py`, `pricing.py`)
- [ ] Zero `@@index` on any FK/lookup column in the whole schema —
  invisible now, becomes real as tables grow
- [ ] Synchronous SMTP/Razorpay SDK calls block the event loop
  (`email.py`, `payments.py`)
- [ ] The same "resolve by id/label/keyword" logic is copy-pasted
  independently in `pricing.py`/`customer.py`/`orders.py` instead of
  shared
- [ ] DFM is called twice per upload-to-quote lifecycle with the full
  file re-sent both times — neither call uses `apps/dfm`'s own analysis
  cache
- [ ] `get_current_user` does a full DB round-trip on every request to
  re-derive fields already in the JWT

**DFM per-process plan (your half is done, see `PROGRESS.md` — the dead
`clearance` field was removed 2026-08-20):**
- [ ] Nothing further on your side unless Reeban's `apps/dfm` Phase 1
  work surfaces a new backend wiring need

**Other:**
- [ ] Admin console functional testing checklist
- [ ] Check in with the `backend` branch's author on whether its
  `pricing_configurations` table is still relevant (~10-min conversation)
- [ ] Tune process parameters with real shop numbers — blocked on
  Pavan/finance supplying invoices/utilization/recoat times; build the
  plumbing against placeholders now
- [ ] **Watch-and-raise, not a today-task**: every slice still runs
  synchronously inside the HTTP request (a modest file takes 20-30+
  seconds end to end) — fine at current traffic, but raise it once
  concurrent uploads become common or slices regularly exceed ~10-15s.
  Cheapest first step needs no new infra (FastAPI `BackgroundTasks` + a
  poll endpoint) before reaching for a real queue.
- [ ] **Watch-and-raise, not a today-task**: comparing DFM engine checks
  against real pricing/order outcomes — worth doing once there's enough
  real order volume to trust the comparison, not before.

---

### Reeban (@ReebanAustrive)

**This week's priority** (cuts DFM memory pressure regardless of the
tier decision — in the separate `DFM-Engine` submodule repo, remember to
bump the pin in `fracktal-ops` after merging there):
- [ ] Trapped Cavities severity fix — still raw-count-based
  (`scoring.py:165`), the exact bug class already fixed elsewhere in the
  same hardening pass
- [ ] Auto-orient's ~42× ray-index-rebuild cost (`checks/orientation.py`)
  — likely the largest single OOM contributor found in the audit
- [ ] DFM per-process plan Phase 1 — `process_family` parameter +
  threshold table (`docs/DFM-SEQUENCING-AND-PROCESS-PLAN.md`)

**Slicer/upload:**
- [ ] `.3mf` accepted at upload, always fails at pricing — needs a
  product call on reject-cleanly-at-upload vs. real conversion; make the
  pragmatic call and document it
- [ ] Real per-variant quality profiles for `julia_250`/`volterra_300_alf`
  (currently borrowing another variant's speeds) — naming already
  decided (`Normal`/`High`/`Ultra`), fold in the material-temp
  reconciliation from the print-time investigation
- [ ] Split-plan for oversize parts — the bbox-fit/dispatch half is done;
  the ceil-division split-plan into segments/seams still needs a
  schema/UX decision before it can be built
- [ ] Seed real per-material DFM thresholds — blocked on Pavan's shop
  calibration numbers; build the admin-entry plumbing against
  placeholders now
- [ ] Support-mesh/slice pre-warming (exploratory) — same "upload once,
  toggle options" pattern `analysis_cache.py` already optimizes on the
  DFM side; worth investigating an equivalent on the slicer side
- [ ] PETG is the one genuinely untested material in the ground-truth
  slicer comparison (CF-Nylon covered the other engineering-material
  profile) — the rest of that spot-check is done, see `PROGRESS.md`

**`apps/slicer-service` audit findings (2026-08-19, unassigned until
now — your domain, but flagging the volume honestly rather than
pretending it's a quick add-on):**
- [ ] **Likely root cause of the slicer-service memory crash**: the `-v`
  verbose CuraEngine flag + `capture_output=True` fully materializes
  potentially many MB of stdout as a Python string on top of CuraEngine's
  own subprocess memory (`cura_command.py:196`, `slicer.py:197`)
- [ ] Single uvicorn worker with no threadpool offload — the synchronous
  `subprocess.run()` blocks the entire process including `/health` for
  the full slice duration
- [ ] No concurrency limit — fixing the above the natural way (threadpool)
  without a `max_concurrent_slices` guard would unlock unbounded parallel
  CuraEngine processes (this specific sub-item waits on the Render tier
  call, see the OPEN DECISION above)
- [ ] Cleanup paths live in `try/finally`, which never runs on a hard
  crash — repeated crashes leak temp files between restarts
- [ ] A "successful" (exit 0) slice with near-zero geometry is still
  accepted and priced — no general post-slice sanity check
- [ ] `def_json_resolver.py`'s full inheritance-merge is redone from
  scratch on every `/analyze` call — only the raw per-file parse is
  cached, the heavier merge step isn't (a sibling module already fixed
  the identical problem)
- [ ] `_rotate_stl` re-parses the STL independently instead of reusing
  the mesh already loaded moments earlier in the same request
- [ ] A real per-infill-pattern multiplier table exists but is never
  referenced — currently inert, will silently compute wrong mass/time
  the moment pattern selection is wired through
- [ ] G-code parsing assumes absolute-E mode with no `M83`
  (relative-extrusion) check — benign today, latent risk
- [ ] Doc staleness: the slicer-service skill's nozzle-resolution
  description no longer matches the code

**`apps/dfm` audit findings beyond the two priority items above:**
- [ ] Every check endpoint is `async def` calling fully synchronous,
  CPU-bound geometry functions — blocks the whole single-worker process,
  including `/health`, for the full analysis duration
- [ ] `cavity.py`'s boundary-loop walk has no pathological-mesh safety
  valve, unlike two structurally identical walks elsewhere that already
  got one
- [ ] The analysis cache has no in-flight/stampede protection — two
  near-simultaneous uploads of the same file both pay the full expensive
  analysis
- [ ] The `DFM_INTERNAL_KEY` exemption (used by all real customer/
  internal traffic) skips the per-IP rate limit entirely with nothing
  else bounding concurrent expensive analyses
- [ ] Doc staleness: `analysis_cache.py`/`HOW_IT_WORKS.md` claim
  auto-orient makes network calls to slicer-service — actively
  misleading for anyone debugging with that assumption, contradicted by
  `orientation.py`'s own docstring
- [ ] The rate limiter's single-replica safety assumption references a
  `railway.json` that no longer exists in this repo — unverifiable from
  code now

**Post-deployment bug bash:**
- [ ] `slicer-service` + `dfm` end to end against the deployed URLs —
  also the natural place to close the loop on issue #140

---

### Aniket (@aniketmukherjee-jpg)

- [ ] Invoice PDF generation — the last piece of the P1-4 remainder (GST
  reconciliation and pay-later gating are done, see `PROGRESS.md`); needs
  a template/library decision, held back from agent-crew wave 1 for
  exactly that reason
- [ ] Post-deployment bug bash: re-run the internal portal checklist
  (already completed once on localhost) against the deployed staff
  dashboard specifically — confirm nothing broke crossing a real network
  boundary

---

### Naveen (@Naveenthesparrow)

- [ ] **Own the product functional testing pass** (driver for the
  customer-journey checklist, coordinates the other three portal
  checklists) — still needs an actual browser-driven pass across all
  four checklists including the required cross-device/mobile check; unit
  test coverage alone (already merged) isn't a substitute, see
  `PROGRESS.md` for why
- [ ] Finish wiring `useReferenceData.ts` into the remaining
  customer/admin consumers — 5 admin pages migrated already (wave 1,
  see `PROGRESS.md`), `InternalQuoteBuilder.tsx` and the "Generic
  Materials" tab (no backend route exists for it) still on `adminStore.ts`
- [ ] Post-deployment bug bash: drive the full customer-journey checklist
  against the deployed frontend specifically, cross-device/mobile
  included

---

## 📋 Dependency map

```
Pavan: real pricing numbers ──► unblocks Sandhanam's D2/P4-7 tuning
                             ──► unblocks Reeban's material-coverage decision follow-through

Pavan: Razorpay test-mode key signup ──► unblocks Aniket exercising the real checkout-to-paid flow

Pavan: Render tier decision ──► unblocks sizing slicer-service/dfm's concurrency guard
                             ──► unblocks further infra spend decisions

Sandhanam: SliceCache hit-rate measurement ──► informs whether cache-key tuning is worth doing

Reeban: split-plan for oversize parts ──► needed before Phase 3's larger multi-process
                                           pricing work can assume every part fits one machine

Reeban: apps/dfm Phase 1 (process_family) ──► needed before per-process DFM rules mean anything
                                               in the customer-visible score, not just the pricing gate
```

---

## 🤖 Agent-crew execution — wave 1 done, 2026-08-20

Engineering/code-level items were executed directly via 5 parallel coding
agents rather than queued for the human team — functional testing,
credential signups, the Render tier upgrade, and anything needing a real
product judgment call stayed with the team throughout. **~25 bugs/gaps
fixed, pushed to `main`, verified (160/160 backend tests, 45/45 frontend
tests, `tsc -b` clean).** Full detail — what each agent covered, the
git-worktree-isolation failure and its shared-directory fallback, the
cross-agent API-contract bug found at integration review — is in
`docs/PROGRESS.md`'s 2026-08-20 "agent-crew wave 1" entry.

**Wave 2, still deliberately not launched**: the DFM auto-orient/Trapped-
Cavities fix and DFM per-process Phase 1 (cross-repo, needs the
`DFM-Engine` submodule — Reeban, listed above), the `.3mf` upload bug and
real quality profiles (needs physical printer-speed data — Reeban),
invoice PDF generation (needs a template/library decision — Aniket).

---

## 🔴 OPEN DECISION detail — Render reliability incidents

Both `slicer-service` and `dfm` crashed for real on Render's free 512MB
tier on 2026-08-19 — genuine memory-pressure OOMs, not hangs,
auto-recovering in under a minute each time.

`slicer-service`: `subprocess.run()` calling CuraEngine had no timeout at
all — fixed with a 180s timeout + clean 504 (commit `c52190ca`). A
second, different incident happened after that fix deployed: a genuine
memory spike during an actual slice, crashing the container in ~74s —
well under the new timeout, confirming a real memory-pressure crash on
the free tier, not a hang. Same day, `pricing.py`/`slicer.py`/
`dfm_engine.py` were fixed to parse a failed response for a real `detail`
field first, instead of dumping Render's raw HTML 502 page into the
customer-facing UI when a platform-level failure (not a real app error)
occurred.

`dfm`: hit the identical pattern the same day — surfaced in the browser
as a confusing CORS error plus a 502, confirmed **not** a CORS
misconfiguration (`apps/dfm/main.py` already sets `allow_origins=["*"]`)
— Render's own platform-level 502 page has no CORS headers since the
request never reached the app while it was down. This is the
already-known `RISKS-AND-GOTCHAS.md` G-3 risk (trimesh memory spikes on
complex parts, same 512MB ceiling), not a new bug — just the first time
it fired live.

**Pavan's decision on 2026-08-19 was to accept this risk for now during
test-mode QA** rather than upgrade immediately — now under active
reconsideration, see the OPEN DECISION section at the top of this doc.

---

## 🔴 Real incidents, 2026-08-17/18 — for the record, no open action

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

Still the top stated priority (see Naveen's, Reeban's, Sandhanam's, and
Aniket's per-person sections above for who owns which checklist) — no
one has run a structured, browser-driven pass across all three portals
as a single deliberate exercise yet. What each checklist covers:

- **Customer journey** (Naveen, driver): upload → DFM analysis →
  material/infill/precision selection → price calculation → orientation
  apply/reset → DFM gate (pass and hard-block paths) → checkout (guest
  and logged-in) → order confirmation → order history/tracking.
  Cross-device/mobile viewport required.
- **Internal portal** (Aniket): quote builder overrides, quote lifecycle
  status transitions, order list/detail views, DFM fail-filter routing —
  already run once on localhost (see `PROGRESS.md`), needs a re-run
  against the deployed staff dashboard.
- **Admin console** (Sandhanam): materials/machines/processes CRUD,
  Pricing Engine tabs, engine config edits reflected in a real next
  quote, `MachineMaterial` CRUD.
- **Slicer/DFM correctness spot-check** (Reeban): mostly covered by the
  2026-08-18 QA sweep already (material/infill/precision/orientation/
  machine sensitivity confirmed live, ground-truth comparison 68/~128
  combos all under 1.1% divergence) — PETG is the one genuinely
  untested gap left.
- **Payment/checkout edge cases**: deferred until real Razorpay
  test-mode keys land (Pavan's signup, see above) — currently nothing
  to edge-case test since the flow can't be exercised beyond mocks yet.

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
  (ties into Aniket's invoice-PDF item above) + a payment-request flow.
- **No payment-confirmation gate before production handoff** — founder
  wants a manual internal confirmation step, not automatic trust.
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
