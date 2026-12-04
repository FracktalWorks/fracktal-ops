# FDM costing without a full slice — research and measured results

**Date:** 2026-09-17 · **Status:** research → **decided 2026-09-19, see the Decision block below**; no production code changed
**Question asked:** can we replace CuraEngine on Cloud Run with a simpler,
cheaper system of similar accuracy — ideally a first-principles cost function
from bounding box, height, aspect ratio, thin walls, porosity/infill, volume and
similar parameters — and what is the best way to do FDM costing from user
inputs that stays both simple and accurate?
**Companion docs:** [`ESTIMATION-ENGINE.md`](./ESTIMATION-ENGINE.md) (the
existing two-tier design this validates and amends),
[`PRICING-ENGINE-SPEC.md`](./PRICING-ENGINE-SPEC.md),
[`GCP-CLOUD-RUN-COST-ANALYSIS.md`](./GCP-CLOUD-RUN-COST-ANALYSIS.md)
**Reproduce:** [`research/fdm-costing/`](./research/fdm-costing/) — corpus
generator, slicer runner, prototype estimator, results CSV.

> ## ✅ Decision — 2026-09-19 (Pavan): finalized
>
> **Keep CuraEngine as the binding FDM number, slim its packaging, and add
> the per-layer cross-section estimator as Tier 1** (§7). One change to the
> plan as first written: **do not evaluate the vendored printer-profile
> formulas. Drive both tiers from one explicit, generic *machine-class
> settings* record** (≈15 numbers per machine class × quality tier, plus a
> per-material multiplier) fed to CuraEngine as `-s` overrides on top of its
> stock `fdmprinter` defaults, and to the estimator as the `machine` /
> `parameters` blocks the estimate contract already defines. Rationale: the
> price depends on about ten settings (§7.1); the other ~600 are inside the
> calibration band; an explicit record is admin-visible, testable, identical
> for both tiers, and makes the formula-evaluation bug (§4) moot instead of
> fixing it. Accuracy expectation: within 5–10 % of a full actual-profile
> slice once the numbers are seeded from a one-time Fracktory dump and
> calibrated per machine class (§7.2 `a, b`). **Work items:
> `TEAM-TASKS.md` FC-1…FC-8, with FC-1 rewritten to this decision.**
>
> ### The machine-class settings record (what FC-1 builds)
>
> Per **machine class** (Julia 250 / Volterra 300 ALF / Twin Dragon 600 …),
> per **quality tier** (Normal / High / Ultra → layer height), with a
> per-**material class** multiplier. Seed values below are the Julia 250
> Normal / 0.4 mm values the vendored profile formulas *intend* (derived by
> hand from `base_fracktal_printer.def.json` + `julia_250.def.json`) — **to
> be confirmed against one settings dump from the Fracktory desktop app
> before use**, then calibrated.
>
> | Field | Cura setting(s) it drives | Julia 250 · Normal seed | Stock default CuraEngine used until now |
> |---|---|---|---|
> | `nozzleDiameterMm` / `lineWidthMm` | `machine_nozzle_size`, `line_width` (+ wall/skin/infill widths) | 0.4 / 0.42 | 0.4 / 0.4 |
> | `layerHeightMm`, `initialLayerHeightMm` | `layer_height`, `layer_height_0` | 0.2 / 0.3 | (same, already sent) |
> | `wallCount` | `wall_line_count` | 2 | 2 |
> | `topLayers`, `bottomLayers` | `top_layers`, `bottom_layers` | **4 / 4** (0.8 mm) | **8 / 6** |
> | `speeds.wall` (outer) | `speed_wall_0` | **34** | 30 |
> | `speeds.innerWall` | `speed_wall_x`, `speed_wall` | **45** | 60 / 30 |
> | `speeds.skin` | `speed_topbottom` | **48** | 30 |
> | `speeds.infill` | `speed_infill` | 60 | 60 |
> | `speeds.travel` | `speed_travel` | 120 | 120 |
> | `speeds.firstLayer` | `speed_layer_0`, `speed_travel_layer_0` | 24 / 80 | 30 / 60 |
> | `speeds.support` | `speed_support` (+ interface ×0.7) | 48 | 60 |
> | `accelerationMmS2`, `jerkMmS` | `machine_acceleration`, `machine_max_jerk_xy` (+ per-axis max) | 1000 / 20 | 1000 / 20 |
> | `minLayerTimeS`, `minSpeedMmS` | `cool_min_layer_time`, `cool_min_speed` | 6 / 7 | 6 / 10 |
> | `infillPattern` | `infill_pattern` (+ `infill_line_distance` computed as today) | triangles (zigzag >80 %) | grid |
> | `supportType`, `supportAngleDeg`, `supportDensityPercent`, `supportInterface` | `support_structure`, `support_angle`, `support_infill_rate`, `support_interface_enable` | **tree** / 50 / — / on | normal / 50 / 15 / on |
> | `adhesionType`, `brimLineCount` | `adhesion_type`, `brim_line_count` | brim / 6 | brim / 6 |
> | `retractionMm`, `retractionSpeedMmS` | `retraction_amount`, `retraction_speed` | 1.2 / 60 | 6.5 / 60 |
> | material class: `speedMultiplier`, `maxFlowMm3S`, `printTempC`, `bedTempC`, `densityGCm3` | `speed_*` scaling, flow cap, temps (from the `.fdm_material` XML as today) | PLA 1.0 / 12 / 190 / 60 / 1.24 | — |
>
> Everything not in this table stays at CuraEngine's stock default on
> purpose. The record lives as a versioned seed file in
> `apps/slicer-service/resources/machine_classes/` (so the slicer works
> with no DB) and, later, as an admin-editable JSON column on `Machine`
> (Track A owns the schema). `minSpeedMmS`, `brimLineCount`, `retraction*`
> and `speeds.firstLayer` are additions to the contract's `machine` block
> and need the three track owners' sign-off per `contracts/estimate.md`.

---

## 0. Answer in one page

1. **CuraEngine is not the expensive part.** The engine is a 12 MB binary that
   needs 9.4 MB of shared libraries. The container ships a 1.3 GB extracted
   Cura GUI AppImage around it. Measured here on 25 slices of an 18-part corpus:
   median slice 1.5 s, mean 2.1 s on clean meshes, peak RSS 52–223 MB. At
   Cloud Run's request-based rate that is roughly $0.0001 per slice, and the
   monthly free tier covers ~11,000 eight-second slices (or ~45,000
   two-second ones) at the current 2 vCPU / 4 GiB sizing. The only real Cura costs are (a) the image bloat, (b) the
   `--min-instances=1` warm instance (~$39/month at this sizing, more than
   all compute at ≤10k slices/month), and (c) pathological inputs: a
   non-watertight 43k-triangle mesh took 50–83 s because Cura's contour
   stitching is cubic. **Fix the packaging (§3.3), not the engine.**

2. **A slicer-free estimator built from per-layer cross-sections is viable
   and worth building — but only as the *live/preview and fallback* number,
   exactly as `ESTIMATION-ENGINE.md` already specifies.** The prototype
   written for this research (pure Python: trimesh + shapely, no toolpaths)
   lands, against CuraEngine's own numbers, at **6.9 % mean absolute error on
   print time and 3.1 % on material** for parts without supports, and 16 % /
   8 % with supports (support modelling is the open problem). Its wall path
   lengths match Cura to the millimetre. A single fitted calibration factor
   brings all-parts time error to 8.3 %.

3. **Bulk "physical parameter" cost functions — volume, bounding box, aspect
   ratio, surface area — cannot reach that.** Measured on the same corpus: a
   good shell-plus-infill heuristic is off by 23 % on time (max 59 %), and a
   volume-only model by 50 % (max 81 %). The literature agrees (20–35 % for
   parametric estimators, 13–24 % MAPE for ML on global features). The
   errors are structural, not tunable: a hollow enclosure, a tall column and
   a solid block of the same volume print in wildly different times, and no
   scalar feature set separates them. This is the mechanism behind the
   "hallucinated" Phasio prices. Use bulk features only for coarse routing
   (lead-time bands, "needs a human"), never for a price.

4. **The current CuraEngine setup is not running the Julia profile at all.**
   Headless CuraEngine never evaluates Cura's Python `"value"` formulas; the
   Fracktal definitions express every feature speed, wall count and skin
   thickness as a formula, so the engine silently falls back to
   `fdmprinter.def.json` stock defaults (outer wall 30 mm/s, skin 30 mm/s,
   8 top + 6 bottom layers, `support_structure=normal` instead of the
   profile's tree supports). This is the most likely root cause of the
   still-open finding in `PROGRESS.md` (2026-08-04) that our slices run
   1.3–3× longer than the Fracktory desktop app, worse on small parts. The
   fix (decided 2026-09-19) is to stop depending on the profile chain and
   drive the engine from an explicit machine-class settings record (§4,
   Decision block above). **Any accuracy work — estimator or slicer — is
   pointless until the binding number is computed with the right settings.**

5. **No other open-source slicer is meaningfully cheaper or more accurate.**
   PrusaSlicer, OrcaSlicer, SuperSlicer and CuraEngine all use the same
   Marlin-planner time model; the one controlled study found Cura the *most*
   accurate against a stopwatch. Kiri:Moto's estimate is unverified; WASM
   builds are 3× slower; the Python/Go/Rust slicers are toys. A slim
   CuraEngine build is the right Tier 2. Details in §6.

**Recommended architecture** (§7): one contract, two engines, calibrated
against each other. Tier 1 = per-layer cross-section estimator (this
research's algorithm, hardened) for instant feedback, all non-FDM processes,
and fallback. Tier 2 = slim CuraEngine driven by the explicit machine-class
settings, as the binding FDM number. Customer inputs stay at five: material, quality tier, infill,
supports, quantity; everything else resolves from admin machine profiles.

---

## 1. What "replace Cura" actually decomposes into

The request bundles three separable problems. They have different answers.

| Problem | What it costs today | Best lever |
|---|---|---|
| **Compute cost** of a slice on Cloud Run | ~$0.0001 per slice; free tier covers ~11k eight-second slices/month; warm instance $39/month | slim image, drop or downsize `--min-instances`, cap triangle count |
| **Accuracy** of the number we bill on | unknown vs. shop floor; 1.3–3× vs. Fracktory app (§4) | explicit machine-class settings (Decision block); then calibrate against actuals |
| **Dependency** on one vendored binary | outage = no FDM quotes; slow slices block the UI | Tier 1 estimator behind the same contract (`ESTIMATION-ENGINE.md` §1.0) |

A "simpler system of similar performance" is therefore not one thing. The
slicer stays as the binding number because nothing simpler reproduces it
within the ±5 % a price needs; the estimator is added for speed and
independence; the packaging is fixed for cost.

---

## 2. Method — what was measured here, not assumed

Everything below marked *measured* was run in this session on a 4-vCPU
sandbox with the repo's own `apps/slicer-service` pipeline (`cura_command.py`
→ CuraEngine 5.9.0 from the same AppImage the Dockerfile downloads), printer
`julia_250`, material `fracktal_pla_175`, quality `normal` (0.2 mm), 20 %
infill, with and without supports. Ground truth is CuraEngine's own
`Print time (s)` and `Filament (mm^3)` — i.e. the number the platform bills
on today — plus a G-code pass that extracts per-feature path lengths.

**Corpus (18 parts, 25 slices)** — chosen to span where estimators fail:
solid block, 8 mm cube (cooling-floor dominated), 20 mm cube, 180×120×40
block, thin-walled open box (2 mm walls), 1.2 mm-walled cup (walls thinner
than 2 lines), 3 mm tube, 10×10×150 column, cylinder, 100×100×3 plate (all
skin), plate with 25 pegs (many islands), L-bracket with a 36 mm overhang,
sphere (every layer different), perforated block (36 holes), the Stanford
bunny (non-watertight, 123 boundary edges), a 43k-triangle cycloidal gear
(non-watertight), a machined-part STL (`featuretype`), and a 327k-triangle
sphere for scaling.

**Three estimators scored against Cura on identical settings:**

- **Volume-only** (`bulk_v0`): extruded volume = mesh volume × (infill +
  fixed shell fraction); time = volume ÷ mean flow. What "price per cm³"
  tools do.
- **Bulk shell + infill** (`bulk_v1`): vertical surface area × wall
  thickness + horizontal area × skin thickness + interior × infill %; time
  per feature at nominal flow + per-layer overhead + min-layer-time floor.
  The best a bounding-box / area / volume model can do without sectioning.
- **Layer-based** (`estimator.py`, ~300 lines): cross-section every layer,
  offset walls, derive skin/infill/support regions, path lengths from areas
  and Cura's own line-distance formulas, time from a Marlin-style trapezoid
  planner with junction-jerk corner slowdowns and Cura's exact
  minimum-layer-time rule. No toolpaths are generated. §5 has the algorithm.

Web research (four parallel streams; sources in §9) covered the academic
build-time literature, commercial instant-quote mechanisms, every open-source
slicer with a headless mode, Python geometry libraries, and Cloud Run
pricing. Claims from it are marked **[lit]** or **[verified source]**; the
sandbox measurements are marked **[measured]**.

---

## 3. Finding 1 — the cost of CuraEngine is packaging, not compute

### 3.1 What a slice actually costs **[measured]**

| Part | Triangles | Supports | Cura wall time | Peak RSS |
|---|---|---|---|---|
| 20 mm cube | 12 | no | 0.05 s | 52 MB |
| 180×120×40 block | 12 | no | 0.48 s | 52 MB |
| plate + 25 pegs | 3,212 | yes | 4.3 s | 58 MB |
| bunny (dirty mesh) | 16,301 | yes | 11.2 s | 58 MB |
| sphere, 327k triangles | 327,680 | no | 5.9 s | 223 MB |
| cycloidal gear (dirty mesh) | 43,368 | no / yes | **49.6 s / 82.7 s** | 96 / 104 MB |

Median across all 25 slices: 1.5 s. Mean excluding the cycloidal: 2.1 s.
The cycloidal is the important outlier: it is not big, it is
**non-watertight**, and CuraEngine's `stitch()` phase (closes gaps up to
10 mm, O(n³) in open polylines — [verified source] `src/slicer.cpp`) is what
burns the time. This matches the 2026-08-19 production hang and the 180 s
timeouts already documented in `GCP-CLOUD-RUN-DEPLOY.md` §6: the cost tail
is driven by mesh *quality*, not mesh *size*. A cheap pre-check
(`boundary_edge_count`, which DFM already computes) predicts it.

### 3.1.1 Finding 1b — Watertight Support Complexity (#232) **[measured]**

The original mesh pre-gate assumed watertightness was sufficient to prevent slow slices.
Production incident #232 disproved this: a valid, 100% watertight ~81,920-triangle noisy
icosphere with supports enabled repeatedly timed out (>180s) on Cloud Run.

The cause is not stitch repair, but tree support generation over a rough, heavily fragmented
overhang surface. When surface noise breaks the overhang into thousands of tiny disconnected
islands, CuraEngine must trace separate support branches layer by layer, consuming extreme CPU.

Measured staging examples:

| Mesh | Triangles | Overhang faces | Boundary edges | Result |
|---|---:|---:|---:|---:|
| Smooth sphere | 20,480 | 5,122 | 186 | ~10 s |
| Noisy sphere | 20,480 | 5,158 | 7,922 | ~63 s |
| Noisy sphere | 81,920 | 20,551 | 8,195 | ~114 s |
| Noisy sphere | 81,920 | 20,565 | 19,143 | ~179 s |
| Noisy sphere | 81,920 | 20,555 | 40,467 | timed out (>180 s) |

#### Why Support Complexity Differs from Mesh Complexity
- **Mesh complexity** concerns topological integrity (holes, open boundaries, non-manifold edges) and overall triangle volume. A clean watertight mesh bypasses mesh repair entirely.
- **Support complexity** is driven by the spatial fragmentation of overhang boundaries when `supportEnabled=True`.
- **Composite heuristic**: Raw boundary-edge count alone produces false positives on smooth surfaces with subtle noise. The pre-gate normalizes by overhang face count ($B / F_{ov}$ roughness $\ge 0.8$) and uses a composite score $(B \times F_{ov}) / 100,000 \ge 5000$ with triangle count $\ge 40,000$ and boundary edges $\ge 15,000$. Dense smooth meshes (e.g. 327k triangles) retain roughness $< 0.05$ and score $< 100$, slicing normally.
- **Rollout & Fallback**: Guarded by `SUPPORT_COMPLEXITY_MODE=shadow|provisional|enforce`. In `provisional` mode, high-risk meshes bypass CuraEngine and return HTTP 422 for engineer review, cached in the backend `TOO_COMPLEX` memo to prevent repeated wasted slices.

#### Production shadow results (2026-12-01): the score does not predict slow slices — known gap **[measured]**

Production has run the pre-gate in `shadow` since it merged (2026-10-27). Read-only
pull of the slicer-service logs for the 35 days to 2026-12-01: 16 support-enabled
`support_complexity_evaluation` lines, joined to their `support_complexity_outcome`
by `request_id`. Every evaluation logged `decision=allow` (shadow never blocks), so
the score column is what `provisional`/`enforce` would have acted on:

| Request (prefix) | Triangles | Roughness | Score | Outcome |
|---|---:|---:|---:|---|
| `9237fa09` | 632,744 | 0.30 | **59,218** | exact slice, 47 s |
| `ac2e3733` | 534,244 | 0.14 | **32,536** | exact slice, 85 s |
| `fd0c2293` | 537,988 | 0.21 | 3,148 | **timeout, 180.6 s** |
| `191f6d36`, `25932b2e`, `a0e6fdf2` (one part, 3 tries) | 103,068 | 0.16 | 356 | **timeout, 180.2–180.3 s** |

At the 5,000 threshold, the only two parts over it sliced fine, and every part that
timed out scored under it: the score is wrong in both directions on real uploads.
None of the four slow parts is rough in the sense of the staging corpus above
(roughness 0.16–0.21, not > 1.5), so the cause of the production timeouts is not yet
known. Sixteen samples are not enough to re-fit the score.

**Decision (2026-12-01): keep `SUPPORT_COMPLEXITY_MODE=shadow`; this is a known gap.**
Do not switch production to `provisional` or `enforce` on the current score. The
180 s support budget stays the only protection, and a part that hits it goes to
manual review on the order. Revisit with more shadow data; re-run the query in
`GCP-CLOUD-RUN-DEPLOY.md` §4.1 and extend this table first.

### 3.2 What that costs on Cloud Run

Rates from the repo's own billing-catalog pull (`GCP-CLOUD-RUN-COST-ANALYSIS.md`
§2, Tier 1, request-based): $0.000024/vCPU-s, $0.0000025/GiB-s; free tier
180,000 vCPU-s + 360,000 GiB-s per month.

| Scenario | Per slice | 1k / 10k / 100k slices per month (after free tier) |
|---|---|---|
| CuraEngine, 2 vCPU / 4 GiB, 2 s typical | $0.00012 | $0 / $0 / ~$6 |
| CuraEngine, same, 8 s (support-heavy parts) | $0.00046 | $0 / $0 / ~$41 |
| CuraEngine, 60 s pathological | $0.0035 | $0 / ~$30 / ~$343 |
| Estimator, 1 vCPU / 512 MiB, 1 s | $0.000025 | $0 / $0 / $0 (inside free tier) |
| **Warm instance** `--min-instances=1` at 2 vCPU / 4 GiB | — | **$38.88 / month regardless of traffic** |

Two conclusions the founder should have in front of them:

- **Per-slice duration, not engine choice, is the cost lever.** The
  difference between a 2 s and a 60 s slice is 30×; the difference between
  CuraEngine and any other C++ slicer is <2× (§6). Bounding the tail
  (triangle cap, watertightness gate, 60 s timeout instead of 180 s) is
  worth more than any engine swap.
- **The warm instance is the bill.** `--min-instances=1` was set 2026-09-08
  for latency. At ≤10k slices/month it costs more than all slicing
  combined. Cloud Run does not count image size against cold-start time
  (image streaming — [verified source] Cloud Run docs), so the ~5–10 s cold
  start is Python import time, not the 1.3 GB of Qt. A Tier 1 estimator
  that answers the interactive path in <1 s removes the reason for the
  warm instance entirely.

### 3.3 Slim the image — the zero-risk win **[measured]**

`ldd` on the patched binary: CuraEngine needs exactly four bundled shared
objects from the AppImage — `libArcus.so`, `libpolyclipping.so.22`,
`libssl.so.3`, `libcrypto.so.3` — **9.4 MB total**, plus system libgomp/
libstdc++. The Dockerfile currently copies every `usr/lib*`, `lib*` and
`*.so*` in the squashfs (Qt6, PyQt6, Python 3.10, Charon…), which is where
the 1.3 GB comes from. Copying only the `ldd`-listed libraries drops the
runtime payload from ~1.3 GB to ~22 MB with no behaviour change. Building
CuraEngine from source with Conan (`enable_arcus=False`) would go further
but is fiddly (**[lit]** NixOS packaging thread); the copy-only-what-`ldd`-
needs approach is a one-line Dockerfile change.

Also worth doing: pass `-m 2` (CuraEngine 5 uses a `std::thread` pool sized
to `hardware_concurrency()-1`, not OpenMP — [verified source]
`src/Application.cpp`) so the subprocess does not oversubscribe the 2 vCPU
container, and lower the 180 s timeout to 60 s with a watertightness
pre-gate.

---

## 4. Finding 2 — headless CuraEngine is not running the Julia profile

This was found while dumping the settings the benchmark actually ran with,
and it changes what "accuracy" means for everything else in this document.

**Mechanism [verified source, measured].** Cura's definition files carry two
kinds of values: `default_value` (a literal) and `value` (a Python
expression such as `"min(round(speed_print * 0.75, 0), 100)"`). Only the
Cura *frontend* evaluates `value`; the C++ engine reads `default_value`.
`def_json_resolver.py` flattens the inheritance chain and converts
numeric-looking `value` strings to `default_value`, but leaves every
non-trivial formula untouched — so CuraEngine ignores it and uses the stock
`fdmprinter.def.json` default. The flattened definition used for every
slice in this benchmark resolved to:

| Setting | Fracktal profile intends (formula, as the Fracktory GUI would evaluate for `julia_250`) | What headless CuraEngine actually used |
|---|---|---|
| `speed_wall_0` (outer wall) | `min(round(speed_wall*0.75),80)` → **34 mm/s** | **30 mm/s** (stock default) |
| `speed_wall` / `speed_wall_x` | `min(round(speed_print*0.75),100)` → **45** | **30 / 60** |
| `speed_topbottom` (skin) | `min(round(speed_print*0.8),100)` → **48** | **30** |
| `speed_layer_0` | `min(25, round(speed_print*0.4))` → **24** | 30 |
| `top_bottom_thickness` → layers | 0.8 mm → **4 top / 4 bottom** at 0.2 mm | **8 top / 6 bottom** (stock `top_layers`/`bottom_layers` defaults; the thickness→layers formula is never evaluated) |
| `wall_line_count` | `round((wall_thickness-w0)/wx)+1` → 2 | 2 (coincidentally the stock default) |
| `infill_pattern` | `'zigzag' if density>80 else 'triangles'` → **triangles** | **grid** (and `slicer.py` computes `infill_line_distance` with the grid multiplier, so density is at least self-consistent) |
| `support_structure` | `'tree'` | **normal** (zigzag, 15 %, with interface) |
| `line_width` | `round(machine_nozzle_size*1.05,2)` → 0.42 | 0.4 (set explicitly by `-s line_width=0.4` from the CLI) |
| `cool_min_layer_time` | 6 | 6 (numeric `value`, correctly converted) |
| `machine_acceleration` / `machine_max_jerk_xy` | 1000 / 20 | 1000 / 20 |

**Consequences.** Skin prints at 30 instead of 48 mm/s *and* there is
1.6 + 1.2 mm of it instead of 0.8 + 0.8 mm; outer walls at 30 instead of
34. Skin and walls are 51 % of all extrusion length in this corpus (§5.4),
and their share grows as parts get smaller. That is exactly the shape of
the unresolved 2026-08-04 finding in `PROGRESS.md`: "print time
overestimated 1.3×–3.06× across every config, worse as the part gets
smaller … not yet root-caused". It is also why the H1 fix (2026-08-03) had
to compute `infill_line_distance` in Python — the same non-evaluation
mechanism, seen from the other side.

**Fix — decided 2026-09-19: explicit settings, not a formula evaluator.**
Two options were on the table. (a) Give `def_json_resolver.py` a restricted
evaluator for Cura's Python `value` expressions (what the Cura frontend's
`SettingFunction` does) so the vendored profile chain resolves as the GUI
would. (b) Stop depending on the profile chain: keep CuraEngine on its stock
`fdmprinter` defaults and pass an explicit, generic **machine-class settings
record** (the ~15 fields that move the price, Decision block at the top) as
`-s` overrides — the same record the estimator reads. **(b) was chosen**:
it is smaller, admin-visible and testable, gives both tiers one source of
truth, tolerates profile drift between the vendored files and the
Fracktory app, and the fields it leaves at stock defaults are inside the
calibration band. The cost is a one-time dump of the intended values from
the Fracktory app to seed it (the table in the Decision block is the
formula-derived starting point), and per-material nuance reduced to a speed
multiplier + max flow rate. Verify the same way H1 did: dump the resolved
settings from our engine (`-p`) and from the Fracktory app for one config
and diff the ~15 fields. **Do this before any calibration work**, because
every calibration sample collected today is against the wrong settings.

---

## 5. Finding 3 — what a slicer-free estimator can and cannot do

### 5.1 The field, in three tiers of information

| Tier | Inputs | Documented accuracy vs. slicer or actuals **[lit]** | Who uses it |
|---|---|---|---|
| **Global features** — volume, bbox, surface area, height, aspect ratio, support volume | 5–20 scalars | Parametric estimators 20–35 % (Munguía 2009); ANN on 5 features MAPE 20–24 %, voxel CNN 13–21 %, R² 0.86–0.90 on 2,948 Thingiverse parts (Oh et al. 2021, NIST); linear geometry index R² 0.58 (Kristiawan 2025) | Hubs' per-cm³ formula, Shapeways (volume + machine-space), Sculpteo, most GitHub "cost calculators", Phasio-style engines |
| **Per-layer / cross-section features** — contour length, area, islands, layer count, overhang per layer | O(layers) profiles | Di Angelo & Di Stefano ANN 3–16 % (FDM); Zhang/Bernard ~10 %; Rickenbacher regression on N_layers + V + S_support; **this prototype 6.9 % / 3.1 % [measured]** | Nobody as OSS — this gap is real |
| **Mesh-native ML** (PAGE-Net GNN, 2026) | mesh graph + 17 global feats + 4 params | R² > 0.96, WAPE 1–2 % vs PrusaSlicer on 90k labelled instances; support mass only R² 0.68 | Xometry-class players regress *price* on geometry over millions of historical quotes (patents US11086292 etc. — no slicing anywhere in the claims) |
| **Full slice** | toolpath | exact against itself; vs stopwatch Cura MAE 49.5 min, PrusaSlicer 203 min on multi-hour prints (Manford 2022) | every bureau that publishes a defensible FDM time |

Two facts from the literature anchor the design:

- **Kinematics, not volume, is the error term on small parts.** For a
  segment of length *L* with acceleration *a* from junction speed *v_j* to
  cruise *v*, effective speed is far below nominal: at *v* = 60, *a* = 3000,
  *v_j* = 10, a 1 mm segment averages 33 mm/s, 5 mm 51 mm/s, 20 mm 58 mm/s.
  A fitted per-machine "average printing speed" model cut error from
  48–59 % (naive length/speed) to <5.5 % mean, 8.5 % max on real prints
  (Materials 2019, PMC6926927). Firmware-in-the-loop simulation gets 0.04 %
  (TimeKlip 2026). Non-printing motion can be up to 50 % of a print.
- **Hollow vs solid is unrecoverable from scalars.** Shapeways added a
  "machine space" term precisely because per-cm³ pricing over-charged
  hollow parts and under-charged tall thin ones; Hubs' knowledge base
  documents parts where support doubled the material the formula never
  saw. The literature's top-ranked drivers for FDM time are layer count,
  per-layer contour length, per-layer area, island count and contour
  segment statistics (Hallmann 2019 sensitivity; Kristiawan 2025) — all
  per-layer quantities.

### 5.2 Measured results on the corpus **[measured]**

Error is relative to CuraEngine 5.9.0 on identical settings. Full per-part
table in Appendix A; CSV in `research/fdm-costing/results.csv`.

| Model | Print time MAPE (median / max) | Material MAPE (median / max) |
|---|---|---|
| **Layer-based estimator, no supports** (18 slices) | **6.9 % (6.9 / 15.6)**, bias −5.5 % | **3.1 % (max 7.9)** |
| Layer-based estimator, supports on (7 slices) | 16.5 % (18.8 / 33.8), bias −15 % | 8.0 % (max 20) |
| Layer-based, all 25, one fitted global factor (1.055), leave-one-out | 8.3 % (6.3 / 30.4) | — |
| Bulk shell + infill heuristic, all 25 | 23.5 % (26 / 59) | 9.8 % (7.3 / 45) |
| Bulk shell + infill, best leave-one-out linear fit | 17.9 % (18.1 / 53) | — |
| Volume-only, all 25 | 50.1 % (57 / 81) | 32.5 % (39 / 64) |

What the per-part table shows:

- **Wall geometry is exact.** On the 1.2 mm cup the estimator's outer-wall
  length is 127,650 mm vs Cura's 127,649; inner wall 64,463 vs 64,462;
  total time 7,592 s vs 7,623 s (−0.4 %). Material is within ±5 % on every
  clean part. This is the cross-section doing what bulk features cannot:
  the cup, tube, hollow box and thin plate all come out right because the
  estimator *sees* the wall band, the skin band and the (absent) infill
  region per layer.
- **The remaining time error is a consistent −5 % to −15 % under-estimate
  on small or curved parts** (cube −8 %, 8 mm cube −11 %, column −12 %,
  sphere −14 %, cycloidal −16 %) and +9 % on the hollow box. Diagnosed from
  the G-code: Cura's planner spends more time in junction slow-downs than
  the prototype models — its zigzag infill emits ~3.4 moves per infill
  line, its walls carry seam/wipe/coast moves, and its travel is
  retraction-heavy on multi-island layers. This is the residual the
  calibration layer in `ESTIMATION-ENGINE.md` §3.6 is designed to absorb,
  and the literature's fitted-speed approach shows it collapses to <8 %
  once *a*, *v_j* and per-feature speeds are fitted per machine.
- **Bulk heuristics fail where predicted.** Volume-only is −68 % on the cup,
  −78 % on the tiny cube, +57 % on the big block: the sign flips with
  surface-to-volume ratio, so no single factor fixes it. The shell+infill
  heuristic (the best bounding-box/area model) is still −36 % on the
  perforated block (36 holes = perimeter it cannot see), −33 % on the
  bunny, +25 % on the cup, and its leave-one-out calibrated error is
  still 18 %.
- **Support is the open problem for any non-slicing model.** The
  face-normal ray-cast estimate recovers 40–100 % of Cura's support
  material and 25–60 % of its support *time*: Cura's "normal" supports add
  brim, interface roofs/floors, towers for tiny islands, xy-offset, and
  join distance that a projected-area model doesn't see. PAGE-Net's
  90k-sample GNN gets R² 0.68 on support mass for the same reason. The
  right answer is the layer recursion CuraEngine itself uses
  (`support.cpp::computeBasicAndFullOverhang` — overhang = layer − offset
  of layer below, joined top-down, minus xy-distance; [verified source]),
  which is 2–3 polygon ops per layer and reproduces the support *area*
  almost exactly — see §7.2. Until then, price supports from the Tier 2
  slice or a bounded surcharge, never from the estimate.
- **Dirty meshes must be stitched, not dropped.** trimesh's
  `polygons_full` silently discards every open contour: on the bunny it
  yielded 32 % of the mesh volume. The prototype's contour stitcher
  (tolerance ladder 0.02 → 0.1 → 1 → 2 → 10 mm, PrusaSlicer's ladder plus
  Cura's 10 mm cap, then force-close long leftovers) recovers 101 % of
  the bunny's volume and brings it to −7 % on time / +1 % on material.
  Fifteen minutes of this research went to discovering that; it is the
  single most important robustness rule for a production estimator.

### 5.3 Runtime — the honest surprise **[measured]**

The prototype is **slower than CuraEngine** on average: 11.3 s mean
(max 72 s on the pegs plate; 228 s on the dirty cycloidal) vs Cura's 2.1 s
(max 11 s; 83 s). The cause is not mainly the cross-sectioning (trimesh's plane–triangle
intersection is vectorised; a z-bucketed numpy implementation is
published at 0.73 s for 1.3M triangles × 500 planes **[lit]**) but
pure-Python contour chaining and per-layer shapely set operations — in particular the
skin computation, which intersects each layer with the 8 layers above and
6 below. This is fixable to ~1–3 s with known techniques (z-bucketed
vectorised slicing at 0.73 s per 1.3M triangles per a published numpy
implementation **[lit]**; `shapely.polygonize` or numba for chaining;
fixed-precision overlays, which alone gave 7× on the cylinder; comparing
against only the *k*-th layer above/below for skin). But it means the
claim "a Python estimator is cheaper to run than CuraEngine" is **false
until that engineering is done**, and cost alone is not a reason to build
it. Latency for the interactive path (a slider that re-prices on every
change) and independence from the slicer are.

### 5.4 Where the time actually goes (why a formula needs layers)

Extrusion + travel path length across the 18 no-support slices, from
CuraEngine's G-code **[measured]**: skin 30 %, sparse infill 42 %, outer
wall 11 %, inner wall 10 %, travel 7 %, brim <1 %. Because skin and walls
print at half the infill speed, walls+skin are the *majority of time* on
most parts in this corpus (the big block, where sparse infill dominates,
is the exception). Any cost function that starts from
"volume × infill %" has the minority term right and the majority term
wrong.

---

## 6. Finding 4 — the alternative slicers **[lit, verified where marked]**

| Candidate | Headless | Time model | Size | Verdict |
|---|---|---|---|---|
| **CuraEngine 5.x** (current) | yes, pure CLI | Marlin-planner port (`src/timeEstimate.cpp`, [verified source]); most accurate of three slicers vs stopwatch in Manford 2022 (MAE 49.5 min) | 12 MB + 9.4 MB libs **[measured]** | **Keep; slim it (§3.3); evaluate formulas (§4)** |
| **PrusaSlicer 2.9** | yes, no display needed ([verified source] CI use); Debian pkg 162 MB installed, pulls GTK/wx even for CLI | Same Marlin-planner family (`GCodeProcessor.cpp`); Normal+Stealth; **wrong under Klipper limits** (#15138); MAE 203 min in Manford 2022 (likely mis-set limits) | ~95 MB AppImage; 75–300 MB RSS, 1–34 s user time per part on a 2-core VM ([verified source] prusaslicer-cli-docker stats) | No accuracy or cost gain; full profile re-authoring (`.def.json`/`.inst.cfg`/`.fdm_material` → `.ini`) |
| **OrcaSlicer / Bambu Studio** | yes (`--slice 1 --load-settings …`); ~110 MB headless sidecar exists ([verified source] Bambuddy) | PrusaSlicer-derived | ~110–220 MB | Smallest full slicer; same re-authoring cost; 43 settings CLI-blocked |
| **SuperSlicer** | yes | PrusaSlicer-derived | — | Same as PrusaSlicer |
| **Kiri:Moto** (JS, MIT) | yes, Node CLI | **unverified** (source unreachable this session) | ~150 MB Node | Unknown provenance of the number we would bill on — no |
| **cura-wasm / OrcaWasm** | Node/browser | same engine, older version | small | ~3× slower, single-threaded, cura-wasm archived 2023 — no (matches `CLIENT-SIDE-RENDERING-RESEARCH.md`) |
| **Mandoline (Py), GoSlice (Go), Gladius (Rust), ColdCrabby (Rust)** | CLI | Mandoline & Gladius self-report unreliable/acceleration-blind times; others none | tiny | Not production slicers; Mandoline crashes on Benchy |
| **Slic3r 1.3, IceSL, Skeinforge** | — | — | — | Dead or GUI-only |
| **G-code post-simulators** (PrintTimeGenius, gcodestat, klipper_estimator) | post-slice | firmware simulation, <3 % vs actuals | tiny | **Useful add-on**: run on our own G-code with the Julia's real planner constants for a better *time* without changing the slicer |
| **pyslm / pyclipr** | library | laser-scan time model (L-PBF), not FDM | — | Reusable offset/hatch code for Tier 1, not a slicer |

Every open-source quote engine that produces a defensible FDM time still
calls PrusaSlicer or CuraEngine; the rest are volume heuristics. There is
**no** packaged "estimate-only slicer" that computes per-layer perimeter and
area without toolpaths — the thing §5 shows works. That is the gap
`ESTIMATION-ENGINE.md` targets, and this research confirms it is worth
filling rather than waiting for.

---

## 7. Recommended way to do FDM costing

### 7.1 Inputs — as simple as possible, no simpler

What the customer sets (five things, all already in the UI):

| Customer input | What it drives | Sensitivity (literature ranking + this corpus) |
|---|---|---|
| **Material** | density → mass; speed cap / cooling → time; `slicerMaterialKey` → Tier 2 | 10–25 % on time for engineering materials |
| **Quality tier** (Normal / High / Ultra → layer height) | layer count — the single most sensitive parameter (Hallmann 2019) | ~1/layer_height on time |
| **Infill %** | sparse infill volume and its path length | 42 % of path length in this corpus, but at the fastest speed |
| **Supports** (auto / on / off) | support material and time; the least predictable term | up to 2× material on overhang-heavy parts |
| **Quantity** | amortisation of startup and per-job labour | linear, with batch breaks |

What the *admin* sets once per machine/material and the customer never sees
(these are what `ESTIMATION-ENGINE.md` §2 already routes through
`Machine`/`ParameterSet`): line width, wall count, top/bottom thickness,
per-feature speeds, acceleration, jerk, minimum layer time, adhesion,
support angle/density/pattern, calibration coefficients. Orientation comes
from DFM's recommendation, not the customer.

**Parameters the request mentioned that should *not* be direct cost
inputs:** aspect ratio, bounding-box volume, "estimated porosity". They are
proxies for layer count, chamber occupancy and infill — each of which is
computed directly and exactly by the layer profile. Bounding box *is* the
right billing basis for powder-bed processes (SLS/MJF occupancy,
`ESTIMATION-ENGINE.md` §4.2), just not for FDM time.

### 7.2 The cost function

Pricing stays as `PRICING-ENGINE-SPEC.md`'s 8-term skeleton. The estimator's
job is only the two physical quantities it feeds — **machine time** and
**material** — and this is the form that works, per layer *i* (heights at
Cura's mid-layer planes: `h0/2`, then `h0 + (i−½)h`):

```
P_i        = union of stitched cross-section polygons at layer i          (§5.2: stitch, never drop)
W_i        = P_i − offset(P_i, −walls·w)          wall band  →  V_wall,i = area(W_i)·h      (exact, Arachne-agnostic)
loops_i    = boundary(offset(P_i, −(k+½)·w)), k = 0..walls−1 ; if the k-th offset vanishes, one centre line of half the band boundary
R_i        = offset(P_i, −walls·w)                inner region
Skin_i     = R_i − ( ∩_{j=1..top} R_{i+j}  ∩  ∩_{j=1..bottom} R_{i−j} ),  then open by skin_preshrink (1 mm) and expand by 1 mm ∩ R_i
Infill_i   = R_i − Skin_i
L_skin,i   = area(Skin_i)/w + skin outline               L_infill,i = area(Infill_i) · dirs / line_distance  (+ ½·n_lines·line_distance if zig-zag connected)
line_distance = w·100/density · {grid 2, triangles/cubic 3, lines/gyroid 1, lightning 1.6}     ← Cura's own formula, so volume ≈ density for every pattern
Support_i  = ((P_i − offset(P_{i−1}, tan(angle)·h)) joined top-down with Support_{i+1}) − offset(P_i, xy_dist)    ← CuraEngine's own recursion
V_i        = h · ( area(W_i) + L_skin,i·w + L_infill,i·w + area(Support_i)·support_density ) ; V_0 uses h0 and w·1.05 ; + brim on layer 0
T_i        = max( Σ_f kinematic(L_f,i, v_f, a, jerk) + travel_i + retract_i ,  Cura's min-layer-time rule: slow extrusion uniformly so naive time = t_min − travel, floor cool_min_speed )
kinematic  = per-segment trapezoid with junction speed v_j = jerk / (2·sin(θ/2)) at each corner of turning angle θ; hatch lines = n segments of mean length min(0.7·√A, 1.41·strip width) with reversal junctions
T          = a_machine · Σ T_i + b_machine        mass = ρ · (1 + waste) · Σ V_i      (a, b fitted per machine/material from Tier 2 slices and shop actuals; defaults 1, 0)
```

This is `ESTIMATION-ENGINE.md` §3 with the corrections the benchmark forced.
**Amendments to that spec** (it should be updated, not replaced):

1. §3.1 "fast mode" sampling of 24–160 planes: **drop it.** Every layer is
   cheap once slicing is vectorised, and skin/support recursions need every
   layer anyway.
2. §3.2's `P_i(δ) ≈ P_i − 2πδ·(N_i − H_i)` offset approximation: **replace
   with real polygon offsets** — they are the reason walls match Cura to
   the millimetre, and the approximation breaks on anything with corners.
3. §3.2's `patternFactor` (grid 1.00, gyroid 1.12…): **replace with Cura's
   `infill_line_distance` multipliers** so material is pattern-exact; keep a
   pattern *time* factor for gyroid/honeycomb (short segments).
4. §3.3's 100 %-infill self-check: keep it, and add the stitching
   statistics (`open_dropped`, `forced_closed`) to `confidence.warnings`.
5. §3.4 ray-cast support: **replace with CuraEngine's layer recursion**;
   keep ray-cast only as a cheap cross-check.
6. §3.5(d) cooling floor: the rule is "slow extrusion moves uniformly until
   naive time reaches `t_min − travel`, never below `cool_min_speed`, travel
   never slowed" — the prototype's earlier `max(t, t_min)` was 13 % low on
   the column.
7. Wall material must come from the **band area**, not loop length × width:
   Arachne fills a 1.2 mm wall with two beads of variable width; loop
   length × 0.4 mm under-counts it by 25 %.
8. Add the contour stitcher (§5.2) as a hard requirement before any polygon
   work, with a `meshfix`-style gate driven by DFM's boundary-edge count.

### 7.3 Where it sits in the system

Unchanged from `ESTIMATION-ENGINE.md` §1.0 and `contracts/estimate.md`, now
with evidence: **Tier 1 for live preview, non-FDM, and fallback; Tier 2
(CuraEngine) binding for FDM.** Two additions:

- **Calibration is free and continuous.** Every Tier 2 slice is a labelled
  sample for Tier 1 on the same geometry and parameters. The −5.5 % mean
  bias measured here is exactly what the per-machine `a` absorbs; the
  residual scatter (±7 %) is the number to report as `expectedErrorPercent`.
- **Tier 1's residual is also a QA signal on Tier 2.** When the estimate and
  the slice disagree by more than the calibrated band, one of them is wrong
  — and §4 shows the slice can be. Log and alert on the delta.

### 7.4 How this prevents "hallucinated" prices

The Phasio failure was a bulk formula presented with confidence. Four
mechanisms here make the estimator refuse rather than guess: the
100 %-infill volume self-check (wrong sections → wrong price → route to a
human), the stitching statistics (dirty mesh → widen the band), the
calibration envelope (`confidence.level = extrapolating` outside the fitted
size range), and the Tier 2 delta monitor. Bulk features are kept only for
what they are good at — a 50 ms "is this quote-able at all" gate and
lead-time bands.

---

## 8. What to do, in order

| # | Work | Effort | Why first |
|---|---|---|---|
| 1 | **Machine-class settings record** (Decision block): seed file + loader in `slicer-service`, every field emitted as `-s`, the same record handed to Tier 1; seed values confirmed once against a Fracktory settings dump | 1–2 d | Every slice is currently priced on stock Cura defaults, not the Julia profile. Likely closes the 1.3–3× finding from 2026-08-04. Replaces the formula-evaluator idea in §4. |
| 2 | **Slim the slicer image**: copy only the four `ldd`-listed libraries; `-m 2`; 60 s timeout; watertightness/triangle pre-gate | 0.5 d | ~1.3 GB → ~22 MB runtime payload; bounds the cost tail (§3.1). |
| 3 | **Decide on `--min-instances`** with the numbers in §3.2 in hand | 0 d | $39/month is the whole slicing bill. |
| 4 | **Build Tier 1 from `research/fdm-costing/estimator.py`** per §7.2, with vectorised slicing and the CuraEngine support recursion; target ≤2 s at 300k triangles | ~8–10 d of the `ESTIMATION-ENGINE.md` E1–E7 plan (that plan's 21-day critical path stands; this research de-risks E2–E5) | Instant re-pricing in the UI; slicer outage tolerance; non-FDM processes. |
| 5 | **Calibration loop**: log every Tier 2 result as a Tier 1 sample; fit `a, b` per machine/material; regression corpus in CI (this corpus is a starting set) | 2 d | Turns the −5.5 % bias and ±7 % scatter into a monitored number. |
| 6 | Optional: run a firmware-level G-code simulator (`gcodestat`-style, Julia planner constants) on Tier 2's G-code for a stopwatch-grade time | 2–3 d | Independent of engine choice; the literature's only route below ~5 % vs reality. |

**Not recommended:** swapping to PrusaSlicer/Orca (same model, months of
profile re-authoring, no accuracy gain), WASM/browser slicing (slower, and
already closed in `CLIENT-SIDE-RENDERING-RESEARCH.md`), or any price
computed from bounding box / volume / aspect ratio alone.

---

## 9. Sources

**Measured in this session** (scripts in `research/fdm-costing/`): CuraEngine
5.9.0 from `UltiMaker-Cura-5.9.0-linux-X64.AppImage` via `apps/slicer-service`'s
own `cura_command.py`; 17-part corpus; three estimators; `ldd` on the binary.

**Slicer internals [verified source]:** CuraEngine `src/timeEstimate.cpp`,
`src/slicer.cpp`, `src/LayerPlan.cpp` (`forceMinimalLayerTime`,
`computeNaiveTimeEstimates`), `src/support.cpp`, `src/Application.cpp`,
`include/utils/ThreadPool.h`, `src/GCodePathConfig.cpp`; Cura
`resources/definitions/fdmprinter.def.json` (`infill_line_distance`,
speed and skin formulas); PrusaSlicer `src/libslic3r/GCode/GCodeProcessor.cpp`,
`TriangleMeshSlicer.cpp`, `CoolingBuffer.cpp`, `PrintConfig.cpp`; PrusaSlicer
issues #15138 (Klipper limits), #11992 (GUI-less build), #13212 (`--info`).

**Literature [lit]:** Materials 2019 12(23):3982 "Build Time Estimation for
FFF via Average Printing Speed" (PMC6926927); Oh et al. 2021 J. Comput. Des.
Eng. 8(5):1243 (NIST, 2,948-model benchmark); Hallmann, Schleich & Wartzack
2019 ICED (CuraEngine sensitivity); Di Angelo & Di Stefano 2011 IJAMT 57:215;
Komineas et al. 2018 Procedia Manuf. 21:647; Kristiawan et al. 2025 Proc.
Design Society; Manford, Budinoff & Bushra 2022 Manuf. Lett. 33:752 (slicer
vs stopwatch); PAGE-Net, IJAMT 2026 (10.1007/s00170-026-17892-2); TimeKlip,
IJAMT 2026 (10.1007/s00170-026-18038-0); Munguía 2009; Zhang & Bernard 2015;
Rickenbacher 2013; Hopkinson & Dickens 2003; Ruffo, Tuck & Hague 2006;
Lindemann 2012; Baumers 2012/2016; Livesu et al. 2017 CGF survey (Alexander
1998 cost model; Morgan 2016 prism support volume); Xometry patents
US11086292B2 / US11693388B2; Shapeways pricing posts (2010, 2018); Hubs Talk
threads 9589 / 1623; Sculpteo, Treatstock, Phasio, DigiFabster public pages.

**Tooling and cost [lit / verified source]:** trimesh `intersections` docs
and issue #743; pyslm / pyclipr; Luke Parry's z-bucketed slicing benchmark;
pymeshfix; manifold3d discussion #1118; Cloud Run pricing and
"container image streaming" docs; Billa05/prusaslicer-cli-docker resource
stats; Bambuddy headless sidecars; Cloud-CNC/cura-wasm benchmark; SimplyPrint
cloud-slicing posts; Hackaday 2018 Pi slicing timings; OctoPrint
PrintTimeGenius, arhi/gcodestat, Annex-Engineering/klipper_estimator.

---

## Appendix A — per-part results **[measured]**

Cura = CuraEngine 5.9.0 through `apps/slicer-service`, `julia_250`, PLA,
normal/0.2 mm, 20 % grid infill. "Layer est." = the prototype in
`research/fdm-costing/estimator.py`. "Bulk-shell" = surface-area × wall
thickness + interior × infill heuristic. "Volume-only" = mesh volume × factor.

| Part | tris | sup | Cura time (s) | Cura material (mm³) | Cura wall (s) | Cura RSS (MB) | Layer est. time | err | Layer est. material | err | est wall (s) | Bulk-shell time err | Bulk-shell material err | Volume-only time err |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| big_block_180x120x40 | 12 | no | 68,636 | 237,087 | 0.48 | 52 | 66,424 | -3% | 240,970 | +2% | 0.50 | -7% | -0% | +57% |
| bunny_60mm | 16,301 | no | 7,918 | 18,294 | 3.94 | 59 | 7,389 | -7% | 18,539 | +1% | 4.64 | -33% | -12% | -32% |
| column_10x10x150 | 12 | no | 5,280 | 7,657 | 0.15 | 52 | 4,654 | -12% | 7,479 | -2% | 2.20 | -15% | -8% | -64% |
| cube_20 | 12 | no | 1,447 | 3,661 | 0.05 | 52 | 1,331 | -8% | 3,699 | +1% | 0.26 | -17% | -4% | -31% |
| cup_d60_h70_w1.2 | 1,024 | no | 7,623 | 19,554 | 1.49 | 52 | 7,592 | -0% | 19,672 | +1% | 3.75 | +25% | +1% | -68% |
| cycloidal_50mm | 43,368 | no | 18,994 | 27,605 | 49.59 | 96 | 16,036 | -16% | 27,379 | -1% | 228.10 | -28% | +28% | -77% |
| cylinder_d40_h60 | 512 | no | 7,466 | 23,589 | 0.97 | 52 | 7,221 | -3% | 23,824 | +1% | 5.22 | -15% | -4% | +26% |
| featuretype_80mm | 3,476 | no | 9,527 | 22,565 | 1.71 | 53 | 8,951 | -6% | 23,482 | +4% | 17.47 | -26% | -4% | -38% |
| hollow_box_80x60x40_w2 | 28 | no | 10,363 | 28,364 | 0.14 | 52 | 11,344 | +9% | 28,996 | +2% | 0.71 | +3% | +1% | -66% |
| l_bracket_overhang | 36 | no | 6,078 | 13,546 | 0.11 | 52 | 5,550 | -9% | 14,381 | +6% | 0.77 | -6% | +15% | -46% |
| perforated_block | 4,764 | no | 10,971 | 24,143 | 2.60 | 76 | 11,149 | +2% | 25,083 | +4% | 17.00 | -36% | -7% | -56% |
| plate_100x100x3 | 12 | no | 12,146 | 29,331 | 0.05 | 52 | 11,939 | -2% | 29,828 | +2% | 0.04 | -1% | -1% | -69% |
| plate_25_pegs | 3,212 | no | 15,558 | 29,451 | 3.41 | 58 | 15,683 | +1% | 30,436 | +3% | 71.82 | -27% | +4% | -68% |
| solid_block_60x40x20 | 12 | no | 6,037 | 17,350 | 0.06 | 52 | 5,835 | -3% | 18,141 | +5% | 0.30 | -10% | +1% | -1% |
| sphere_d40 | 5,120 | no | 4,141 | 11,978 | 0.90 | 54 | 3,546 | -14% | 11,032 | -8% | 1.24 | -16% | -7% | +1% |
| sphere_d60_327k | 327,680 | no | 10,677 | 34,761 | 5.92 | 223 | 9,571 | -10% | 32,667 | -6% | 11.54 | -14% | -6% | +32% |
| tiny_cube_8 | 12 | no | 295 | 402 | 0.03 | 52 | 262 | -11% | 425 | +6% | 0.16 | -19% | +2% | -78% |
| tube_d40_d34_h50 | 1,024 | no | 5,305 | 13,032 | 1.36 | 52 | 4,931 | -7% | 12,727 | -2% | 9.25 | -31% | -10% | -59% |
| bunny_60mm | 16,301 | yes | 12,882 | 29,455 | 11.21 | 58 | 8,534 | -34% | 23,579 | -20% | 4.77 | -59% | -45% | -59% |
| cycloidal_50mm | 43,368 | yes | 22,991 | 32,472 | 82.69 | 104 | 17,097 | -26% | 32,188 | -1% | 229.52 | -41% | +9% | -81% |
| featuretype_80mm | 3,476 | yes | 9,956 | 23,858 | 2.07 | 53 | 9,135 | -8% | 24,241 | +2% | 18.04 | -29% | -9% | -40% |
| l_bracket_overhang | 36 | yes | 8,829 | 23,096 | 0.21 | 52 | 7,171 | -19% | 21,401 | -7% | 0.71 | -35% | -32% | -63% |
| perforated_block | 4,764 | yes | 10,970 | 24,143 | 4.18 | 77 | 11,149 | +2% | 25,083 | +4% | 16.90 | -36% | -7% | -56% |
| plate_25_pegs | 3,212 | yes | 15,557 | 29,451 | 4.33 | 58 | 15,916 | +2% | 31,419 | +7% | 71.94 | -27% | +4% | -68% |
| sphere_d40 | 5,120 | yes | 5,013 | 14,186 | 2.18 | 54 | 3,758 | -25% | 11,924 | -16% | 1.25 | -31% | -22% | -17% |

Support term alone:

| Part (supports on) | Cura support material (mm³) | est support material | Cura Δtime vs no-support | est Δtime |
|---|---|---|---|---|
| bunny_60mm | 10,896 | 5,040 | +4,964 s | +1,145 s |
| cycloidal_50mm | 4,660 | 4,809 | +3,997 s | +1,061 s |
| featuretype_80mm | 1,233 | 759 | +429 s | +183 s |
| l_bracket_overhang | 9,503 | 7,020 | +2,751 s | +1,621 s |
| perforated_block | 0 | 0 | -1 s | +0 s |
| plate_25_pegs | 0 | 983 | -1 s | +233 s |
| sphere_d40 | 2,082 | 893 | +872 s | +212 s |

## Appendix B — settings CuraEngine actually used in this benchmark

Extracted from the flattened definition `cura_command.py` generated
(`default_value` only, since that is all the engine reads) plus the CLI `-s`
overrides it sent. This is the evidence for §4.

CLI overrides sent: `layer_height=0.2`, `layer_height_0=0.3`,
`material_bed_temperature=60`, `roofing_layer_count=1`,
`machine_nozzle_size=0.4`, `line_width=0.4`, `material_print_temperature=190`,
`machine_heat_zone_length=12`, `skin_overlap=12`, `infill_sparse_density=20`,
`infill_pattern=grid`, `infill_line_distance=4.0` (+ nozzle heat/cool timings).

Effective engine values: `speed_print=60`, `speed_wall=30`, `speed_wall_0=30`,
`speed_wall_x=60`, `speed_infill=60`, `speed_topbottom=30`, `speed_travel=120`,
`speed_layer_0=30`, `speed_support=60`, `cool_min_layer_time=6`,
`cool_min_speed=10`, `wall_line_count=2`, `top_layers=8`, `bottom_layers=6`,
`machine_acceleration=1000`, `machine_max_jerk_xy=20`, `acceleration_enabled=false`,
`retraction_amount=6.5`, `retraction_speed=60`, `retraction_combing=all`,
`adhesion_type=brim`, `brim_line_count=6`, `support_structure=normal`,
`support_pattern=zigzag`, `support_infill_rate=15`, `support_angle=50`,
`support_interface_enable=true`, `support_z_distance=0.1`,
`support_xy_distance=0.7`, `initial_layer_line_width_factor=105`,
`zig_zaggify_infill=true`, `infill_overlap=0`.

## Appendix C — reproducing

```
# 1. CuraEngine: same AppImage as apps/slicer-service/Dockerfile, extracted; patchelf the interpreter;
#    LD_LIBRARY_PATH to the squashfs root. CURA_ENGINE_BIN points at the binary.
# 2. corpus
python docs/research/fdm-costing/make_corpus.py models          # synthetic parts (+ bunny/cycloidal/featuretype if models_src/ has them)
# 3. ground truth, from apps/slicer-service with its own venv
cd apps/slicer-service && uv run python ../../docs/research/fdm-costing/run_one.py <stl> <0|1> <out.json>
# 4. estimator + baselines (venv with trimesh, shapely, scipy, numpy)
python docs/research/fdm-costing/estimator.py results models results/cmp/<part>.json <part>
python docs/research/fdm-costing/summarize.py results/cmp
```
