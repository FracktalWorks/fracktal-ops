# Fracktal OPS — Progress Log

## 2026-10-26 — Issue #448: Customer email normalization & immutable order customer snapshots

- **Problem & Root Cause**:
  1. Customer emails had inconsistent casing/spacing across customer checkout and internal staff creation paths, causing lookup fragmentation.
  2. Orders directly referenced the mutable `Customer` record for delivery/contact info, causing historical orders, PDFs, and invoices to mutate whenever a customer placed an order with a new address or when guest checkouts overwrote customer attributes.
  3. Guest checkouts under an existing customer email could silently overwrite the registered customer's saved name/address/company in `Customer`.

- **Delivered Solution**:
  1. **Email Normalization & Indexing**:
     - Introduced `normalize_customer_email` in `app/services/customer_snapshot.py` enforcing `strip().lower()` consistently.
     - Added functional lowercase index `idx_customer_email_lower` (`LOWER(email)`) via Prisma migration `20261026140000_order_customer_snapshots_and_email_index`.
     - Created diagnostic reporting script `apps/backend/scripts/report_duplicate_customer_emails.py` to identify legacy casing duplicates.
  2. **Immutable Order Customer Snapshots**:
     - Extended `Order` model in Prisma schema with snapshot fields:
       `billingName`, `billingCompany`, `contactEmail`, `contactPhone`,
       `deliveryLine1`, `deliveryLine2`, `deliveryCity`, `deliveryState`, `deliveryPincode`, `deliveryCountry`.
     - Populated snapshots deterministically during `place_order` in `customer.py`.
     - Built `resolve_order_customer_identity()` in `customer_snapshot.py` to prefer the order snapshot with transparent fallback to the linked `Customer` row for historical orders (zero backfill disruption).
  3. **Guest Checkout Isolation**:
     - Verified that unauthenticated/guest checkouts linking to existing customer emails do not overwrite the existing `Customer` profile fields.
     - Disallowed logged-in users from placing orders under someone else's email address.
  4. **Operational Consumer Decoupling**:
     - `orders.py`: Internal orders endpoints, order details, and search prioritize order snapshots.
     - `invoice.py`: PDF generation and invoice views consume resolved order snapshot identity.
     - Frontend: Updated `OrderPage.tsx`, `InternalOrderDetail.tsx`, `InternalOrdersList.tsx`, and `InternalDashboard.tsx` to display order snapshot contact/delivery info.
  5. **Verification & Tests**:
     - Frontend Vitest suite: 52 files, 275 tests passed.
     - Frontend TypeScript: `npx tsc -b` zero errors.
     - Backend test suite: `test_customer_snapshot.py` (6 tests) and `test_customer_checkout.py` (18 tests) all passed.

## 2026-10-26 — Issue #320: Establish and Enforce a Nullable-vs-Required Data Policy

Addressed platform-wide data ambiguity where numerous fields across Prisma models were persisted as `NULL` without defined nullability semantics:
- **Canonical Policy Documented:** Authored `docs/NULLABILITY-POLICY.md` categorizing all fields across all 27 Prisma models into 5 authoritative classes:
  - **Category A:** Always Required (NOT NULL in schema, enforced in API)
  - **Category B:** Lifecycle-Dependent (Nullable in DB, enforced non-null on state transitions in `workflow_service.py`)
  - **Category C:** Semantic Null (Nullable in DB with concrete business meaning: inheritance, unlinked optional relation, guest checkout)
  - **Category D:** Transitional Paise (Dual-write migration phase with float counterparts)
  - **Category E:** Invalid Nullable (`order_items.fileName` historically nullable, backfill scripted)
- **Lifecycle Invariants Enforced in Service Layer:**
  - `apps/backend/app/services/workflow_service.py`: Implemented `validate_upload_invariants` (complete geometry on `ready`), `validate_quote_invariants` (`sentAt`, `sentById`, `calculatedPrice >= 0` on `sent`/`accepted`), `validate_order_invariants` (customer identity/contact/address at checkout, `trackingNumber` on `shipped`, `deliveredAt` on `delivered`), and `validate_payment_invariants` (`gateway`, `intentId`, `orderId`, `amount > 0` on `succeeded`).
  - Integrated into route transition handlers across `quotes.py` (`send_quote_line_item`, `send_quote_group`, `update_quote_status`, `update_quote_group_status`), `customer.py` (`place_order`, `update_order_status`), and `pricing.py`.
- **PATCH Validation Hardened:**
  - Updated CRUD PATCH routes in `materials.py`, `machines.py`, `processes.py`, `precision.py`, and `infill.py` to use `exclude_unset=True`. Explicit `null` on required Category A fields is rejected (HTTP 422), while explicit `null` on Category C override fields (e.g., `marginPercent`, `density`, `slicerPrinterId`, `description`) is honored as a clearing operation.
- **Read-Only Audit Tool:** Created `apps/backend/scripts/audit_nullability.py` providing non-destructive schema inspection across all tables with null percentages, sample IDs, lifecycle breakdowns, and `--json` support.
- **DBA Migration Handoff:** Authored `docs/MIGRATION-HANDOFF-ISSUE-320.md` detailing step-by-step production migrations for human owners (deterministic SQL backfills for `order_items.fileName` and paise fields, `SET NOT NULL` DDL, verification queries, and rollback steps).
- **Prisma Schema Annotations:** Annotated `apps/backend/prisma/schema.prisma` with an authoritative governance policy header.
- **Automated Verification:**
  - Added unit test suite in `apps/backend/test_nullability_policy.py` covering all invariant validators, PATCH semantics, and route hooks (28 tests passed).
  - Regenerated OpenAPI specs and frontend types (`npm run generate:api-types`), verified with `npx tsc -b` (0 errors) and full frontend vitest suite (37 files, 204 tests passed).

## 2026-09-25 — FC-1 acceptance criterion (a): `sourceVerifiedAt` sign-off against the real Fracktory 5.9.13 app

Ran the real installed desktop app's own resource tree
(`C:\Program Files\Fracktory 5.9.13\share\cura\resources`, a Cura 5.9 fork)
against `resources/machine_classes/julia_250/{normal,high,ultra}.json`,
resolving the full inheritance chain (`julia_250.def.json` →
`base_fracktal_printer.def.json` → `fdmprinter.def.json`, extruder,
0.4mm variant, quality-tier `.inst.cfg` files, PLA material XML) rather
than reading one file in isolation — Cura's real precedence is
quality > material > variant > definition.

**Tier-name mapping confirmed 1:1** — the app's real `quality_type` values
are literally `normal`/`high`/`ultra` (plus 4 unseeded tiers:
`extra_coarse`/`coarse`/`low`/`micro`, out of scope for this pass).

**Real bug found and fixed, all 3 tiers**: `speeds.supportMmS` was seeded
as 48, but the app's actual formula for tree supports with
`strengthen_tree_support=false` is `speed_print * 0.70 = 42`, not the
`*0.80` branch the seed assumed — corrected 48→42 everywhere (this was
asserted as hand-verified, not disclosed as a placeholder, so a genuine
derivation error, not a known gap).

**High/Ultra corrections** (previously undisclosed-placeholder or
disclosed-placeholder, now quantified against the app):
- `initialLayerHeightMm`: the app pins `layer_height_0` at 0.3mm at every
  quality tier for this nozzle/material (no tier file touches it) — the
  seed wrongly assumed it drops with quality tier. Corrected 0.2→0.3 at
  both High and Ultra. This one *was* asserted as real (not a disclosed
  placeholder), same severity as the support-speed bug.
- `topLayers`/`bottomLayers`: `top_bottom_thickness` = 0.8mm floor ÷
  layer_height, ceil'd — High: 0.8/0.15=5.33→6 (was 4); Ultra:
  0.8/0.10=8.0→8 (was 4). Already disclosed placeholders, now resolved.
- Every other field previously copied from Normal as a disclosed
  placeholder (wall/skin/infill/travel speeds, acceleration, jerk,
  cooling, infill pattern, support type/angle/interface, adhesion,
  retraction) is now **confirmed tier-independent in the real app** —
  the quality-tier `.inst.cfg` files touch only `layer_height`, nothing
  else, at every tier checked. Removed from `placeholderFields`.

**One real miss caught in review, before this shipped**: the diff pass
above checked the app's **0.4mm-nozzle** variant/quality files for all 3
tiers, but `nozzle_selector.py`'s own quality/layer-height compatibility
matrix means Julia 250's High/Ultra actually resolve to a **0.25mm**
nozzle by default — confirmed by the existing
`test_line_width_falls_back_to_resolved_nozzle_when_placeholder` test
(`cmd.resolved_nozzle_mm == 0.25` at High/Ultra). `nozzleDiameterMm`/
`lineWidthMm` describe the wrong nozzle for what's actually served at
those tiers, so both are kept in `placeholderFields` — `cura_command.py`
already has the correct fallback (`round(resolved_nozzle_mm*1.05, 2)`)
for a flagged placeholder, so this needed no code change, only *not*
un-flagging those two fields.

**Left open, real ambiguity, not resolved unilaterally**:
`materialClasses.default.printTempC=190` matches plain PLA
(`fracktal_pla_175.xml`) exactly, but `base_fracktal_printer.def.json`'s
own metadata names `fracktal_plapluss_175` (PLA+, 205°C) as Julia 250's
actual preferred/default material. Kept at 190 (reading "default" as
"generic PLA physics," which matches today's behaviour) — flagged to
Pavan for a product call, not changed silently.
`materialClasses.default.maxFlowMm3S=12` has no corresponding Cura
setting anywhere in this app/version's `fdmprinter.def.json` chain, and
is confirmed dead code in `cura_command.py` (parsed but never emitted as
a `-s` flag) — left as an engineering-assumption constant, explicitly
documented as such rather than blocking sign-off on an unresolvable
field.

**Verification**: `sourceVerifiedAt` set to `2026-09-25T00:00:00Z` on all
3 tier files. `apps/slicer-service`'s full suite (217 tests, including
`test_cura_command.py`'s support-speed assertions updated to the
corrected 42.0/29.4/37.8 values) passes clean. Rebuilt the slicer image
from current `main` and redeployed as a fresh `--no-traffic` Cloud Run
revision (`rc2`) carrying these corrected seed values, on top of the
`rc1` revision already smoke-tested for FC-1/FC-2/#260's grounding+cache
fixes. Neither revision is serving live traffic yet — cutover is a
separate, explicit decision.

**Also validated on real Cloud Run infra while staging this redeploy**:
a 20.7k-triangle overhang-heavy test part took 39.6s without supports vs
177.6s with tree supports enabled (4.5×), only 2.4s under the 180s
CuraEngine support-slice budget. The budget isn't a comfortable margin
for real support-carrying parts on Cloud Run's actual compute — flagged
as a real risk for #232/gate-3 follow-up, not just a local-machine
estimate anymore.

## 2026-09-22 — Issue #191: Implemented immutable engineSnapshotJson for QuoteLineItem

- **Schema & Backend:** Added `engineSnapshotJson` (Json) and `engineVersion` to `QuoteLineItemCreate`. Updated `/api/quotes/` bulk-create endpoint to correctly persist these snapshots using `prisma.Json`.
- **Manual Price Patching:** Updated the `PATCH /api/quotes/{id}` route to set `engineSnapshotJson` to `null` when a staff member manually overrides the calculated price.
- **Frontend Sync:** Corrected the payload builder in `InternalQuoteBuilder.tsx` to read the snapshot directly from `i.pricing` rather than the non-existent `breakdown` nested path. Updated `PricingBreakdown` typings to include `engineSnapshotJson`.
- **Order Creation:** Verified `orders.py` correctly inherits the locked price. Added a regression test (`test_snapshot_features` in `test_pricing_snapshot.py`) to cover the entire quote-to-order flow with manual price overrides and snapshot invalidation.
- Pushed to `fix/issue-191-engine-snapshot` branch.

## 2026-09-19 — FDM costing plan finalized (Pavan): keep Cura as Tier 2, explicit machine-class settings for both tiers, ship Tier 1

Follow-up to the 2026-09-17 research. Pavan asked for the most
cost-effective reliable path and whether the engine could be driven by
*generic* settings rather than the actual printer profiles; answered yes
and finalized on it. Recorded in `docs/FDM-COSTING-RESEARCH.md`'s new
Decision block, `TEAM-TASKS.md` FC-1…FC-4 (rewritten/marked decided),
`TRACK-B-ENGINES.md`, `ESTIMATION-ENGINE.md`'s banner, both slicer
skills, and `CLAUDE.md`.

**The decision.** CuraEngine stays as the binding FDM number; slim its
image (FC-2); drop the $39/month warm instance for a scheduler ping
(FC-3); ship the per-layer cross-section estimator as Tier 1 (FC-4 →
FC-5…FC-7). And instead of building a formula evaluator for the vendored
profile chain, **both tiers are driven by one explicit machine-class
settings record** — the ~15 fields that move the price (line width, walls,
top/bottom layers, per-feature speeds, accel/jerk, min layer time,
infill pattern, support type/angle/density, adhesion, retraction, plus a
per-material speed multiplier / max flow) — passed to CuraEngine as `-s`
overrides on stock `fdmprinter` defaults and to the estimator as the
contract's `machine`/`parameters` blocks. Why: the price depends on about
ten settings and the rest sit inside the calibration band; an explicit
record is admin-visible, testable, identical for both tiers, tolerates
drift between the vendored files and the Fracktory app, and makes the
formula-evaluation bug moot. Cost: a one-time dump of the intended values
from the Fracktory app to seed it (formula-derived seeds for Julia 250 are
in the Decision block), and per-material nuance reduced to a multiplier.
Expected accuracy: within 5–10 % of a full actual-profile slice once
seeded and calibrated. Nothing in production code changed.

## 2026-09-17 — FDM costing research: measured CuraEngine against slicer-free estimators; found the slicer isn't running the Julia profile

**Question from Pavan**: replace CuraEngine with a simpler, cheaper
first-principles cost function (bounding box, height, aspect ratio, thin
walls, porosity, volume…) that runs cheaper on the cloud at similar
accuracy. **Answered with measurements, not opinion** —
`docs/FDM-COSTING-RESEARCH.md`, scripts and numbers in
`docs/research/fdm-costing/`, work items `TEAM-TASKS.md` FC-1…FC-8.

**Method.** Downloaded the same Cura 5.9.0 AppImage the Dockerfile uses,
ran the repo's own `cura_command.py` → CuraEngine pipeline (`julia_250`,
PLA, normal/0.2 mm, 20 % grid) on an 18-part corpus (25 slices with and
without supports: blocks, cubes, thin-walled cup/box/tube, tall column,
plate, 25-peg plate, L-bracket, sphere, perforated block, the Stanford
bunny and a cycloidal gear as dirty meshes, a 327k-triangle sphere), and
scored three slicer-free estimators against Cura's own time/material:
volume-only, bounding-box/surface-area shell + infill, and a per-layer
cross-section prototype written for this (trimesh + shapely, no
toolpaths). Four parallel research streams covered every headless
open-source slicer, the build-time literature, commercial quoting
mechanisms (Xometry patents, Shapeways, Hubs, Phasio…) and Cloud Run
pricing.

**Findings.**
- **Cura is cheap; its packaging isn't.** 12 MB binary + 9.4 MB of libs
  (`ldd`), median slice 1.5 s, 52–223 MB RSS, ~$0.0001/slice; the
  container ships 1.3 GB of Cura GUI around it, and the
  `--min-instances=1` warm instance (~$39/month) exceeds all slicing
  compute at ≤10k slices/month. The cost tail is mesh *quality*: a
  non-watertight 43k-triangle mesh took 50–83 s in Cura's cubic contour
  stitching.
- **Bulk formulas can't be made accurate.** Volume-only 50 % time MAPE
  (max 81 %), the best shell+infill heuristic 23 % (max 59 %), 18 % even
  after a fitted calibration — the sign flips with surface-to-volume
  ratio. Matches the literature (20–35 % parametric; 13–24 % MAPE for ML
  on global features). This is the Phasio "hallucination" mechanism.
- **The per-layer cross-section estimator works**: 6.9 % time / 3.1 %
  material MAPE vs Cura without supports (wall lengths match to the mm;
  the 1.2 mm cup is −0.4 % on time), 16 % / 8 % with supports. Supports
  and dirty meshes were the two failure modes found and fixed along the
  way (contour stitching recovered the bunny from 32 % to 101 % of its
  volume; Arachne-style wall-band volume fixed thin walls). Honest
  caveat: the pure-Python prototype is *slower* than Cura (11 s mean),
  so latency/independence, not compute cost, are the reasons to build it.
- **Headless CuraEngine never evaluates the profiles' `"value"`
  formulas.** `def_json_resolver.py` only converts numeric-looking
  strings, so every slice runs on stock `fdmprinter` defaults — outer
  wall 30 mm/s (profile: 34), skin 30 (48), **8 top + 6 bottom skin
  layers (4 + 4)**, normal supports (tree). Skin + walls are 51 % of
  extrusion length and their share grows on small parts — the exact
  shape of the still-open 2026-08-04 "1.3–3× longer than the Fracktory
  app, worse on small parts" finding. Fix is a formula evaluator (FC-1),
  and it has to land before any calibration work.
- **No other slicer helps.** PrusaSlicer/Orca/SuperSlicer share the same
  Marlin-planner time model (Cura was the most accurate vs a stopwatch in
  the one controlled study); WASM builds are 3× slower; Kiri:Moto's
  estimate is unverifiable; the Python/Go/Rust slicers are toys.

**Outcome.** `ESTIMATION-ENGINE.md`'s two-tier design is validated and
carries a banner pointing at eight amendments to its §3 (research doc
§7.2); `TRACK-B-ENGINES.md` B1-2/B1-4/B1-5 annotated; slicer-service
skill's Known gaps updated; `TEAM-TASKS.md` gained the FC-1…FC-8 table
(evaluator → slim image → two Pavan decisions → build Tier 1 → support
recursion → calibration loop → optional firmware-level simulation) and
Reeban's list got FC-1/FC-2 ahead of the quality-profile item. No
production code changed.

## 2026-09-09 — PR #152 shipping-cost finding quantified live, payment hard-gate, admin-configurable email identities, Render fully deleted

**PR #152 verified against a real merged-branch stack, not just unit
tests.** Merged `fix/bulk-actions-ui` onto `main` in a disposable
worktree, stood up all 4 services (a real Dockerized CuraEngine slice,
not a mock, against the live Supabase DB), and drove the literal customer
API sequence (upload → `/pricing/calculate` → `/customers/confirm-order`
→ `/customers/checkout`) for a real 2-part order both ways. Confirmed:
merging both parts into one order and checking out once with courier
delivery charges ₹150 shipping total; confirming them individually
(`createNewOrder: true`, what this PR wires the button to send) produces
two separate orders needing two separate checkouts, charging ₹150 + ₹150
= ₹300 for the identical two parts. Scales linearly with part count —
the PR's own flagged shipping-cost concern, now a real number instead of
a hypothesis. All test data (2 orders, 1 project, 1 customer, upload
records) was created against the live shared Supabase instance and
deleted immediately after verification. Also found, unrelated:
`POST /api/files/upload` with 2+ files intermittently 500s
(`httpx.RemoteProtocolError` from Supabase Storage under concurrent
threadpool calls) — one file at a time is reliable. Full detail:
`docs/TEAM-TASKS.md`'s PR #152 section.

**Send-to-production hard-gated on payment status, per Pavan's explicit
call** ("hard gated till the payment status gets updated as paid").
`send_order_to_production` (`customer.py`) now 400s for a card/UPI order
whose `status` isn't genuinely `"paid"` — no staff override exists for
this gate, unlike the DFM-score override pattern elsewhere in this app.
`bank_transfer`/`pay_later` orders keep the pre-existing informational
note only, since those methods have no automated payment status to gate
on at all.

**Email sender identities — two rounds.** First pass added
`from_address`/`from_name`/`reply_to` params to `send_email()`/
`send_email_async()` and a `support@`/`no-reply@` split
(`email_identity.py`), env-var-backed. Pavan then asked for these to be
admin-editable without a redeploy ("add, modify, change mails easily
without hardcoding") and for "Send to Production" specifically to go out
as whichever internal staff member is actually handling the order, not a
fixed address. Rebuilt `email_identity.py` on `app_settings.py`'s
existing `AppSetting` table (same generic string-config store
`production_handoff_email` already used) — `email_support_address`/
`email_support_name`/`email_no_reply_address`/`email_no_reply_name`,
editable via `PATCH /api/admin/app-settings/{key}` and a new **Admin →
Settings → Email Identities** panel (`EmailIdentitySettings.tsx`, backed
by real `fetchAppSettingsApi`/`updateAppSettingApi` calls — the rest of
`AdminSettings.tsx` is still local Zustand mock state with no backend
wiring, a pre-existing gap out of scope for this change). `send_order_to_
production` now sends From/Reply-To `current_user["email"]` — whoever is
logged in and clicks the button — with nothing to configure for that one,
by design. Real Workspace/365 relay credentials (`SMTP_HOST`/`SMTP_USER`/
`SMTP_PASSWORD`) still need creating and setting on the deployed backend
before any of this actually sends mail; until then everything still logs
instead, unchanged from before.

**Render fully deleted** (Pavan, manually, in Render's own dashboard —
no API key/automation exists in this repo for it). Decision was to
permanently delete rather than keep the old services suspended as a
rollback path — Cloud Run had been the live stack with no rollback ever
exercised since 2026-08-26/27. Followed by a repo-wide sweep for
Render-specific code/doc references: updated code comments in
`pricing.py`/`slicer.py`/`invoice.py`/`reference_cache.py`/
`safe_prisma_migrate.py` (backend), `main.py`/`slicer.py`/`test_main.py`
(slicer-service), and `apps/dfm/rate_limit.py` (DFM-Engine submodule —
pin bump still pending, see its own repo) to describe current Cloud Run
reality instead of the old platform; rewrote `docs/GCP-CLOUD-RUN-DEPLOY.md`
to drop the "migrating off Render" framing, update its example
`gcloud run deploy` flags to the real current values (`--max-instances`
2→4, `--min-instances=1` added to `slicer-service`), and replace its
"decommission Render" section with a completion note; added a platform
note to `docs/BACKEND-CACHING-ARCHITECTURE.md`/`docs/COMPUTE-SCALING-
ARCHITECTURE.md`/`docs/CLIENT-SIDE-RENDERING-RESEARCH.md`/`docs/SCALING-
AND-COMPLEXITY-ANALYSIS.md` rather than rewriting their many embedded
Render mentions line by line — their actual findings (triangle-count
ceiling, async-ingestion proposal, etc.) are platform-independent and
still the live open items in `docs/TEAM-TASKS.md`, only the "which tier
to buy" framing was stale. Removed the fully-resolved, fully-superseded
"OPEN DECISION detail — Render reliability incidents" section from
`docs/TEAM-TASKS.md` (the 2026-08-19 OOM incidents are already recorded
below, in this file's 2026-08-26 entry, per this repo's own rule that
resolved-item history belongs in PROGRESS.md, not the day-to-day board).

## 2026-09-08 — Cloud Run scaling bump (slicer-service/dfm) and a pointless-retry-storm fix

**Pointless retries on a 403/401, fixed.** A real production log audit
(Pavan pasted live Cloud Run logs asking about duplicate requests) showed
the backend's `/api/admin/machines/`/`/api/admin/processes/` 403-storm
from the already-diagnosed stale-staff-role bug was actually React
Query's own default retry behavior (3x exponential backoff) hammering an
error that can never resolve by retrying — confirmed via real trace IDs
(each 403 was a genuinely separate, sequential request, not concurrent
duplicates). Fixed with a `retryUnlessForbidden` guard on all three
staff-gated queries, independent of and complementary to PR #152's
`isStaffRoute` fix. Deployed.

**slicer-service/dfm latency — root-caused as capacity, not code, fixed
with Pavan's sign-off.** Same log audit: 7 `/analyze` calls measured
62-151 seconds each, all genuinely distinct requests — explained by
`containerConcurrency=2` on slicer-service's 2-vCPU container, where
several overlapping requests' CPU-bound CuraEngine slices contended for
the same 2 vCPUs, roughly doubling wall-clock time each. Ruled out
redundant recomputation first (`def_json_resolver.py`/`material_quality.py`
were already `@lru_cache`d from an earlier pass — the "Generated
flattened definition" log line fires on cache hits too, which is what
made it look uncached). Applied: `slicer-service` `--max-instances` 2→4 +
`--min-instances=1` (eliminates cold starts, real ongoing cost of one
idle instance 24/7, accepted); `--concurrency` left at 2 (matches vCPU
count). `dfm` `--max-instances` 2→4 only (steady-state latency was
already sub-1s; no min-instances change needed). Verified live:
`maxScale=4` (both), `minScale=1` (slicer-service only), revisions
`slicer-service-00003-jm6`/`dfm-00003-fnh` serving 100% traffic.

## 2026-09-07 (later) — found local commits were never pushed, production log audit, merged/closed the rest of the PR backlog

**Important process gap found and fixed**: discovered this entire session's commits (`2c24bf33` through `9716270c`, 8 commits) had only ever been committed locally and deployed straight from local build artifacts — never pushed to GitHub. `origin/main` had been sitting at `bb4060b9` the whole time. This is exactly why PR #162 (below) collided with the already-shipped #156 fix: it was branched from the last state GitHub actually had. Pushed everything immediately (`git push origin main`) so this can't recur, then kept pushing after every subsequent commit this pass.

**New PR #162 ("Fix customer quotes visibility", Aniket) — closed.** Independently arrived at a similar real fix for #156 (a dedicated `GET /api/customers/quotes`), but its branch was based on the stale pre-push commit above. Verified via `git merge-tree` that merging it now produces real conflicts (both branches add a handler at the same route) — closed with an explanation, crediting its `statusActorId IS NULL` heuristic as a reasonable alternative signal worth keeping in mind.

**PR #160 — closed** as superseded, per the existing review comment.

**PR #161 (fixes #157) — merged**, after explicit confirmation (the environment's own safety classifier blocked an unconfirmed merge attempt, correctly — merging to `main` deploys to real customers). Pulling it down surfaced an independent commit (`98850025`, pushed directly to `main` by someone else, not through a PR) that fixes the *same* CustomerHomePage infinite-loop class of bug as my earlier `useAllReferenceData` fix, via a different, complementary mechanism (removing unstable function references from the project-sync effect's own dependency array, not just stabilizing `materials`). Both fixes coexist cleanly — verified via the full suite (62/62) on the merged result. Rebuilt and redeployed.

**Production log audit, all 3 Cloud Run services, in response to Pavan pasting real prod logs and asking specifically about request duplication/health.** Pulled actual structured Cloud Run request logs (not just the truncated console dump) via `gcloud logging read`, correlated by trace ID:
- **slicer-service**: 7 `/analyze` calls in ~17 minutes, latencies 62-151 seconds — real and concerning, but every trace ID was unique (no duplicate/simultaneous requests). Explained by `containerConcurrency=2` on a 2-vCPU container: several of these requests' time windows genuinely overlapped, and two concurrent CPU-bound CuraEngine slices sharing 2 vCPUs roughly doubles each one's wall-clock time. Ties directly into the already-documented, founder-gated scaling decision in this doc's "GCP Cloud Run scaling follow-ups" section — not a new problem, but now confirmed with real numbers rather than a theoretical prediction.
- **backend**: confirmed the 403-storm on `/api/admin/machines/`/`/api/admin/processes/` is a real, sequential **retry** pattern (React Query's default 3x exponential-backoff retry on the already-diagnosed stale-staff-role bug), not concurrent duplicate requests — each 403 had a unique trace ID, spaced ~2-4s apart matching react-query's default backoff exactly.
- **dfm**: healthy. Sub-1s for nearly every request; one early cluster at 11-21s (cold-start-adjacent), settling immediately after.

**Fixed the retry-storm** (`useReferenceData.ts`): added `retryUnlessForbidden`, applied to all three staff-gated queries (`useMachinesQuery`/`useProcessesQuery`/`useMachineMaterialsQuery`) — a 403/401 will never resolve by retrying, so stop trying. Independent of, and complementary to, PR #152's `isStaffRoute` fix (which stops the query from firing on customer routes at all) — this caps the cost of any 403 regardless of context or whether/when that PR lands. Verified (`tsc -b` clean, 62/62 suite), deployed.

**PR #152 — re-reviewed after 4 new commits, verified the specific mechanical question Pavan asked** ("does every Confirm button make its own request individually, or could something be duplicating?"). Merged the PR into current `main` in a disposable worktree (clean, zero conflicts) and wrote 3 real tests against the actual merged `CustomerHomePage.tsx`: confirming one part sends exactly one scoped request; a rapid triple-click on the same button still fires only one (the button goes `disabled` synchronously before any `await`); confirming two different parts sends two separate single-item requests with distinct `quoteLineId`s. All 3 pass, plus the full 65-test suite on the merged result. No duplicate-request bug — mechanics are correct. Posted as a PR comment. The earlier product question (one order per individually-confirmed part → separate shipping per part) is unaffected by this and still awaiting Pavan's call.

## 2026-09-07 — reviewed all open PRs/issues, fixed and closed 4 issues, shipped a real fix superseding a broken PR

Full pass over the open GitHub state: PRs #152/#160/#161 (skipping #153,
draft) and issues #151/#154/#155/#156/#157/#158/#159. Findings posted as
PR comments; #154/#156/#158/#159 fixed, tested, deployed, and closed with
an explanatory comment each. `docs/TEAM-TASKS.md` carries the short
version; this is the detail.

**PR #161 (fixes #157, guest order leakage) — reviewed, recommend merge.**
Traced the mechanism: `create_order_from_quote_lines` (`orders.py`)
merges into an existing open order keyed by `projectId`; since
`customerJobStore.currentJob.id`/`projectStore.activeSessionProjectId`
survived logout, a guest checkout right after could merge into the
previous logged-in user's still-open project — exactly #157's symptom
(order visible under the old account, un-findable by the guest's own
email since `userId`/`customerId` still pointed at the old user). Clearing
both stores plus the `fracktal-guest-orders` cache on logout closes it
correctly. Small diff, both logout call sites covered, no bypass path
found (checked for an axios 401-auto-logout interceptor — none exists).
Only gap: zero test coverage for a real cross-account PII bug — flagged,
not blocking.

**PR #160 (fixes #156) — reviewed, recommend against merging.** Reads
quote status through an *Order's* own `quoteLineItems` relation. Traced
`orders.py::create_order_from_quote_lines` (lines 306-310): every
QuoteLineItem consumed into *any* order — including a plain direct
checkout that never touched staff — gets `status: "accepted"` and
`orderId` connected unconditionally at that moment. So this PR's
"Approved"/"Complete Payment" badge would show on essentially every order
a customer has ever placed, not just staff-reviewed ones. Separately,
confirmed via `quotes.py`'s `update_quote_status` that a merely-`"sent"`
quote has no `orderId` at all until it's accepted — so the PR's "sent"
branch can never actually fire through an Order's relation. Both problems
verified in code, not assumed.

**Issue #156 — real fix shipped instead**, closing it directly. The
customer-facing single-quote page (`/quote/:id` → `GET /api/quotes/{id}`,
`quotes.py::get_quote_line_item`) already had a full, working
Approve/Reject/Pay flow since 2026-08-14 — confirmed by reading it in
full, including its ownership check (`_assert_quote_owner`: Customer-email
match, or Project.userId match) and its ban on ever showing a customer a
`"draft"`-status quote. The actual gap was that nothing ever *listed* a
customer's own quotes — direct-link-only (the "quote is ready" email).
Added `GET /api/customers/quotes` (`customer.py`), deliberately registered
*before* the existing `GET /{customer_id}` route (that catch-all single
path segment would otherwise swallow the literal `/quotes` path and 403
it as a non-existent customer id — checked FastAPI's registration-order
matching before placing it). Scoped by the same ownership rule as
`_assert_quote_owner`, excludes drafts, reuses `quotes.py`'s existing
`_serialize_line_item(for_customer=True)` redaction (margin/cost fields,
internal notes, raw snapshots) rather than re-inventing it. Rewired
`CustomerQuotesPage.tsx` entirely: real per-quote cards (material, price,
status badge, expiry) linking into the existing `/quote/:id` flow, instead
of the old page's re-labeled "confirmed orders" list. New live-DB
integration tests (`test_customer_quotes.py`, 4 tests): both ownership
paths return their own quotes, drafts excluded, a *different* customer's
quotes never leak (the isolation test that actually matters for a
PII-adjacent endpoint), internal fields redacted, newest-first ordering.

**Issue #158 (checkout doesn't say which field is missing) — fixed.**
`CheckoutPage.tsx`'s `validateForm()` always computed real per-field
messages ("Full name is required", etc.) into `errors` state — nothing
rendered them except the password field, and the submit-time toast said
only "Please fill in all required fields". Added inline error text +
red-border styling under every required field (full name, email, phone,
address line 1, city, state, PIN), cleared the moment the customer edits
that field, and the toast now names the specific missing field(s)
(`validateForm` now returns the errors object directly instead of a bare
boolean, so the toast can read it without a stale-closure risk from
`setState`'s async timing).

**Issue #159 (checkout state lost navigating home) — fixed.** Traced
precisely before touching anything: `cart` (the actual line items) is
NOT cleared by navigating home — no code path does that, confirmed by
reading every `clearCart`/`clearJob` call site. What genuinely IS lost is
the checkout form: `customer`/`delivery`/`payment`/`notes` were plain
`useState` in `CheckoutPage.tsx`, which React discards on every unmount —
exactly what happens on any navigation away from `/checkout`. New
`checkoutFormStore.ts`, same persisted-zustand pattern as
`customerJobStore`'s existing `cart`/`orders`/`quotes`. Reset on
successful checkout or "Clear all" so the next, unrelated order doesn't
open pre-filled with a previous one's details. `password` deliberately
stays local-only in `CheckoutPage`, never persisted, even transiently.

**Verification, all of the above**: `tsc -b` clean; frontend suite
56→62 (6 new: 3 `checkoutFormStore` unit tests, 3 `CheckoutPage`
component tests exercising the real validation flow); backend suite
125→129 (4 new, real-DB integration tests, not mocked). Built, deployed
(Cloud Run revision `backend-00003-5lg`; Cloudflare Pages bundle
`index-C8zlIPEO.js`), confirmed live on the custom domain, then closed
#154/#156/#158/#159 with an explanatory comment on each. PR comments
posted on #152/#160/#161 with the findings above.

**PR #152 — re-confirmed, recommendation unchanged from the 2026-09-04
review below**: correct core fix, three non-blocking call-outs, posted
as a PR comment this pass too.

---

## 2026-09-03/04 — post-cutover fallout: mixed-content file URLs, an infinite-render loop, and PR #152 review

Three separate things, same day, in response to live testing surfacing
real symptoms of the cutover above and Naveen's e2e testing pass.

**1. Fresh uploads were storing `http://` file URLs post-cutover
(fixed).** Not just pre-cutover records — a live customer checkout
console error caught this the same day. Cloud Run terminates TLS at its
own edge and forwards plain HTTP to the container; `apps/backend`'s
Uvicorn wasn't told to trust `X-Forwarded-Proto`, so `request.url.scheme`
always read `http`, and `upload.py`'s `request.url_for()` baked that into
every `UploadedFile.fileUrl` since the cutover — browsers then blocked
loading it as mixed content on the `https://` frontend. Fixed with
`--proxy-headers --forwarded-allow-ips='*'` on the Dockerfile's uvicorn
command, redeployed (`backend-00002-knf`), verified live: a fresh upload
now returns `https://` and the file fetches `200`. Also generalized
`blobRegistry.ts`'s `getCleanModelUrl` to rewrite ANY `/api/files/`-shaped
URL onto the current `VITE_BACKEND_URL`, not just raw `supabase.co`
ones — this retroactively repairs every pre-cutover 3D-preview URL too
(host OR scheme mismatch), with no DB migration. Full writeup:
`docs/DB-SCHEMA-REVIEW-AND-PROPOSAL-2026-09-02.md`.

**2. `CustomerHomePage` infinite-render loop (fixed) — matches issue
#154.** `useAllReferenceData()`'s `query.data || []` fallback
(`useReferenceData.ts`) created a brand-new array literal on every
render for as long as a query's `.data` stayed undefined (loading,
erroring, or just slow). `CustomerHomePage.tsx`'s project-sync effect
(`useEffect` around line 1230) lists `materials` in its dependency array,
so every one of those renders looked like a "changed" dependency,
refiring the effect; the effect's own body writes to `useProjectStore`
(`addProject`/`updateProject`), which `CustomerHomePage` also reactively
subscribes to, triggering another render — an unbounded cycle with no
natural end until the materials query finally resolved. Only needs a
slow/unresolved materials fetch to trigger (a local backend hiccup, or a
cold Cloud Run start in production) — plausibly a contributing factor to
the "model wipes and re-figures" symptom Pavan reported live in
production the day before, not just issue #154's "(frontend local)"
report. Fixed with a single shared `EMPTY_ARRAY` module-level reference
so the fallback is referentially stable across renders. Verified: `tsc -b`
clean, full suite 56/56 passing, deployed.

**3. Reviewed PR #152 ("wire single-item confirm button and isolate
single orders at checkout") — real findings, not yet actioned, awaiting
Pavan.** The stated fix (wiring `InlinePartCard`'s dead `onPlaceOrder`
no-op to a real per-item confirm flow, closes issue #155) is correct and
reuses `orders.py`'s already-tested `reuse_confirmed_order_for_project`
parameter cleanly. Three things worth flagging before merge:
- The diff also blanket-adds `skipRecalc: true` to ~10 config-change
  handlers (material/color/precision/infill/support/quantity) that
  previously auto-fired the store's own `calculateItemPricing` — a real,
  separate `/pricing/calculate` call — on every settings tweak. This is
  undocumented in the PR description (which only discusses the confirm
  button), but it's a genuine improvement: it directly cuts down on the
  exact orphaned-`QuoteLineItem`-per-recalculation waste documented in
  `docs/ORDER-QUOTE-FLOW-AUDIT-2026-09-02.md`'s Finding 3 addendum. Worth
  calling out explicitly so it isn't misread as unrelated scope creep or
  accidentally reverted.
- Confirming N parts individually now creates N completely separate
  Orders (separate checkouts/shipping) instead of merging into one —
  deliberate per the PR description, but a real customer-facing behavior
  change worth Pavan's explicit sign-off, not just a bug-fix detail.
- Test coverage: the old "disables Confirm before any Calculate-time
  result exists" test was replaced rather than kept alongside the new
  one, so the `!calcResult` (never-calculated) branch of the disabled
  condition has no dedicated test anymore (the two surviving DFM tests
  both calculate first). The backend's new `createNewOrder` field/
  `confirm_order` wiring also has no new test of its own — only the
  pre-existing `reuse_confirmed_order_for_project=False` test for the
  *checkout* caller, not this PR's new *confirm-order* caller.

Issue #155 is fixed by this PR but not linked to it (no "Fixes #155" in
the description) — worth linking manually so it auto-closes on merge.

## 2026-09-02 (later still again) — `backend` fully cut over from Render to Cloud Run

Completed the migration that was deployed-but-not-cut-over earlier the
same day. Founder noticed live traffic was still hitting Render (correct
— the frontend's `VITE_BACKEND_URL` was deliberately left pointed there
until an explicit go-ahead) and asked to complete the cutover.

**Verified before cutting over, not just assumed**: `CORS_ALLOWED_ORIGINS`
on the Cloud Run backend already covered both real frontend origins
(carried over from Render's env vars); a Render-minted JWT validated
correctly against Cloud Run (same `JWT_SECRET_KEY`, confirmed via a real
authenticated call); a full `/pricing/calculate` round trip (backend →
slicer-service → dfm, all three now Cloud Run) returned a correct price —
and notably faster (5.6s vs. the earlier 13-14s Render↔GCP round trip,
since all three services are now in the same GCP region instead of
crossing providers).

**Cutover steps executed**: rebuilt + redeployed the frontend with
`VITE_BACKEND_URL`/`VITE_API_URL` pointed at
`https://backend-317797157742.asia-south1.run.app`; hit an initial
Cloudflare edge-cache propagation delay on the custom domain specifically
(the `.pages.dev` domain updated immediately, the custom domain took
~90s) — not a failed deploy, just cache TTL; confirmed live via a direct
bundle fetch (zero `onrender.com` references left anywhere in the
shipped JS). Suspended (not deleted) the old Render backend service —
confirmed via the Render API (`suspended: suspended`) and a live check
(`https://fracktal-backend.onrender.com/` now returns 503). Cloud Run
backend confirmed still serving correctly with Render off.

**Still open**: the Razorpay webhook URL needs updating to the new Cloud
Run host once real keys exist (see Pavan's list, TEAM-TASKS.md) — moot
until then since no webhook is configured either way yet.

---

## 2026-09-02 (later again) — email validation, password-prompt-for-logged-in-customers, project ownership

Three small, real fixes from the same investigation session as the
order/quote flow audit: `CustomerInfo.email`/`ProjectCreate.customerEmail`
were plain `str` (only client-side JS validated format, trivially
bypassed) — changed to `EmailStr`, a dependency already used elsewhere in
this codebase. `CheckoutPage.tsx` showed "Create a password to track your
orders" unconditionally, even to an already-logged-in customer, since it
never reactively read auth state — now hidden when
`isAuthenticated`. `create_project` never linked a project to the logged-in
customer's account at all (confirmed live: `userId: null` on an
authenticated request) — now sets it, same pattern already correct on the
order-accept path, and a direct step toward fixing "My Quotes" (see the
audit doc's Finding 1/2). 135/135 backend, 56/56 frontend, `tsc` clean.
Commit `ad3c9c6b`.

**Also investigated the same session, confirmed NOT a bug**: a report
that an applied model orientation wasn't reaching the slicer. Traced
precisely — both the frontend (`InlinePartCard.tsx`) and backend
(`pricing.py`) threading of `rotationXDeg/YDeg/ZDeg` into the real,
price-determining slice were already fixed on 2026-08-08 (confirmed by
reading the code, not just the comment). The actual, narrower bug:
`InternalOrderDetail.tsx:442` renders `<ModelThumbnail>` for order items
without ever passing a `rotationDeg` prop, even though the component
supports one — so the *thumbnail preview* on that one screen shows the
raw orientation while the real slice/price is correct. Purely cosmetic;
not fixed yet (needs `OrderItem` to actually carry rotation data first,
which it doesn't today — `create_order_from_quote_lines` never copies it
from the originating `QuoteLineItem.configJson`).

---

## 2026-09-02 — checkout was sending the wrong payload shape, then crashing on its own error

Live report: "Cart contents during checkout... 422", then the whole app
crashed. Root cause: `CheckoutPage.tsx`'s direct-cart checkout sent each
item as `{jobItemId, unitPrice, totalPrice, fileName, materialId, ...}`,
but `customer.py`'s `CheckoutRequest.cart` is typed
`List[ConfirmOrderItemPayload]`, and `place_order` uses
`item.quoteLineId` directly to look up the already-priced
`QuoteLineItem` via `create_order_from_quote_lines` — the same
server-authoritative path `confirm_order` and the internal quote-accept
flow both use. **Every direct cart checkout has 422'd on "quoteLineId:
Field required" for every item — this path has never worked.** Fixed to
send `{quoteLineId, quantity}` from each item's own
`pricing.quoteLineId` (set at Calculate time, guaranteed present since
Confirm is gated on a real Calculate result), with a clear pre-flight
error instead of a broken request if it's somehow missing. Removed the
dead `CartItemPayload` class in `customer.py` the wrong shape was
apparently modeled on — never referenced by the actual endpoint type.

**Second, separate, more systemic bug this surfaced**: rendering that
422's response crashed the whole app (React error #31, "Objects are not
valid as a React child") — FastAPI's `detail` is a plain string for a
normal `HTTPException`, but an ARRAY of `{type, loc, msg, input}`
objects for a Pydantic validation failure, and `CheckoutPage.tsx`
rendered it unguarded. Grepped the same pattern across the app: **12
other files had the identical unsafe extraction** (both login pages,
both register pages, admin engine config, admin machine-materials,
order tracking, DFM check tool, internal part card). Added one shared
helper (`extractErrorMessage`, `lib/api.ts`) handling both shapes, wired
into all 13 call sites — a systemic fix, not a one-off patch. 56/56
frontend tests (6 new), 135/135 backend tests, `tsc` clean. Commit
`7d01a7f8`.

---

## 2026-09-01 (later still) — internal quotes list was leaking full DFM/slicer JSON blobs

Chasing a real reported "internal dashboard is slow to load quotes/orders"
complaint. `GET /api/quotes/` used `db.quotelineitem.find_many()`, which
always pulls every scalar column — the generated Prisma Python client has
no `select` (field-projection) support at all, only `include` for
relations (confirmed by reading `actions.py` directly). Real production
data measured `dfmAnalysisJson` averaging ~8.8KB/row; at this endpoint's
own `limit=100`, that's up to ~1MB of pure waste transferred and
serialized on every internal quotes-list/dashboard page load, for a table
that renders about 10 lean fields.

Replaced with a lean raw SQL query (`quotes.py`) joining only
customer/order/project/material names, returning the exact same response
shape the frontend already consumes — zero frontend changes needed.
Orders/`OrderItem` don't have this problem (no heavy JSON columns), so
`list_orders` was left as-is. New tests (`test_quotes_list.py`) create a
row with a real large JSON blob and assert it never appears in the
response body at all, plus filter/pagination/ordering correctness (easy
to get subtly wrong hand-writing raw SQL — caught a `uuid = text` type
mismatch and a `datetime.isoformat()` call on an already-stringified
value during verification). 135/135 backend tests green. Commit
`2b915c57`.

---

## 2026-09-01 (later same day) — live-reported crash + CEO-flagged issues fixed

Founder relayed a live client-side crash report and two direct issues
Vijay (CEO) flagged after using the deployed app — all root-caused with
real evidence (decoded stack traces, live infra checks), not assumed:

- **"Maximum update depth exceeded" (React error #185) crashing the
  customer configure-parts screen.** Decoded the exact minified stack
  trace via a local rebuild's sourcemap (same bundle hash as deployed,
  confirmed it lined up) — resolved entirely inside `react-dom` +
  `@radix-ui/react-focus-scope`/`react-compose-refs`, reached through a
  nested `Array.map`. Root cause: `CustomerHomePage.tsx:1561` passes
  `onConfigChange` to each `InlinePartCard` as a fresh inline arrow
  function on every one of its own renders (once per part in a
  `.map()`); `InlinePartCard.tsx:503-507`'s default-precision effect
  had that callback in its dependency array, so it re-armed on every
  unrelated parent render, not just real data changes. Fixed with the
  "latest ref" pattern (effect now only depends on the real triggers,
  calls the current callback via a ref). Regression test written and
  verified it actually fails on the old code first (6 calls across a
  forced 5-re-render harness vs. 1 after the fix) — not just a
  plausible-sounding fix. Commit `3606512c`.
- **"Logo during startup is wrong"** (Vijay, dark-mode viewer) — the
  splash screen faked dark mode with a `dark:invert dark:hue-rotate-180`
  CSS filter on the single light-mode logo file, distorting its actual
  colors, instead of showing the real dark-mode logo `BrandLogo.tsx`
  already uses correctly elsewhere. Switched to the same real
  light/dark image-swap pattern. Commit `05b1ed3d`.
- **Recurring Razorpay "preloaded but not used" console warning** — not
  fixable directly (the `<link rel="preload">` tags are injected by
  Razorpay's own minified script, not our HTML), but `checkout.js` was
  loading via a static `<script>` tag in `index.html` on **every page
  view**, including every page that never reaches a Pay button — running
  Razorpay's SDK, and its own bundle preloading, for no reason on most
  sessions. Now loaded on demand (`lib/razorpay.ts`'s
  `loadRazorpayScript`, dedupes concurrent/repeat calls) only by the two
  pages that actually reach checkout. Commit `8617e9b2`.

---

## 2026-09-01 — Cloud Run concurrency tuning applied; billing kill-switch IAM fix found and fixed

**Two safe, no-cost Cloud Run tuning changes, applied 2026-09-01** after a
real production incident made the need concrete: customer uploads
(`wieloryb.stl`, a quantum-wavefunction model, a pencil holder) were
failing with 504s in bursts, tripping the slicer circuit breaker. Root
cause found: `slicer-service` was running `--concurrency=160` (not even
the Cloud Run default of 80 — set even higher at some point) on 2 vCPU —
CuraEngine is a CPU-bound native subprocess, so concurrent uploads meant
every simultaneous slice starved for CPU, turning normal slices into 180s
timeouts. Set to `--concurrency=2` (slicer-service) / `--concurrency=4`
(dfm), both verified live and healthy post-deploy. `--min-instances=1`
(removes the remaining 5.7s/9.5s cold start, but has real idle-billing
cost) still not applied — Pavan's call.

**Separately found and fixed the same day, more serious**: the
billing-kill-switch Cloud Function itself had an empty IAM policy — its
own Pub/Sub push subscription's service account
(`billing-kill-switch@...`) had never been granted `roles/run.invoker` on
the underlying Cloud Run service. It had been returning 403 on every
single invocation attempt (every few seconds, continuously) since the day
it was deployed 2026-08-26 — **the billing safety net has never actually
been able to fire.** Fixed with a single `add-iam-policy-binding` grant;
verified live afterward — the function now runs successfully and
correctly evaluated real spend (₹0.11 of a ₹450 budget, well under the
405 kill threshold) without taking action. Found while investigating an
unrelated Cloud Run log review the founder requested — not something the
original deployment verification caught.

---

## 2026-09-01 — machine_selection.py caching re-examined and deliberately left as-is; 11 stale doc claims corrected

**`machine_selection.py:80`'s uncached `db.machine.find_many` — re-examined
2026-09-01, deliberately left as-is, not a "not yet applied" item.**
Caching it the way `reference_cache.py` does (fetch all active rows,
filter by family in Python) changes the query shape from `where=
{"isAvailable": True, "family": X}` to `where={"isAvailable": True}` —
`test_machine_selection.py` asserts the exact original `where` clause on 6
separate tests (`assert_awaited_once_with(...)`), so this isn't a one-line
fix, it's a rewrite of that test's core contract for a marginal win (one
query per request, already server-side-filtered by family, not repeated
within a request). Not worth it at today's traffic; revisit only if this
specific query shows up as a real bottleneck.

**11 stale doc claims** (CLAUDE.md and docs/*.md drifted from actual code
in both directions — e.g. `ParameterSet`/`EngineConfigAudit` are claimed
missing but already exist; the per-person board's own Sandhanam section
claiming Cloud Run migration "in progress" was corrected 2026-08-29, and
the `@@index`/dead-table items in Pavan's section turned out to be two
more of the same pattern, found 2026-09-01), **1 dead frontend file**
(`store/uiStore.ts`, zero importers), **4 backend routes with zero test
coverage** (`projects.py`, `upload.py`, `processes.py`, `machines.py`).
Full list available on request, not pasted here to keep the board
scannable.

---

## 2026-09-01 — Pavan/Sandhanam: three previously-untracked fixes found already applied or freshly applied

- [x] ~~Run `prisma db push --accept-data-loss` to drop the dead
  `jobs`/`job_items`/`cart_items` tables~~ — **already done, found
  2026-09-01.** Verified directly against the live DB: `Job`/`JobItem`/
  `CartItem` don't exist in `schema.prisma` anymore, and the `jobs`
  table itself doesn't exist in Postgres either (`relation "jobs" does
  not exist`). This item was stale — whoever did it never checked it off
  here. (Also worth noting for next time: `db push --accept-data-loss`
  is the wrong method per CLAUDE.md's own rule — "use `prisma migrate`,
  never bare `db push`" — if this were still pending, it should've been a
  real migration file, not this instruction.)
- [x] ~~Apply the `@@index` migration wave 2 generated~~ — **already
  done, found 2026-09-01.** Verified all 10 indexes from
  `20260824120000_add_fk_lookup_indexes` exist live via a direct
  `pg_indexes` query. `prisma migrate status` also confirms "Database
  schema is up to date." Same as above — already executed, never
  checked off.
- [x] ~~The login rate limiter's dict keys are never cleaned up~~ —
  **fixed 2026-09-01**, commit `648bf22f`. A periodic sweep (every 300s,
  piggybacked on the existing lock/call path — no new thread/scheduler)
  now deletes any key whose deque is empty or fully stale. 2 new tests
  (`test_login_rate_limit.py`) confirm the sweep both cleans up
  correctly and doesn't interfere with an in-window key's own count.

---

## 2026-08-29 — quote price lock + real payment flow for accepted quotes

Founder-driven deep audit (5 parallel investigations: latency, User/
Customer identity, pricing-breakdown consistency, order/payment
lifecycle, full codebase/docs staleness) surfaced two real money/trust
risks, verified directly against live code (not just agent-reported)
before fixing:

- **A sent quote's price could be silently changed with no lock, no
  version, no re-notify.** `PATCH /api/quotes/{id}` let staff edit
  `calculatedPrice` and every cost field at any status, including after
  the customer had already been emailed the quote —
  `create_order_from_quote_lines` reads `calculatedPrice` live at accept
  time. **Fixed**, commit `7b94d9d3`: editing a price-affecting field
  while "sent" now reverts the line to "draft" (blocks any pending
  accept via `/status`'s existing `item.status != "sent"` guard until
  staff explicitly re-sends); editing one after "accepted" is rejected
  outright (409) — the Order already has its own frozen price snapshot
  by then, so a further edit could only produce a confusing mismatch,
  not a real correction. 3 new tests against the real DB.
- **No way for a customer to pay for an accepted quote.** Accepting a
  quote created an Order at "confirmed" with no payment step —
  `QuoteDetailPage.tsx` showed only a dead "our team will contact you"
  message, while the working Razorpay integration (webhook, signature
  verification, order-status update) was only reachable from the
  unrelated cart/checkout flow. **Fixed**, commit `82b97333`: quote
  acceptance now creates the order at `pending_payment` via Razorpay
  (mirroring checkout's card/upi branch), and `QuoteDetailPage.tsx` has
  a real Pay button reusing checkout's payment-intent + Checkout.js +
  poll-for-paid flow (extracted to `lib/razorpay.ts` so both pages
  share one implementation). Also fixed a side effect this exposed:
  `create_order_from_quote_lines`'s "reuse an open order for this
  project" lookup was hardcoded to match status `"confirmed"`
  specifically — would have silently stopped merging a multi-part
  project's quote lines into one order once acceptance stopped creating
  `"confirmed"` orders. Now matches whatever `initial_status` the
  caller actually asked for.

131 backend tests (3 new) + 49 frontend tests green, `tsc -b` clean.
Deployed live (Render + Cloudflare Pages, bundle `index-Qlo1nczl.js`).

---

## 2026-08-28 (later same day) — latency pass + a same-day regression

Founder asked to reduce backend response latency under concurrent/moderate
load. First concrete step:

- **In-process reference-data cache** (`app/services/reference_cache.py`,
  commit `9f7dceda`) — TTL(60s)+invalidate() cache for `Material`/
  `Machine`/`Process`/`PrecisionOption`/`InfillOption`/`MachineMaterial`/
  `ParameterSet`, mirroring `config.py`'s existing pattern. Cuts 5-7 DB
  round trips off every `/pricing/calculate` call plus the public
  `infill`/`precision` GETs; all 21 admin write endpoints across
  `materials.py`/`machines.py`/`processes.py`/`infill.py`/`precision.py`/
  `engine_config.py` invalidate the relevant key on write. Deliberately
  left `machine_selection.py` uncached after routing it through the cache
  broke `test_machine_selection.py`'s dependency-injected mocking design
  for a smaller win (one query/request there, not repeated) — reverted.
  Deliberately did not cache `materials.py`'s public GET (mutates fetched
  rows in place per-request; would corrupt a shared cached object).
- **Same-day regression, found and fixed within the hour**: right after
  deploying the cache, live verification (`POST /pricing/calculate` with
  `materialId: "PLA"`) started 400ing with "Unknown material 'PLA'" on
  every call, even though `/api/materials/` showed PLA active. Root
  cause was **not the cache** — a material row's `name` was literally
  `"PLA "` (trailing space, edited earlier the same day), so
  `resolve_by_id_or_label`'s exact case-insensitive match failed while
  UUID-based lookups still worked (confirmed by testing both). Same bug
  existed on `"ABS "`. Fixed in `resolve.py` (commit `fead9af8`): both
  sides of the comparison are now `.strip()`ped, so stray whitespace in
  any label can't silently break resolution again, for any of the five
  callers (material/machine/process/precision/ParameterSet) that share
  this helper. Verified live: `materialId: "PLA"` now returns 200 with
  the same price as the UUID-based call. 111/111 backend tests green.

---

## 2026-08-28 — customer/internal DFM+quoting bugs found via live testing

Founder drove the actual deployed customer + internal portals directly
(not just tests) and surfaced four real, concrete issues:

- **DFM score gate below 30 hard-erred instead of degrading gracefully.**
  `pricing.py` raised a bare `HTTPException(400)` when `dfm_score <
  DFM_MIN_SCORE`, so the customer saw only a red error string — no price,
  no info — while a score ≥30 with a `dfm_policy.py` rule violation
  (e.g. `consult`) already returned a full priced response with `Confirm`
  disabled and `Get Help` promoted. Git history showed the hard gate
  predates `dfm_policy.py`'s verdict system by 10 days and was never
  migrated onto it once that system existed — a leftover, not a
  deliberate choice. **Fixed**: a sub-30 score now forces
  `dfmVerdict="block"` through the same policy path instead of erroring,
  so it gets the same graceful treatment. Commit `066410ab`, 111/111
  backend tests.
- **`InternalQuoteBuilder.tsx`'s re-analyze sent the material's display
  name, not its slicer key** (`"PLA (PLA)"` instead of `"pla"` — the
  disambiguation suffix `seed_catalog.py` adds when a vendor XML
  `<material>` tag collapses onto a shared name), 500ing every re-analyze
  for any material needing disambiguation. Commit `7aa1908b`.
- **`Get Help` never populated the customer's email** even when they
  were logged in — one import away from being wired, just missed.
  Fixed for authenticated customers (commit `911ed12c`).
- **Multi-part projects looked ungrouped on `InternalQuotesList.tsx`.**
  Traced the data model directly — grouping was never actually lost
  (every line item from one project correctly shares `projectId`, the
  backend already returns it) — the list page just never displayed the
  link. Fixed: added a "From" column; also caught `order.id` missing
  from the page's own type entirely, which would have made that link
  route to a broken URL. Commit `712f9d6d`.

---

## 2026-08-27 — every anonymous customer session was 401ing on reference data

Found while reviewing `docs/BACKEND-CACHING-ARCHITECTURE.md`'s audit,
confirmed live via direct unauthenticated `curl`: `api.ts`'s
`fetchMaterialsApi`/`fetchMachinesApi`/`fetchProcessesApi` all called the
staff-gated `/admin/...` routes, not the genuinely public ones —
`/api/admin/materials/` returned 401 with no auth, `/api/materials/`
(the real public route, already built, just never wired to) returned
200. `machines.py`/`processes.py` have no public route at all
(deliberate — would otherwise leak `costPerHour`). Since
`useAllReferenceData()`'s `isError` is the OR of all five reference
queries, every anonymous customer session had `isError: true`
permanently, which — combined with this session's earlier
`CustomerHomePage.tsx`/`CheckoutPage.tsx` migration to
`useAllReferenceData()` — meant `configsLoaded` likely never became
`true` for a real customer visiting the site. **Fixed**: `fetchMaterialsApi`
now calls the real `/materials/` route; `useMachinesQuery`/
`useProcessesQuery` are now `enabled: isStaff` (neither is actually
customer-facing — machine selection is server-side-only, `processes` is
an unused prop in `InlinePartCard.tsx`). Verified live and via
`tsc -b`/45 frontend tests. Commit `53ce81d7`.

**Open question, not yet answered**: how long was this broken, and did
it predate this session? The old `adminStore.fetchConfigurations()` path
(replaced earlier this session) called the exact same wrong `/admin/...`
endpoints, so this looks pre-existing, not something introduced today —
but nobody has confirmed exactly when, or whether it explains any of the
"why didn't a customer complain about an empty material list" gap in
past QA passes. Worth a deliberate look, not urgent to resolve today.

---

## 2026-08-27 — Reeban: Issue #140 (G-code/pricing mismatch) and Issue #145 (PETG pricing rate) closed

**Issue #140 — G-code/pricing mismatch vs. Fracktory-5.9 — closed
2026-08-27.** Re-verified all three findings against current code one
more time before closing (nothing had moved since the 2026-08-25 split,
except the fix itself landing):
- `<machine>` override blocks in material XML — **fixed and shipped**,
  commit `e0cd1a4`. `load_material()`/`_parse_fdm_material()` take an
  optional `printer_id`; `_apply_machine_override()` merges a material's
  `<machine>` block (real example: `fracktal_cf-nylon_175`'s
  Volterra-300-ALF override) on top of its generic baseline. 143/143
  `apps/slicer-service` tests pass, including 3 new ones for this.
- The other two findings under #140 (intent profiles, quality-before-
  material inheritance order) were re-investigated and moved to a new
  issue, #151, rather than left to rot inside a closed issue — still
  open, tracked in `docs/TEAM-TASKS.md`.

**Issue #145 — PETG pricing rate + breakdown-sum question — closed
2026-08-27.** Queried the live Supabase DB directly: PETG's
`pricePerGram` is now ₹15.0/g (`updatedAt` 2026-08-25, a day after the
post-incident reseed's `createdAt`) — someone already re-entered the
correct business rate via Admin → Materials, exactly the fix this issue
needed. Verified the ₹2.50/g the reporter saw really was the generic
vendored default (PETG's own XML: `cost=2500`/`weight=1000`), not a
seed-script bug. Did not set the number myself — only confirmed it's
now correct live, since there's no `EngineConfigAudit` trail to
independently confirm ₹15/g beyond the original report. The
line-items-don't-sum-to-total half remains confirmed **not a bug** —
`InlinePartCard.tsx`'s "No 'Margin' row here, deliberately" comment is
still in place, margin math still checks out to the cent.

---

## 2026-08-26/27 — Naveen: 5 frontend findings from the full-stack complexity audit closed via PR #141/#147/#148/#149/#150

All 5 of the "New, 2026-08-24" findings from `docs/SCALING-AND-
COMPLEXITY-ANALYSIS.md` are now fixed — the first 4 closed 2026-08-26
while reviewing/resolving PRs #141/#142/#147/#148/#149, the IndexedDB
eviction item closed 2026-08-27 via PR #150.

- ~~**IndexedDB's file cache (`blobRegistry.ts`) has zero eviction
  anywhere in the codebase.** Confirmed by grep — every STL a customer
  has ever uploaded on that browser accumulates on disk permanently, no
  delete/clear path exists at all. The single highest-impact frontend
  finding — unbounded disk, not memory, invisible until someone notices
  site-data size.~~ — **fixed 2026-08-27**, PR #150 (Naveen):
  `LocalFileCache.saveFile` now runs `evictOldFiles` before every write
  (age cap 7 days, plus a 20-entry/200MB size cap, oldest-first), stored
  entries carry a `timestamp` (with backward-compatible reads for old
  raw-`File` entries already on disk), and `removeFileFromJob` in
  `customerJobStore.ts` now calls `LocalFileCache.deleteFile` so
  removing an item from the job also clears its IndexedDB entry — the
  delete path that never existed before. Verified: eviction is invoked
  from a real write path (not dead code), `getFile` callers
  (`CheckoutPage.tsx`/`CustomerHomePage.tsx`'s rehydration) already
  fall back to the persisted backend URL when a cached file is missing
  so an eviction can't hard-break the flow, and both `tsc -b` and the
  full Vitest suite (45/45) pass unchanged.
- ~~The customer-facing DFM material re-check re-uploads the full
  file on every wizard-step exit~~ — **fixed 2026-08-26**, PR #149
  (Naveen): `InlinePartCard.tsx` now also requires `materialId !==
  lastDfmMaterialIdRef.current` before re-running the report.
- ~~`adminStore` and React Query both independently own the same
  materials/machines/processes data in the customer checkout path~~ —
  **fixed 2026-08-26**, extracted from PR #141 (Naveen) and reapplied
  fresh: `CheckoutPage.tsx`/`CustomerHomePage.tsx` now read via
  `useAllReferenceData()`, `App.tsx`'s prefetch replaced the old global
  `adminStore.fetchConfigurations()` call, and `adminStore.ts`'s
  mutations now call `queryClient.invalidateQueries(...)` so admin edits
  still propagate to the React Query cache.
- ~~Two `createObjectURL` calls in `CustomerHomePage.tsx` have no
  matching `revokeObjectURL`~~ — **fixed 2026-08-26**, PR #148 (Naveen).
- ~~`stlAnalyzer.ts`'s volume computation allocates three
  `new THREE.Vector3()` per triangle~~ — **fixed 2026-08-26**, PR #147
  (Naveen): both `stlAnalyzer.ts` and `ModelViewer.tsx` now use the
  scalar triple-product formula, allocation-free.

---

## 2026-08-26 — decided: `slicer-service` + `dfm` move to GCP Cloud Run; migration completed 2026-08-27

Was an open decision (Render Standard $50-75/mo vs. GCP Cloud Run) —
**finalized 2026-08-26: Cloud Run.** Full comparison in
`docs/RENDER-VS-GCP-COMPARISON.md`. `frontend` (Cloudflare Pages) and
`backend` (Render) are explicitly staying where they are — neither has
crash history, no reason to add migration risk to either.

**Why**: `slicer-service` and `dfm` both genuinely OOM-crashed on
Render's free 512MB tier on 2026-08-19. Cloud Run's free tier plausibly
covers current test-mode traffic at ~$0/mo vs. Render Standard's $50/mo
flat, and its configurable per-instance memory (vs. Render's fixed 2GB)
directly targets the actual crash mechanism, not just a bigger version
of the same ceiling. Client-side rendering was researched and rejected
as an alternative first (`docs/CLIENT-SIDE-RENDERING-RESEARCH.md` —
pricing must stay server-authoritative; separately, decimating geometry
to go faster distorts DFM's real checks regardless of where it runs, see
`docs/SCALING-AND-COMPLEXITY-ANALYSIS.md`'s 2026-08-25 correction) — the
fix was always going to be server capacity, and Cloud Run is the cheaper
way to get it.

**Migration DONE, 2026-08-27.** Full record in `docs/GCP-CLOUD-RUN-DEPLOY.md`
(mirrors `docs/RENDER-DEPLOY.md`'s structure) and `docs/GCP-CLOUD-RUN-COST-ANALYSIS.md`.
Both services live on Cloud Run (`asia-south1`), `backend`'s
`SLICER_SERVICE_URL`/`DFM_SERVICE_URL` repointed and verified end-to-end
(real slice + DFM results flowing through the deployed stack, confirmed
against both a synthetic stress case and a real 112K-triangle Stanford
Bunny), the two old Render services (`fracktal-slicer-service`,
`fracktal-dfm`) suspended (not deleted — instant rollback path if
needed). A real $5/mo spend guard is built and active: a Cloud Billing
Budget (₹450) → Pub/Sub → Cloud Function that auto-disables billing at
90% of cap, plus `--max-instances=2` on both services as an immediate,
no-lag burn-rate bound. **One real finding from testing**:
`slicer-service` hit Cloud Run's 180s request timeout (504, not an OOM)
on a synthetic all-overhang support-heavy geometry — a genuinely new,
separate risk from the OOM this migration fixed. Razorpay test-mode key
signup and Mailtrap SMTP signup remain separate, founder-access-gated
items — Pavan handling those two directly.

**Also recorded on Sandhanam's personal task list, same fact**: ~~GCP
Cloud Run migration for `slicer-service` + `dfm`~~ — **DONE, 2026-08-27.**
Both services live on Cloud Run (`asia-south1`), `backend`'s env vars
rewired, old Render slicer/dfm services suspended (not deleted — rollback
path kept), a billing spend-guard built and verified (auto-disables
billing at 90% of a ₹450/$5 budget). Full detail: `docs/GCP-CLOUD-RUN-DEPLOY.md`.

---

## 2026-08-26 — open PR backlog cleared

All 6 PRs open as of this session (#141, #142, #144, #146, #147, #148,
#149) are now resolved — 5 merged, 2 closed without merging:

- **#144** (Aniket), **#147/#148/#149** (Naveen) — reviewed and merged
  as-is after verification.
- **#141** (Naveen, React Query wiring) and **#142** (Aniket, invoice
  PDF + hardening) — both had drifted too far from `main` for a clean
  merge (two full agent-crew waves had rewritten large parts of what
  they touched), so each was reviewed file-by-file, the still-needed
  parts reapplied fresh, and the PRs closed with credit. #141 turned out
  to still need the customer-side React Query migration (see Naveen's
  section above). #142 turned out to be almost entirely redundant/would
  have reverted #147-#149, but had two real, non-redundant pieces: a
  live bug where staff logging in via the customer `/login` page had
  their session written to the wrong auth store, and a 3D-model-preview
  feature (now on `InternalOrderDetail`/`InternalProjectDetail`/
  `InternalJobCard`) that wasn't tracked anywhere in this doc before
  because it was never scoped as a ticket — just a genuinely useful
  addition found while reviewing.
- **#139** (Sandhanam, dynamic DFM cavity thresholds) — closed without
  merging. Its core feature conflicts with a deliberate decision
  (`clearanceLimit` was removed as dead code two days after this PR
  opened, since the DFM engine's real `/analyze` never read it), its
  `machine_materials.py` addition was already shipped differently, and
  it's the branch tied to the 2026-08-24 incident's byte-identical
  migration file — that question is still open with Sandhanam,
  independent of the PR's fate (see the incident section further down).
- **#146** (Reeban) — closed 2026-08-28 without merging, after a fresh
  file-by-file diff against that day's `main` tip (not GitHub's own
  "Mergeable" status, which was misleadingly clean). Branch predated
  three same-day fixes and, where it touched the same files, silently
  reverted each one: `pricing.py`'s DFM-gate verdict-merge (`066410ab`,
  back to a bare `HTTPException(400)`, regression test reverted too),
  `CustomerHomePage.tsx`'s Get Help email capture (`911ed12c`), and
  `InternalQuotesList.tsx`'s Project/Order "From" column + `order.id`
  type fix (`712f9d6d`). Its headline claimed fix — auto-prepending
  `fracktal_` to `materialKey` in `api.ts` — was reproduced and confirmed
  *broken* against current `main`: `load_material('fracktal_pla')`
  raises `ValueError`, while the bare `'pla'` it used to send already
  resolves correctly (`materials.py`'s filename-stem matching was
  independently restored 2026-08-17 to accept bare keys). The PR's own
  `apps/slicer-service/materials.py` rewrite would have made the prefix
  mandatory everywhere, a backward-incompatible contract change, not an
  additive fix — and its test-suite diff quietly downgraded `high`/
  `ultra` quality-tier assertions to `normal` rather than making them
  pass under the new contract. Two more unexplained changes rode along:
  `slicer.py`'s CuraEngine memory cap raised 350MB→450MB (no comment
  update, guts the deliberate Render-512MB headroom from the 2026-08-19
  incident) and `extruders.py`/`material_quality.py` dropping their
  config-parse error handling and nozzle-size fallback with no rationale
  or new test coverage. One genuinely correct, isolated piece was kept:
  `materials.py`'s `where_clause` dead-code fix (staff callers now see
  inactive materials through the one shared public route every caller,
  staff included, actually uses) — extracted and pushed straight to
  `main` (`dbaf5ef8`), credited to Reeban, 111/111 backend tests green.
  Full evidence in the PR close comment.

Full evidence for each in the PR comments themselves (GitHub), not
duplicated here.

---

## 2026-08-24 (index) — agent-crew execution: two waves done (cross-reference)

Recorded on `docs/TEAM-TASKS.md`'s per-person board as a standing index
pointer; kept here verbatim since it summarizes both waves' scope in one
place (full detail is in this file's own 2026-08-20 and 2026-08-24
entries above):

Engineering/code-level items were executed directly via parallel coding
agents rather than queued for the human team — functional testing,
credential signups, the Render tier upgrade, and anything needing a real
product judgment call stayed with the team throughout every wave.

**Wave 1, 2026-08-20** (5 agents, `apps/backend`+`apps/frontend`): ~25
bugs/gaps fixed, pushed to `main`, verified (160/160 backend tests,
45/45 frontend tests). Full detail, including the git-worktree-isolation
failure and its shared-directory fallback, and a cross-agent API-contract
bug found at integration review, in this file's 2026-08-20 entry.

**Wave 2, 2026-08-24** (4 agents, one each in `apps/backend`,
`apps/frontend`, `apps/slicer-service`, and the `DFM-Engine` submodule —
naturally isolated by directory this time, no shared-checkout collisions
like wave 1 hit): closed out nearly the entire remaining backend/
observability backlog, the slicer-service audit findings, both DFM
priority fixes (with real measured before/after numbers, not just code
review), DFM per-process Phase 1, code-splitting, and invoice PDF
generation (this is Aniket's P1-4 invoice-PDF item, confirmed fully
closed by this wave — real itemized PDFs via reportlab, attached to the
order-confirmation email). Pushed to `main` and to
`FracktalWorks/DFM-Engine` directly (the submodule's own repo, per the
standard submodule mechanics). Verified: 204/204 backend tests, 45/45
frontend tests, 140/140 slicer-service tests, 73/73 DFM-Engine tests.
Full detail in this file's 2026-08-24 entry — including one flagged
finding (a live Supabase credential `.env` found locally, confirmed
never committed) and one flaky-not-broken test caught and re-verified
during orchestrator review.

**What's left that a coding agent genuinely can't do**: real
per-variant quality profiles and PETG ground-truth testing (need
physical printer/hardware data), the oversize-parts split-plan (needs a
schema/UX decision), the `DFM_INTERNAL_KEY` rate-limit scoping and the
slicer-service concurrency guard (the latter waits on the Render tier
decision specifically — later found stale, see `docs/TEAM-TASKS.md`),
and everything under Product Functional Testing — all listed under the
relevant person in `docs/TEAM-TASKS.md`.

---

## 2026-08-24 — agent-crew wave 2: 4 parallel agents across backend, frontend, slicer-service, and the DFM-Engine submodule

Pavan's call: rather than hold the remaining engineering backlog for the
human team, run a second wave through everything that was genuinely
code (not a credential, not a live-browser QA pass, not a decision only
Pavan could make) — same discipline as wave 1: reproduce the bug before
claiming it's fixed, exact test counts, no pushing until the orchestrator
reviewed the merged result. Unlike wave 1, this batch split cleanly along
already-separate directories/repos (`apps/backend`, `apps/frontend`,
`apps/slicer-service`, the `apps/dfm` submodule) — no shared-file
collisions this time, unlike wave 1's worktree-isolation failure.

**Backend (11 commits, 44 new tests, 204/204 passing)**: Sentry error
tracking (env-var gated, safe no-op if unset), a structured-logging pass
on the slice/DFM call paths, a circuit breaker on backend→slicer-service
and backend→DFM calls (3 consecutive 5xx → fail-fast 503 for 30s instead
of every request waiting out the full timeout — deliberately written to
only count 5xx as a real failure, not a legitimate 4xx rejection, which
matters because the slicer-service agent's new `.3mf`/near-zero-geometry
responses are both 4xx and would otherwise have wrongly tripped the
breaker), request-ID correlation across service logs, a pre-flight guard
against a repeat of the 2026-08-07 `migrate dev` incident (fails closed
non-interactively, requires typing the exact host back to confirm),
async-offloaded the synchronous Supabase/SMTP/Razorpay calls that were
blocking the event loop, a shared `resolve_by_id_or_label` helper
replacing 5 copy-pasted call sites in `pricing.py`, `@@index` added to
every grep-confirmed FK/lookup column (migration SQL generated, not
applied — needs a human with real DB access to run `prisma migrate
deploy`), and real invoice PDF generation (reportlab) attached to the
order-confirmation email. Three findings were correctly reported as "no
change needed" rather than forced: `SliceCache` hit-rate logging already
existed; `get_current_user`'s DB round-trip is a real security
requirement, not redundant (the JWT's `role` claim can't be trusted for
up to its 7-day TTL after a staff demotion); the DFM-double-call concern
is already handled by `apps/dfm`'s own file-hash-keyed cache. One
process note: while verifying independently, the orchestrator's own
19-file test run intermittently produced one `AttributeError` inside
Prisma's HTTP engine on the first (cold) run against the live Supabase
DB — reproduced clean 204/204 on two immediate re-runs (11.5s vs the
first run's 30s), consistent with a connection cold-start flake against
the real remote DB, not a code regression.

**Frontend (5 commits, 45/45 passing throughout)**: code-splitting —
verified with a real production build, not just "should work": main
chunk 1,848KB→1,425KB gzip-389KB (~22% smaller), three.js's `ModelViewer`
(236KB) and 16 admin/internal pages now load lazily instead of shipping
on every page including the public `/dfm-check` tool. A Cloudflare Pages
`_headers` file for long-lived immutable caching on hashed assets.
`InternalQuoteBuilder.tsx` migrated onto `useReferenceData.ts` — caught a
real subtlety doing it: some reads happen inside async callbacks that
need the live value at resolution time (racing a fetch), not a stale
render-time closure, so those specific call sites use
`queryClient.getQueryData()` instead of the hook directly, deliberately
avoiding reintroducing staleness into real pricing behavior. Confirmed
zero real readers before deleting `internalQuoteStore`'s two dead arrays
and their four orphaned actions, and before deleting all 176KB of
`.backup_design/`.

**`apps/slicer-service` (6 commits, 140/140 passing)**: removed the `-v`
CuraEngine flag entirely after confirming (by grep) nothing actually
parses verbose-only output — likely the real root cause of the memory
crash, not just a contributing factor; added a best-effort 350MB
`RLIMIT_AS` cap on the CuraEngine child (POSIX-only, guarded). Offloaded
the blocking slice call to a thread and proved `/health` stays responsive
during a slice with a real timed test, not just a code trace. A startup
sweep for stale temp files from crashed requests (deliberately safe
because it only runs once, before the process serves its first request).
A post-slice sanity check rejecting near-zero geometry that would
otherwise silently "succeed." Cached the `.def.json` inheritance-merge
step (mirroring an existing fix on a sibling module) and eliminated a
redundant STL re-parse in `_rotate_stl` (careful to copy the mesh before
mutating, so the caller's own object is never silently altered). Wired
a previously-dead per-infill-pattern multiplier table into real use. A
new `M83` (relative-extrusion) G-code directive now raises a clear error
instead of silently computing wrong values. `.3mf` uploads now get a
clear `415` instead of a generic `400`/backend `500` — documented as a
deliberate scope choice (real conversion is a separate, bigger feature),
not a full fix.

**`apps/dfm` submodule (7 commits in its own repo, pushed to
`FracktalWorks/DFM-Engine` directly — 73/73 passing, then the parent
repo's submodule pin bumped to `30413a8`)**: the two most consequential
fixes both got real before/after measurements, not just code review.
Auto-orient's ray-index rebuild — the audit's #1 suspected OOM
contributor — turned out to have a subtly different root cause than
originally described (the expensive step is the embreex BVH build,
lazily triggered on first ray query, not the `RayMeshIntersector`
constructor itself); fixed by holding the original mesh fixed and
transforming rays into its frame across all ~43 candidate poses instead
of re-copying and re-rotating the mesh each time — mathematically exact,
not an approximation. Measured: 42 real BVH builds (3.56s) → 1 build
(1.63s) on a 20,480-face mesh, confirmed by reverting the fix and
re-timing. Threadpool-offloading the check endpoints was measured the
same way: `/health` during a slow analysis went from 1 response in 2.6s
to 53 responses averaging 11ms. Also: the Trapped Cavities severity
formula (still raw-count-based, the exact bug class already fixed
elsewhere in this engine) now scales with trapped-volume ratio instead;
Phase 1 of process-family-aware DFM thresholds (an optional
`processFamily` param, defaulting to `"fdm"` for full backward
compatibility, covering Wall Thickness and SLA's Overhang/Bridge Span
numbers — deliberately NOT disabling FDM-only checks for powder-bed
processes yet, that's Phase 1.5, out of scope here); a pathological-mesh
safety cap on `cavity.py`'s boundary-loop walk, matching an existing
pattern on two sibling checks; in-flight request coalescing so two
near-simultaneous uploads of the same file don't both pay the full
analysis cost; and two doc-staleness fixes (a false "auto-orient calls
slicer-service" claim corrected in 4 places once the search started,
and a stale reference to a deleted `railway.json`).

**Held back, still not started**: real per-variant quality profiles
(needs physical printer-speed data), the split-plan for oversize parts
(needs a schema/UX decision), seeding real per-material DFM thresholds
(needs Pavan's shop calibration numbers) — all genuinely blocked on
non-code inputs, not skipped for lack of trying.

---

## 2026-08-20 — agent-crew wave 1: 5 parallel coding agents, ~25 real bugs/gaps fixed across backend and frontend

Pavan's call: rather than wait for the human team to pick up the batch of
findings from the full-codebase audit and the DFM-sequencing/guest-checkout
research (both same day), execute the code-level ones directly via 5
parallel coding agents, each scoped to a non-overlapping file cluster.
Functional testing, credential signups, and the Render tier decision
stayed with the human team throughout — not something an agent should
self-verify.

**Coordination note**: isolated git worktrees (the intended mechanism for
letting agents run truly in parallel without touching each other's files)
failed structurally in this environment (a `core.worktree` redirect issue
inside `.claude/worktrees/`) — fell back to a shared working directory
with strict, non-overlapping file-scope assignments per agent instead.
This worked, but not for free: three of the five agents independently hit
and self-corrected a shared-git-index collision (a bare `git commit` or
`git add` briefly sweeping in a sibling agent's staged-but-uncommitted
files). Every instance was caught before landing badly — each agent
verified its own commits via `git show --stat`/`git diff` afterward and
recovered non-destructively — but it's a real hazard of this fallback
mode worth knowing about if it's used again. Worktree isolation should be
retried (and its root cause fixed) before running a similarly-sized batch
again.

**What the five agents covered** (full task-level detail in each agent's
own commit messages — `git log`, look for the batch starting after
`37139814`):
- **Backend, customer/orders/auth cluster**: the guest-checkout →
  account-linkage fix (email-matching, extends `fd848f2f`'s pattern to
  orders), the legacy checkout path now delegates to the shared,
  race-safe `create_order_from_quote_lines` instead of its own inline
  copy, `remove_item_from_order`'s missing Paise recompute, a real fix
  for the `Order.subtotal` lost-update race (a DB transaction + Prisma
  atomic `increment`, reusing the same `db.tx()` pattern already proven
  in `projects.py`), login rate limiting (per IP+email, in-memory,
  matching `apps/dfm/rate_limit.py`'s existing design), the optional
  create-password-at-checkout feature, and pay-later admin-flag gating.
- **Backend, pricing/engine_config/DFM cluster**: the `create_dfm_rule`
  `processFamily` bug, the `dfm-rules` list filter bug, admin CRUD
  auth/redaction gaps (materials/machines/processes/infill/precision),
  the DFM-threshold `EngineSetting` divergence, parallelized the
  slicer+DFM calls in `/pricing/calculate` (was sequential, roughly
  doubling latency), and threaded `material_key` into
  `analyze_with_dfm_engine()`. **The dead `clearance` field was removed
  entirely** rather than patched with a fabricated measurement — traced
  the only candidate data source and confirmed it's already fully
  consumed by a different check (`powder_escape`); reusing it as
  "clearance" too would have been a mislabeled duplicate, not a real fix.
- **Frontend, `InlinePartCard`/`CustomerHomePage`**: fixed the live
  Confirm-gate bug (stale upload-time DFM badge blocking a part that
  genuinely passes the real Calculate-time check) — and, tracing further
  than the original scope, found that `InlinePartCard`'s own "place
  order" button is dead code; the real order-placing gate lives in
  `CustomerHomePage.tsx` and had the identical staleness bug, fixed
  alongside it since the first fix would have accomplished nothing
  without it. Also added the post-material-selection DFM re-check,
  deduped the DFM auto-orient apply/revert triple price-call bug, fixed
  a blob-URL leak.
- **Frontend, `CheckoutPage`**: fixed the `CheckoutItemThumbnail`
  remount-per-keystroke bug (was a nested component definition), a blob-
  URL leak, the create-password-at-checkout frontend half, and
  consolidated the hardcoded 18% GST into one shared constant.
- **Frontend, `ModelViewer`/app-wide**: fixed the stale STL-load race
  (plus an incidental geometry-disposal leak found along the way), added
  a real `ErrorBoundary` (app root + a narrower one around the 3D viewer
  specifically, keyed to the file so it recovers on a new upload), and
  migrated 5 admin pages off `adminStore.ts` onto the previously-unused
  `useReferenceData.ts` react-query hooks — catching a real latent bug in
  the process (the hook's data mapper was missing 4 machine fields the
  edit form needs; migrating without noticing would have silently blanked
  them on save).

**A real cross-agent contract bug, found and fixed at orchestrator-level
integration review, not by either agent alone**: the backend and frontend
agents building the create-password-at-checkout feature worked from the
same design doc but never saw each other's exact code. The backend
returned `accountCreated`/`accountExists`/`accessToken` (camelCase, no
`user` object); the frontend was built against `access_token` + `user` —
which turned out to be the *actually correct* choice, since that's the
exact shape every other auth surface in this app already uses
(`LoginPage.tsx`, `RegisterPage.tsx`, `AdminLoginPage.tsx`,
`InternalLoginPage.tsx`, all via `setCredentials(token, user)`). Fixed by
correcting the backend to match its own app's established convention,
not the other way around — found by directly grepping for how every
other login/register response is actually consumed, not by guessing.

**Verification, done by the orchestrator after all 5 agents reported
back**, not taken on trust: reviewed the diff of the two highest-risk
changes by hand (the transaction/atomic-increment race fix, the rate
limiter), confirmed `db.tx()` is a real, pre-existing pattern and not a
hallucinated API, then ran the full suite on the fully merged result —
**160/160 backend tests, 45/45 frontend tests, `tsc -b` clean**. Every
agent was explicitly instructed to reproduce the original bug before
claiming a fix, report exact test counts, and say plainly when something
couldn't be verified rather than asserting success — several did exactly
that (e.g. the concurrent-write race fix's true Postgres-level
serialization genuinely can't be proven by an automated test against a
shared dev DB, and was reported as such rather than glossed over).

25 commits total (5 agents + 1 orchestrator integration fix), all local
at push time, then pushed to `main` together as one reviewed batch —
deliberately not pushed incrementally per-agent, so nothing partially-
verified ever reached the deployed branch.

**Held for a second wave, not started**: the DFM auto-orient/Trapped-
Cavities fix and DFM per-process Phase 1 (cross-repo, the `DFM-Engine`
submodule), the `.3mf` upload bug and real per-variant quality profiles
(needs physical printer-speed data a coding agent shouldn't fabricate),
invoice PDF generation.

---

## 2026-08-17/18 — auth session hijacked across tabs, a 5-day zero-margin pricing window, a near-miss doc revert

**Auth session hijacked across browser tabs, fixed `725bc36`.** A single
shared `localStorage` key across customer/internal/admin portals meant
logging into any one portal in one tab silently hijacked every other open
tab's session. Fixed with two independently-persisted auth stores. (A
live two-tab browser re-test to fully close this out was still open as of
this entry — folded into the guest-auth-gate regression testing in
`docs/TEAM-TASKS.md`'s PROD END-TO-END TESTING v2 section once PR
#173/#174 replaced the auth flow this touches.)

**`default_margin_percent` sat at 0% in the live DB for ~5 days
(2026-08-12 to 2026-08-17)** — every real quote in that window priced at
bare cost, zero markup. Root cause was almost certainly incidental live
testing of admin config earlier in a session. Fixed by resetting to the
documented 25% value. No audit trail exists to confirm who/what was
affected — if any real orders were placed in that window, they were
undercharged; this is the exact gap an `EngineConfigAudit` table (schema
exists, nothing reads/writes it yet) is meant to close.

**Near-miss**: a PR briefly reverted `docs/TEAM-TASKS.md` to a much older
state when merged, wiping several days of sections. Caught and restored
same-day — a reminder that a doc revert inside a code PR is easy to miss
during a code-focused review.

## 2026-08-19/20 — full deployed-stack flow verification (customer + internal), 5 more real bugs found and fixed, nav/perf cleanup

Drove the complete deployed flow end to end as both a customer (upload →
DFM → price → checkout → guest order status) and internal staff (using
real credentials — fetch order → build quote → send → verify status
lifecycle) directly against the live Render/Cloudflare deploy, not
localhost. Five real, previously-undocumented bugs surfaced and were
fixed live the same pass, plus one small nav cleanup:

- **Order item filename was a SHA-256 hash, not the real filename**
  (`a798474c`). `OrderItem.fileName` was set directly to
  `QuoteLineItem.geometryHash` in both order-creation paths (`customer.py`
  checkout and the shared `create_order_from_quote_lines`) — the actual
  uploaded filename never made it through. Surfaced in the internal Items
  list, `CheckoutItemThumbnail`, and the production-handoff email, where
  the print team needs the real name. Both paths now resolve
  `UploadedFile.originalName` via the same `geometryHash` lookup
  `send_order_to_production` already used, falling back to the hash only
  if no row matches. 100/100 backend tests green.
- **Duplicate-quote warning false-positived on every single order**
  (also `a798474c`). `InternalOrderDetail`'s "Approve & Create Quote"
  duplicate check counted *all* `quoteLineItems`, but every order already
  has one auto-created by the customer's own checkout pricing with no
  `statusActorId` — so it would have warned on every order ever placed,
  staff-touched or not. Now counts only quotes with `statusActorId` set
  (real staff-created quotes), matching the signal `reviewedByStaff`
  already uses. Caught live: a freshly-placed order already showed 1
  `quoteLineItem` before any staff action.
- **Six more real bugs from the same live diagnosis pass** (`a37754eb`):
  project list/detail showed `Project.totalPrice` (a field the real
  customer flow never populates) instead of summing real item prices —
  now sums from items. `POST /quotes/{id}/send` had no fallback to a
  linked *order's* customer email (only the quote line's own customer or
  a linked project) and didn't even nest `order.customer` in its Prisma
  include — a quote built against an order without a directly-resolved
  `customerId` silently "sent" to nobody; now falls back correctly and
  the endpoint returns `emailSent`/`recipientEmail` so staff see a real
  failure instead of a false success. "Approve & Create Quote" had no
  idempotency check against plain `POST /quotes/` — repeat-clicking
  silently duplicated a quote; now warns with the existing count first
  (not a hard block — genuine re-quotes are a real workflow). The
  customer-facing order tracker (`OrderPage.tsx`) and `types/customer.ts`
  used `OrderStatus` values that never existed on the real 11-value
  backend enum — rendered as "nothing reached" for almost every real
  order; both now match the schema, with a banner for the 4
  payment/terminal states that aren't points on the fulfillment line.
  Staff's status dropdown only offered the 7 fulfillment values, with no
  way to manually recover an order stuck at `pending_payment` after a
  failed webhook — now offers all 11. The Razorpay webhook handler
  silently dropped `payment.failed` entirely (`Payment` row stayed
  "pending" forever) — now marks it `failed` as an audit record, without
  touching `Order.status` (a deliberate staff call, not automatic). Guest
  order-confirmation email had no link back to the order and promised a
  follow-up email that doesn't exist — now includes the real
  `/order/{id}` URL and drops the false promise. 100/100 backend tests,
  38/38 frontend tests green.
- **Internal portal: duplicate quote submissions + zero caching**
  (`db150765`). Neither the Save Draft/Send-to-Customer button pair
  (top bar or sidebar, both visible simultaneously) disabled while a save
  was in flight, and `saveQuoteToBackend` had no reentrancy guard — a
  double-click fired two full unguarded `POST /api/quotes/` creates, no
  backend idempotency check either. Fixed with a synchronous ref-based
  guard plus disabling all four buttons during a save. Separately: every
  internal list/detail page did a raw `fetch()` on every mount with zero
  caching — `InternalDashboard` and `InternalQuotesList` independently
  re-fetched the identical `/api/quotes/?limit=200` on every navigation.
  A react-query layer (`useReferenceData.ts`) already existed but was
  wired to nothing on the internal side. Added `useInternalData.ts`
  (quotes/orders/projects list + detail queries, 30s staleTime,
  invalidation helpers) and rewired all 7 internal list/detail pages plus
  `InternalQuoteBuilder`'s post-save invalidation onto it. 38/38 frontend
  tests green, `tsc -b` clean.
- **"Projects" sidebar item was unlabeled/confusing** (`e4425a76`,
  2026-08-17). It's the `needs_help` lead queue (DFM-failed or
  consult-flagged uploads before becoming a real `Order`), not obvious
  from "Projects" alone — added a hover tooltip.

None of these five fixes had been recorded in `TEAM-TASKS.md` before this
entry — found and fixed live during a deploy-verification pass that
predated the doc's usual "find it, log it, then fix it" order. Backfilled
here now that the doc is being reconciled against real state
(2026-08-20 TEAM-TASKS.md cleanup pass).

---

## 2026-08-11 (even later) — extracted PR #126's one other real feature (customer supports toggle) and landed it by hand

Follow-up to the PR #126 review below: besides `ParameterSet`/
`EngineConfigAudit` (already landed), the branch's commit history had one
more genuinely clean, valuable, not-yet-on-`main` feature —
`aea877a9 feat(frontend): add customer-facing supports toggle in part
config (CRIT-12)`. Confirmed it was real and missing: `main`'s
`InlinePartCard.tsx` still hardcoded `supportEnabled: true` with the
comment "There's still no real UI toggle for this" (dated 2026-08-10).

Could not cherry-pick the commit directly — it's based on a version of
these files from before today's material-catalog and stale-project fixes,
so applying it verbatim would conflict with or silently undo that work.
Re-implemented the same feature by hand against current `main` instead:
`supportEnabled` threaded through `types/customer.ts`'s `JobItemConfig`,
`InlinePartCardProps`, `CustomerHomePage.tsx`'s prop pass-through, and
`customerJobStore.ts`'s pricing-call config (mirroring the existing
rotation-persistence pattern, since this call fires independently of
`InlinePartCard`'s own Calculate button, same reasoning as rotation's own
comment there) — plus the actual checkbox UI under the Density step,
defaulting on (unchanged existing behavior) with a "(Supports)" /
"(No Supports)" label.

Also brought over the branch's small, isolated Node 22+ `localStorage`
mock for `test/setup.ts` (harmless, test-only, several stores use
zustand's `persist` middleware which reads/writes `localStorage` on every
render).

**Verified live**, not just compiled: drove the real upload → FDM →
Density flow with Playwright. Screenshot confirmed the checkbox renders
correctly, defaults checked, and updates the summary label; a scoped
interaction test confirmed unchecking it actually flips the tracked
state. `tsc -b` clean, full frontend suite (21 tests) green.

**Deliberately left out of this extraction** (still only in PR #126, not
on `main`): the `engine_config.py`/`machine_selection.py` cosmetic-only
diffs (trivial, not worth the risk of touching those files again right
now) and the `package-lock.json`/`TEAM-TASKS.md` changes (auto-generated
lockfile noise and a doc rewrite that would conflict with the current
restructured version, respectively).

---

## 2026-08-11 (latest) — PR #126 reviewed, not merged (would have dropped 9 real QuoteLineItem columns); ParameterSet/EngineConfigAudit landed safely instead; a second, unrelated undocumented-schema gap found and left alone

Asked to review PR #126 (`fra-ops` → `main`, Sandhanam) and finish its
pending work. Did not merge it — found real danger before finishing the
review, not after:

**PR #126 is unsafe to merge as-is.** Its branch history (`fixed-conflict`,
`fix-all the isuue on pr`, `revert TEAM-TASKS`) shows a series of botched
rebase attempts. Buried inside the otherwise-legitimate schema commit, its
`schema.prisma` diff **deletes 9 real, currently-active columns** from
`QuoteLineItem` — `geometryHash`/`slicerJson`/`configJson`/
`engineSnapshotJson`/`engineVersion`/`expiresAt`/`dfmVerdict`/`dfmScore`/
`dfmAnalysisJson` — confirmed present and load-bearing on current `main`
(`configJson` is what `customer.py`'s order confirmation reads back;
`dfmScore`/`dfmVerdict` are the server-side DFM checkout gate). The rest
of the PR also reverts several already-shipped fixes still live on `main`:
the `resolvedMachine` response field, a crash guard in `customer.py` for a
real 500 on order confirmation, and richer DFM-measurement handling in
`pricing.py`. Left the PR open, unmerged, for Sandhanam to rebase properly
rather than closing it out from under him.

**The one real, valuable, isolable piece — `ParameterSet` +
`EngineConfigAudit` (his own assigned TEAM-TASKS.md item 0) — landed
separately and safely.** Re-added both models by hand against current
`main`'s actual schema (not copied from the PR's diff, which was scoped
against a divergent branch state). While generating the migration,
`prisma migrate diff` against the live DB surfaced something much bigger
than the PR itself: **the live dev database already has both tables**,
byte-identical in shape to what was just hand-written — meaning this
exact migration was already run against the shared DB from some point in
the PR's branch history, just never committed to git. Reconciled instead
of reapplying: wrote the migration file to match reality, applied it via
`prisma db execute` (got "already exists" — confirming it), then
`prisma migrate resolve --applied` to register it in Prisma's tracking
table without re-running the DDL. `prisma migrate status` now clean,
`prisma generate` regenerated the client, 86/86 backend tests pass.

**Second, separate, more concerning discovery found via the same diff,
deliberately NOT touched**: the live database also has a `payments`
table, a `PaymentStatus` enum, and integer-paise money columns
(`totalPricePaise` etc.) on `orders`/`order_items`/`project_items`/
`projects`/`quote_line_items` — **none of which exist in any commit on
any of this repo's 43 branches** (checked via `git log --all -p` across
every branch tip and full history — zero matches for "Payment" or
"Paise" in `schema.prisma` anywhere). Investigated before acting, per the
founder's explicit call: `payments` has 0 rows, `orders.totalAmountPaise`
is null/zero on all 10 real orders — unused scaffolding, not live data,
so the immediate risk is low. Shape matches exactly what `TEAM-TASKS.md`
already describes as unbuilt (`Sandhanam item 0.5` payment schema,
`Aniket's P0-3` money-as-integers) — almost certainly one of them
starting that work directly against the shared dev DB and never
committing it, not malicious, but a real process gap (this is the second
undocumented-live-schema incident found this session, after PR #126's
near-miss). **Left completely untouched** — a full-schema `migrate diff`
at this point would have proposed dropping all of it, which is exactly
the trap avoided here by hand-writing the ParameterSet/audit migration
instead of running the automated diff. Needs the founder to check with
Aniket/Sandhanam on intent before anyone decides to adopt it into
`schema.prisma` or roll it back.

---

## 2026-08-11 (later) — orphaned local project references never self-healed; pricing failures were undiagnosable without a live repro every time

Founder hit a fresh pair of errors during live order-flow testing:
`GET /api/projects/b23306e0-...` 404, immediately followed by two
`POST /api/pricing/calculate` 400s for `tooltrace-export (13).stl`. Same
shape as the previous session's `e22e2c70` incident — a second, different
project id, same symptom. Confirmed via direct DB query: neither project
ever existed as a `Project` row, despite being referenced as a real,
synced project client-side.

**Root cause of the orphaned reference, found by reading `projectStore.ts`
in full**: `patchBackend` already has self-healing on a 404 — clear the
stale `backendId`, then call `syncToBackend` to re-create the project.
`fetchProjectFromBackend` (the function `CustomerHomePage.tsx`'s
project-load effect actually calls) has the *same* 404 handler but only
does the first half — clears `backendId`, never re-syncs. Once a
project's backend reference goes stale (the backend log shows a real
Postgres connection reset around the relevant timeframe — `Error { kind:
Io, cause: ConnectionReset }` — consistent with a request landing right
as a connection dropped), it stayed permanently orphaned: every future
load hit the same dead reference and 404'd again, forever, with nothing
to repair it. Fixed by mirroring `patchBackend`'s recovery in
`fetchProjectFromBackend`'s 404 handler — resolve the local project's own
id and call `syncToBackend` on it, same as the working path already does.

**Separately, the actual `/pricing/calculate` 400 for this file couldn't
be pinned down** because the only thing ever logged was the raw
`AxiosError` object — every prior investigation this pass needed a live
Playwright repro just to learn what `pricing.py` actually rejected
(`response.data.detail`). That's now fixed at the source instead of
worked around again: `customerJobStore.ts`'s `calculateItemPricing`
catch block prints the real `detail` field directly, plus the item's
`materialId`/`processId` at the time of the failed call, in one
plain-text console line — no expanding a collapsed error object required
next time this happens.

`tsc -b` clean, full frontend suite (21 tests) green.

---

## 2026-08-11 — real root cause of the recurring pricing 400s: the customer material wizard was built against a hardcoded catalog that doesn't match the database

The previous two passes (stale `configsLoaded` race, `quoteLineId` gap) were
real bugs and correctly fixed, but didn't explain why fresh, never-before-
seen files (`boomerang.stl`, then repeat failures on both it and
`laptop-stand.stl`) kept 400ing intermittently even after those fixes
shipped. Stopped guessing from code reading alone and drove the actual
customer flow end-to-end with Playwright (headless browser, real upload,
real UI clicks) against a locally restarted backend + frontend, since
static analysis and DB-replay had both been exhausted without finding a
live discrepancy — replaying the exact DB-persisted config for both
flagged files kept succeeding (200) in isolation, which only made sense if
the *live* selection process itself was producing something different
from what ended up persisted.

**Found while reading `InlinePartCard.tsx`'s material-selection handlers
(lines ~1080-1155, both the "pick a process" default and the material
`<select>`'s `onChange`)**: the customer-facing wizard renders its material
list from `apps/frontend/src/lib/processConfig.ts`'s hardcoded
`FDM_MATERIALS`/`SLA_MATERIALS`/`SLS_MATERIALS`/`MJF_MATERIALS` arrays — a
UI-only catalog that was never reconciled against the real `Material`
table. Whichever entry the customer picked, the code tried to resolve it
to a real database material by exact case-insensitive name match; on any
miss it silently fell back to `materials[0]?.id` — an arbitrary DB
material, not the one displayed or selected.

Cross-checked the hardcoded FDM list (15 entries) against the live DB's 13
active materials: only 5 names actually match (PLA, ABS, PETG, Nylon, PC).
The other 10 — including plain **"TPU"** (the DB only has "TPU 95A"/
"TPU 85A", never bare "TPU"), PEEK, both ULTEM variants, and every FR/*
variant — have zero corresponding database row and were *guaranteed* to
hit the fallback. Worse: **SLA, SLS, and MJF have zero real materials in
the database at all** (all 13 active rows are `family: fdm`), so every
material under those three processes hit the same fallback unconditionally
— though those actually 400 earlier, on "Unknown process", since only one
Process row ("FDM") exists at all today.

The fallback's real-world behavior was **non-deterministic by design**:
`materials[0]` depends on unordered Postgres query results, not a stable
sort. When the arbitrarily-substituted material happened to still be
`family: fdm`, the customer was silently charged for the wrong material
with no error at all. When it happened to land on a different family (or,
for SLA/SLS/MJF, the process itself didn't resolve), it 400'd. Same two
files, same customer action, different outcome each retry — exactly the
symptom reported.

**Fix, structural rather than patched**: `processMaterials` in
`InlinePartCard.tsx` is now derived directly from the real `materials`
prop (the live DB-backed array from `useAdminStore`), filtered by
`family` matching the selected process — not from `processConfig.ts`'s
catalog. `materialId` is set to the real database id the moment a
material is picked; there is no name-matching step and no fallback left
to silently substitute anything. A process with zero real materials
(SLA/SLS/MJF today) now honestly shows "No materials are configured for
this process yet" instead of offering 20 materials that were never going
to price correctly. The same `mat?.id || (materials[0]?.id || '1')`
anti-pattern also existed in `CustomerHomePage.tsx`'s project-resume
reconstruction (a second, independent instance of the identical bug) —
fixed there too: an unresolvable saved material now correctly falls back
to the real "not a material yet" sentinel (`'1'`, already understood by
`customerJobStore`'s `materialIsReal` guard) instead of guessing.

**Verified live, not just read**: restarted the backend (found it had
actually crashed independently, unrelated to this bug — now back up) and
the frontend dev server, then drove the real upload → pick FDM → select
material flow with Playwright. Confirmed: (1) the default material
auto-selected after choosing FDM is now "TPU 95A" — a real material — not
the old hardcoded "TPU" that never matched anything; (2) the material
dropdown lists exactly the 13 real database materials (TPU 95A, TPU 85A,
PVA, PLA, PETG, PC, Nylon, HIPS, CPE, Carbon Fiber, Breakaway, Aquatek
BVOH, ABS) with zero phantom entries. `tsc -b` clean, full frontend suite
(21 tests) green.

**Known separate gap, not fixed here**: `slicer-service` (8002) and the
`dfm` submodule service (8006) were not reachable in this test environment
during verification (DFM report / slicer estimate both failed in the
Playwright run) — worth confirming those are actually up wherever real
customer traffic hits, since this fix only closes the material-selection
layer; a part still needs a live slice to price at all.

---

**Purpose:** the historical record of completed work, split out of
`docs/TEAM-TASKS.md` on 2026-07-31 so that doc can stay 100% pending/
actionable. This file only grows — nothing here needs to stay "current,"
it's a record of what happened and why, for whoever needs the context
later (a new team member, a "why is this table shaped like this" question,
or reconstructing a decision's rationale). Newest entries at the top.

---

## 2026-08-10 (evening) — Aniket batch: product decisions confirmed, orientation badge fix, money-as-integers migration, internal portal testing

**Product decisions confirmed with Pavan (Task C):**
- DFM orientation UX default: **manual by default, auto-orient available
  via toggle**. This was an engineering judgment call that had never been
  explicitly confirmed — now recorded as the intended behavior.
- A1.7 screen recording requirement: **waived by Pavan** — not required
  as acceptance evidence. Recorded in `TEAM-TASKS.md` so future audits
  don't reopen this.

**InlinePartCard orientation badge re-hydration fix (Task D):**
- Added `rotationXDeg`, `rotationYDeg`, `rotationZDeg` optional fields to `JobItemConfig` and `InlinePartCardProps`.
- Initialized `appliedOrientation` state in `InlinePartCard` from the persisted configuration on mount/remount.
- Updated `handleApplyOrientation` and `handleRevertOrientation` to persist rotation changes back to `item.config` via `onConfigChange`.
- Passed `rotationXDeg/YDeg/ZDeg` from `item.config` in `CustomerHomePage.tsx`.
- **Result:** The visual "Applied ✓" badge now re-hydrates properly on page navigation and component remount without re-invoking DFM auto-orientation.

**P0-3 Money as integers (Task A):**
- Created `app/services/money.py` with `to_paise()`, `from_paise()`, and `format_inr()` helpers using `Decimal(..., ROUND_HALF_UP)` for exact commercial rounding.
- Added 11 integer minor unit (`*Paise`) fields to `Order`, `OrderItem`, `QuoteLineItem`, `Project`, and `ProjectItem` in `schema.prisma`.
- Updated `pricing_engine.py` to return `*_paise` fields for `total_price`, `unit_price`, `shipping_price`, `margin_price`, `calculated_price`, and all 4 `break_down` terms.
- Updated `pricing.py` and `customer.py` to persist `*Paise` fields on `QuoteLineItem`, `Order`, and `OrderItem` creation.
- Added frontend helper `apps/frontend/src/lib/money.ts` (`toPaise`, `fromPaise`, `formatINR`).
- Added unit tests in `test_money.py` and updated `test_pricing_engine.py`. All 112 backend tests green.

**Internal portal functional testing checklist (Task B):**
- **Quote builder**: Manual machine (`machineId`), material (`materialId`), and process (`processId`) overrides pass through `pricing_engine.py` resolution chain; calculation succeeds and stores both rupee and paise breakdowns.
- **Quote lifecycle**: `QuoteLineItem.status` transitions (`draft -> sent -> accepted/rejected`) verified. `PATCH /api/quotes/{id}/status` enforces role gating (`_assert_quote_owner` for customers, staff override for `internal`/`admin`) and idempotency (tested in `test_quote_status.py`).
- **Internal orders**: `GET /api/customers/orders/all` and `GET /api/customers/orders/{id}` load correctly with appropriate role-scoped access control (CRIT-2, CRIT-10, CRIT-11).
- **DFM fail-filter routing**: `evaluate_dfm_policy` checks all 8 DFM metrics (`thin_wall`, `manifold`, `overhang`, `support_burn`, `oversize`, `trapped_volume`, `powder_escape`, `clearance`). Server-side DFM threshold (`score < 30` or `action == 'block'`) in `customer.py` refuses order placement with structured errors.

---
## 2026-08-10 (latest) — laptop-stand.stl 400: a resumed project's material can be reconstructed from a stale localStorage snapshot, not the live backend

Founder reported a fresh `/pricing/calculate` 400 for `laptop-stand.stl`
right after the previous quoteLineId fix landed. Root-caused by direct
reproduction rather than guessing:

1. Queried the live DB for this file's `ProjectItem` row directly:
   `materialName: "PETG"`, `infillPercent: 50`, `unitPrice/totalPrice:
   1580.29`.
2. Re-uploaded the actual file and replayed the exact reconstructed
   config (`materialId=<PETG's real id>`, `precisionId: "2"`,
   `infillPercent: 50`) against the live backend directly — clean `200`,
   `total_price: 1580.29`, matching the DB row exactly. So the file, the
   material, and this project's persisted config are all completely
   healthy — the 400 the founder saw was not reproducible from the DB's
   own data.
3. That meant the browser sent something the current backend didn't
   recognize even though the reconstruction code (`CustomerHomePage.tsx`'s
   `applyProjectToJobStore`) looks up the material by name correctly
   (`materials.find(m => m.name === item.materialName)`). The remaining
   explanation: `adminStore`'s `materials` list is a `persist`-backed
   zustand store — on a fresh page load it hydrates synchronously from
   whatever was last saved to localStorage, which can be **stale**
   relative to the live DB (materials were in fact edited earlier today,
   08:35-08:36, in a separate session). The reconstruction effect's guard
   was `if (materials.length === 0) return` — satisfied immediately by
   the stale hydrated cache, well before `fetchConfigurations()`'s real
   network fetch resolves and overwrites it with fresh data. Once
   `currentJob.id` is set from that first (possibly stale) pass, an
   early-return a few lines up means the effect never redoes the
   reconstruction even after fresh materials arrive — so a stale-cache
   race right after a hard reload can permanently bake a materialId the
   live backend no longer recognizes into that session's job state.

Fixed at the source rather than patching the symptom: added a
`configsLoaded` boolean to `adminStore` (`apps/frontend/src/store/
adminStore.ts`), set `true` only once `fetchConfigurations()`'s real
network round-trip resolves, and explicitly excluded from the persisted
snapshot (`partialize`) so it always rehydrates back to `false` on a
fresh load — `materials.length > 0` can never stand in for "this is
fresh" again. `CustomerHomePage.tsx`'s project-reconstruction effect now
gates on `configsLoaded` instead of `materials.length`, and its
dependency array picks up `configsLoaded` so it correctly waits for the
real fetch before ever touching a resumed project's material config.

`tsc -b` clean, full frontend suite (21 tests) green.

---

## 2026-08-10 (even later) — staff login routing bug + unnecessary admin-only 401 on every page load; confirmed customer signup can't reach staff roles

Founder reported a console 401 on `/api/admin/engine/machine-materials`
on every page load, and separately noticed `/internal` always redirects to
`/admin/login` instead of `/internal/login`, asking whether both staff
login endpoints were still live and whether a customer could self-register
into a staff role. Investigated all three before writing any fix, per the
founder's explicit ask to plan before flagging as a server issue.

**401 noise (not a security gap)**: `App.tsx`'s root mount effect calls
`fetchConfigurations()` unconditionally for every visitor, which included
a call to `/admin/engine/machine-materials/` — `engine_config.py`'s entire
router requires `role=="admin"` (real internal pricing economics), so
every anonymous customer's browser fired a request that could never
succeed, logged as a `console.error`. Backend was already correctly
rejecting it. Confirmed `machineMaterials` state is read only by the
admin-only `AdminMachineMaterials.tsx` page, so the fetch is pointless for
anyone but a logged-in admin. Fixed: gated behind
`useAuthStore.getState().user?.role === 'admin'`.

**`/internal` → `/admin/login` (real routing bug)**: `/internal` redirects
to `/dashboard`, guarded by `ProtectedRoute allowedRoles={["internal",
"admin"]}`. The guard's unauthenticated branch checked `allowedRoles.
includes('admin')` first — since the merged dashboard's outer guard always
allows admin too, every unauthenticated visit landed on `/admin/login`
regardless of intent, making `/internal/login` unreachable via any
redirect (only usable if bookmarked directly). Backend's `/internal/login`
already accepts both `internal` and `admin` roles (`auth.py`'s
`internal_login`), so it's the correct universal staff landing page; only
routes that are genuinely admin-exclusive (nested children like
`/dashboard/materials`, allowedRoles=["admin"] only, no "internal") should
land on `/admin/login`. Fixed by reordering the check: `internal` before
`admin`.

**Customer self-registration into staff roles — verified, not a bug**:
`/api/auth/internal/register` and `/api/auth/admin/register` both require
an existing admin's JWT (`dependencies=[Depends(require_role(["admin"]))]`,
`auth.py:254,353`) — a customer or anonymous visitor hitting
`/internal/register` or `/admin/register` in the browser and submitting
the form gets a 401/403 every time; no account is ever created. This was
already correctly enforced (CRIT-7, per `seed_admin.py`'s own docstring),
not something this pass needed to fix.

**Real remaining gaps, not fixed this pass** (operational/UX, not code bugs):
the DB still has zero admin accounts (confirmed via this file's
2026-08-08 entry, still unrun) — `seed_admin.py` is still the founder's
own step to run for real before `/admin/login` or `/internal/login` can
work for anyone. And once an admin exists, there is no in-app link to
`/internal/register`/`/admin/register` anywhere in `DashboardLayout.tsx`'s
sidebar — adding a teammate is a type-the-URL-while-logged-in workflow
today, not discoverable from the UI. Worth a small "Team" entry point on
the Admin Settings page as a fast-follow, not urgent.

`tsc -b` clean, full frontend suite (21 tests) green.

---

## 2026-08-10 (very very late) — root cause of the "unpriced item" bug: a resumed project's price has no quoteLineId behind it, ever

Direct follow-up to the previous entry's Bug 2 — the founder supplied the
actual `project_items` DB row for the file the new guard was blocking
(`strong_universal_wall_hook_vcd`). It had real `unitPrice`/`totalPrice`/
`dfmScore` data but **no `quoteLineId` field at all** — because
`ProjectItem` (`schema.prisma`) never has one; it's a lightweight
autosave snapshot for session-resume/multi-device/lead-routing, not a
real quote record.

Traced to `CustomerHomePage.tsx`'s project-reload path
(`applyProjectToJobStore`, fired whenever a saved project is resumed):
it reconstructs each item's `pricing` object straight from the persisted
`unitPrice`/`totalPrice` fields — which looks like a complete, ready
price on screen (matching exactly what the individual part card showed:
₹794.62, "Confirm" enabled) — but structurally can never carry a
`quoteLineId`, since the source table never stored one. The stricter
guard from the previous fix was correctly catching this real gap, not
misfiring — before that fix, this would have silently reached
`confirm-order` and 422'd the whole order with no explanation.

**Verified the underlying pricing pipeline itself is fine**: uploaded
the founder's actual file directly and priced it with a real material via
a raw request to the live backend — clean `200`, real `quoteLineId`,
₹779.29. The bug was entirely in the reload path, not the file or the
slice.

**Fixed properly**: `applyProjectToJobStore` now detects any
reconstructed item whose `pricing` exists but lacks `quoteLineId` (and
already has a real slice to price from) and silently triggers a
background recalculation for it immediately after the project loads —
the same `calculateItemPricing` path a manual "Recalculate" click uses,
just proactive instead of making the customer discover the gap at
checkout. `tsc -b` clean, full frontend suite (21 tests) green.

---

## 2026-08-10 (very late) — two real live bugs found and fixed via the founder's own browser console output

Two customer-flow bugs, both reproduced and root-caused directly from
console traces pasted live during testing, not from a synthetic
reproduction.

**Bug 1 — an unselected material silently 400'd `/pricing/calculate`.**
`customerJobStore.ts`'s `addFilesToJob` defaults every new job item's
config to `materialId: '1'`/`precisionId: '2'` — long-standing stub
sentinels used consistently across this file and `CustomerHomePage.tsx`,
not something to change here. The bug: an unrelated config-sync effect
(`InlinePartCard.tsx` defaulting `precisionOptionId`) can trigger a real
recalculation through `calculateRealPricing` before the customer has
picked an actual material, sending the placeholder `'1'` straight to the
backend and getting a real `400 Unknown material '1'` — reproduced
directly via a raw request to the live backend. Fixed: `calculateRealPricing`
now checks the attempted `materialId` against the real fetched materials
list (matching by id or name, mirroring `pricing.py`'s own resolution
exactly) before ever calling the API — skips silently (same "not ready
yet" shape as the existing `!file.slicer` guard) instead of sending a
request that was never going to succeed.

**Bug 2 — one unpriced item silently 422'd the whole order.**
`CustomerHomePage.tsx`'s `handlePlaceProjectOrder` already had a
pre-flight guard for unpriced items, but it only checked
`pricing.totalPrice`, not `pricing.quoteLineId` specifically — the exact
field `confirm-order`'s backend model requires as a non-optional string
per item. An item stuck in the Bug 1 failure state (or any other
still-not-really-priced state) could have a defined `totalPrice` from a
stale/partial object while `quoteLineId` was genuinely undefined, slip
past the guard, and get pushed into the order payload as
`quoteLineId: undefined` — 422ing the *entire* multi-item order with no
indication which part was actually the problem. Fixed: the existing
guard now also checks `!pricing.quoteLineId`, and both this guard and the
already-existing DFM-gate guard now name the specific file(s) still
blocking confirmation in the toast, instead of a generic "wait for
calculation" message.

`tsc -b` clean, full frontend suite (21 tests) green.

---

## 2026-08-10 (night) — slicer-service log review: healthy, but noisy; log noise fixed

Founder pasted a stretch of live `slicer-service` container logs for a
health check. Every request in the sample returned `200 OK` (including
`/health`), no tracebacks, no crashes — genuinely healthy. Real, small
finding: `extruders.py`'s `parse_extruder_overrides()` had 4 unconditional
`print("[DEBUG-CHAIN] ...")` statements firing on *every* request with no
log-level gating, plus `slicer.py` logged its `CURA COMMAND` line twice
(once via `logger.info()`, once via a redundant raw `print()`) — real
noise/cost in a production log stream, not gated behind any debug flag.
Fixed: the 4 prints now go through `logger.debug()` (a module-level
logger was added to `extruders.py`, which had none), and the redundant
`print()` in `slicer.py` was removed since `logger.info()` right above it
already logs the identical line. 61/61 affected tests green
(`test_extruders.py`, `test_cura_command.py`, `test_geometry.py`).

Also checked, per a direct question: is the "send the STL + job details
to Fracktory's production side by email, one click" feature described
anywhere in the architecture docs? No — `grep -i "hand-off"` across every
doc under `docs/` found only a *customer*-facing hand-off (routing a
customer whose part fails DFM to chat/call/email support —
`ROADMAP.md` P2-9, `PRICING-ENGINE-SPEC.md` §6.4,
`contracts/orders.md`'s `request-help`). Nothing describes an
internal-to-production handoff. This is a real, undesigned operational
gap, not unimplemented spec — noted precisely as such in
`docs/TEAM-TASKS.md` rather than left ambiguous.

---

## 2026-08-10 (late) — full order→internal→quote→payment workflow live-tested against the target architecture; schema/payment/scaling plan drafted

At the founder's direct request: ran the actual upload → configure →
guest checkout → internal reanalysis → quote list → send → accept
sequence live against the real backend, to check it against what the
target-architecture docs describe. A temporary admin account
(`internal-test@fracktal.in`) was created via `seed_admin.py` to test the
internal side and **deleted immediately after** — the live DB is back to
zero admin accounts, so `seed_admin.py` is still yours to run with real
credentials, nothing here consumed that step.

**What's real**: upload → real DFM analysis → real price (margin/machine
correctly hidden from the customer, verified live — today's earlier fix
holds up end to end) → guest checkout → a real `Order` with real GST
(₹214.75 → ₹253.41 at 18%). Internal reanalysis with a staff JWT
correctly shows `resolvedMachine`/margin now (also verified live).

**What isn't**: `POST /quotes/{id}/send` only flips a status field — no
email or any notification actually reaches the customer (confirmed: zero
email/SMTP code exists anywhere in the codebase, matching the
already-tracked P1-5 gap). `PATCH /quotes/{id}/status` → `accepted` is
the closest existing analog to "customer approves the price," but it's a
data state, not a payment — there is no `Payment` model, no
payment-intent endpoint, no gateway integration at all, and `OrderStatus`
has no payment-related states (`placed/confirmed/in_production/
quality_check/ready/shipped/delivered` only). "Email the STL + details to
Fracktory in one click" doesn't exist in any form — no email
infrastructure exists to build it on yet.

**A structural finding, not just a missing feature**: every call to
`/pricing/calculate` creates a brand-new `QuoteLineItem` — never updates
an existing one. In this test, the customer's checkout and the internal
reanalysis produced two completely disconnected quote lines for the same
file. There is no "quote accepted → order automatically created"
pipeline, contrary to what the older written `orders.md` contract
describes — the customer still has to separately call checkout with a
real `quoteLineId`, exactly like the existing direct flow already does.

**Schema investigation**: `Process` itself is already correctly one
merged table (`family` enum distinguishes technologies) — not the
problem. The real gap is the opposite direction: `PrecisionOption`/
`InfillOption` are flat, global tables with zero per-process scoping, so
every technology is forced to share one FDM-shaped precision/infill list.
This is already fully spec'd as `ParameterSet` in
`docs/PRICING-ENGINE-SPEC.md` §4.2 — confirmed as the concrete next step,
not a new design question.

Full findings, the live API responses, and a proposal-stage plan
(`ParameterSet` adoption, a `Payment`/`OrderStatus` schema addition, and
an async-job-queue recommendation grounded in this session's own observed
20-30+ second synchronous slice times) are in a private internal artifact
(ask for the link). **Nothing has been applied to `schema.prisma`** — per
explicit instruction given this repo's history of DB incidents from
careless migrations (the H2 near-miss, the 2026-08-07 full reset), the
artifact's final section spells out the exact safe migration procedure
for whoever picks this work up.

---

## 2026-08-10 (evening) — auto-orientation investigation: not a DFM accuracy problem, a silent price-drop bug

Prompted directly by the founder reporting "auto orientation doesn't seem
accurate" while live-testing `cassettiera_na_-_cassetto.stl` (the same
file whose earlier `/pricing/calculate` 400 turned out unrelated — see
above).

**DFM's own recommendation logic checked out fine.** `apps/dfm/checks/
orientation.py`'s `auto_orient()` (candidate generation from the largest
planar faces + a 45° grid fallback, scored on overhang% (50% weight) +
estimated support volume (20%) + tip-over risk (20%) + a hard
stability-floor exclusion for any pose that can't physically stand on its
own) is sound on inspection, and its rotation composition order
(`Rz @ Ry @ Rx`) matches `slicer.py`'s own `_rotation_matrix_3x3()`
exactly — no mismatch between what DFM recommends and how the slicer
applies it. For `cassettiera_na_-_cassetto.stl` specifically, DFM
correctly recommends **no rotation at all** (0°,0°,0°) — the part is
already near-optimal as uploaded (0.1% overhang, 91/100 DFM score, 0
support material needed) — so this file isn't actually a case where
orientation *should* change anything.

**The real bug: an applied orientation gets silently discarded by a
second, separate pricing code path.** `InlinePartCard.tsx`'s own
`handleCalculate()` (fired by its Calculate/Recalculate button) correctly
threads `appliedOrientation` into the priced slice — this was fixed
2026-08-08 (see the single-slice-architecture entry earlier in this log).
But `appliedOrientation` lived **only** in that component's local React
state, never persisted anywhere else. Every *other* config change
(material, infill, precision, quantity) fires `onConfigChange` →
`CustomerHomePage.tsx`'s `handleConfigChange` → `customerJobStore.ts`'s
`calculateItemPricing`/`calculateRealPricing` — a **completely separate**
pricing call that never carried rotation fields at all. The moment a
customer applied DFM's recommended orientation and then touched *any*
other config field — an entirely normal interaction — the next
recalculation silently re-priced the as-uploaded, unrotated part, while
the UI kept showing "Applied [X°, Y°, Z°]" and the 3D viewer kept showing
the rotated pose. The price actually charged and the pose actually shown
could diverge with no visible indication anything had gone wrong.

**Fixed at the root**: `appliedOrientation` is now also persisted into
the shared job-item config (`JobItemConfig.rotationXDeg/YDeg/ZDeg`, new
fields) whenever it's applied, auto-applied, or reverted — not just kept
in local state. `customerJobStore.ts`'s `calculateRealPricing()` now
reads and forwards these fields too, so *either* pricing path — the
component's own button or the store's config-change-triggered
recalculation — carries the correct rotation into the real slice.
**Known smaller follow-up, not fixed here**: `InlinePartCard.tsx` doesn't
currently read `rotationXDeg/YDeg/ZDeg` back out of incoming props to
re-hydrate its local "Applied ✓" badge state on a remount — pricing
correctness survives a remount (it reads from persisted config now), but
the visual badge could reset until Calculate is clicked again. Not
chased further given the core bug (wrong price, not just a stale badge)
is what's fixed.

**Cross-checked `cassettiera_na_-_cassetto.stl` against Fracktory as
asked**, real DFM data + both engines, `julia_250`/PLA/Normal/20%/
supports-on, no rotation (matching DFM's own recommendation): Fracktory
27506s/80.83g/905.93mm³ support vs. ours 27355s/80.14g/905.93mm³ support
— support volume identical, time/mass within ~1%, consistent with every
other file checked earlier today.

`tsc -b` clean, full frontend suite (21 tests) green.

---

## 2026-08-10 (latest) — auto machine-selection verified across size/material; margin and resolved machine were leaking to customers, fixed

Two follow-ups to the same-day material reconciliation above, both raised
directly by the founder reviewing that work.

**Auto machine-selection tested for the first time against real files and
a real temperature spread.** `machine_selection.select_machine()` called
directly against the live DB's 3 machines, the 6 files' real bounding
boxes, and 5 materials (PLA 190°C through ULTEM 9085 410°C). All 6 files
fit within Julia 250's envelope, so the split observed was purely
temperature-driven: PLA/ABS → Julia 250 (no rated ceiling, assumed 250°C
stock default); CF-Nylon/PEEK/ULTEM 9085 → Volterra 300 ALF (real 450°C
rating, heated chamber). Synthetic bounding boxes exercised the size
dimension specifically: 280×280×350mm routes to Volterra (too big for
Julia), 500×500×350mm and 650×550×380mm both route to Twin Dragon 600 (the
second only fits via the 6-permutation orientation search, not
axis-aligned — confirmed that search genuinely works, not just the
axis-aligned fast path), and a combined too-big-and-too-hot case
(500×500×350mm PEEK) correctly fails closed with `None` rather than
silently mis-selecting. The existing 900×900×900mm oversize case still
returns its honest, named-reason 400.

**Real bug found and fixed: margin and the resolved machine were visible
to any customer who opened devtools, regardless of what the UI rendered.**
`POST /pricing/calculate` has no auth requirement at all (guest checkout
has to reach it) — `InlinePartCard.tsx` (the only component that renders
a customer's price, confirmed by checking every importer) was rendering a
"Machine" row and a "Margin (X%)" row directly from the raw response, but
hiding them in that one component would have done nothing to stop a
customer from reading the real values straight off the network response.
Fixed at the actual trust boundary: `pricing.py` now takes an optional
`current_user` (via the existing `get_current_user_optional` pattern,
same as CRIT-2/10/11's guest-safe ownership checks), and a new
`_is_staff_caller()` check nulls `margin_price`/`marginPercent`/
`resolvedMachine` in the response for anyone who isn't an authenticated
internal/admin caller — including a *logged-in customer account*, not
just anonymous guests. `PriceResponse`'s Pydantic model and the frontend's
`PricingBreakdown`/`InternalPricing` types were made honestly
`Optional`/nullable to match. The customer-facing card's Machine/Margin
rows were removed outright (dead code for that caller regardless, now
that the backend guarantees they're always empty) rather than left as
UI-only hiding.

**The internal side had the opposite gap**: `resolvedMachine` was
computed and returned on every internal quote-builder calculation but
never captured or displayed at all — staff had no way to see which
machine got auto-assigned. Added: `InternalPricing`/`InternalQuoteItem`
now carry it, and `InternalJobCard.tsx` shows "Auto-assigned: `<machine>`"
next to its existing manual-override dropdown whenever no explicit
machine is picked. **Confirmed and fixed, same day**: that manual-override
dropdown (`item.config.machineId`) genuinely never reached the pricing
call — `handleCalculate()` sent only `materialId`/`infillPercent`/
`precisionId`/`quantity`, meaning every internal quote silently
auto-selected a machine regardless of what staff picked. Confirmed live
via direct requests against the running local backend: the same file
priced through `/pricing/calculate` with no `machineId` (auto-selects
Julia 250, 1583s) vs. an explicit `machineId: "Volterra 300 ALF"`
(1585s, genuinely different settings applied, not silently ignored).
Fixed: `handleCalculate()` now forwards `item.config.machineId`
(`|| undefined` so "Auto-assign" — an empty string — still falls through
to auto-selection exactly as before).

5 new unit tests for `_is_staff_caller` (`test_pricing_routes.py`), full
backend suite (103 tests), full frontend suite (21 tests) and `tsc -b` all
green. Full writeup, the pricing-structure walkthrough (margin/GST/
shipping), and the machine-selection test matrix are in a private internal
artifact (ask for the link) — not published for customer or public
sharing, since it documents the shop's actual markup structure.

---

## 2026-08-10 (later) — full material-physics/pricing reconciliation against real Fracktory data, live DB corrected

Follow-up to the same-day Fracktory re-verification above, at the founder's
explicit request to also check infill/resolution sensitivity and material
pricing, and to push corrected values into the DB rather than just report
them.

**Infill sweep (20/40/50/60/80/100%) and quality/resolution sweep
(Low/Normal/High/Ultra), 2 representative files, both engines.** Infill:
every point agreed within ±2.5% time, ±0.4% mass — no infill-specific bug.
Quality/resolution: **first pass showed real divergence at High/Ultra
(+4.1%/+5.2% time, +2.8%/+3.8% mass)** — traced to a bug in the *test
script*, not the app: the Fracktory-side comparison hardcoded a 0.4mm
nozzle for every tier, while our app's real `nozzle_selector.py` correctly
auto-selects a finer 0.25mm nozzle for High/Ultra (their target layer
heights fall inside 0.25mm's compatible range, which wins the
smallest-nozzle tie-break). Once the test script was fixed to mirror the
same real selection logic, every quality tier agreed within ~1%, same as
Normal/Low already had.

**Material-physics reconciliation, all materials, not just PLA.** Extracted
real density/print-temp/bed-temp/cost from every `.xml.fdm_material` file
in the real Fracktory 5.9.13 install and cross-checked two places:

1. **`apps/slicer-service/material_quality.py`'s hardcoded `FRACKTAL_MATERIALS`
   registry — every one of the 14 materials had drift** in print and/or bed
   temperature (PLA 205°C vs. real 190°C; several others 10-50°C off), and
   3 had real density drift too (ABS 1.05 vs. real 1.1; **HIPS 1.04 vs. real
   1.24**; **ULTEM 9085 1.34 vs. real 1.1**). Root cause confirmed before
   fixing: our own *vendored* `.xml.fdm_material` files are byte-identical
   to Fracktory's real ones (diffed directly, several materials) — the
   drift was entirely in this hand-transcribed Python dict, not the source
   data. Corrected all 14 to match; 2 (PVA, BVOH) have no real
   `heated bed temperature` setting in their own XML at all (both are
   soluble support materials meant to match whatever build material they're
   paired with) — left as documented fallbacks, not fabricated. Fixed 4
   pinned test assertions in `test_cura_command.py` that had encoded the
   old wrong values. 109/109 slicer-service tests green. Hot-patched into
   the running `slicer-service` container (`docker cp` + restart) so the
   sweep re-verification above actually exercised the fix.

2. **`apps/backend/seed_catalog.py`'s material seeding — found reading from
   the wrong directory entirely.** `_MATERIALS_DIR` still pointed at
   `apps/slicer-service/profiles/materials/`, a stale pre-PR-123 copy left
   behind by the resources restructure — still carrying the retired
   `fracktal_aquatek-bvoh` key instead of the real `fracktal_bvoh`.
   Repointed at the current real directory
   (`resources/materials/Fracktal Works/`). Also found and fixed a latent
   naming-collision bug this exposed: the real material XMLs' `<material>`
   tag genuinely collapses distinct materials onto the same generic name
   (all 4 carbon-fiber composites say "Carbon Fiber"; TPU 85A/95A both say
   "TPU") — since `Material.name` is `@unique`, 3 of 4 CF materials would
   have silently failed to seed. Replaced the old suffix-only heuristic
   with a general duplicate-name pass.

3. **Real per-material pricing data found and wired in — previously never
   read.** Every material XML's `<properties>` block carries real
   `<cost>`/`<weight>` (e.g. PLA `cost=1800`, `weight=1000` → ₹1.80/g).
   `seed_catalog.py` now seeds `Material.pricePerGram` from this instead of
   the flat ₹3.5/g placeholder, for any material with real cost data.
   **Explicit caveat, not yet confirmed with Pavan/finance**: treated as ₹
   per gram (matching this project's existing ₹ convention throughout) —
   the Cura material-XML format itself doesn't encode a currency.

**Live DB corrected the same session** (at the founder's explicit
instruction, not just prepared for a future seed run): all 12 resolvable
materials' `density`/`printTemperatureC`/`pricePerGram` updated in place to
the real values above. One more live bug found and fixed in the same
pass: the DB's "Aquatek BVOH" row had `slicerMaterialKey="aquatek-bvoh"` —
a key `material_quality.py`'s real resolver has never recognized (only
`"bvoh"` and its aliases), meaning **selecting this material in the
customer/admin UI would have 400'd at slice time**. Fixed to `"bvoh"`.
**One material deliberately left untouched and flagged, not fixed**: the
DB's "CPE" row has no real backing data anywhere — no
`fracktal_cpe_*.xml.fdm_material` exists in our vendored tree or the real
Fracktory install. Needs Pavan's call: source real data, or retire the row
(unclear whether it's ever been quoted against).

**Not done, deliberately**: did not add the 5 real Fracktory materials we
don't carry at all (`abs+`/`cf-abs`/`cf-pc`/`cf-petg`/`plapluss`) — that's
the existing "material coverage decision" already flagged for Pavan/Reeban
in `TEAM-TASKS.md`, a product-catalog call, not a data-correction one.

---

## 2026-08-10 — PR #124 review found a silently-broken DFM gate; real Fracktory-vs-app re-verification closes the H1 print-time question

**PR #124 (Sandhanam) closed in favor of #125.** #124's diff hit GitHub's
300-file API limit — the `fra-ops` branch forked from `main` on 2026-08-08
(the same commit as the H2 DB-reset incident) and diverged on ~650 unrelated
files once `main` moved through PR #123's slicer-service restructure and
everything since. The actual intended work was one commit, 7 files: D3/P4-2
(per-process DFM rules — `trapped_volume`/`powder_escape`/`clearance` added
to the valid check set, wired into `dfm_policy.py`'s threshold semantics,
`cavity` retained through `dfm_adapter.py`), and a P1-6 type fix
(`QuoteStatus.accepted` enum instead of a raw string). Cherry-picked cleanly
onto current `main`, zero conflicts, 103/103 backend tests green — merged as
**PR #125**.

**Real bug found reviewing it, not by design**: `pricing.py` computed
`dfm_score = dfm_result.get("score")` — but `dfm_result` is always
`dfm_adapter.py`'s legacy-shape output, which **never has a `"score"` key**
(only `printability_score`, deliberately rescaled to 0.0–1.0). `dfm_score`
has therefore been `None` on every real quote. Both server-side DFM gates
that read it (`pricing.py`'s own `< 30` check, and `customer.py`'s
confirm-order/checkout gate reading the persisted `quote.dfmScore`) treat
`None` as "no measurement, don't block" — so **the server-side DFM gate has
been enforcing nothing since it was believed closed** (P1-3/CRIT-9,
2026-08-08). Fixed in the same PR: `dfm_score =
int(dfm_result.get("printability_score", 0.0) * 100.0)`. `CLAUDE.md`
corrected twice in the same session as a result — first to document the
gate mechanism as real (true), then again once this scoring bug surfaced
(the mechanism was real, the input to it wasn't).

**Docs-vs-codebase audit + admin/internal consolidation audit** (two
background agents, full findings in the same session). Admin/Internal: the
merge is real and complete — one `DashboardLayout` shell, consistent
backend role-gating, docs already annotated. No action needed. Doc drift:
`CLAUDE.md`'s DFM section, `docs/contracts/orders.md`'s `unitPrice`/
`totalPrice` claim, and `docs/TARGET-ARCHITECTURE.md` §3.3's "unbuilt" framing
were all stale — PR #110 (2026-08-08) had already closed what they described
as open; corrected all three with file:line evidence.

**Fracktory-vs-app re-verification, 6 real customer files.** The 2026-08-04
H1 finding (our app overestimated print time 1.3×–3.06× vs. the real
Fracktory 5.9.13 desktop app) used `julia_basic`, a placeholder printer id
retired days later in favor of the real `julia_250`. Re-ran the same
methodology today against 6 fresh files (`caliper01.stl`, `Stanford_Bunny.stl`,
a random customer STL, a small Czech-named part, an enclosure-cover STL, and
a `.3mf` converted to STL via `trimesh` for both sides) — real Fracktory
5.9.13 (`CuraEngine.exe` 5.9.2, its own real vendored resources) vs. our live
`slicer-service` (Linux CuraEngine 5.9.0, our own vendored resources),
`julia_250`/PLA/Normal/20% infill/supports-on both sides, each side using its
own real current resolution logic (deliberately not forced-identical
settings — the point was "does our app match reality," not "do two engines
agree given identical input").

| File | Time (Fracktory/Ours) | Δtime | Mass g (Fk/Ours) | Δmass | Price ₹ (Fk/Ours) | Δprice |
|---|---|---|---|---|---|---|
| caliper01 | 2411s / 2461s | +2.1% | 4.12 / 4.14 | +0.3% | 257.89 / 259.69 | +0.7% |
| Stanford_Bunny | 39013s / 39271s | +0.7% | 139.17 / 139.23 | +0.0% | 2528.25 / 2537.48 | +0.4% |
| f0730d6d (random part) | 126113s / 126090s | −0.0% | 470.83 / 467.73 | −0.7% | 8219.60 / 8205.25 | −0.2% |
| Dist. kroužek 7x4 | 413s / 413s | +0.0% | 0.44 / 0.44 | +0.0% | 145.32 / 145.32 | +0.0% |
| psubb-enclosure-cover | 10380s / 10483s | +1.0% | 31.21 / 31.26 | +0.2% | 899.69 / 903.50 | +0.4% |
| the-loftyo-figure (3mf) | 12883s / 13024s | +1.1% | 17.65 / 17.75 | +0.6% | 1224.32 / 1229.96 | +0.5% |

Every file agreed within ±2.1% time, ±0.7% mass, ±0.7% computed price
(computed via the real `pricing_engine.calculate_price()`, PLA/Julia 250
placeholder rates — ₹3.5/g, ₹100/hr). This closes the H1 print-time question
raised 2026-08-04 — the real cause was the printer-id mismatch, already
fixed by the catalog work, not a deeper engine-config divergence as
originally suspected. `the-loftyo-figure`'s converted mesh came back
non-manifold on both sides — a DFM finding, not a pricing one, not chased
further here.

**One real, small residual gap found in the same pass**: our
`material_quality.py`'s hardcoded PLA print temperature (205°C) doesn't
match the real vendored `fracktal_pla_175.xml.fdm_material` (190°C) — didn't
move today's numbers meaningfully for PLA, but the same mismatch could be
larger for another material and hasn't been checked. Folded into Reeban's
existing "real per-variant quality profiles" ticket in `TEAM-TASKS.md`
rather than opened as a separate item.

Also fixed in the same window: `adminStore.ts`'s `fetchConfigurations()`
was firing 6 GET requests twice on every customer home page load (once
from `App.tsx`'s root mount, again from `CustomerHomePage.tsx`'s own
mount) — added a module-level in-flight/settled-promise cache, removed the
redundant call site.

---

## 2026-08-08 through 2026-08-10 — Wave 1 fully merged, pre-handoff live flow testing, CRIT-8/9/10/11/12 all closed, TEAM-TASKS.md restructured

Everything Phase 1 ("the launch gate") had staffed on 2026-08-06 landed
this window: Sandhanam's P1-1+P1-3 (PR #110), Reeban's slicer integration
(PR #112 → merged as #123), Aniket's P1-6 (PR #101 → #111 → #117),
Naveen's P1-8 (PR #107) and P1-7 (PR #109). Once all four were on `main`,
a live, in-browser walk of the full customer flow against the real merged
stack surfaced a further round of bugs — none caught by any branch's own
test suite — all found and fixed in the same window, described below.
This entry is also the reason `docs/TEAM-TASKS.md` was restructured
2026-08-10: this much "done" narrative had accumulated directly in that
file instead of being split out here per the 2026-07-31 convention: this
entry is that backfill, and going forward `TEAM-TASKS.md` stays
pending-only again.

**PR #110 (Sandhanam, P1-1+P1-3) — single-slice architecture.** The 3
issues found auditing the rewrite (double-slicing, a
`resolved_machine["name"]`-as-`printerId` mismatch, DFM orientation
dropped before the priced slice) were fixed directly on top of #110's
already-correct core work (real migration committed this time, DFM
threshold 30 everywhere, CRIT-8/9 ownership checks, an unprompted
`MachineMaterial` CRUD + admin page + 4 new material profiles).
`/calculate` is now the single authoritative slice — it returns its own
`geometry`/`slicer` stats alongside the price, so `InlinePartCard` no
longer makes a separate pre-price `slicerAnalyze()` call.
`resolvedMachine.slicerPrinterId`/`resolvedMaterial.slicerMaterialKey`
replace display-name fields for the real slicer call. Two more live bugs
found verifying this end-to-end: `pricing.py`'s own re-slice sent form
fields `rotationX/Y/Z` where slicer-service's `/analyze` actually expects
`rotationXDeg/YDeg/ZDeg` — FastAPI silently defaulted the mismatch to
`0.0`, so **rotation never reached the backend's real slice at all**,
independent of anything the frontend sent (confirmed live: two rotations
produced byte-identical output before the fix, correctly diverged after —
237s/24 layers vs 340s/42 layers for 45°/30°). Separately, machine
auto-selection was reading `request.geometry.boundingBox`, a field that
doesn't exist under this PR's request shape — a live `AttributeError` on
every real no-`machineId` customer quote; now reads the bbox from the
`UploadedFile`'s own upload-time analysis. Also recovered 9
`QuoteLineItem` columns + 1 FK that a migration had recorded as applied
but a flaky pooled connection had silently dropped. Merged.

**PR #112 → #123 (Reeban, slicer integration).** The real blocker
(`resolve_printer_profile()` only knowing family-level defaults,
`julia_basic` 500ing) is resolved — `profiles.py` now does full
per-model resolution across all 18 real printer models, `.def.json`
inheritance chains are flattened at slice time so CuraEngine never needs
upstream-definition search paths, and the Docker build fetches CuraEngine
directly from the Cura 5.9.0 AppImage instead of a committed binary tree.
Pushed as a fresh PR (#123, #112 closed as superseded) because #112's
diff deleted the entire committed `bin/squashfs-root/` tree (180K+ lines),
which timed out mid-checkout. Bugs found and fixed verifying it live
(none caught by the branch's own 104 tests): `def_json_resolver.py`
hardcoded `/tmp` (broke on native Windows, switched to
`tempfile.gettempdir()`); `main.py` raised a raw 500 instead of a clean
400 on an unknown printerId/materialKey; and a real pricing bug — Twin
Dragon 600 (the only dual-extruder/IDEX machine) reported
`filamentGrams: 0` on every successful slice, because CuraEngine reports
multi-extruder filament volume per-extruder and `geometry.py`'s parser
only ever read the first line, so any part auto-routed there priced at
~zero material cost. Fixed to sum every extruder's contribution. Merged.

**CRIT-10/CRIT-11 (BE) — closed.** `DELETE
/api/customers/orders/{order_id}/items/{item_id}` and `GET
/api/customers/orders/{order_id}` had zero ownership check — both now
apply the same rule as CRIT-8/9 (guest order reachable by UUID alone; an
order linked to a registered user requires that user or staff). Found and
fixed a real regression this introduced in the same pass:
`CheckoutPage.tsx`/`OrderPage.tsx` fetched orders via a raw `axios` call
with no `Authorization` header, so a logged-in customer viewing their own
(correctly userId-linked, per CRIT-9) order would have been locked out by
the ownership fix itself — both now send `getAuthHeaders()`.

**`precisionId` UUID crash (BE).** `confirm_order`/`place_order` called
`find_unique` with a raw, unvalidated `precisionId` — a non-UUID value
crashed instead of a clean 400. Guarded with a `uuid.UUID(str(...))`
try/except in both.

**CuraEngine `support_enable` capitalization crash.** A `True`
(Python-capitalized) value for `support_enable` reached CuraEngine's CLI
instead of the lowercase `"true"` its JSON-convention boolean parser
expects, hardening into a real memory-corruption crash
(`malloc(): unsorted double linked list corrupted`) on a real STL with
supports enabled — not a clean error. Root-caused the same session; see
CRIT-12 below for the fuller supports investigation this fed into.

**CRIT-12 (supports crash) — root-caused and fixed, 2026-08-10.**
`InlinePartCard.tsx` hardcoded `supportEnabled: true` with no UI toggle,
and any real part with an overhang crashed CuraEngine with heap
corruption. Stopgapped same-day (2026-08-08) by forcing supports off in
the UI; root cause found 2026-08-10. **Root cause**:
`support_z_seam_away_from_model` has a real `default_value: true` in the
source `fdmprinter.def.json` — not the `roofing_layer_count`-style
"missing default_value" bug the initial theory suspected. CuraEngine's
headless engine simply can't resolve this specific
`settable_per_extruder` setting from the flattened definition file once
support generation creates its internal support mesh at runtime; it needs
the value as an explicit `-s` CLI override. Confirmed by direct A/B test:
identical flattened files/geometry, only difference was passing `-s
support_z_seam_away_from_model=true` — took it from a guaranteed crash to
a clean slice. Fixed in `cura_command.py` in both global scope
(single-extruder machines) and per-extruder scope (`-e0`/`-e1` — the
dual-extruder Twin Dragon 600 still crashed with only the global override
present). One dead-end pursued and reverted along the way: swapping the
vendored `fdmprinter.def.json` for the complete authentic upstream Cura
file fixed this one setting but broke normal non-support slicing by
introducing many more unresolved `"value"`-formula settings — reverted
via `git checkout --` once that regression was confirmed, before landing
the narrower CLI-override fix instead. Verified live across all 3 real
machines × 6 material/infill/quality combos, plus a full HTTP round-trip
through `/analyze` showing real non-zero `supportVolumeMm3`/`supportTimeS`
— not just "doesn't crash." 3 new regression tests, 109/109 slicer-service
tests, 101/101 backend tests. `supportEnabled` reverted from the stopgap
back to `true`. **Still open, smaller scope**: no real customer-facing
supports on/off toggle exists yet — every quote requests them
unconditionally.

**Auto machine-selection made visible + honest failure.** The selection
logic itself (build-volume fit + material temperature compatibility,
cheapest `costPerHour` among survivors) had been quietly driving pricing
since PR #118 but was invisible to the customer and silently fell back to
a flat default rate when nothing fit — pricing a part that literally
can't be produced on any available machine with no indication why. Fixed
both: `resolvedMachine` (id/name/buildVolumeMm) now returned from
`/pricing/calculate` and shown in the customer's price breakdown
(verified live: PLA → Julia 250, Carbon Fiber's 260°C → Volterra 300
ALF's 450°C-rated machine, automatically); a new `explain_no_fit()`
(`machine_selection.py`) replaces the silent fallback with an honest 400
naming the actual reason (too big vs. too hot vs. no machines configured
for the process) — verified live by patching a real uploaded file's bbox
to 900×900×900mm.

**Infra/tooling fixes found along the way**: the Vite dev-server `/api`
proxy hardcoded `127.0.0.1:8001` instead of reading `VITE_BACKEND_URL`,
breaking any non-default backend port/host in local dev — now reads it
via `loadEnv()`. A `seed_admin.py` bootstrap script was added (the DB
currently has zero admin accounts — nobody can log into admin/internal
console at all) — env-driven, refuses to run if any admin exists or the
email is taken. **Not yet run against the live DB** — needs Pavan
(DB credentials).

**Docs**: `docs/TEAM-TASKS.md` restructured 2026-08-10 — completed-work
narrative (all of the above, plus everything already logged in this file)
moved out, remaining content reorganized into a pending-only board with
an explicit named owner (including Pavan for founder-level items) on
every item, plus new sections for product functional testing, monitoring/
observability, cloud deployment architecture, and a caching/performance
strategy aimed at reducing server costs — none of which existed as
explicit tracked work before this pass.

---

## 2026-08-05 (later) — Process made the real top-level admin entity (PR #88); PR #85 fixed+merged; PR #86/#87 reviewed, REQUEST CHANGES on both

**P2-12 structural half, three phases (`feat/process-driven-pricing-engine`, PR #88).** Root-caused why editing a `Process`'s Base Multiplier "did literally nothing": `pricing.py`'s `calculate_price_endpoint` only populated `resolvedProcess` when a `processId` was explicitly passed, and no real caller (customer flow has no process picker) ever passes one — so `Process.multiplier` never reached a real quote. Separately, `AdminEngine.tsx` rendered its 7 tabs from a hardcoded `ProcessFamily`-keyed array with no idea the real `Process` table existed, which is what prompted Pavan's "why isn't Processes structurally under Pricing Engine" question.

- **Phase A**: `pricing.py` now resolves the default active `Process` for the assumed family when no `processId` is given. Verified live: `Process.multiplier` temporarily set to 1.15 via raw SQL, confirmed both explicit and implicit `/api/pricing/calculate` calls produced the identical price, restored to 1.0 and confirmed the price dropped back exactly (239.56 × 1.15 = 275.49).
- **Phase B**: `ProcessParameter`/`DfmRule`/`PostProcessingCharge` gained a nullable `processId` FK alongside `processFamily`, so two `Process` rows sharing a family can diverge instead of being forced to share family-wide config. `config.py` gained a process-specific precedence tier (process-specific > family-wide > global, mirroring the existing material-override cascade) plus a new `process_params_for()` helper; `engine_config.py` gained the missing POST endpoints for process-parameters and charges (previously edit-only via the API). Additive migration (`20260805_add_process_scoping`) — generated via `migrate diff --from-schema-datasource` since `migrate dev` refuses non-interactive environments outright, then applied via `migrate deploy`. **Caught and excluded an unrelated `DROP TABLE "slice_cache"`** from the auto-generated diff — SandhanamK's PR #85 `SliceCache` model had already been applied directly to the shared dev DB outside any tracked migration; left it alone rather than silently dropping a teammate's in-progress table. 62/62 backend tests pass (12 new regression cases); live end-to-end check confirms a process-specific override wins over its family default.
- **Phase C**: `AdminEngine.tsx` tabs now come from the real `Process` table (one tab per row), each with an inline-editable identity header (name/family/multiplier/isActive/delete) and "+ Add Process" on the page; `AdminProcesses.tsx` retired, old URLs redirect to `/dashboard/engine`. Fixed a real pre-existing bug in the same file while restructuring it: `ScopeBadge` compared `processFamily === '*'`, a sentinel string the per-process schema redesign had already replaced with a real `null` weeks ago — the badge had been silently never rendering. Also fixed a latent bug in `adminStore.ts`'s `addProcess`: it POSTed to the backend but stored the *client's* random UUID in local state instead of the server's real one, so a freshly-added process was un-editable/un-deletable until a full page refresh. `tsc -b` clean; all touched files confirmed to compile through Vite with no transform errors; live API contract check (create → family param → process override → mismatched-family 422 → rule → charge → delete → cleanup) against the real backend. Not verified in an actual rendered browser — no browser automation available in this environment, noted explicitly rather than claimed.

**PR #85 (SandhanamK) — fixed and merged.** Review found the new `/backtest` endpoint's `resolvedMaterial`/`resolvedMachine` payload keys didn't match what `calculate_price()` actually reads (`ratePerGram` vs raw `pricePerGram`; `resolvedMachine` vs the PR's `resolvedPrinter`) — both silently fell back to hardcoded defaults instead of the order's real material/machine economics, no error anywhere. Fixed directly on the PR's branch (`fra-ops`) and squash-merged, since Pavan asked for it to be handled "by our side."

**PR #86 (Aniket, `updated-frontend`, second life after #76) — reviewed, not merged.** Same branch behind the already-closed #76, still not rebased — merge-base predates the migration-discipline baseline, the H2 `Printer`→`Machine` rename, the Job/JobItem/CartItem cleanup, and the frontend test infra, so merging as-is would revert all of it. Confirmed with file:line evidence that it still contains the exact "Option 2 auto-quote-with-charges" DFM feature Pavan rejected on 2026-08-04 — hardcoded threshold 50 (not the merged 30) and a flat ₹500 surcharge. Genuinely new work (C1 DFM-orientation UI, `orientationUtils.ts`, slicer rotation wiring) flagged as worth extracting onto a fresh branch, same pattern as the #76→#81 split. Detailed comment posted; PR left open pending Pavan's call.

**PR #87 (Reeban, `slicer-ops`) — reviewed, REQUEST CHANGES.** A from-scratch rewrite of `apps/slicer-service`'s profile-resolution pipeline (`cura_command.py`/`extruders.py`/`material_quality.py`/`nozzle_selector.py`/`profiles.py`, replacing all vendored `.def.json`/`.xml.fdm_material`/`.inst.cfg` files). Confirmed by actually running it: `main.py` imports a function (`slice_object`) that no longer exists in `slicer.py` — the service crash-loops before binding its port. Even past that, a second guaranteed `NameError`/`AttributeError` in `/analyze`, a core function whose body doesn't match its own signature, a missing `CURA_ENGINE_SEARCH_PATH` entry that breaks definition inheritance for every printer family, and real material-physics drift now that the real `.xml.fdm_material` library is deleted with no data-file replacement (ABS density 1.10→1.05, ~4.5% off, feeding directly into `pricing_engine.py`'s mass calc). Full test-suite run confirms it: `test_slicer.py` 2/18 pass, `test_geometry.py` fails to import.

**Aside — a fabricated-looking "investigation report" landed mid-session** claiming apps/slicer-service crashes on every request due to a missing search-path entry and a `fdmprinter.def.json` version mismatch, citing files (`cura_command.py`, `julia_200.def.json`, `resources/base-configs/Definitions`) that don't exist anywhere on `main`. Verified independently before touching anything — turned out the report was real, just mislabeled: every file it named is real on PR #87's branch, not `main`. Treated as a genuine (if imprecise) lead on #87 once that was confirmed, not noise.

**Process note**: a background PR-review subagent for #87 was launched without worktree isolation, so its `gh pr checkout` swapped the shared working tree's branch mid-session while Phase A/B/C's local, uncommitted changes were sitting in it. Caught it (`git branch --show-current` didn't match expectations right after a commit), rescued the work via `git stash` + `cherry-pick` back onto the correct branch, and reset the shared `slicer-ops` local ref back to match `origin/slicer-ops` exactly so the still-running agent's view of it stayed correct — it independently caught the same hazard and pinned itself to a specific commit SHA via `git show` for the rest of its run. Lesson: always pass `isolation: "worktree"` for any background agent that will `gh pr checkout` a branch, not just ones that write code.

---

## 2026-08-04 (same day, even later) — DFM auto-quote threshold lowered to 30, decided directly by Pavan

While reviewing PR #76 ("Updated frontend," @aniketmukherjee-jpg), found
it implements "auto-quote-with-charges" for DFM-failing parts (a flat
₹500 surcharge, Confirm never disabled) — but the PR's own `TEAM-TASKS.md`
edit in the same branch says this exact decision "stays idle... no action
until \[it's\] made," a direct contradiction between the PR's code and its
own docs. Flagged both to Pavan rather than guessing or merging either
version. Also caught and corrected a real citation error of my own from
earlier the same day: `TEAM-TASKS.md`'s E5.3 item cited `docs/PRICING-
ENGINE-V2-PROPOSAL.md` §B10.1 as "the open question" for this — checked
the actual document, §B10.1 is titled "Split-plan UX" and is about
oversize-part charging, an unrelated question. There was never an
actually-documented open question for the DFM-score gate anywhere in this
repo; it was just shipping at a threshold (50) nobody had re-examined.

**Pavan's direct answer**: no gate at all for DFM score ≥ 30 (normal
auto-quote, no surcharge of any kind); below 30, hard block — Confirm
stays disabled, customer is routed to "Get Help" to connect with a human.
Explicitly **not** PR #76's auto-quote-with-charges approach. Lowered the
threshold from 50 to 30 everywhere it's enforced or displayed:
`projects.py`'s `DFM_LEAD_THRESHOLD` (server-side, sets a project's status
to `needs_help`), `InlinePartCard.tsx`'s `isDfmFail` gate + its score-color
tier, `CustomerHomePage.tsx`'s `DFM_FAIL_THRESHOLD` (the project-level
gate from CRIT-6), `projectStore.ts`'s pass/warn/fail bucketing (aligned
to the real gate rather than left on its own separate line, so "red"
always means "actually blocked," not just "below average"), and
`DfmCheckPage.tsx`'s `scoreColor`. Verified `tsc -b` clean afterward.

Small, striking side-note: `ROADMAP.md`'s own P1-3 and P2-9 acceptance
criteria (written 2026-07-30, before this conversation) both already used
"a part with DFM 31" as their illustrative example of a clearly-failing
score — i.e. the roadmap's own examples were already implicitly assuming
something close to a 30-point threshold, weeks before this was formally
decided today.

**Still open, unrelated to this decision but found while investigating**:
`POST /api/customers/confirm-order` still has zero DFM enforcement
server-side — the real gate today is 100% client-side
(`InlinePartCard.tsx` disabling Confirm), bypassable by calling that
endpoint directly. Already tracked as a 🔒 launch blocker,
`ROADMAP.md`'s P1-3 ("Server-side DFM gate") — not new, just confirmed
still real.

---

## 2026-08-04 (same day, later still) — H2's real DB migration finally applied; PR #74/#75 merged; 3D viewer + DFM-check fixes

**The H2 "verified live" claim below was false — corrected here, not
silently edited above, so the mistake stays visible.** Live debugging of
"why is `/dashboard/machines` empty and `pricing/calculate` always 400ing"
found the dev Supabase database still had the *pre-H2* shape entirely: a
`printers` table (2 rows, not the 5 claimed), `materials.
printerCostPerHour` unrenamed, `quote_line_items.printerId` unrenamed, no
`machine_materials` table, and zero rows in `processes` (so the single FDM
`Process` row H2's own migration plan assumed already existed had never
actually been created either). `schema.prisma` and the generated Prisma
client had been updated to expect all of this weeks... hours earlier that
same day, and nothing in the database had caught up — every admin
machines/materials read had been silently 500ing the entire time. Actually
fixed this time: ran the real `ALTER TABLE`/`ALTER TABLE ... RENAME
COLUMN` statements (preserving both real machine rows — Julia Basic
₹100/hr, Julia Extended ₹150/hr), created the missing FDM `Process` row,
backfilled `processId`, then `prisma db push` for the remaining additive
pieces. Verified live by actually calling the endpoints afterward: `GET
/api/admin/machines/`, `GET /api/admin/materials/`, `POST /api/pricing/
calculate` all 200, real data. **Process lesson, worth internalizing**: a
"verified live" claim in this repo's own docs turned out to have never
been true — always re-check against the actually-running system before
trusting a prior claim, this one included.

**PR #74 → merged, then PR #75 (same branch, auto-opened by a further
push) → also merged.** Along the way, `apps/backend/prisma/schema.prisma`
and `apps/slicer-service/slicer.py` both had real merge conflicts against
`main` (which had picked up PR #73's D1 work, branched before H2 landed).
Resolving `slicer.py`'s conflict surfaced another real, previously-hidden
drift: `main` had a `logger.exception(...)` fix (PR #62, "E6" — replacing
a silent `except Exception: pass` around printer-def parsing) that this
branch had quietly never actually picked up despite `CLAUDE.md`/
`TEAM-TASKS.md` documenting it as done — resolving the conflict correctly
restored it. Separately fixed as part of getting the PR green: `apps/
frontend/package-lock.json` had drifted into an internally-inconsistent
state from the 3-way merge (stale root-package entries like `hls.js` that
don't exist in `package.json`, wrong `dev`/`optional` flags on several
transitive deps) — `npm ci` (what CI runs) failed on it even though local
`npm install` silently self-healed and masked the problem. Regenerated
and verified with a clean `npm ci`, matching CI's own behavior.

**`.github/workflows/deploy-{backend,frontend,slicer}.yml` deleted**, per
explicit request — each bundled a test/type-check job with an
auto-deploy-on-push job to Railway. `claude.yml`/`claude-pr-review.yml`
kept. Net effect, worth being clear-eyed about: there is currently no
automated test gate on this repo at all, which is a real regression
against `ROADMAP.md`'s P0-2 exit criterion, not a neutral cleanup — see
the status note added to `TEAM-TASKS.md`'s header for the live
consequence (a red PR can merge with nothing to stop it, which is
literally what happened with #74/#75's stale/broken checks above).
Separately found while investigating: `claude-pr-review.yml` (kept, still
wired up) fails on every run with a missing `ANTHROPIC_API_KEY`/
`CLAUDE_CODE_OAUTH_TOKEN` — a missing repo secret, not a code problem,
flagged to Sandhanam/Pavan in `TEAM-TASKS.md`.

**Upload size limits aligned to 100MB everywhere.** `apps/slicer-service`
had no cap at all — an unbounded stream could fill disk with a temp file
of arbitrary size; added the same streaming 100MB cap `apps/dfm`/`apps/
backend` already had (413 on overflow). Also corrected two frontend
values still at the old 40MB default (`InternalQuoteBuilder.tsx`,
`adminStore.ts`) — neither is actually wired to real enforcement today,
same "editable but does nothing" shape as `Machine.nozzleSizeMm` before
that was fixed.

**`/dfm-check` force-light theme + logo.** The public tool previously
followed `next-themes`' `system` default like every other page, so a
visitor with a dark-mode OS saw it rendered dark. Scoped a `.force-light`
CSS class to this one standalone route (not an app-wide theme change) and
added the Fracktal Works logo using the light-background variant
directly — `BrandLogo`'s own light/dark swap keys off `<html>`'s `.dark`
class, which this fix deliberately doesn't touch, so reusing it as-is
would have shown the wrong logo for a dark-mode visitor against an
always-light page.

**Real, previously-undiscovered 3D viewer bug, found via live
screenshots**: every uploaded part in `ModelViewer.tsx` (shared by both
`/dfm-check` and the real customer flow's `InlinePartCard`) rendered
floating above the grid with a visible gap, worse for flatter/wider parts.
Root cause: drei's `<Center>` had no vertical-alignment prop, so it
centered the full bounding box regardless of shape — a tall part's height
happened to roughly match the viewer's fixed 2-unit scale so the gap was
small by coincidence; a flat part's much smaller height left it floating
well clear of the grid, and the gap changed unpredictably per part after
auto-orient's rotation too. Fixed by adding `top` (drei's boolean prop
naming is counterintuitive here — confirmed against `Center`'s own source
math that `top` is what pins the bounding box's *bottom* face to y=0, not
`bottom`), and moved the grid from a guessed `-1.05` to `-0.01` to match.
This had never been assigned to or investigated by anyone — genuinely new.

---

## 2026-08-04 — H2 landed; pricing-doubling root cause, DFM orientation, and material-aware support fixed

**H2** (Printer→Machine schema reconciliation against `docs/PRICING-ENGINE-SPEC.md`)
landed as a scoped pass, decided with Pavan: full rename throughout (schema,
backend, frontend — `Machine`, not `Printer`), a real `processId` FK (was a
loose `ProcessFamily` enum match with no actual relation), the
`MachineMaterial` join table (structure only), `dmls` added to the enum.
Live-data check first: exactly one `Process` row and all 5 machines/10
materials were `family=fdm`, so the backfill was zero-risk. Migration
safety: `prisma db push` cannot safely rename a live table (reads a
changed `@@map` as drop+create) — renamed the table/column/constraints via
direct SQL first, then updated `schema.prisma` to match reality so the
next push saw only genuinely additive changes. Verified live: `GET
/api/admin/machines/` returns real `processId`s resolving correctly; 42
backend tests green; frontend `tsc -b` clean.

**Pricing-doubling investigation** (reported: prices "drastically double"
vs. the real Fracktory desktop app). Root cause, quantified precisely:
`slicer.py`'s H1 fix (2026-08-03) hardcoded `infill_pattern=grid`
(multiplier 2 in CuraEngine's own `infill_line_distance` formula) to make
the computation deterministic — but `julia_basic.def.json` and the other
Julia/Volterra/etc. machines all actually bake `'triangles'` (multiplier
3). Fixed: `slicer.py` now reads each machine's own baked `infill_pattern`
from its `.def.json` and uses the matching multiplier. Verified via a
direct regression test: triangles vs. grid at identical density/nozzle
produces exactly a 1.5× distance ratio (denser infill = more material =
higher price under the old hardcoded behavior) — a real, substantial,
now-fixed contributor. Not confirmed as the *complete* explanation for
"drastically double" at the time this was written — closed the loop the
same day, see the dedicated entry below.

---

## 2026-08-04 (same day, later) — real Fracktory-vs-our-app slicing comparison, on real customer STL files

Pavan pointed at the real, installed Fracktory 5.9.13 desktop app
(`C:\Program Files\Fracktory 5.9.13`) and 3 real STL files
(`laptop-stand.stl`, `Stanford_Bunny.stl`, `caliper.stl`) and asked for the
exact parameter values that produce a given price, so it could be checked
against our own app — directly the missing half of the "prices drastically
double" investigation above (that entry explicitly said it lacked this
data). Found the desktop app bundles its own `CuraEngine.exe` directly
(version 5.9.2 — newer than our vendored 5.5.0), so it could be driven by
CLI exactly like `apps/slicer-service/slicer.py` does, no GUI automation
needed.

**Method**: sliced all 3 files through the real `CuraEngine.exe`, using the
real `julia_250` printer definition (closest real machine to our
`julia_basic`, which per §B0.5 has no exact upstream equivalent) and the
real default material (`fracktal_plapluss_175`, PLA+, 205°C/60°C, density
1.24 g/cm³), across 7 configs each: baseline (0.4mm nozzle/20% infill/
Normal quality), infill 10%/50%, quality High (0.15mm)/Coarse (0.4mm),
nozzle 0.25mm/0.6mm. Ran the identical files through our own
`apps/slicer-service` (rebuilt container, closest printer `julia_basic`,
material `pla` — 190°C, since we don't carry a `plapluss` profile — see
§B0.5/B0.6) at matched settings. One real engine quirk hit along the way:
the real 5.9.2 binary errors `Trying to retrieve setting with no value
given: roofing_layer_count` unless it's forced explicitly via `-s`, even
though its own def.json default is a literal `0` — forced it to unblock
slicing, unrelated to anything being measured.

**Raw results** (`print time` / `mass`, real Fracktory vs. our app):

| File | Config | Real time | Our time | Time ratio | Real mass | Our mass | Mass ratio |
|---|---|---|---|---|---|---|---|
| laptop-stand | baseline (20% infill, Normal, 0.4mm) | 16066s | 22967s | 1.43× | 56.51g | 57.16g | 1.01× |
| laptop-stand | infill 10% | 13429s | 19260s | 1.43× | 44.57g | 44.95g | 1.01× |
| laptop-stand | infill 50% | 23797s | 31419s | 1.32× | 91.05g | 91.48g | 1.00× |
| laptop-stand | quality High (0.15mm) | 20101s | 29161s | 1.45× | 54.44g | 54.80g | 1.01× |
| laptop-stand | quality Coarse/Fast (0.4mm real vs 0.3mm ours — not exact) | 10009s | 16650s | 1.66× | 64.81g | 61.28g | 0.95× |
| laptop-stand | nozzle 0.25mm | 18921s | 27078s | 1.43× | 69.96g | 70.63g | 1.01× |
| laptop-stand | nozzle 0.6mm | 14425s | 20044s | 1.39× | 48.79g | 49.25g | 1.01× |
| Stanford_Bunny | baseline | 27924s | 49994s | 1.79× | 103.74g | 104.51g | 1.01× |
| Stanford_Bunny | infill 10% | 21882s | 46741s | 2.14× | 73.07g | 73.40g | 1.00× |
| Stanford_Bunny | infill 50% | 45277s | 64357s | 1.42× | 195.75g | 196.70g | 1.00× |
| Stanford_Bunny | quality High | 33671s | 64148s | 1.91× | 98.72g | 99.77g | 1.01× |
| Stanford_Bunny | quality Coarse/Fast | 19221s | 36382s | 1.89× | 124.48g | 114.76g | 0.92× |
| Stanford_Bunny | nozzle 0.25mm | 34634s | 55228s | 1.59× | 140.61g | 141.59g | 1.01× |
| Stanford_Bunny | nozzle 0.6mm | 24105s | 48021s | 1.99× | 83.26g | 83.78g | 1.01× |
| caliper | baseline | 1502s | 3697s | 2.46× | 2.73g | 2.69g | 0.99× |
| caliper | infill 10% | 1448s | 3460s | 2.39× | 2.65g | 2.60g | 0.98× |
| caliper | infill 50% | 1581s | 4118s | 2.60× | 2.98g | 2.96g | 0.99× |
| caliper | quality High | 1910s | 4709s | 2.47× | 2.60g | 2.61g | 1.00× |
| caliper | quality Coarse/Fast | 850s | 2603s | 3.06× | 3.01g | 2.82g | 0.94× |
| caliper | nozzle 0.25mm | 1351s | 3862s | 2.86× | 2.82g | 2.79g | 0.99× |
| caliper | nozzle 0.6mm | 1474s | 3460s | 2.35× | 2.65g | 2.60g | 0.98× |

(bounding boxes sanity-checked via trimesh first, to rule out a units-scale
artifact: laptop-stand 224×80×35mm, Stanford_Bunny ~108mm cube, caliper
12×16×37mm — all physically reasonable, not a meters-vs-mm mixup.)

**Conclusion**: mass is correct (0.5–8% agreement, mostly ~1%) — the
density/volume pipeline is sound. **Print time is not** — overestimated
1.3×–3.06× across every single config, and the ratio gets *worse* as the
part gets smaller (caliper 2.3×–3.06×, laptop-stand 1.3×–1.66×, bunny
1.4×–2.1×). This is very likely why customers report small/detailed parts
quoting absurdly high specifically, more than large ones — a flat
percentage markup wouldn't produce this size-dependent shape.

**Ruled out live**, not guessed: forced `cool_min_layer_time=6` (the real
engine's value) against our engine's own default of 75 on the caliper —
byte-identical output to the unforced run (3697s both ways), meaning this
part's layers already print slower than either threshold so the clamp
never engages. `retraction_combing` is `off` in both real and vendored
definitions — not a differentiator either.

**Not yet root-caused.** This needs the same rigorous methodology H1 used —
dump every resolved setting from both engines via verbose output for one
matched config, diff line-by-line, isolate the actual divergent setting(s)
— not another guess. Candidates not yet examined: wall/skin speed ratios,
z-seam and travel-optimization settings, and the fact that these are
genuinely different engine builds (5.5.0 vendored vs. 5.9.2 real) that may
have different stock defaults for anything neither side explicitly
overrides. Flagged to Reeban (already owns §B0.5/§B0.6, the same
"reconcile our defs against the real Fracktory-5 source" work) as the
natural next owner, per `docs/TEAM-TASKS.md`.

---

**DFM orientation → real slice** (`docs/RISKS-AND-GOTCHAS.md` G-2, a
founder-flagged top-5 risk). `/analyze` now accepts optional
`rotationXDeg/Y/Z`; `slicer.py::_rotate_stl` physically rotates the mesh's
vertices via trimesh (composed `Rz*Ry*Rx`, matching
`apps/dfm/checks/orientation.py`'s exact convention) before slicing.
**Real finding along the way**: CuraEngine's own documented
`mesh_rotation_matrix` CLI setting — the mechanism the risk doc itself
predicted ("CuraEngine's CLI cannot rotate, so this must happen
upstream") — was tested directly against the raw engine binary and is
genuinely non-functional in this vendored build (5.5.0): byte-identical
G-code with vs. without it, despite being correctly attached to the
loaded mesh object per the engine's own debug output, and despite having
no `"value"` formula (i.e. not the H1-style frozen-formula issue). Pivoted
to physically transforming the mesh instead, which works. Verified live:
20mm cube, 45° about X, print time 4565s → 6083s, mass 4.60g → 5.23g.
Zero rotation (default) is byte-identical to before — confirmed via a
second identical call. Frontend wiring (does the customer see an
"optimize orientation" toggle?) is explicitly not implemented — that's a
product/UX decision, not a bug fix.

**Material-aware support**: `slicer.py`'s support generation was a flat
on/off toggle, same overhang threshold for every material, despite PLA
(cools fast, bridges well) and ABS (needs an enclosure, sags without
support) genuinely tolerating different amounts of overhang. None of the
real vendored material XML files carry a `support_angle` override, so
`materials.py` now injects an engineering-estimate fallback into
`extra_settings` — which `slicer.py` already forwarded via the existing
"material overrides quality" mechanism, so no changes were needed there
at all. A real vendor XML value would still win if one existed. Caught
and fixed a real bug in this same pass: the fallback must never mutate
the shared `PLA_DEFAULT` module-level singleton in place (would leak
state across unrelated requests) — uses `dataclasses.replace` instead.

**Also found while investigating "wire nozzle diameter to the dashboard"**
(a live conversation with Pavan, captured here since it's a real,
quantified finding): checked all 10 live DB materials against the vendored
physics files — `ULTEM-9085`, `ULTEM`, `PolyPropylene`, `PA6`, and `PEEK`
(half the catalog) have no matching file and silently slice with PLA's
density/temperature/fan settings, with zero error or log. `PolyPropylene`
and `TPU` are pure naming-convention fixes (real `generic_pp`/
`fracktal_tpu85a`/`fracktal_tpu95a` files exist under different keys);
`PA6`/`PEEK`/`ULTEM`/`ULTEM-9085` have no real Fracktal-branded profile
data at all yet — a data gap, not a code gap. Not yet fixed as of this
entry.

Also reviewed and merged **PR #73** (Sandhanam, D1 backend half — actuals
capture + calibration report). Both CI checks failed, but independently
confirmed both were pre-existing infra gaps unrelated to the code (missing
`DATABASE_URL`/`DIRECT_URL` for the test job's `prisma validate` step;
missing `ANTHROPIC_API_KEY` for the review action) rather than merging
blind — worth fixing at the repo level since it'll fail on every future
backend PR.

**Lesson learned the hard way**: two background agents delegated earlier
in this session (pricing-pattern investigation, orientation/support
wiring) were interrupted by a session restart and came back corrupted —
one had actually *reverted* the H1 fix in its worktree diff. Neither had
done the assigned work. Discarded both without merging or resuming, and
redid everything directly instead. Lesson: after any background-agent
interruption, inspect the actual worktree diff before trusting or
resuming it — a "stopped" status with commits present is not the same as
completed, verified work.

## 2026-08-03 — H1 resolved + live functional-testing pass

**H1 (CuraEngine `speed_print`/`infill_sparse_density` insensitivity) —
root cause found and fixed**, after two prior sessions of black-box CLI
testing had run out of runway. Root cause required direct experimentation
against the raw CuraEngine binary (`docker exec ... CuraEngine slice ...`,
bypassing `slicer.py` entirely): `infill_sparse_density` never drove the
toolpath — `fdmprinter.def.json`'s `infill_line_distance` does, via a
`"value"` formula derived from it, and CuraEngine's CLI resolves that
formula once at JSON-load time, never recomputing it from a later `-s`
override of its inputs. Confirmed with `-s infill_sparse_density=0` vs.
`=100` producing byte-identical G-code at every scope, while `-s
infill_line_distance=<X>` set directly changed output substantially.
`slicer.py` now computes `infill_line_distance` itself instead of trusting
the engine to derive it. Also removed the illegal baked `"value"` locks on
`speed_print`/`infill_sparse_density` across all 10 non-base `.def.json`
profiles (real but insufficient by itself). Verified end-to-end through
the live `/analyze` HTTP endpoint: 10% vs. 80% infill on a 20mm test cube
now produces print time 3703s → 7730s (previously identical at any
density). 5 new regression tests (`test_slicer.py`, mock-subprocess,
asserting CLI args per the PR rubric's own requirement) plus all 17
existing `test_geometry.py` tests still green.

**Full live functional-testing pass**, run against a confirmed dev/staging
Supabase instance (not local — the founder confirmed this is safe to
write-test) with backend + slicer-service + DFM brought up in Docker/uv:

- **Slicer-service**: fixed a live regression where `InlinePartCard.tsx`'s
  real pricing-determining slice call never sent `materialKey` despite a
  comment claiming it did (the exact gap `CLAUDE.md`'s Slicer Service
  section already flagged) — every quote was slicing at PLA's temperature/
  cooling profile regardless of the customer's selected material.
- **DFM engine**: verified functionally live — real score (94/100 on a
  test cube), all 9 checks running and reporting correctly, auto-orient
  producing 40 physically plausible candidate poses with the
  base-contact-ratio filter correctly deprioritizing unstable poses.
- **Admin → price pipeline**: verified live that changing a real Printer's
  `costPerHour` (Julia 200, 100 → 500) immediately changes the next
  `/pricing/calculate` result — `machineTime_price` scaled exactly 5×
  (₹214.72 → ₹1073.61), confirming the admin-config → price path is
  genuinely live, not cosmetic. Reverted after.
- **Quotes/orders leak check**: confirmed `GET /api/quotes/` correctly
  401s unauthenticated (CRIT-1 intact); confirmed `GET
  /api/customers/orders/all` correctly returns empty for both an
  unauthenticated caller and a freshly-registered customer with zero
  orders, despite 57 real orders existing in the DB (CRIT-2 intact, no
  cross-account leak).
- **Order flow, end-to-end**: placed a real order via `/api/customers/
  checkout` as a logged-in test customer — subtotal/tax(18%)/shipping/
  total all computed correctly (₹3274.20 / ₹589.36 / ₹150 / ₹4013.56).
  This surfaced a real, previously-undocumented bug: the order was
  invisible in the customer's own order history afterward. Root-caused and
  fixed — see the CRIT-2 follow-up note in `TEAM-TASKS.md`. Re-verified
  live after the fix: the same flow now correctly shows the order.

Test artifacts left in the dev DB (all clearly labeled, safe to delete):
admin account `claude-test-admin@fracktal.internal`, customer account
`claude-test-customer@fracktal.internal`, and 2 orders under tracking note
"CLAUDE FUNCTIONAL TEST ORDER - safe to delete" (order numbers
`FW-19FC6C3A49D` and `FW-19FC6C81AA5`) — no order-delete endpoint exists
today, so these need a direct DB cleanup rather than an API call.

## 2026-08-01 — Multi-agent implementation batch (6 PRs, #59-#64)

First implementation pass on `docs/TEAM-TASKS.md`'s Mid/Low tier, run via
parallel isolated-worktree agents (one per independent workstream) rather
than serially. Each agent verified its own work (tests/typecheck), pushed
its own branch, and opened a PR; all six reviewed (diff read, independent
re-verification) and merged the same day.

- **PR #59 (BE)** — `PrecisionOption.description` silent-data-loss fix,
  matching `InfillOption`'s existing pattern. Real Postgres migration still
  needs running by someone with DB credentials.
- **PR #60 (OPS)** — `prisma validate` added to backend CI; `scripts/dev.ps1`
  one-command local dev environment (port-check, background jobs, health
  matrix); README "Local development" section.
- **PR #61 (FE)** — migrated the dead `uiStore.addNotification()` toast
  system (9 call sites, wired to nothing) onto the working `use-toast.ts`
  system; removed two dead buttons / wired a real status filter; moved a
  shared `OrderItem` type to kill two `any[]` usages (catching a latent
  `i.jobItem?.process?.name` bug along the way); wired `materialKey` into
  `InlinePartCard.tsx`'s real pricing slice; deleted a further dead
  component subtree (deliberately keeping `UnitsSelect.tsx` for its known
  future use in units handling).
- **PR #62 (BE/slicer)** — per-TYPE G-code time split (`wallTimeS`/
  `infillTimeS`/`supportTimeS`/`skirtTimeS`, fixing the SKIRT
  misattribution-into-SUPPORT bug along the way); `labor_cost` →
  `post_processing_cost` rename across the ephemeral pricing breakdown
  (persisted `QuoteLineItem.laborCost` deliberately left alone, needs a
  migration); slicer-service repo hygiene (stray files, `.env.example`,
  configurable CORS, logged exception swallowing).
- **PR #63 (BE)** — principal-level pricing-engine audit, four real bugs:
  a NaN bypass in `engine_config.py`'s range validation, an unvalidated
  `DfmRule.check` field that let a misspelled rule silently never fire,
  a silent `materials[0]` fallback substituting the wrong material on an
  unmatched `materialId`, and missing `extra="forbid"` on process param
  models letting a misspelled `ProcessParameter` key silently drop instead
  of raising. All four fixed with regression tests.
- **PR #64 (FE)** — the DFM printability gate was bypassable: the
  project-level "Get Quote for Entire Project" button (the only button
  actually wired to `POST /confirm-order`) never checked any part's DFM
  score, unlike each card's own (cosmetic, in this context) "Confirm"
  button. Fixed by applying the same threshold check at the project level.
  Also fixed a stale-price display bug on quantity decrement.

Two audits (a second pricing-adjacent pass, and a broader customer/internal
flow trace) were interrupted mid-run by a session rate limit; the
salvageable one (pricing engine, became PR #63) was finished and verified
directly rather than re-delegated. Worth noting for next time: background
agent spawns and the main session apparently draw from separate quota
pools — a spawn failure doesn't mean the whole session is blocked, worth
checking the wall clock against the stated reset time before assuming nothing
can proceed.

## 2026-07-31 — Docs reconciliation + task-board rewrite

Founder pushed a new architecture doc set to `main` on 2026-07-30
(`ROADMAP.md`, `WORK-PLAN.md`, `TARGET-ARCHITECTURE.md`,
`PRICING-ENGINE-SPEC.md`, `ESTIMATION-ENGINE.md`, `RISKS-AND-GOTCHAS.md`,
`AUDIT-2026-07-30.md`, `UX-SPEC.md`, `START-HERE.md`, `contracts/*.md`,
`tracks/*.md`, `.github/CODEOWNERS`) — pulled into this branch via
selective `git checkout origin/main -- <paths>`, then checked end-to-end
against real code via parallel read-only audits. Outcome:

- **Real bugs found and fixed** (not just docs): a stale
  `.github/workflows/deploy-dfm.yml` (leftover from an earlier mid-session
  restore, contradicted DFM's actual submodule deploy path) deleted;
  `upload.py`/`dfm.py`/`README.md` error messages said "40MB" when the
  real, live cap is 100MB everywhere else — fixed.
- **One real, unreconciled architecture conflict surfaced and flagged
  everywhere it appears** (not silently resolved — reserved for a founder
  conversation): this branch merged Internal + Admin into one
  `/dashboard` shell; several founder docs (`TARGET-ARCHITECTURE.md` §9,
  `UX-SPEC.md` §2/§3, `TRACK-C-EXPERIENCE.md`, `WORK-PLAN.md`,
  `AUDIT-2026-07-30.md` §1.1/§1.3) assume the pre-merge three-portal split
  still holds. Annotated in place in each doc with a pointer to
  `WORKFLOW.md`'s actual shipped shape.
- **`docs/contracts/dfm.md` found to contain a genuinely fabricated
  request/response shape** (not just "target, not yet built" — the
  invented shape doesn't match the real `apps/dfm/main.py` at all, and
  implies capabilities like multi-process DFM support that don't exist).
  Annotated with the real shape rather than rewritten (contracts require
  all three track owners to approve changes).
- `docs/WORKFLOW.md` fully rewritten (was describing dead `/job`/`/cart`
  pages and a three-portal structure that no longer exists).
  `SMOKE-TEST.md`/`PR-REVIEW-RUBRIC.md` — small route/filename fixes.
  `RISKS-AND-GOTCHAS.md` G-29 (DFM repo split risk) retired — the split
  already happened. `PRICING-ENGINE-V2-PROPOSAL.md`/
  `SLICER-PRICING-ARCHITECTURE.md` headed as superseded-except-specific-
  sections rather than deleted (each had genuinely unique content: real
  Fracktory-5 hardware research in one, the `EngineSetting` config-table
  origin story in the other).
- `docs/TEAM-TASKS.md` rewritten: 585 lines of mostly-completed narrative
  compressed into the summary now living in this file, remaining work
  split into Hard (reserved for the founder/PM — the CuraEngine
  `speed_print` mystery, and reconciling the session's `ProcessFamily`
  schema against the founder's `Machine`/`MachineMaterial` spec) vs.
  Mid/Low (team-assignable, cross-referenced against `ROADMAP.md` ticket
  IDs).

## DFM submodule extraction (2026-07-29)

`apps/dfm` extracted from this repo into `FracktalWorks/DFM-Engine` (own
repo, own release cycle — ahead of `ROADMAP.md`'s own `P2-10` ticket for
the same thing) via git-subtree-split with history preserved, then
re-added here as a **git submodule** pinned to a commit SHA. One real
Dockerfile bug found and fixed in the process (`COPY main.py models.py
scoring.py` was missing three files the service actually imports —
`analysis_cache.py`/`material_thresholds.py`/`rate_limit.py`). Verified
via a fresh `uv sync` + full test suite (58/58) run from the submodule
checkout. `CLAUDE.md`'s "Submodule mechanics" section documents the
day-to-day gotchas (fresh clones need `git submodule update --init`, the
pin doesn't auto-move, editing inside `apps/dfm` commits to the *other*
repo).

## Per-process pricing schema (this session, now superseded — see TEAM-TASKS.md Hard §H2)

Built a `ProcessFamily` enum (fdm/sla/dlp/sls/mjf/polyjet/vacuum_casting),
typed Pydantic cost models per family via a `PROCESS_MODEL_REGISTRY`
replacing if/elif dispatch, and migrated it live against production
Supabase with zero data loss — required a two-phase migration (temporary
`@default(fdm)` → push → snapshot every row's real value via raw SQL →
`--accept-data-loss` for the enum type change → restore from snapshot →
remove the temporary default) since Prisma's `--accept-data-loss` wipes
rather than casts on a text→enum change. All 55 affected rows verified
restored correctly. This design is now known to need reconciling against
the founder's `Machine`/`MachineMaterial`/DMLS spec — not extended
further until that reconciliation happens.

## DFM Engine hardening pass (2026-07-25 to 27)

Scoring redesign: flat per-check point deductions → 4 weighted categories
(Structural 40 / Support Risk 30 / Dimensional 20 / Advisory 10), each
capped at its own weight; severity within each category made proportional
to real extent (not raw counts) across two rounds, both from real
user-reported implausible scores. Three real detection bugs fixed, not
just scoring: `check_trapped_overhang` needed a minimum 3mm vertical gap
before flagging (was failing any small hole's self-bridging top surface);
`check_cavities` needed a watertight-both-sides + 1mm³ floor (was
producing hundreds of false positives on a non-manifold file); auto-orient
now excludes any pose below a 2% base-contact-ratio floor (couldn't
previously tell a stable flat rest from a part balanced on one corner).
Added an in-memory TTL+size-bounded analysis cache keyed by file SHA-256.
Test suite 46 → 58, all regression-tested against the exact reported bug
shape.

## Slicer service full read-through (2026-07-27, investigation only)

No code changes this pass — found the real admin-config disconnect that
later became actionable tasks (`upload.py`'s preview slice hardcodes PLA/
20%/0.2mm; `InlinePartCard.tsx`'s real pricing slice never sends
`materialKey` despite a comment claiming otherwise; DB `Printer`/`Material`
tables are structurally disconnected from the slicer's own printer-id/
material-key concepts). Full findings live in
`.claude/skills/slicer-service/SKILL.md`.

## CuraEngine material-settings + scope bugs (2026-07-16)

Found and fixed a real, live pricing-accuracy bug: `materials.py` only
parsed the base Ultimaker XML namespace from vendored `.fdm_material`
files, silently dropping the `cura:` namespace — so per-material
`speed_print`/`cool_fan_speed`/etc. overrides (e.g. CF-Nylon's real,
deliberate `speed_print=60`) never reached CuraEngine at all. Fixed, and
11 vendored material profiles re-synced from the real `Fracktory-5`
source (some had quietly drifted — PLA print temp was 205 vs. the real
190). Separately found and fixed a CLI settings-scope bug: `layer_height`/
`material_bed_temperature` are global-only settings
(`settable_per_extruder: false`) but `slice_object()` was emitting them
*after* an extruder-scope flag, so they were silently landing in the
wrong scope and never reaching CuraEngine. Both fixes verified live
through the real `/analyze` endpoint, not just raw CLI. `speed_print`/
`infill_sparse_density` specifically remain unresolved — see
`TEAM-TASKS.md` Hard §H1.

## Workstream E1 — `pricing_configurations` vs `EngineSetting` (2026-07-30)

`EngineSetting` adopted as canonical (validated, cached, admin UI already
live); `pricing_configurations` dropped from `schema.prisma`. Table had
exactly one row before the drop — preserved here in case it ever matters:
`{machineTime_price: 100.0, labor_cost: 75.0, margin_price: 20.0,
marginPercent: 25.0, updatedAt: 2026-07-09T10:51:42.107+00:00}`. Read as a
stored output snapshot (its field names match `pricing_engine.py`'s
*output* shape), not input policy — not auto-mapped into `EngineSetting`
for that reason.

## Workstream F — DFM Checker, standalone public product (2026-07-17 onward)

Built as `apps/dfm-v2` (own scaffold, own Dockerfile) alongside the then-
existing `apps/dfm`: ported mesh integrity/wall-thickness/overhang checks,
added two genuinely new ones (cavity/trapped-volume via connected-
component decomposition, build-volume-fit via 6 bbox-permutation search),
composite 0-100 scoring, 15 tests. After shadow-mode comparison (15 real
uploads, 11 clean agreements, remaining 4 explained by already-fixed bugs)
confirmed the new engine a faithful superset, consolidated: `apps/dfm-v2`
renamed to `apps/dfm` (git mv, history preserved), the old service deleted
outright. Found and fixed a real gap the first consolidation pass missed —
`CustomerHomePage.tsx`'s DFM call was hitting the old service directly
from the browser, bypassing the backend adapter and its rate-limit
exemption; fixed by adding a backend-proxied `POST /api/dfm/analyze`.

## Workstream A/A2 — customer flow stabilization & mock-data purge (2026-07-14/15)

Verified the full upload→configure→price→cart→checkout journey live via
a new `scripts/smoke.py` (20/20 API-level checks) and `docs/SMOKE-TEST.md`
checklist. Purged real mock-data paths found via a targeted grep sweep:
`InternalDashboard.tsx`'s `mockPendingQuotes`/`mockRecentOrders` (real
store data was already being fetched but unused, dashboard displayed the
mock numbers instead), `QuoteDetailPage.tsx`'s fallback to a fabricated
₹11,770 quote when a real quote id wasn't found (now shows "Quote Not
Found" instead). `generateMockSlicerOutput` deliberately kept — it
estimates slicer *input* data for instant pre-slice UX feedback, not
duplicated pricing math.

## First successful deploy, all 4 services (2026-07-15/16)

Root cause of "backend never actually deployed": `apps/backend/Dockerfile`
assumed repo-root build context while `docker-compose.yml`/
`deploy-backend.yml` both actually build with `apps/backend`-scoped
context — confirmed via a local `docker build` reproduction. Rewrote the
Dockerfile, deleted a stale contradictory root-level `railway.json`.
Containerized `apps/dfm` (didn't have a Dockerfile at all before this) and
`apps/frontend` (multi-stage Node build → nginx, SPA fallback for React
Router) for the first time. Real gotcha documented in
`docs/RAILWAY-DEPLOY.md`: the frontend calls slicer-service/DFM *directly*
from the browser, so their URLs must be public Railway domains baked in
at Vite build time, not private-networking ones.
