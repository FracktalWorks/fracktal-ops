# Fracktal OPS — Team Task Breakdown

**Status:** active tactical board · pending work only, as of 2026-07-31
**Rule for every task:** done = subtasks checked + tests green (`unittest` / `tsc`) + verified live on the running stack + PR reviewed by one teammate.
Owner keys: **BE** backend · **FE** frontend · **AM** DFM/geometry (dfm-engine author) · **OPS** devops-leaning dev · **PM** you.

**Looking for what's already done?** → `docs/PROGRESS.md`. This file used
to carry a condensed "recently completed" section; it's been split out
entirely so this board stays 100% actionable — every line below is
pending work, nothing here is historical narrative.

## How this relates to `docs/ROADMAP.md`

`ROADMAP.md` is the phase structure (Phase 0–4, ticket IDs `P<phase>-<n>`,
🔒 = launch blocker) the founder pushed 2026-07-30. **This doc stays the
day-to-day board** — per `ROADMAP.md`'s own words, nothing here is discarded,
items are absorbed into phases. Where a task below has a roadmap
counterpart, its ticket ID is cross-referenced inline (`→ P2-4`, etc.) — if
the two ever disagree on scope, `ROADMAP.md` wins (it's the newer, reviewed
document), but come back here for exact implementation state and PR history.

---

## 🚨 CRITICAL — security/data-integrity, fix this week regardless of everything else

Found 2026-07-31 by a final pre-implementation full-app pass (4 parallel
audits: backend, frontend, slicer/DFM re-verification, docs). These are
mechanically simple fixes, not judgment calls — assignable to any BE/FE
dev — but rank above the Hard section because they're live, exploitable,
**today**, not architecture debt. Pull them forward regardless of whatever
else is being planned.

- [ ] **CRIT-1 (BE).** `GET /api/quotes/`, `GET /api/quotes/{item_id}`,
      `PATCH /api/quotes/{item_id}` (`apps/backend/app/api/routes/
      quotes.py:132,185,270`) have **no auth guard at all** — only `POST /`
      is role-gated. Anyone can list every internal quote line item
      (customer name/email, prices, internal notes) and, worse, **rewrite**
      `calculatedPrice`/`taxAmount`/`shippingPrice`/`internalNotes` and
      reassign customer/order/project/material on an existing quote with
      no check whatsoever. More severe than the already-known confirm-
      order price-trust bug — that one accepts a price on a *new* order;
      this one lets anyone tamper with *existing* internal records. Add
      `require_role(["internal","admin"])` to all three routes (or the
      router mount in `main.py:62`).
- [ ] **CRIT-2 (BE).** `GET /api/customers/`, `GET /api/customers/
      {customer_id}`, `GET /api/customers/orders/all`, `GET /api/
      customers/orders/{order_id}` (`customer.py:450,482,518,556`) have no
      auth guard — same class of bug already fixed in `projects.py`'s
      `GET /` (CLAUDE.md P0 item 4) but never applied here. Leaks the full
      customer table (email/phone/company/address) and every order to
      anyone unauthenticated. Same fix pattern as the projects.py
      precedent — add the role guard.
- [ ] **CRIT-3 (BE).** Path traversal in local-storage file serving —
      `upload.py:184-196`'s `GET /{filename:path}` builds
      `os.path.join("uploads", filename)` with no sanitization (exercised
      whenever Supabase isn't configured — i.e. every local/dev run today).
      A `filename` containing `../` segments reads arbitrary files off the
      local disk, and the route has no auth either. Sanitize (reject any
      `filename` containing `..` or resolving outside the `uploads/`
      directory) and consider whether this route needs auth too.
- [ ] **CRIT-4 (AM, cross-repo).** DFM's real enforced cap
      (`apps/dfm/main.py`'s `MAX_UPLOAD_BYTES`) is **50MB** — confirmed via
      code, its own `HOW_IT_WORKS.md`, and full git history (never been
      100MB). The backend mirrors a **100MB** cap in two places (`dfm.py`,
      `upload.py`, both comments claiming it "must match
      `CustomerHomePage.tsx`'s client-side cap," which is also 100MB) —
      those error-message strings were fixed to say the right number this
      session, but that number is wrong relative to the real downstream
      service. Net effect: a 60–100MB file passes frontend + backend
      checks, then gets a confusing 413 from DFM. This is the never-
      finished tail of an earlier "raise DFM's cap 50MB→100MB" task —
      decide the real target (50 or 100) and make it consistent
      end-to-end: `apps/dfm/main.py` (separate repo, commit+push there,
      then bump the submodule pin here), `apps/backend`'s two mirrored
      constants, `DfmCheckPage.tsx`'s two "50MB" text references, and
      `dfmCheckerApi.ts`'s client timeout.

---

## 🔴 HARD — reserved for you

### H1. CuraEngine `speed_print` / `infill_sparse_density` insensitivity (was B0.7)

Exhaustively tested across every settings-scope theory (general/scene,
`-e0` extruder, per-mesh after `-l`, explicit `infill_extruder_nr=0`) — none
made a difference, even though `support_enable` (same `settable_per_mesh`
metadata as `infill_sparse_density`) responds correctly from plain `-e0`
scope. A real version mismatch was found and ruled out as a red herring
(vendored `CuraEngine 5.5.0` vs. Fracktory-5's real `5.9.2` — worth fixing
regardless, but not this bug's cause, since the actual `layer_height`/
`material_bed_temperature` scope bug was found and fixed separately by
reading CuraEngine's own `--help` text on `-g` semantics).

**One untested lead** (2026-07-28): `julia_basic.def.json` bakes
`speed_print` in as a forced `"value"` formula (always recomputed, not a
`"default_value"` fallback) — if CuraEngine resolves a definition's own
`"value"` formula *after* CLI `-s` overrides, that would silently discard
the quality profile's speed override regardless of scope. Concrete next
step: slice the same STL at two different `-s speed_print=` values and
diff the actual per-move `F` values in the output G-code (not just
`printTimeSeconds`) to see whether the CLI value reaches the toolpath at
all. `infill_sparse_density` has no equivalent baked `"value"` in
`julia_basic.def.json`, so this lead may only explain half the bug — check
the other Julia SKU `.def.json` files for the same pattern before assuming
it's the whole answer.

**Why this is reserved, not delegated**: two rounds of CLI-level
experimentation already ran out of runway; the next step is either
CuraEngine source-level debugging or a direct line to the Fracktory team
who get correct infill-sensitive results through the desktop GUI — not
more black-box CLI trial and error. **This blocks trusting B1–B4 below** —
every FDM quote today may not actually reflect the customer's infill/
layer-height/quality selection.

### H2. Reconcile the pricing/schema architecture against the founder's spec

This session built a `ProcessFamily`-enum-based per-process schema
(typed Pydantic cost models, `PROCESS_MODEL_REGISTRY`) and migrated it live
against production data. The founder's `docs/PRICING-ENGINE-SPEC.md`
(pulled 2026-07-30, → `P2-7`/`P2-8`) specifies a materially different
design: `Printer` → `Machine` rename + `processId` FK, a new
`MachineMaterial` join table, `ParameterSet`/`PostProcessingStep`/
`CustomerPricingAgreement`/`EngineConfigAudit`/`MachineMaterialCalibration`
tables, a six-level config resolution chain with mandatory `resolvedFrom`
provenance, `POST /api/pricing/quote` replacing `/pricing/calculate`
(persisted `QuoteLine`, integer-paise money, mandatory `idempotencyKey`,
DFM snapshotting, `confidence`/`gate` workflow), volume-based costing modes
for non-FDM processes, and build-packing/batch quoting for powder-bed
processes. DMLS (in the founder's process list, not in this session's
enum) ships quote-on-request only, never auto-priced.

**Why this is reserved**: it's a full schema + API-contract rework
touching every pricing consumer (customer flow, dashboard quote builder,
admin config pages), decided mid-session to be done "everything, including
the P0 stateful rewrite" — then explicitly paused before any implementation
began so this task-extraction pass could happen first. Needs your call on
sequencing against Phase 2's other tickets before a team member starts
cutting schema migrations against live production data again.

---

## 🟡 MID/LOW — assignable to team (review via PR)

### §A. Finish customer-flow stabilization (`FE + BE pair`, ~1–2 days)

- [ ] A1.3/A1.4 Walk the full journey (drop STL → card → 3D preview → DFM
      panel → material/infill/precision → Calculate → breakdown → cart →
      checkout → order row in DB), log and fix any break with
      console+network+backend-log evidence.
- [ ] A1.6 Verify changing material/precision changes price (re-slice path)
      — **note**: per H1 above, this may currently be broken for infill/
      layer-height specifically; a failure here may just be re-confirming
      H1, not a new bug.
- [ ] A1.7 Screen capture of the working journey, attach to PR.
- [ ] **New (2026-07-31, FE, high-impact).** The toast/notification system
      on auth + checkout is a complete no-op. `useUIStore().addNotification()`
      is called across 9 files to report success *and* failure — login,
      register (customer/internal/admin), checkout, project save, quote
      actions — but nothing anywhere subscribes to `uiStore`'s
      `notifications` array. The actual mounted toast renderers
      (`<Toaster/>`/`<Sonner/>` in `App.tsx`) are driven by a *different*,
      unrelated system (`hooks/use-toast.ts`), which only
      `CustomerHomePage.tsx` uses. Concretely verified: `LoginPage.tsx` has
      no local error state and no inline error render — a failed login
      just stops the spinner with zero user-visible feedback. Same blind
      spot on checkout failure (`CheckoutPage.tsx`, 9 call sites). Fix:
      either wire `uiStore`'s notifications into the mounted toaster, or
      migrate all 9 call sites to `use-toast.ts` (simpler, one working
      system instead of two).
- [ ] **New (2026-07-31, FE, cheap).** Two dead buttons with no click
      handler: `OrderPage.tsx:346-353` ("Download Invoice"/"Email
      Confirmation" on the post-checkout confirmation page) and
      `InternalOrdersList.tsx:147-150` ("Filter" in the dashboard orders
      header, no wired filter state anywhere in the file). Either wire
      them up or remove them — a visible button that does nothing reads as
      broken to whoever clicks it.
- [ ] A3. One-command local dev environment (→ `P0-5`) — `scripts/dev.ps1`
      or compose profile starting backend+dfm locally/slicer via docker
      with a health-matrix printout; stale-port-killer helper;
      `apps/frontend/.env.example` (already exists — confirm still
      accurate); README "Local development" section; verify via fresh-clone
      simulation + `scripts/smoke.py`.

### §B. FDM quoting accuracy remainder (`BE + FE`, needs H1 resolved first for B1/B3 to be meaningful)

*Full technical context: `.claude/skills/slicer-service/SKILL.md`.*

- [ ] B0.5/B0.6 Reconcile vendored data against the real `Fracktory-5`
      source: `julia_basic` has no upstream equivalent (real candidates
      found: `julia_250` for the basic tier, `volterra_300_alf` for the
      heated-chamber/engineering-material tier — decision needed, replace
      outright or keep as placeholder + add real rows); material list has
      3 divergent/missing entries each way (ours: `fracktal_aquatek-bvoh`
      vs. their `fracktal_bvoh`, plus an untracked `fracktal_cpe`; theirs:
      `abs+`/`cf-abs`/`cf-pc`/`cf-petg`/`peek`/`plapluss`/`ultem9085` we
      don't carry).
- [ ] B1. Slice-result cache (`SliceCache` Prisma table, sha256 cache key
      over geometry+config, estimate-vs-measured price badge in FE) — needs
      A1 done.
- [ ] B2. Per-TYPE time split from G-code (modal feedrate integration per
      `;TYPE:` section → `wallTimeS`/`infillTimeS`/`supportTimeS`); includes
      the already-decided `labor_cost` → `post_processing_cost` rename
      (coordinate with every FE consumer of that field name in the same PR).
- [ ] B3. Persist DFM auto-orient recommendation through to the real slice
      (`InlinePartCard.tsx::handleCalculate` currently sends the
      as-uploaded, unrotated file regardless of what auto-orient
      recommends) — needs B1.
- [ ] B4. Real per-variant quality profiles (→ `P2-5`) — `julia_250`/
      `volterra_300_alf` need `base_fracktal_printer`'s 7 global tiers
      vendored (not yet copied in); canonical 3-tier naming already decided
      (`Normal`/`High`/`Ultra`, zero renaming needed — these names already
      exist unchanged across every quality dir checked). Also: the G-code
      `;TYPE:` parser has no `SKIRT` bucket — skirt/brim extrusion silently
      misattributes into whichever of SUPPORT/INFILL/SHELL was active
      before it (a real precision bug for materials with high
      `brim_line_count`, e.g. CF-Nylon) — needs its own state + regression
      test alongside B2.
- [ ] **New, from the slicer-service full read-through (2026-07-27,
      → `P2-4`/`P2-5`)**: `upload.py`'s upload-time preview call sends only
      `printerId`/`infillPercent=20`/`layerHeight=0.2` hardcoded (every
      upload previews as PLA) — low priority since it's preview-only.
      **Higher priority**: `InlinePartCard.tsx`'s calculate-time call (the
      real, pricing-determining slice) never sends `materialKey` despite a
      comment claiming otherwise — print time always uses PLA's cooling
      behavior regardless of selected material; mass still comes out
      correct only because pricing re-masses the density-independent
      volume with the real material's DB density afterward. This is the
      same materialKey-wiring gap confirmed independently on the DFM side
      too (`CLAUDE.md` backlog #22).

### §C. Fit-check, split plan, DFM rules & charges (`BE + FE`, → `P3-6`/`P2-9`)

*Depends on H2's schema decision landing first — `Printer`/`Machine` field
additions below should target whichever schema wins.*

- [ ] C1. Machine-fit analyzer + split plan — additive schema fields
      (`processFamily`/`slicerId`/`bedMarginMm`/`qualityDirName`/
      `heatedChamber`/`maxNozzleTempC` on Printer-or-Machine,
      `slicerMaterialKey` on Material), 6-permutation bbox-fit service
      reusing the same algorithm `apps/dfm`'s `build_volume.py` already has
      (now cross-repo — reimplement rather than import, see
      `.claude/skills/slicer-pricing-architecture/SKILL.md`), split-plan
      ceil-division into segments/seams.
- [ ] C2. Wire `DfmRule` actions + charges into quoting — `dfm_policy.py`'s
      pass/warn/surcharge/consult/block resolution is scaffolding today,
      zero wiring into `/pricing/calculate` (its own docstring says so);
      needs `dfmVerdict`/`fitReport`/`charges[]` on the response, verdict
      banners + split-plan notice in FE, live-editable rule behavior
      verified with no redeploy.

### §D. Calibration & multi-process hardening (`BE + FE + AM`)

- [ ] D1. Actuals capture + quoted-vs-actual report (→ `P3-3`) — `OrderItem`
      actuals fields, internal-role capture endpoint, admin calibration
      report (mean/P90 error per process/material).
- [ ] D2. Tune process parameters with real shop numbers (→ `P4-7`) —
      source sheet from invoices/utilization/measured recoat times, enter
      via the existing Admin → Pricing Engine page, back-test against 2–3
      known past jobs per process. **DMLS note (per founder spec)**: stays
      quote-on-request only until this calibration lands, never auto-priced.
- [ ] D3. Per-process DFM rules for SLA/DLP/SLS/MJF/PolyJet (→ `P4-2`,
      `CLAUDE.md` backlog #8/#23) — min-wall/trapped-volume/powder-escape/
      clearance checks, thresholds via the already-ready `DfmRule` table.

### §E. Hygiene, CI, deployment (`OPS`, parallel, low-risk)

- [ ] E1.3 Rebase/align the `backend` branch on the `EngineSetting`-over-
      `pricing_configurations` decision — **check with its author whether
      this is still relevant given H2's pending schema rework**, may be
      moot if that branch gets superseded first.
- [ ] E2.3/E2.4 (→ `P0-2`) `prisma validate` on schema-change PRs; branch
      protection blocking merge on red CI.
- [ ] E3.1–E3.5 Railway env hardening (fresh `JWT_SECRET_KEY`, scoped CORS
      origins, `SLICER_SERVICE_URL`/`DFM_SERVICE_URL`), first real staging
      deploy + `seed_config.py` run + `scripts/smoke.py` against staging,
      **rotate the Supabase service_role key** (it transited a chat
      earlier — do this regardless of anything else here), confirm the
      slicer image's `materials.py` fix survived into the built image.
- [ ] E4. Frontend test foundation (→ `P1-8`) — Vitest + RTL setup,
      ≥10 tests on the money path (pricing adapter, `addToCart` skip-unpriced
      regression, `InlinePartCard` real-endpoint calls), wire into CI.
- [ ] E5.3 Implement the DFM-failure UX decision once made — fields
      (`dfmError`/`analysisError`) already reach the FE, just need the
      actual gate/banner/hand-off behavior built. **E5.1/E5.2 (the decision
      itself + where to record it)**: `docs/PRICING-ENGINE-V2-PROPOSAL.md`
      §B10.1 is still the live open question (not re-decided by the
      founder's new docs) — needs a PM call: auto-quote-with-charges vs.
      always-consult for the DFM-failure/oversize case.
- [ ] E6. `apps/slicer-service` repo hygiene — delete stray tracked debug
      files (`env_files.txt`/`usr_files.txt`, empty `requirements.txt`,
      unreferenced `tiny.stl`), delete 7 unreachable-by-construction loose
      `.inst.cfg` files sitting outside any machine subdirectory.
- [ ] **New, from the docs-consistency audit (2026-07-31)**: real per-
      material/per-nozzle-size quality profiles exist under
      `apps/slicer-service/profiles/quality/` but are never read (only the
      generic global quality file applies); a material XML's `<machine>`
      override block is parsed out of scope. Low priority, documented in
      `.claude/skills/slicer-service/SKILL.md`.
- [ ] **New (2026-07-31, BE, small).** `PrecisionCreate`/`PrecisionUpdate`
      (`precision.py:37-42`) accept a `description` field that doesn't
      exist on the `PrecisionOption` schema — an admin-submitted
      description is silently accepted then silently dropped, never
      persisted or returned. `infill.py`'s equivalent field does persist
      correctly — same fix pattern.
- [ ] **New (2026-07-31, OPS, small).** `apps/slicer-service` has no
      `.env.example` at all (`materials.py` reads `PROFILES_DIR` from the
      environment with nothing documenting it, unlike `apps/dfm`'s own
      `.env.example`); `docker-compose.yml`'s `slicer-service` block passes
      no environment at all. Also: wildcard CORS
      (`allow_origins=["*"]`/methods/headers) in `main.py:15-20` with a
      literal `# Adjust in production` TODO still in place — not
      env-configurable, unlike `apps/backend`'s `CORS_ALLOWED_ORIGINS`.
      Low severity (not a public surface today) but a real unresolved TODO.
- [ ] **New (2026-07-31, BE, small).** Silent, unlogged exception
      swallowing in `slicer.py:88-111` — the `try/except Exception: pass`
      around loading `machine_extruder_trains`/nozzle-size extraction means
      a malformed printer `.def.json` silently skips extruder-definition
      loading with zero log output, unlike `main.py`'s analogous path
      (`logger.exception(...)`). A silently-wrong nozzle size affects line
      width/flow with no trace in logs — add logging at minimum.
- [ ] **New (2026-07-31, FE, cleanup — do not blindly delete).** A dead
      component subtree beyond the 4 already-known dead files:
      `PartCard.tsx`/`ThreeModelViewer.tsx`/`STLModel.tsx`/
      `UnitsSelect.tsx`, reachable only via the already-dead
      `PartConfigDrawer.tsx` and a barrel (`components/parts/index.ts`)
      with zero real importers. **Caveat**: `docs/START-HERE.md` names
      `UnitsSelect` specifically as existing "only in dead components,"
      implying it's a head start for units handling (a P1 launch-blocker
      per `ROADMAP.md`) rather than pure noise — don't delete it without
      checking whether P1's units work plans to revive it. The other three
      + `lib/printabilityTests.ts` (unreachable, contains a moot
      `TODO: implement minimum wall thickness check`) are safer deletion
      candidates on their own. (Already deleted this pass, confirmed truly
      dead with no future-value caveat: `NavLink.tsx`, `SaveProjectDialog.tsx`,
      `lib/pricingEngine.ts`, `hooks/usePriceCalculator.ts` — the latter two
      were live parametric-pricing landmines directly against the project's
      "never parametric" rule.)
- [ ] **New (2026-07-31, FE, small).** `items: any[]` on real order data in
      `InternalOrdersList.tsx:31` and `InternalDashboard.tsx:39` (further
      `any`-cast per-item in `.map()`/`.reduce()` callbacks) — a properly
      typed `OrderItem` interface already exists in
      `InternalOrderDetail.tsx`, just needs reusing.

### §F. DFM Checker remainder (`AM`, low priority — needs real usage data first)

- [ ] F3.4 Seed real per-material DFM thresholds — deliberately still open,
      needs shop calibration input, not fabricated values.
- [ ] F4.2 Promote specific DFM engine checks into the live `DfmRule`
      pipeline — deliberately deferred until compared against enough real
      orders to trust; not a build task yet, a "when we have the data"
      trigger.

---

## Suggested schedule

| Week | Tasks |
|---|---|
| 1 | 🚨 CRIT-1–4 (same day if possible — live PII/write exposure) · §A (finish stabilization + toast fix) · H1 kickoff (you) · H2 sequencing decision (you) |
| 2 | §B (blocked on H1 resolution for B1/B3's value) · §E hygiene/CI/deploy (parallel, no dependency) |
| 3 | §C (blocked on H2 schema decision) · §D1 (independent) · §E4 |
| 4 | §D2/D3 (measurement-bound) · §F (opportunistic) · buffer |

## Dependency map

```
CRIT-1–4 ──► independent, no blockers, do first
H1 (you) ──► B1 ──► B3          H2 (you) ──► C1 ──► C2
A1 finish ──► everything FE-visible
E1.3 ──► check against H2 first  E2 ──► protects all merges
D2 needs real shop numbers (measurement-bound, not code-bound) · D1 independent
```
