# Track B — Engines

**You own:** the estimator (both tiers), the slicer wiring, the pricing cost
models, calibration, and file ingestion.
**One-line mission:** produce quantities and prices we can defend — and know when
we can't.

> **Agent prompt:** read `docs/START-HERE.md`, then this file. Work the next
> unchecked ticket in order. Read every contract under *Contracts I consume*
> before writing code. Never edit paths outside *Paths I own* — file a schema
> request issue instead.

---

## Paths I own

```
apps/estimator/**                   ← new service, yours from scratch
apps/slicer-service/**
apps/backend/app/services/**        pricing_engine, process_models, estimator client
```

## Paths I must not edit

```
apps/backend/prisma/**              ← Track A, EXCLUSIVELY. File a schema request.
apps/backend/app/api/**             ← Track A
apps/frontend/**                    ← Track C
```

## Contracts

**I produce:** [`estimate.md`](../contracts/estimate.md) ·
`price_quote_line()` (signature in [`pricing-quote.md`](../contracts/pricing-quote.md) §1)

**I consume:** [`dfm.md`](../contracts/dfm.md)

**My fakes:** fixture meshes in `apps/estimator/tests/fixtures/` and a fake config
resolver. The estimator is a **pure function** — it needs no backend, no database,
and no frontend to develop or test.

---

## Read first

[`ESTIMATION-ENGINE.md`](../ESTIMATION-ENGINE.md) and
[`PRICING-ENGINE-SPEC.md`](../PRICING-ENGINE-SPEC.md) are your specs. §3 of the
former is the algorithm; don't re-derive it.

**⚠️ Amended 2026-09-17 by [`FDM-COSTING-RESEARCH.md`](../FDM-COSTING-RESEARCH.md)**
— the §3 algorithm was prototyped and measured against 25 real CuraEngine
slices (6.9 % time / 3.1 % material without supports). It works, with
**eight amendments listed in that doc's §7.2** that override §3 where they
conflict: real polygon offsets (not the `P − 2πδ` approximation), wall
material from the offset-band *area*, Cura's `infill_line_distance`
multipliers instead of `patternFactor`, Cura's exact minimum-layer-time
semantics, no plane sampling (every layer), contour stitching before any
polygon work, support via CuraEngine's layer recursion instead of ray
casting, and stitching statistics in `confidence.warnings`. A working
prototype to start from is in `../research/fdm-costing/`. **Also a
prerequisite for all accuracy work: `TEAM-TASKS.md` FC-1** — the slicer
currently ignores the Julia profile's formula-valued settings, so Tier 2
numbers used as calibration labels today are wrong. **Decided 2026-09-19:**
FC-1 is an explicit machine-class settings record, not a formula evaluator
— the `machine`/`parameters` blocks of `contracts/estimate.md` become the
single source for both tiers, and B1-9/B1-10 pass them to CuraEngine as
`-s` overrides on stock `fdmprinter` defaults. Four fields need adding to
the contract's `machine` block (`minSpeedMmS`, `brimLineCount`,
`retractionMm`/`retractionSpeedMmS`, `speeds.firstLayer`) — raise with the
three track owners before B1-1.

**The tier policy, stated once:** for FDM, **CuraEngine is primary and the
parametric estimator is the fallback.** Live preview uses the parametric tier
because a slice is too slow to sit behind a slider, but the binding number is a
real slice whenever one is available.

---

## Tickets, in order

### Phase 1 — estimator core *(weeks 1–8, your critical path)*

- [ ] **B1-1 · Service scaffold + contract** · 2 d
  `apps/estimator` with `POST /estimate` exactly as specified. Result cache keyed
  on **the full tuple** — geometry hash, scale, orientation, every parameter,
  profiles, mode, source, and `engineVersion` (G-20). A version bump invalidates.

- [ ] **B1-2 · Layer profile** · 3 d
  Cross-sections via `trimesh.intersections.mesh_multiplane`; per-layer area,
  perimeter, island and hole counts. ~~Adaptive sampling with refinement where
  section area jumps >40 %. `fast` and `exact` modes.~~ *(amended 2026-09-17:
  every layer, no sampling — cheap once slicing is z-bucketed/vectorised, and
  the skin/support recursions need every layer. **Stitch open contours**
  (0.02 → 0.1 → 1 → 2 → 10 mm ladder, then force-close long leftovers) before
  any polygon work: trimesh's `polygons_full` silently drops open loops and
  returned 32 % of the bunny's volume. See `research/fdm-costing/robust_sections.py`.)*
  **AC:** 100k triangles profile in <500 ms in fast mode; area/perimeter within
  2 % of exact mode.
  Also here: **triangle-count ceiling with decimation for analysis** (G-3) — a
  100 MB STL must not OOM the container.

- [ ] **B1-3 · FDM feature decomposition + volume** · 3 d 🔒
  Wall, skin and infill line lengths per layer; extruded volume; mass with waste.
  **Ship the 100 %-infill self-check**: `V_extruded` must converge on
  `mesh.volume`; a >5 % divergence emits a warning and routes to a human.

- [ ] **B1-4 · FDM time model** · 3 d 🔒 ⛔ **the critical path — protect it**
  Acceleration de-rating (`v_peak = min(v, sqrt(a·s))`), travel and retraction,
  per-layer overhead, and the **minimum-layer-time cooling floor**. Skipping the
  first and last is why naive estimators run 40–60 % low on small detailed parts.
  *(amended 2026-09-17: the floor is Cura's exact rule — slow all extrusion
  uniformly until naive time reaches `t_min − travel`, never below
  `cool_min_speed`, travel never slowed — then re-run the kinematic model at the
  slowed speeds; a plain `max(t, t_min)` was 13 % low on a 10×10×150 column.
  Corner slow-downs: junction speed `jerk/(2·sin(θ/2))`; zig-zag infill adds
  two 45° junctions per line. Prototype in `research/fdm-costing/estimator.py`.)*
  Nothing else in this track is scheduled beside this. Do it alone, do it first.

- [ ] **B1-5 · Support model** · 2 d
  ~~Ray-cast overhang projection~~ *(amended 2026-09-17: use CuraEngine's own
  per-layer recursion — overhang = layer − offset(layer below, tan(angle)·h),
  joined top-down, minus xy-distance, plus interface layers. Ray casting
  recovered only 40–100 % of Cura's support material and 25–60 % of its time
  on the research corpus; keep it only as a cross-check.)* Keep the **3 mm
  self-bridging exclusion**. Per-process angles and densities.

- [ ] **B1-6 · Units & scale handling** · 2 d 🔒 **highest-value small ticket**
  `scale` is a required input. Implement the **implausible-bbox heuristic**: under
  ~5 mm in every axis or over 10× the largest build volume → `unitWarning` in the
  response so Track C can ask the customer. Scale participates in the geometry
  hash.
  ⚠️ Today there is **no units handling in the live flow at all** — an
  inch-authored STL quotes 16,387× wrong on volume (G-1).

- [ ] **B1-7 · Orientation handling** · 1 d 🔒
  `orientation` is a required input and is **applied to the mesh before slicing**
  — CuraEngine's CLI cannot rotate. Echo it in the response. Verified defect
  today: nothing applies DFM's recommendation before pricing (G-2).

- [ ] **B1-8 · Validation corpus + accuracy gate** · 3 d 🔒
  ~30 parts spanning thin-wall, solid, tall-thin, lattice, overhang, many-island,
  tiny, near-build-volume, organic. Ground truth from shop actuals where
  available, Tier 2 slices otherwise. `test_estimator_corpus.py` **fails CI** when
  any part leaves its band.
  **AC:** accuracy is a measured, enforced number — not a claim.

- [ ] **B1-9 · Tier 2 behind the contract** · 3 d 🔒
  `apps/slicer-service` served via `/estimate` with `backend=slicer`, returning
  the **identical response shape**. `auto` mode: Tier 2 for FDM when healthy,
  automatic fallback to Tier 1 with the `fallback` block populated. Log every
  Tier 2 run as a Tier 1 calibration sample.
  **AC:** killing the slicer degrades quotes to estimates and never breaks
  quoting; both tiers are byte-compatible in shape.

- [ ] **B1-10 · Full slicer parameter set + settings verification** · 3 d 🔒
  Extend `/analyze` to accept everything that changes price: `materialKey`
  (**never sent today**), wall count, top/bottom layers, support
  angle/density/pattern/type, adhesion type, nozzle diameter, initial layer.
  **Unknown parameter → 400, never silent-ignore.**
  Then **verify the settings took effect**: parse the G-code header, compare
  against what was requested, and `409` on divergence for pricing-relevant
  settings. `TEAM-TASKS.md` B0 records identical G-code from `infillPercent=5`
  and `80` — that class of bug must become impossible (G-10, G-11).

- [ ] **B1-11 · Native Julia quality profiles** · ~1 wk elapsed
  Real profiles for the 8 variants borrowing `julia_extended`. Elapsed-time-bound
  (needs shop machine time) — **start it early and run it in the background**.

### Phase 2 — pricing engine *(weeks 9–12)*

- [ ] **B2-1 · Config resolution chain** · 2 d — six levels, first non-null wins,
  with `resolvedFrom` provenance on every term.
- [ ] **B2-2 · Universal cost skeleton** · 3 d — the eight terms; machine rate
  split into depreciation + power × electricity + overhead; integer paise.
- [ ] **B2-3 · FDM cost model + `price_quote_line`** · 3 d 🔒 — the frozen
  signature. **AC:** the worked example in `PRICING-ENGINE-SPEC.md` §4.4
  reproduces exactly.
- [ ] **B2-4 · DFM gate & confidence routing** · 2 d — block / auto / warn /
  review, thresholds per process; route `extrapolating`, tier-disagreement, and
  DFM-unreachable to a human (G-9).
- [ ] **B2-5 · Calibration layer** · 2 d — least-squares fit per machine ×
  material from actuals **and from Tier 2 comparison samples**; confidence levels;
  the envelope check that makes the engine refuse rather than extrapolate.
- [ ] **B2-6 · Impact preview & backtest** · 2 d — a pure function over stored
  `QuoteLine` snapshots; no re-slicing needed.
- [ ] **B2-7 · `GET /estimator/profiles`** · 1 d — what makes admin dropdowns
  validated and closes audit P1-2.
- [ ] **B2-8 · Auto machine selection** · 3 d — cheapest available machine whose
  build volume fits the **oriented** bbox and which is **certified** for the
  material (G-26). Oversize → flag for splitting.
- [ ] **B2-9 · DFM repo split** · 3 d — move it out, freeze the contract, add
  consumer-side contract tests here. **Schedule after B1-4**, not beside it.

### Phase 3 — processes & ingestion *(weeks 13–18)*

- [ ] **B3-0 · Volume path — the shared non-FDM estimator** · 3 d
  `ESTIMATION-ENGINE.md` §4.2. **SLA/DLP/SLS/MJF/DMLS do not use the layer
  profile.** Return `partVolumeMm3`, `boundingBoxVolumeMm3` (AABB in the print
  orientation), `orientedBoundingBoxVolumeMm3`, `heightMm`, `surfaceAreaMm2`,
  `packingRatio`, `partsPerBuild`. A handful of trimesh calls, sub-100 ms.
  ⚠️ The **bounding box is the billing basis for powder beds and is
  orientation-dependent** — a 45° rotation can double it. Use the AABB in the
  print orientation; report the OBB for reference only.
  **AC:** volume and bbox within 0.1 % of trimesh ground truth on the corpus;
  `packingRatio` sane on a hollow enclosure (≈0.1) and a solid block (≈0.9).

- [ ] **B3-1 · Volume cost model — the shared skeleton** · 3 d
  `PRICING-ENGINE-SPEC.md` §3.2. One model, five processes:
  `material = volume_basis × costPerCc × (1+waste)`, `occupancy = bbox_cc ×
  buildVolumeCostPerCc`, `machine = (layers × timePerLayer + cc × timePerCc +
  setup) × costPerHour`.
  Implement `costingMode` (`volume_only` / `volume_plus_time` /
  `build_allocation`) and `costBasis` (`part_volume` / `bounding_box` /
  `max_of_both` / `blend`) — **these exist specifically to make double-counting
  impossible**; the machine term is disabled in `volume_only`.
  **AC:** the SLS worked example in `PRICING-ENGINE-SPEC.md` §4.5 reproduces
  exactly (₹2,785.4/unit).

- [ ] **B3-2 · Per-process parameterisation** · 2 d
  SLA (both time terms + touch-point supports), DLP (`timePerCcSeconds = 0`),
  SLS (bbox occupancy, zero support, `refreshFactor`), MJF (`timePerCcSeconds =
  0`, fusing ₹/cc + detailing ₹/cm² agents). **No per-process code branches** —
  these are all rows in `ProcessParameter`.

- [ ] **B3-3 · Powder-bed packing & quantity** · 2 d
  `partsPerBuild = floor(buildVolumeCc × packingEfficiency / bboxCc)`,
  `buildsNeeded = ceil(qty / partsPerBuild)`, per-build costs allocated. Plus the
  **project-level batch pass**: parts sharing a process and material pack into one
  estimated build rather than each carrying a full share (G-12, G-13).

- [ ] **B3-3b · DMLS** · 3 d
  Same volume model plus what dominates it: metal support at full material cost,
  **hours** of skilled support removal, argon per build hour, build plate, stress
  relief, plate removal. **Ships quote-on-request — do not enable auto-pricing.**

- [ ] **B3-4 · STEP / IGES ingestion** · 8 d — OpenCascade in its own container;
  exact B-rep volume; **explicit units** (kills G-1 for these formats); assembly
  tree → N parts; tessellation deviation as a pinned admin setting (G-4).
- [ ] **B3-5 · Mesh repair** · 8 d — offered never silent; new geometry hash;
  DFM re-run; volume change beyond a threshold routes to a human.
- [ ] **B3-6 · Part splitting** · 7 d — multi-body split (2 d) and oversize cut
  plans with axis-aligned cuts plus manual override (5 d).

---

## Watch out for

| | |
|---|---|
| **B1-4 is the critical path** | Two later tickets depend on it and it cannot be parallelised. Don't interleave it with the DFM repo split. |
| **Silent-ignore is the enemy** | Both CuraEngine ignoring settings and your own code defaulting a missing parameter. Fail loudly, always. |
| **You are pure; stay pure** | The estimator takes calibration coefficients as *input*. Never look them up. That is what makes an estimate reproducible from its own recorded inputs. |
| **Whose supports?** | When Tier 2 runs, use Cura's support numbers, not your ray-cast estimate. Record which (G-7). |
| **Calibration bootstrap** | For FDM, Tier 2 is your calibration target — thousands of samples without a single physical print. For the other four there is no such luxury; build the manual actuals form early. |
| **Schema changes go through Track A** | File an issue with the exact columns. Don't touch `schema.prisma`. |
