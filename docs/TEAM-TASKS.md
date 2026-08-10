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

**Team**: Pavan (founder), Sandhanam (@SandhanamK), Reeban
(@ReebanAustrive), Aniket (@aniketmukherjee-jpg), Naveen
(@Naveenthesparrow). Every item below has one of these five names next to
it — if you don't see your name anywhere, you have nothing currently
assigned; check with Pavan rather than picking up someone else's line.

**We are at the final stage of product implementation — the priority
order for the next push is:** (1) founder-blocked items that unblock
everyone else, (2) product functional testing across all three portals,
(3) monitoring/observability so failures are visible instead of silent,
(4) cloud deployment hardening, (5) the caching/performance pass, (6)
everything else below in the order listed.

---

## 🔴 Pavan — founder-only, blocking

Nobody else can act on these; they're listed here so nothing silently
waits without a visible owner.

- [ ] **Run `seed_admin.py` against the live DB.** The database currently
  has **zero admin accounts** — nobody can log into `/admin/login` or
  `/internal/login` at all. Script exists (`apps/backend/seed_admin.py`,
  env-driven via `ADMIN_EMAIL`/`ADMIN_PASSWORD`/`ADMIN_NAME`, refuses to
  run if any admin already exists), just needs real DB credentials to
  execute. **Highest-priority item in this entire file** — it blocks
  every other admin-console task below.
- [ ] **Run `prisma db push --accept-data-loss`** to actually drop the
  `jobs`/`job_items`/`cart_items` tables and `order_items.jobItemId`
  column (P0-6 remainder). Confirmed live already: all three tables are
  0 rows, zero `order_items` reference a `jobItemId` — this is a
  confirmed-safe cleanup waiting on someone with write access to say go.
- [ ] **Real per-material rates + per-machine shop costs.** Every price
  in `seed_catalog.py`/`seed_config.py` is a placeholder (₹3.5/g materials,
  ₹100/hr machines) — nothing in this repo, docs, or Fracktory-5 has ever
  had the real numbers; they only ever lived in the reset dev DB, entered
  by hand. Run `seed_catalog.py --check-placeholders` for the exact list.
- [ ] **Real shop numbers for process-parameter calibration** (→ Sandhanam
  D2/P4-7) — invoices, machine utilization, measured recoat times, so
  Sandhanam can back-test the pricing engine against 2–3 known past jobs.
- [ ] **Real material datasheets for PA6/PEEK/ULTEM/ULTEM-9085** (density,
  print/bed temp) — 4 of 10 live materials have zero real Fracktal-branded
  physics data and silently slice as PLA today.
- [ ] **Submit the Razorpay merchant KYC application now**, independent of
  engineering timeline. Per the payments spec, this is paperwork-bound
  (days to weeks) and doesn't accelerate with more engineering — starting
  it now just stops it from being the long pole once P1-4 is staffed.
- [ ] **Grant Sandhanam Railway dashboard access** so env hardening
  (below) can actually start.
- [ ] **Add `ANTHROPIC_API_KEY` or `CLAUDE_CODE_OAUTH_TOKEN` as a GitHub
  repo/org secret** — `claude-pr-review.yml` (the automated PR review
  bot) has failed on every single run since before 2026-08-04 for lack of
  this credential. Needs whoever has admin access to this repo's Settings
  → Secrets.
- [ ] **Rotate the Supabase `service_role` key** (it transited a chat
  earlier) — loop in before Sandhanam actually rotates it, it's a shared
  production secret and a blind rotation could break another service.
- [ ] **Decide on a GitHub plan upgrade** for branch protection (P0-2) —
  the current plan returns `403 Upgrade to GitHub Pro or make this
  repository public` on any attempt to require green CI before merge.
  Without this, nothing blocks a red PR from merging, and there is
  currently no CI test gate running at all (the deploy workflows that
  used to run tests were deleted 2026-08-04 per an earlier explicit
  request).
- [ ] **Confirm whether merge-permission is still a live constraint** —
  earlier sessions needed you to merge PRs directly because the harness's
  own permission classifier blocked it; confirm if that's still true.
- [ ] **Sign off on two open product-decision flags**: (1) the "default
  to manual, toggle to auto" DFM-orientation UX default Aniket shipped
  as an engineering judgment call, never explicitly confirmed with you;
  (2) whether a recorded screen-walkthrough of the customer journey
  (A1.7) is genuinely not required, or still worth capturing as
  acceptance evidence.
- [ ] **Confirm real per-variant material/printer coverage** Reeban will
  bring back (which of Fracktory-5's `abs+`/`cf-abs`/`cf-pc`/`cf-petg`/
  `peek`/`plapluss`/`ultem9085` we're actually planning to support, and
  whether `fracktal_aquatek-bvoh`/`fracktal_cpe` — carried on our side but
  not upstream — stay).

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
- [ ] **Internal portal checklist** · **Aniket.** Quote builder (manual
  machine/material override), quote lifecycle status transitions
  (draft→sent→accepted/rejected, his own P1-6 work), internal order list
  and detail views, DFM fail-filter routing.
- [ ] **Admin console checklist** · **Sandhanam** (blocked on Pavan's
  admin-bootstrap run above — flag this dependency, don't silently wait).
  Materials/Machines/Processes CRUD, Pricing Engine tabs (4), Engine
  Config edits reflected in a real next quote, `MachineMaterial` CRUD.
- [ ] **Slicer/DFM correctness spot-check** · **Reeban.** Re-run the
  6-config × 3-machine support/no-support matrix that verified CRIT-12,
  plus a handful of real customer-shaped files (not synthetic cubes) end
  to end through `/pricing/calculate`, confirming price sensitivity to
  material/infill/precision/orientation all still holds post-merge.
- [ ] **Payment/checkout edge cases** — deferred until P1-4 is staffed
  (Wave 2, unassigned below); flagged here so it isn't forgotten once
  that work starts.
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
  bundled with Railway env hardening below (same infra-ownership area).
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

- [ ] **Railway env hardening (E3.1–E3.5)** · **Sandhanam.** Fresh
  `JWT_SECRET_KEY`, scoped `CORS_ALLOWED_ORIGINS`, `SLICER_SERVICE_URL`/
  `DFM_SERVICE_URL` set correctly for the real deployed hostnames, a first
  real staging deploy, run `seed_config.py` against it, run
  `scripts/smoke.py` against staging and confirm green, and confirm the
  slicer image's `materials.py`/nozzle-size fixes actually survived into
  the deployed image (check a live response, don't assume). Depends on
  Pavan granting dashboard access (above).
- [ ] **Deployment architecture review** · **Sandhanam + Pavan.** Today's
  shape: `docker-compose.yml` wires backend+slicer-service only (frontend
  and DFM deploy independently, DFM as a submodule with its own
  `railway.json`). Confirm this is the intended production topology
  (4 independently-deployed services, no shared orchestration layer) or
  whether a real staging/production separation and a documented rollback
  procedure is needed before real traffic — neither currently exists.
- [ ] **CI test gate** (P0-2) · **needs Pavan's plan-upgrade decision
  above, then Sandhanam to wire it.** Currently nothing blocks a
  type-check or test failure from merging — the deploy workflows that
  used to run a test job were deleted 2026-08-04. At minimum, re-add a
  test+type-check-only CI job (no auto-deploy) that reports status on
  every PR, even before branch protection can enforce it.
- [ ] **Confirm DFM-Engine submodule deploy story** · **Sandhanam.** It's
  pinned by commit SHA in `.gitmodules` and deployed independently — make
  sure the staging/production deploy process actually bumps that pin
  deliberately (not accidentally stale, not accidentally auto-tracking
  `main`) as part of the same deploy-architecture review above.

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
- [ ] **P0-7 · Adopt React Query on the frontend** · **Naveen** (has the
  test-infra context already; this is the single biggest concrete
  "fast and responsive" win available). Installed, mounted, zero real
  usage — confirmed by grep, 0 files match `useQuery`/`useMutation`.
  Start with the mostly-static reference data every page currently
  re-fetches on load with no client-side caching or request
  deduplication: materials, machines, processes, precision/infill
  options. This directly reduces both perceived latency (cached data
  renders instantly on repeat navigation) and real backend load
  (fewer redundant GET requests hitting the DB).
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

---

## 🟠 Phase 0 — foundation (cheap, compounding, currently unstaffed)

- [ ] **P0-3 · Money as integers** · **Aniket** · ~2d. Every price field
  is still `Float`. Cheap now, expensive once `orders` has real volume —
  worth doing before real payments (P1-4) land on top of it.
- [ ] **P0-4 · Error tracking** — see Monitoring section above (Sandhanam).
- [ ] **P0-7 · React Query** — see Caching section above (Naveen).
- [ ] **P0-2 · CI correctness gates** — see Cloud Deployment section above
  (Pavan decision → Sandhanam implementation).
- [ ] **P0-6 remainder** — see Pavan's section above (the actual DB write
  is the only remaining step).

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
  Pavan's KYC application (above) remain. Recommend Sandhanam once the
  monitoring/cloud items above are stable, given his P1-1 context on the
  exact trust boundary this attaches to — confirm with Pavan before
  reassigning him again.
- [ ] **P1-2 · Real sessions & authorization** 🔒 · **unstaffed.** BE+FE,
  ~5d. Today's mechanism is the `ids=` query-param stopgap from CRIT-2 —
  works, but doesn't survive a cleared localStorage or work across
  devices.
- [ ] **P1-5 · Notifications** 🔒 · **unstaffed.** BE, ~4d. No
  transactional email at all — no order confirmation, no lead alert.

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

1. [ ] **Print-time overestimate investigation** (fold of H1). Real
   Fracktory-5.9-vs-our-app side-by-side (2026-08-04) found our app
   overestimates print time by 1.3×–3.06× vs. the real desktop app on
   identical STL files, worse on smaller parts — mass matched fine, only
   time is wrong. Two candidate causes already ruled out live
   (`cool_min_layer_time`, `retraction_combing` — identical either way).
   Needs a `-v` verbose-output diff between both engines for one matched
   config (dump every resolved setting from each, diff line-by-line) —
   same rigor as the original H1 investigation. Full 21-row raw data is
   in `PROGRESS.md`'s 2026-08-04 entry.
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
4. [ ] **Material coverage decision** — bring back to Pavan (see his
   section above) which of Fracktory-5's `abs+`/`cf-abs`/`cf-pc`/
   `cf-petg`/`peek`/`plapluss`/`ultem9085` to actually support, and
   whether our own `fracktal_aquatek-bvoh`/`fracktal_cpe` (not upstream)
   stay.
5. [ ] **Seed real per-material DFM thresholds** (F3.4) — blocked on
   Pavan supplying real shop calibration numbers (his section above);
   build the admin-entry plumbing now against placeholder values so it's
   ready the moment real numbers land, don't fabricate numbers yourself.
6. [ ] **Product functional testing — slicer/DFM spot-check** (see
   Testing section above).
7. [ ] **Caching, exploratory** — support-mesh/slice pre-warming (see
   Caching section above).

---

## 👤 Sandhanam (@SandhanamK) — pending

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
   blocked on Pavan/finance (his section above). Build the plumbing now
   against placeholders. Bundle the PA6/PEEK/ULTEM/ULTEM-9085 material
   physics profiles into the same PR once Pavan supplies datasheets.
   **DMLS stays quote-on-request only** until this calibration lands —
   do not wire it to auto-price.
4. [ ] **DFM engine checks into pricing** (F4.2) — not a today-task, a
   "watch and raise it" trigger once there's enough real order volume to
   trust the comparison. Don't build speculatively now.
5. [ ] **Monitoring & observability** — see dedicated section above
   (P0-4, structured logging, incident alerting, health checks).
6. [ ] **Cloud deployment & architecture** — see dedicated section above
   (Railway hardening, deploy-architecture review, CI gate, submodule
   pin discipline).
7. [ ] **Caching & performance** — see dedicated section above
  (`SliceCache` hit-rate measurement, CDN/`Cache-Control`, Redis-if-scaled
  decision).
8. [ ] **Admin console functional testing** — see Testing section above.

---

## 👤 Aniket (@aniketmukherjee-jpg) — pending

1. [ ] **P0-3 · Money as integers** — see Phase 0 section above.
2. [ ] **Internal portal functional testing** — see Testing section above.
3. [ ] **Confirm with Pavan**: the "default to manual" DFM-orientation
   default, and whether A1.7's screen recording is genuinely not needed —
   both flagged in his section above, both originated from decisions
   Aniket made or reported on.

---

## 👤 Naveen (@Naveenthesparrow) — pending

1. [ ] **Own the product functional testing pass** — see dedicated
   section above (driver for the customer-journey checklist, coordinates
   the other three portal checklists).
2. [ ] **P0-7 · Adopt React Query** — see Caching section above.

---

## Suggested order (not strict sequence — items without a dependency can start immediately)

| Priority | Item | Owner |
|---|---|---|
| 1 | Admin bootstrap (`seed_admin.py`) | Pavan |
| 1 | Real pricing numbers (materials/machines/process params/datasheets) | Pavan |
| 2 | Product functional testing (4 checklists) | Naveen (driver) + Aniket + Sandhanam + Reeban |
| 2 | Monitoring/observability (Sentry, structured logs, incident alerts) | Sandhanam |
| 2 | Railway env hardening + deploy-architecture review | Sandhanam (needs Pavan's access grant) |
| 3 | React Query adoption | Naveen |
| 3 | CDN/Cache-Control for frontend build | Sandhanam |
| 3 | `SliceCache` hit-rate measurement | Sandhanam |
| 3 | Money-as-integers (P0-3) | Aniket |
| 4 | Print-time overestimate investigation | Reeban |
| 4 | Real per-variant quality profiles | Reeban |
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

Pavan: Railway access grant ──► unblocks Sandhanam's env hardening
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
