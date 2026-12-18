@AGENTS.md

# Fracktal OPS — Project Instructions

Automated 3D-printing quoting/manufacturing platform ("Fracktal Quotes") with
one merged Internal+Admin dashboard plus a Customer portal, over three
independently deployed services in this repo (`apps/frontend`, `apps/backend`,
`apps/slicer-service`) plus the DFM engine, embedded as a **git submodule**
pointing at its own repo — see below. No root `package.json`/workspaces
despite the `apps/` layout — each app is its own project with its own
package manager.

## Services

| App | Stack | Package manager | Run | Test |
|---|---|---|---|---|
| `apps/frontend` | React 18 + TS, Vite, Zustand, R3F | npm | `npm run dev` (in `apps/frontend`) | `npm test` (Vitest unit tests) · `npm run test:e2e` (Playwright E2E smoke tests) · `npx tsc -b` (type-check) |
| `apps/backend` | FastAPI, Prisma (async) → Postgres, JWT auth | `uv` | `uv run uvicorn main:app --reload --port 8001` | `uv run python -m unittest test_routes_integration.py test_pricing_engine.py test_dfm_policy.py test_dfm_adapter.py test_slicer_cache.py test_payments.py` (98 tests) |
| `apps/slicer-service` | FastAPI wrapper around vendored CuraEngine binary | `uv` | `uv run uvicorn main:app --port 8002` (needs `bin/` unpacked, see Dockerfile) | `uv run python -m unittest test_geometry.py` |
| `apps/dfm` (submodule) | FastAPI, trimesh geometry checks | `uv` | `uv run uvicorn main:app --port 8006` (from inside `apps/dfm`) | `uv run python -m unittest test_dfm.py` (58 tests) |

**Schema changes: use `prisma migrate`, never bare `db push`** (established
2026-08-05, `ROADMAP.md` P0-1). `apps/backend/prisma/migrations/` now has
real history, baselined as `0_init` against the live dev DB. Going
forward: `uv run prisma migrate dev --name <description>` to make a
change (generates + applies a migration file — commit it with the code
change), `uv run prisma migrate deploy` to apply pending migrations
elsewhere, `uv run prisma migrate status` to check for drift (a real
check — don't trust a "should be in sync" claim without running this;
see the H2 incident below, where an unverified "verified live" claim
sat wrong in this file for hours). For a table/column **rename**
specifically, `migrate dev` will still generate a drop+create just like
`db push` used to — the safe order is still SQL first (`ALTER TABLE ...
RENAME`) against the real DB, then `prisma migrate resolve --applied
<name>` to mark a hand-written migration file as already-applied, never
let `migrate dev` auto-generate and run a rename.

**DFM engine moved to `FracktalWorks/DFM-Engine`** (separate GitHub repo,
2026-07-29) — git-subtree-split out of the old `apps/dfm` with history
preserved once it was confirmed to have zero direct code coupling with
`apps/backend` (HTTP + JSON wire shape only, per `apps/backend/app/services/
dfm_adapter.py`'s own docstring). **Re-added the same day as a git submodule**
at `apps/dfm` (`.gitmodules`) so it's still checked out locally for
day-to-day dev/testing, while staying an independently versioned/deployed
repo — `fracktal-ops` only pins a commit SHA, it doesn't own the code.

**Submodule mechanics** (easy to get wrong the first time):
- Fresh clone of `fracktal-ops`: `apps/dfm` is empty until you run
  `git submodule update --init --recursive` (or clone with
  `git clone --recurse-submodules`).
- After anyone pushes new commits to `FracktalWorks/DFM-Engine`, this repo's
  pin doesn't move automatically — `cd apps/dfm && git pull origin main`,
  then back in `fracktal-ops`, `git add apps/dfm && git commit` to bump the
  pinned SHA. Until that commit happens, other clones stay on the old SHA.
- Editing files inside `apps/dfm` and committing from `fracktal-ops` does
  **nothing** — you're not inside `fracktal-ops`'s git repo anymore once
  you `cd apps/dfm`, you're inside DFM-Engine's own repo. Commit and push
  from there, then bump the pin in `fracktal-ops` as above.
- `apps/backend`/`apps/frontend` only hold the consumer-side integration
  (`apps/backend/app/services/dfm_*.py`, `routes/dfm.py`) and env vars
  pointing at wherever it's deployed (`DFM_SERVICE_URL` for backend,
`VITE_DFM_API` for frontend — see `docs/GCP-CLOUD-RUN-DEPLOY.md`/
`docs/CLOUDFLARE-PAGES-DEPLOY.md`).

Never `rtk` a `uv run` command — rtk is a standalone binary, not a uv-managed
tool; the hook already guards this but don't hand-type `rtk uv ...` either.

`docker-compose.yml` at root wires `backend` + `slicer-service` only
(frontend isn't containerized there yet; dfm is a submodule with its own
Dockerfile/`railway.json`, deployed independently, not wired into this
compose file).

## Dead/legacy paths

Root `src/`, `packages/types|utils`, `infra/docker`, `scripts/`, the entire
unused frontend page/store tree (`jobStore`, the parallel `routes/` router,
stray top-level pages), and several other confirmed-orphaned files were
**deleted 2026-07-08** (P2 cleanup — see backlog below). If you're looking
for pre-monorepo scaffolding or a "legacy" version of something, it no
longer exists; the real apps are under `apps/`.

- `apps/slicer-service/bin/squashfs-root/**` — extracted Cura AppImage
  (CuraEngine binary + Qt/PyQt6/Charon libs). Only the `CuraEngine` executable
  is invoked; never edit inside it. Excluded from the CodeGraph index.

## Docs

**👉 `docs/START-HERE.md` is the entry point for any product/scope-level work.**
It orders the reading, assigns tracks, and carries the agent prompt. The set below
is what it points at.

**Planning set (2026-07-30):**
- `docs/START-HERE.md` — reading order, track assignment, document map, and the
  five things to know before writing code.
- `docs/WORK-PLAN.md` — how 2–3 engineers work in parallel: the seam-based track
  split, the ownership map, collision rules (**Track A owns `schema.prisma`
  exclusively**), the schedule, and weekly integration checkpoints.
- `docs/tracks/TRACK-{A-PLATFORM,B-ENGINES,C-EXPERIENCE}.md` — per-engineer
  briefs. Each is an ordered ticket list with acceptance criteria and doubles as
  the status board. **This is what an agent should be pointed at.**
- `docs/contracts/*.md` — the frozen interface boundaries between tracks
  (`estimate`, `pricing-quote`, `dfm`, `orders`, `admin-config`). Changing one
  requires all three track owners to approve.
- `docs/RISKS-AND-GOTCHAS.md` — 30 end-to-end holes; §0 is the top five. Notably:
  **no units handling exists in the live flow** (an inch STL quotes 16,387× wrong)
  and **DFM's recommended orientation never reaches the slicer**.
- `docs/AUDIT-2026-07-30.md` — full system audit: inventory, P0/P1/P2 findings
  with `file:line` evidence, competitor gap analysis, OSS prior art.
- `docs/TARGET-ARCHITECTURE.md` — where the system should land: the
  server-authoritative `QuoteLine` record, anonymous-session ownership, canonical
  data model, config-to-slicer binding. Also lists what explicitly does *not*
  change (slicer pipeline, DFM engine, Pricing V2 config layer) — **note:**
  this predates and does not know about this session's merged Internal+Admin
  dashboard; flagged to the founder for reconciliation, not yet resolved.
- `docs/ESTIMATION-ENGINE.md` — **the Cura-independence design.** Two tiers behind
  one contract: an in-house geometry estimator (mesh cross-sections → per-layer
  area/perimeter → volume, support, time) for all 5 processes and live feedback,
  with the CuraEngine slicer demoted to a *pluggable Tier 2 backend* that still
  produces the binding FDM number. Also specs STEP/IGES ingestion, mesh repair
  and part splitting.
- `docs/PRICING-ENGINE-SPEC.md` — the 8-term universal cost skeleton, per-process
  models for FDM/SLA/DLP/SLS/MJF/DMLS, the 6-level config resolution chain, the
  admin console structure (one tab per technology), and the DFM gate.
  **Reconciliation status, checked directly against schema.prisma + the
  actual admin routes, 2026-08-08** (see `docs/tracks/TRACK-A-PLATFORM.md`'s
  A2-1 ticket for the same list, kept in sync): `Machine`/`MachineMaterial`
  exist now (full CRUD, PR #110) — closes part of the original gap. Still
  genuinely missing: no DMLS process family; no `ParameterSet` (today's
  `PrecisionOption` is a flat, non-technology-scoped stand-in — one global
  precision list shared across every process, not per-process quality
  tiers); no `PostProcessingStep` (only `PostProcessingCharge`, the
  one-off-charge catalogue); no `CustomerPricingAgreement` (no negotiated
  per-customer margin/discount/terms); no `EngineConfigAudit` (admin config
  edits carry no actor/before-after — `EngineSetting.updatedAt` exists but
  nothing records *who* or *what changed from*, the exact gap
  `docs/contracts/admin-config.md` §7 calls "non-negotiable once more than
  one person can change pricing"); no `MachineMaterialCalibration`. The
  precedence chain itself is real but partial: `pricing_engine.py` resolves
  material-override → machine/process → global (3 of the spec's 6 levels)
  as inline checks, not a single named `resolve()` — the "quote-line
  override" and "customer agreement" levels have no schema or code at all.
  Config *writes* are also still per-field (`PATCH /settings/{key}`, one
  value at a time) — none of `admin-config.md` §2's staged/atomic
  `preview`→`apply` flow exists. This is a real, working Phase-1 CRUD
  layer, not yet the Phase-2/3 console the contract specifies.
- `docs/UX-SPEC.md` — wireframes + interaction specs for all three portals,
  including how admins change pricing/machines/processes.
- `docs/ROADMAP.md` — phased work plan (P0 foundation → P1 launch gate → P2
  config truth → P3 ops/CRM → P4 growth), tickets with acceptance criteria.
  Sits *above* `docs/TEAM-TASKS.md`, which stays the day-to-day board.

**Reference docs:**
- `docs/WORKFLOW.md` — frontend flow doc, refreshed 2026-07-08 (backend now
  documented as live, routes/stores/file-structure corrected).
- `README.md` — updated 2026-07-08 to match reality (per-app `uv`/npm setup,
  no more workspaces/TODO claims). Both should be reliable now.
- `docs/CLIENT-SIDE-RENDERING-RESEARCH.md` (2026-08-20) — researched and
  closed: don't move DFM/slicing compute to the browser. (Its original
  alternative — "upgrade the Render tier instead" — is superseded by the
  full Cloud Run migration below; the actual conclusion, server-
  authoritative compute stays server-side, is unaffected by which
  platform runs it.) Read before this question comes up again.
- `docs/FDM-COSTING-RESEARCH.md` (2026-09-17) — researched and measured:
  can CuraEngine be replaced by a cheaper first-principles cost function?
  Answer: the engine is cheap (12 MB binary, ~$0.0001/slice), the 1.3 GB
  AppImage packaging and the `--min-instances=1` warm instance are the
  cost; bulk volume/bbox formulas are 23–50 % wrong on a 25-slice corpus
  and can't be tuned into shape; a per-layer cross-section estimator
  (prototype in `docs/research/fdm-costing/`) hits 6.9 % time / 3.1 %
  material vs CuraEngine without supports and belongs as Tier 1 per
  `ESTIMATION-ENGINE.md` (with listed amendments). **Also found: headless
  CuraEngine never evaluates the Fracktal profiles' `"value"` formulas,
  so every slice today runs on stock fdmprinter speeds/skin layers — the
  likely root cause of the 2026-08-04 1.3–3× print-time discrepancy in
  `PROGRESS.md`.** **Decided 2026-09-19 (Pavan)**: keep CuraEngine as
  Tier 2, slim it, drop the warm instance, ship Tier 1, and drive *both*
  tiers from one explicit generic machine-class settings record instead
  of evaluating the profile formulas (`TEAM-TASKS.md` FC-1…FC-8).
  **Reversed 2026-10-14, done 2026-10-16 (Pavan, #391): the Tier 1
  estimator is retired** — removed from pricing, then deleted (code, CI
  jobs, Cloud Run `estimator`/`estimator-staging`, `ESTIMATOR_*` env and
  secrets). Every FDM price is a real CuraEngine slice; a part that can't
  be sliced in time goes to manual review on the order. FC-1 (the
  machine-class settings record) still drives the slicer. Read before
  touching slicing accuracy or slicer-service packaging work.
- `docs/DFM-SEQUENCING-AND-PROCESS-PLAN.md` (2026-08-20) — when DFM
  should run in the customer flow (and a live Confirm-gate bug found in
  the process), plus the phased plan for making DFM checks process-aware
  (SLA/SLS/MJF) instead of always-FDM.
- **GCP Cloud Run vs. Render Standard** (decided 2026-08-26, comparison
  doc since deleted per the 2026-09-08 docs cleanup — decision record
  kept here): Cloud Run chosen for `slicer-service`+`dfm`, later `backend`
  too — likely ~$0/mo at current traffic vs. Render's $50/mo, and more
  memory headroom per request than Render's fixed 2GB. All 3 services
  and `frontend` are now fully migrated. **Render decision finalized
  2026-09-09 (Pavan): permanently delete the old Render services, not
  keep them suspended as a rollback path** — Cloud Run has been the live
  stack for real traffic since 2026-08-26/27 with no rollback ever
  exercised, and a suspended-but-not-deleted service is a live secret/
  credential-exposure surface (its own env vars, including the old
  Supabase creds) sitting untouched for no real benefit. **Not yet
  executed** — this repo holds no Render API key/automation (checked, none
  exists), so deletion has to happen manually in Render's own dashboard:
  Dashboard → each of the 3 old services (`backend`/`slicer-service`/`dfm`,
  or whatever they're named there) → Settings → Delete Service. Do this
  once nothing is still pointed at their `.onrender.com` URLs (confirmed:
  nothing is — `backend`'s live env vars only reference the Cloud Run
  `SLICER_SERVICE_URL`/`DFM_SERVICE_URL`, and DNS/frontend `VITE_*` vars
  point at Cloud Run too).
- `docs/GCP-CLOUD-RUN-DEPLOY.md` (2026-08-26) — the actual, current
  deploy runbook: project/billing/region setup, Artifact Registry,
  build+push, `gcloud run deploy`, wiring env vars, smoke-test.
- `docs/SCALING-AND-COMPLEXITY-ANALYSIS.md` (2026-08-24) — full-stack
  Big-O/memory/bandwidth/caching audit. Bottom line: a legitimate
  sub-50MB STL can plausibly exceed 512MB (and 2GB under concurrent
  legitimate load) since nothing caps triangle count, only byte size —
  this is unaffected by the platform decision above (more memory per
  instance pushes the wall further away, it doesn't close the gap) and
  remains the top-level open item in `docs/TEAM-TASKS.md`.

## Working in this repo

- **Query CodeGraph before reading files.** `codegraph_explore` (MCP) returns
  verbatim source + callers + blast radius in one call — use it instead of a
  grep→read→re-read loop. Re-run after moving/deleting files you touched.
- **RTK compresses noisy shell output** (git/pytest/ruff/mypy/docker/psql/npm/
  etc.) automatically via a `.claude/hooks/rtk-bash.sh` PreToolUse hook —
  nothing to type, it rewrites transparently. Never applies to `uv run` or
  file reads (`cat`/`head`/`tail`) by design.
- **Review before commit**: use `/code-review` (adversarial pass — try to
  refute each finding, keep only what survives) on non-trivial changes.
- **Verify end-to-end**: use `/verify` — a green test suite is necessary, not
  sufficient; drive the actual affected flow.

## Known architecture issues (from principal-level review, 2026-07-07)

Full writeup was delivered in chat; summary here so it survives context
resets. Ordered by priority — fix top-down.

**P0 — correctness/security, fix before real traffic:**
1. ✅ **Fixed 2026-07-07** (code + client regen — DB migration still open).
   Added `marginPercent`, `pricePerArea`, `startupCostBase`,
   `printerCostPerHour` to the Prisma `Material` model,
   `MaterialCreate`/`MaterialUpdate` schemas, `pricing.py` (direct attribute
   access, no more `getattr` masking), and the admin materials
   form/store/types end-to-end. `uv` is now installed, `uv sync` ran in
   `apps/backend`, and `uv run prisma generate` regenerated the Python
   client — it now has these 4 fields (verified in
   `.venv/Lib/site-packages/prisma/models.py`). **Still open:** no `.env`
   exists locally (no `DATABASE_URL`), so the actual DB schema change
   (`uv run prisma db push`, or `migrate dev` for a tracked migration) has
   not been applied to any real database — someone with real DB credentials
   needs to run that before this field exists in Postgres.
2. ✅ **Fixed 2026-07-07.** `upload.py` no longer swallows slicer/DFM
   failures silently — replaced `print()` with real logging, and added
   `analysisError`/`dfmError` fields to the upload response (additive,
   `analysis`/`dfm` still null on failure so nothing existing breaks).
   **Follow-up still open:** nothing in the frontend reads these new error
   fields yet — actually blocking the pricing flow on DFM failure per the
   product spec is a UX decision (block "Calculate"? banner? redirect to
   helpline?) that needs a product call, not just a bug fix.
3. ✅ **Fixed 2026-07-07.** `JWT_SECRET_KEY` now raises `RuntimeError` at
   startup if unset instead of defaulting to a hardcoded string. CORS origins
   are now env-configurable (`CORS_ALLOWED_ORIGINS`, comma-separated,
   defaults to `http://localhost:5173`), methods/headers scoped down from
   wildcard. Both new env vars documented in `.env.example`.
4. ✅ **Fixed 2026-07-07** (partial, deliberately). `projects.py`'s
   `GET /` (list-all, unfiltered) now requires admin/internal role — it was
   leaking every customer's PII/pricing to anyone unauthenticated and isn't
   called by any live frontend code. Per-ID routes (`GET/POST/PATCH/DELETE
   /{project_id}`) were deliberately left unauthenticated: the guest
   checkout flow creates/reads projects before login, so a blanket auth
   guard there would break the working product flow. Real ownership-scoped
   access control (vs. today's unguessable-UUID model) is a product/schema
   decision beyond a bug fix — worth revisiting if guest PII exposure via a
   leaked/logged project ID becomes a concern.

**P1 — architectural debt:**
5. ✅ **Fixed 2026-07-07.** Removed both frontend mock cost formulas
   (`customerJobStore.calculateMockPricing`,
   `internalQuoteStore.calculateInternalPricing`) — both now call the real
   `/pricing/calculate` endpoint via `calculatePrice()` (`lib/api.ts`) and
   adapt its response into the same result shapes consumers already used
   (`MockPricing`, `InternalPricing`), so none of the ~10 consumer components
   (`InlinePartCard`, `InternalJobCard`, `PricingBreakdown`, etc.) needed to
   change. `internalQuoteStore.generateMockSlicerOutput` was deliberately
   kept — it estimates *slicer input data* for instant feedback before a real
   slice, which is a legitimate UX pattern, not duplicated pricing math.
   `customerJobStore.addToCart` no longer fabricates a price for an unpriced
   item — it skips it (logs a warning) rather than showing a wrong number.
   Verified with a full `npx tsc --noEmit` pass (zero errors) — **not
   verified live in a browser** (couldn't run the full 4-service stack here).
6. ✅ **Fixed 2026-07-07.** `upload.py` now writes a best-effort `UploadedFile`
   audit-trail row (geometry hash via server-side SHA-256, analysis status,
   geometry fields) after each upload. Note: this plugs into nothing else yet
   — investigation while fixing this turned up that `Job`/`JobItem`/
   `CartItem` are *also* entirely unused by the live app (which runs on
   `Project`/`Order` instead), so this is deliberately audit-trail-only, per
   your call not to touch that wider dead branch.
7. ✅ **Fixed 2026-07-07.** Removed the dead `Quote` header model and
   `SystemSettings` table from `schema.prisma` (and their back-relations on
   `User`/`Customer`/`Order`/`QuoteLineItem`, plus the now-unused
   `QuoteStatus` enum). Verified no route referenced `db.quote`/
   `db.systemsettings` before removing, and `prisma generate` regenerates
   cleanly after. **Still open:** needs the same DB-migration step as #1
   above (no local `.env`/DB credentials to apply it).
8. DFM engine is FDM-only despite PRD mentioning SLS/SLA/MJF/Vacuum Casting.
   (Still not addressed — scope/feature gap, not a bug fix. See the new
   "DFM Engine" section below for everything that HAS changed in this area
   since this item was written — the service itself was fully consolidated
   and hardened, just not extended to other processes yet.)
9. ⚠️ **Superseded — this entry describes dead code.** `apps/dfm-v2` was
   later renamed to `apps/dfm` and the OLD `apps/dfm`/`dfm_logic.py` service
   this entry refers to was deleted outright (`4694937b`, "rename
   apps/dfm-v2 to apps/dfm, delete the old (now fully consolidated)
   service") — there is no more shadow-mode dual-service setup, and
   `auto_orient` is a from-scratch, geometry-only rewrite in
   `apps/dfm/checks/orientation.py` (no slicer calls at all anymore — see
   the new "DFM Engine" section below for why and how it actually scores
   candidates today). Kept here only so the historical fix this entry
   documents (~36→5 slicer calls) isn't silently erased; it no longer
   describes live code.
10. ✅ **Fixed 2026-07-07.** `apps/slicer-service/main.py`'s direct-run
    fallback now uses port 8002, matching the Dockerfile/docker-compose/docs
    (was 8003).

**P2 — code health:**
11. ✅ **Fixed 2026-07-07.** `ModelViewer.tsx`'s geometry cache wrote under
    `fileUrl` but read/checked under `cleanUrl` — now both use `cleanUrl`.
12. ✅ **Fixed 2026-07-08.** Deleted the entire dead frontend tree: unused
    parallel router (`routes/AdminRouter|CustomerRouter|InternalRouter.tsx`),
    `store/jobStore.ts` + `types/job.ts`, `components/job/*`, the
    `pages/{job,cart,checkout,upload,order}/` directories, 10 unreferenced
    top-level stray pages (`AdminConfigs`/`AdminMaterials`/`AdminPricing`/
    `AdminPrinters`/`AdminProcesses`/`AdminSettings`/`Dashboard`/`Index`/
    `NewQuote`/`QuotesList.tsx`), 5 unreferenced `pages/customer/*` files
    (`CartPage`/`CustomerDashboard`/`JobPage`/`QuotesListPage`/`UploadPage`),
    and (found while consolidating types, item 14) `store/quoteStore.ts`,
    `components/quote/QuantityInput.tsx`, `components/quote/FileUploader.tsx`,
    `components/dashboard/RecentQuotesTable.tsx`, `lib/mockData.ts`. Verified
    every deletion via grep for importers first, then `tsc --noEmit`
    (0 errors) after each batch.
13. ✅ **Fixed 2026-07-08.** Deleted dead root scaffolding: `src/` (4 stray
    pre-monorepo files), `packages/types|utils` (empty `.gitkeep`),
    `infra/docker` (empty), `scripts/` (empty) — none had a root
    `package.json` tying them to any build. Updated `README.md` to match.
14. ✅ **Fixed 2026-07-08.** `types/index.ts` had 7 domain types
    (`Material`/`Process`/`Infill`/`Precision`/`Printer`/`SlicerOutput`/
    `Quote`/`UploadedFile`/`DashboardStats`) that turned out to be consumed
    only by the dead files removed in item 12 — trimmed to just the 2 that
    are actually live (`PricingBreakdown`, `SlicerAnalysisResult`). Separately,
    `types/customer.ts`'s `SlicerData` and `types/internal.ts`'s `SlicerOutput`
    were both live but near-duplicate (internal's was missing `massGrams`) —
    `internal.ts` now re-exports `SlicerData` as `SlicerOutput` instead of
    redefining it, and `internalQuoteStore.generateMockSlicerOutput` was
    updated to populate `massGrams`. Verified via `tsc --noEmit` (0 errors).
15. ✅ **Fixed 2026-07-08.** Added real unit tests where none existed:
    `apps/backend/test_pricing_engine.py` (16 tests — covers the exact
    per-material-override bug fixed in P0 item 1, precision multipliers,
    minimum price floor, quantity/startup-cost amortization, shipping) and
    `apps/slicer-service/test_geometry.py` (7 tests — geometry analysis,
    print-statistics regex parsing, G-code fallback, per-type extrusion
    split). Both test pure/local logic only — no DB, no CuraEngine subprocess,
    no live slicer-service needed. Frontend still has 0 tests (only
    `tsc --noEmit` type-checking); no DB-backed backend route has a test yet.

**P3 — polish:** ✅ all fixed 2026-07-08.
16. ✅ `docs/WORKFLOW.md` refreshed: header note stating backend/slicer/DFM
    are live, customer routes/pages corrected (upload+configure merged into
    `/`), stores table completed, mock-pricing section replaced with the real
    `/pricing/calculate` description, "FUTURE: BACKEND (Not Implemented)"
    diagram replaced with the live API surface, file-structure tree updated
    post-cleanup, done items pruned from Future Enhancements.
17. ✅ Slicer-debug panel in customer-facing `PricingBreakdown.tsx` is now
    gated behind `import.meta.env.DEV` — visible in dev builds, stripped
    from production. (`InternalJobCard`'s debug panel left as-is: internal
    portal is role-gated.)
18. ✅ `customer.py::place_order`'s project-status update now logs failures
    (order number + project id) instead of `except Exception: pass`.

Working cadence on this backlog is **on-demand** — no autonomous/scheduled
agent runs against it; pick items up when asked.

## Pricing & process architecture (added 2026-07-09)

Domain decisions made with the user (they MANUFACTURE the Julia printers —
in-house FDM machines with several industry-specific variants; they left
Phasio because its parametric equations "hallucinated" prices):

- ⚠️ **AMENDED 2026-07-30 — read `docs/ESTIMATION-ENGINE.md` §1.0 before acting
  on the next bullet.** The stance is now *two tiers behind one contract*: an
  in-house geometry estimator (Tier 1) covers all five processes and serves live
  feedback; the CuraEngine slicer (Tier 2) stays and still produces the **binding
  FDM number**, but as a pluggable backend, not a hard dependency. The original
  "never parametric" rule was aimed at *bulk-heuristic* estimation
  (volume ÷ rate), which does hallucinate; Tier 1 is cross-section-derived,
  calibrated against actuals, and refuses to quote outside its envelope.
  Also new: DFM moves to its own repository; processes at launch are FDM
  (primary), SLA, SLS, MJF, DMLS.
- **FDM quotes are slicer-backed** (real CuraEngine slice = measured time/
  mass) — never replace this with parametric time formulas. *(Superseded in part
  — see the amendment above.)*
- **Mass = extruded volume × material density.** The slicer returns
  density-independent `filamentVolumeMm3`; `pricing_engine.py` re-masses it
  with the chosen DB material's density. `filamentGrams` is a PLA-normalized
  legacy fallback only.
- **The machine owns its economics**: the hourly rate resolves most
  specific first (2026-12-17): a "Material × machine rate"
  (`MachineMaterial.costPerHourOverride`, one material on one machine) →
  the material's own `machineCostPerHour` (any machine) →
  `Machine.costPerHour` → global default. Auto machine selection ranks
  machines by that same rate. Before 2026-12-17 the material's own rate
  came first and silently hid a pair rate for the same material.
- **Material physics come from `profiles/materials/*.xml.fdm_material`**
  (Fracktal-branded library) via `slicer-service/materials.py` — density,
  filament diameter, print/bed temps (pass `materialKey` to /analyze).
  Temps feed CuraEngine's cooling model, so engineering materials
  (CF-Nylon 260°C) get honest print times.
- **Multi-process quoting** lives in
  `apps/backend/app/services/process_models.py`: first-principles cost
  models for SLA, DLP, SLS, MJF, PolyJet, Vacuum Casting (each with its own
  physics — e.g. DLP time ∝ height only; powder-bed has zero support cost;
  vacuum casting amortizes mold over ~20 casts). Dispatched via
  `config.processId` (DB Process id/name or raw keyword); FDM stays on the
  slicer path. `Process.multiplier` (admin knob) scales the whole cost base.

**Open follow-ups (next up when asked):**
19. ✅ **Phase 1 shipped 2026-07-10** (proposal doc deleted 2026-09-08 docs
    cleanup, its one still-open item — split-plan UX, B10.1 — is now in
    `docs/TEAM-TASKS.md`):
    config tables (`EngineSetting`/`ProcessParameter`/`DfmRule`/
    `PostProcessingCharge`) live in DB (69 seeded rows matching the old
    constants), `app/services/config.py` cache (TTL + write invalidation),
    engine reads DB values with code-constant fallback, admin CRUD under
    `/api/admin/engine/*` (renamed `/api/internal/engine/*` 2026-09-12 —
    see "Admin/Internal API consolidation" below) with min/max validation,
    and the Admin → Pricing Engine page (4 tabs). Verified live: margin
    edit reflected in next quote without restart. **Still open:** tuning
    the seeded process params against
    real shop costs (they're engineering estimates); DfmRule/charge rows are
    stored but *evaluation wiring* is Phase 2–3. NOTE: teammate's
    `pricing_configurations` table (from the `backend` branch) overlaps in
    intent — preserved in schema, needs reconciliation with its author.
20. Author real per-variant quality profiles under
    `apps/slicer-service/profiles/quality/` for julia_basic/intermediate/
    advanced/plus/pro_single/snowflake/twin_dragon_600/volterra_dual —
    all currently borrow julia_extended (or pro_dual) speeds via the shim
    map in `slicer.py`.
21. Auto printer selection: pick the cheapest available Printer whose
    buildVolume fits the part bbox (internal portal override allowed);
    wire a printer picker (customer side is auto-only).
22. Wire `materialKey` into the live analyze calls (InternalQuoteBuilder
    knows the selected material; customer flow re-analyzes on material
    change) so slicer temps/density match the chosen material. **Partially
    done 2026-07-2x**: the public `/dfm-check` tool (`DfmCheckPage.tsx`)
    now has a material dropdown that resolves real per-material thresholds
    via `apps/dfm/material_thresholds.py` (see "DFM Engine" section below).
    **Still open**: `InlinePartCard.tsx`'s customer-flow "Full DFM Report"
    call never passes `materialKey` — it's still on the global 2mm/45°
    default regardless of the customer's selected material.
23. Per-process DFM rules (SLS/SLA/MJF have different min-wall/clearance
    constraints than FDM) — extends backlog item 8.

## DFM Engine — hardening pass (2026-07-25 to 2026-07-27)

**Moved to `FracktalWorks/DFM-Engine` (separate repo) on 2026-07-29, then
re-added the same day as a git submodule at `apps/dfm`** — every `apps/dfm`
path reference below still resolves today (the submodule checkout), but the
code is no longer owned/committed from here, just pinned at a SHA — see the
"Submodule mechanics" note near the top of this file before editing
anything under `apps/dfm`. `HOW_IT_WORKS.md` moved with it and is still the
living, line-by-line technical reference.

`apps/dfm` (10 checks: Mesh Integrity, Trapped Cavities, Overhang, Cavity
Access, Trapped Overhang, Bridge Span, Wall Thickness, Build Volume, Warping
Risk, Sharp Corners) went through a multi-round accuracy/scoring hardening
pass, all user-report-driven. **`apps/dfm/HOW_IT_WORKS.md` is the living,
line-by-line technical reference — read it first for anything DFM-related,
this section is just the changelog + pointers.** A companion `dfm-engine`
project skill (`.claude/skills/dfm-engine/SKILL.md`) packages the same
knowledge for quick recall in future sessions — invoke it before touching
`apps/dfm`.

**Scoring redesign**: flat per-check point deductions replaced with 4
weighted categories (Structural 40 / Support Risk 30 / Dimensional 20 /
Advisory 10), each capped at its own weight regardless of how many
correlated checks fire on one physical defect. Severity within each
category was THEN made proportional to real extent (not raw counts) across
two rounds, both from real user reports of implausible scores:
- Mesh Integrity: severity scales with `boundary_edge_count`/
  `non_manifold_edge_count`/`degenerate_face_count` as a fraction of the
  mesh's own scale — a couple of bad edges on a 100k-triangle mesh barely
  moves the needle now, vs. an earlier flat `+= 1.0` for any non-manifold
  mesh regardless of scale (which also had a real dead-code bug: the
  "nuanced" branch could never execute).
- Trapped Overhang/Bridge Span/Cavity Access: severity now scales with
  `trapped_overhang_count / overhang.overhang_face_count` (what fraction of
  the part's OWN overhanging surface is unreachable), replacing a raw-count
  formula that saturated the entire 30-point Support Risk budget at just
  4 faces regardless of mesh size (a 112k-triangle organic mesh with 1412
  real trapped faces was maxing this out identically to a trivial part).

**Real detection bugs fixed** (not just scoring): `check_trapped_overhang`
now requires a minimum 3mm vertical gap before counting a face as
genuinely unsupportable — without it, ANY small hole's top-inner surface
(ray-casting onto the opposite side of the same hole a few mm below) read
as "blocked," which tanked a 7mm ring's score for a completely normal,
self-bridging feature. `check_cavities` requires both sides of a
containment pair to be watertight + a 1mm³ volume floor (a badly
non-manifold file was producing hundreds of false "0mm³ trapped cavity"
results from mesh debris). Auto-orient (`orientation.py`) now excludes any
candidate pose below a 2% base-contact-ratio (footprint vs. that pose's own
bounding-box shadow) from ever being recommended — overhang alone can't
tell a stable flat rest from a part tipped up and balanced on one corner
(near-vertical surfaces read as ~0% overhang either way).

**Performance**: `apps/dfm/analysis_cache.py` — an in-memory, TTL+size-
bounded cache keyed by uploaded-file SHA-256 — skips re-parsing the STL and
re-running auto-orient's candidate search when only `materialKey` changes
(the common "upload once, toggle through materials" flow was previously
re-running everything, including auto-orient, on every toggle).

**Pricing integration status (verified against code, not docs)**:
- Customer portal: DFM score is real (backend-mediated call to apps/dfm)
  and gates the UI (Confirm disabled <50, Get Help promoted). Real
  server-side enforcement exists on the Project/"Get Help" lead-routing
  snapshot (`projects.py`'s `DFM_LEAD_THRESHOLD`).
  ✅ **Corrected 2026-08-10 — this section was stale, found by a docs-vs-
  code audit.** It previously claimed `POST /api/customers/confirm-order`
  "never checks a DFM score at all" and was bypassable. That's no longer
  true (and per the audit, likely stopped being true once P1-1/P1-3
  landed 2026-08-08, this note just never got updated): `customer.py`'s
  `confirm-order`/`checkout` now read the *snapshotted* `quote.dfmScore`
  from the `QuoteLineItem` created at `/pricing/calculate` time and 400
  unless the score clears `EngineSetting`'s `DFM_MIN_SCORE`, or the caller
  is `internal`/`admin` and supplies an explicit `overrideReason` (a
  non-staff attempt to override is a 403). The gate mechanism is real and
  server-side today.
  ⚠️→✅ **Second correction, same day, PR #125.** The mechanism above was
  correct but the score it gated on was silently always `None`:
  `pricing.py` read `dfm_result.get("score")`, a key
  `dfm_adapter.py`'s legacy-shape adapter never emits (only
  `printability_score`, deliberately rescaled to 0.0–1.0). Since both
  gates treat `dfmScore is None` as "no measurement, don't block," the
  server-side DFM gate has been enforcing nothing on any real quote since
  it was believed closed. Fixed: `dfm_score =
  int(dfm_result.get("printability_score", 0.0) * 100.0)`. Verified via
  103/103 backend tests; found while reviewing PR #124 for an unrelated
  reason (D3/P4-2 per-process DFM rules), not by design.
- Internal portal: read-only display of the pre-computed score/verdict
  (badge, a fail-filter, quote-builder routing for flagged leads) — no live
  DFM call, nothing internal is gated by it.
- ✅ **Wired 2026-08-08** (PR #110). `dfm_policy.py`'s pass/warn/surcharge/
  consult/block pricing-gate logic is now called from `/pricing/calculate`
  when the caller supplies `dfmMeasurements`, and the resulting
  `PostProcessingCharge` rows are genuinely summed into the returned price
  (`pricing_engine.py`'s "DFM Surcharges" block) — not just computed and
  discarded. `InlinePartCard.tsx` sends real `overhang`/`thin_wall`/
  `manifold` values from the client-side DFM check; `support_burn`/
  `oversize` are still hardcoded placeholders (`0`/`false`), not real
  measurements — a real gap, just a narrower one than "nothing is wired."

Test suite grew from 46 → 58 (`apps/dfm/test_dfm.py`) across this pass, all
regression-tested against the exact reported bug shape, not just synthetic
happy paths.

**Next up**: apps/slicer-service (the CuraEngine wrapper) — DFM engine work
is paused here, not abandoned; backlog items 8/20/23 above are still open
whenever DFM work resumes.

## Slicer Service — full pass (2026-07-27)

`apps/slicer-service` (real CuraEngine slicing, not an estimate formula) got
the same read-the-actual-code treatment DFM did. **`.claude/skills/
slicer-service/SKILL.md` is the fast-recall reference — load it before
touching this service.** No code changes landed this pass (investigation +
documentation only); the findings below are real, verified gaps, not yet
fixed.

**Pipeline**: geometry summary (`trimesh`, watertight-only — NOT the same
"manifold" definition apps/dfm uses) → material profile resolution
(`.xml.fdm_material`, same files the Fracktory GUI uses) → a single
CuraEngine CLI command assembled from printer/extruder defs → quality
profile → material `<cura:setting>` overrides → explicit caller overrides
(that precedence order matters and is enforced) → stdout+G-code parsing for
print time/mass/filament/per-type extrusion breakdown.

**Verified admin-config reality — the big finding**: two separate calls
reach this service, and NEITHER is meaningfully admin-configurable:
- `upload.py`'s upload-time preview call sends only `printerId`/
  `infillPercent="20"`/`layerHeight="0.2"` hardcoded — no quality, no
  material, no supports. Every upload previews as PLA regardless of anything.
- `InlinePartCard.tsx`'s calculate-time call (the real, pricing-determining
  slice) DOES correctly thread the customer's actual infill/layer-height/
  quality selection — but despite its own comment claiming otherwise,
  **never sends `materialKey`**. Print time is always PLA's speed/cooling
  behavior; mass still comes out correct only because pricing re-masses the
  density-independent `filamentVolumeMm3` with the real material's DB
  density afterward. This is the exact "wire materialKey into the live
  analyze calls" backlog item (#22 above) — now confirmed on BOTH the DFM
  side and this one.
- DB `Printer`/`Material` tables have full admin CRUD but are structurally
  disconnected from this service's own `printerId`/`materialKey` concepts —
  editing them in Admin has zero effect on what CuraEngine actually runs.

**Other known gaps** (documented in the skill, not fixed): real per-
material/per-nozzle-size quality profiles exist under `profiles/quality/`
but are never read (only the generic global quality file applies); a
material XML's `<machine>` override block is parsed out of scope; no rate
limiting (acceptable today only because this isn't a public surface, unlike
apps/dfm).

A companion Field Manual artifact (published, ask the user for the link)
covers the same material visually with diagrams per pipeline stage.

## Admin/Internal API consolidation (2026-09-12)

A full API-surface audit found the Internal+Admin portal merge (Slicer
Service section above; the dashboard shell itself) had never been carried
through to auth or URL naming — traced end to end and fixed:

- **Auth was genuinely duplicated.** `/api/auth/internal/{login,register}`
  and `/api/auth/admin/{login,register}` were four handlers, byte-for-byte
  identical except a hardcoded role. Removed. Staff login now goes through
  the pre-existing universal `POST /api/auth/login` (already returned
  whatever role an account really has, no restriction — the two dedicated
  endpoints added nothing over it except a friendlier 403 message, which
  moved to the frontend). Register is now one `POST /api/auth/staff/
  register` taking an explicit `role: "internal" | "admin"` field instead
  of the role being an accident of which URL was called.
- **Frontend had two near-identical login pages and two near-identical
  register pages** (`InternalLoginPage`/`AdminLoginPage`,
  `InternalRegister`/`AdminRegisterPage`) calling the four old endpoints.
  Replaced with one `StaffLoginPage.tsx` (`/staff/login`) and one
  `StaffRegisterPage.tsx` (`/staff/register`, with an explicit
  Internal/Admin choice on the form). `ProtectedRoute.tsx` had its own
  real bug from having two login pages to redirect between (checking
  'admin' before 'internal' made `/internal/login` unreachable via any
  redirect, found live 2026-08-10) — gone now that there's only one
  destination. Old `/internal/login`, `/admin/login`, `/internal/
  register`, `/admin/register` URLs still work, as plain redirects into
  the two new ones, not separate pages.
- **`/api/admin/{materials,processes,machines,infill,precision,engine,
  app-settings}` renamed to `/api/internal/{...}`.** Verified first: every
  one of these routers' `require_role(...)` dependency was already
  `["internal", "admin"]` (checked directly in each route file) except
  `app_settings.py`, which is `["admin"]` only — so "admin" was never an
  accurate name for six of the seven, just historical from before the
  portals merged. `app_settings` moved to the same `/api/internal/*` URL
  namespace too (one staff portal, one namespace) but its own
  `require_role(["admin"])` dependency is unchanged — the URL was never
  the actual permission boundary, RBAC on each route already was.
- Updated every real caller: `apps/frontend/src/store/adminStore.ts` (22
  call sites), `lib/api.ts`, `AdminEngine.tsx`'s axios instance,
  `test_routes_integration.py`, `test_auth_rate_limit.py`, `scripts/
  smoke.py`, `seed_admin.py`'s printed instructions, and the Playwright
  `e2e/customer-journey.spec.ts` route mocks. Verified after: 131/131
  backend tests, `tsc -b` clean, 78/78 frontend tests.
- **Deliberately not done in this pass**: the React component files
  themselves are still named `AdminMaterials.tsx`/`AdminMachines.tsx`/etc.
  even though the routes/URLs they call are no longer "admin"-branded —
  a purely cosmetic rename with real mechanical risk (import paths,
  `lazy()` references) and zero functional/API-surface impact, so it was
  scoped out rather than bundled in. Worth doing if/when those files are
  next touched for an unrelated reason, not as its own pass.
- Full API-surface trace (every endpoint, the design issues found, the
  root-route role-guard bug this audit also surfaced) is in the published
  "API Surface Map" artifact — ask the user for the link.

## OpenAPI-generated frontend types (2026-09-12)

Follow-up to the audit above, closing its "OpenAPI client" recommendation.
**Real finding first**: `grep -c response_model app/api/routes/*.py` showed
exactly one file (`pricing.py`, 2 routes) had ever declared a real FastAPI
`response_model` — every other route in the backend (all of `quotes.py`,
`customer.py`, `auth.py`, every CRUD router) returns a plain dict with no
declared response schema and no return-type annotation either. This caps
what generated response types can cover today — request bodies are always
accurate (FastAPI derives those from the Pydantic parameter type
regardless of `response_model`), but a generated response type for an
undeclared route is just `unknown`, not a real win. Scoped this pass to
where it's genuinely accurate rather than claiming full coverage:

- `apps/backend/export_openapi.py` — dumps `app.openapi()` to
  `openapi.json` without starting a server or touching the DB (pure route/
  Pydantic-model introspection). `uv run python export_openapi.py` from
  `apps/backend`.
- `apps/frontend`: `npm run generate:api-types` runs `openapi-typescript`
  against that JSON into `src/types/api-schema.d.ts` (committed — the
  intermediate `openapi.json` is gitignored, regenerate on demand).
  Rerun both steps after any backend Pydantic model change that a frontend
  caller depends on.
- Added `response_model=` to `auth.py`'s 4 endpoints (`/register`,
  `/login`, `/staff/register`, `/me`) — each new model mirrors that
  endpoint's actual `return {...}` dict exactly (verified line-by-line, not
  guessed), so this is purely additive to the schema, zero wire-format
  change. `lib/api.ts`'s `registerUser`/`loginStaffUser`/
  `registerStaffUser`/`loginUser`/`calculatePrice` now use the generated
  types instead of `data: any`/`Promise<any>`.
- **A real bug this surfaced**: `pricing.py`'s `/calculate` has always set
  `price_data["dfmScore"] = dfm_score` on its response dict (twice), but
  `PriceResponse` never declared a `dfmScore` field — the exact same
  declared-model-vs-dict-key gap the `resolvedMachine` comment in that file
  already documented once before (2026-08-17), just not caught for this
  field. Pydantic's default `extra="ignore"` silently dropped it from
  every real response; `pricing.dfmScore` on the frontend
  (`customerJobStore.ts`, `CustomerHomePage.tsx`'s `handlePriceCalculated`,
  `GetHelpModal.tsx`'s displayed score) has been `undefined` since it was
  wired in. **Confirmed not a safety gap**: the real order-confirmation DFM
  gate (`CustomerHomePage.tsx`'s `failingDfmItems`) reads `dfmVerdict`
  (a field that WAS declared correctly), not `dfmScore` — this only ever
  broke a displayed number in `GetHelpModal`, never bypassed a block. Fixed
  by adding `dfmScore: Optional[int] = None` to `PriceResponse`.
- **Left as an explicit follow-up, not rushed**: `PriceResponse.charges`/
  `.fitReport`/`.resolvedMachine`/`.geometry`/`.slicer` are all declared as
  bare `Optional[list]`/`Optional[dict]` on the backend — real shapes exist
  (built in `pricing_engine.py`/`dfm_policy.py`) but aren't backed by
  Pydantic models, so the frontend casts them at the one point they're
  consumed (`api.ts`'s `calculatePrice`, `InlinePartCard.tsx`) rather than
  pretending a generated type covers them. Doing this properly means
  reading `pricing_engine.py`'s charge-building logic with the same care
  the `dfmScore` fix got — a real next step, not done speculatively here.
  Same applies to every other route file's missing `response_model` — this
  pass proves the pattern works, extending it everywhere is separate work.
- Verified: 128/128 backend tests, `tsc -b` clean, 82/82 frontend tests.
