# Fracktal OPS — Geometry & Process Estimation Engine

> **Retired 2026-10-16 (#391).** The Tier 1 estimator was removed from pricing on
> 2026-10-14 and deleted (code, CI, Cloud Run services, secrets) on 2026-10-16:
> every FDM price is a real CuraEngine slice. Kept for the record; the measured
> research stays in `docs/research/fdm-costing/`.

**Date:** 2026-07-30 · **Status:** specification, not yet built
**Service:** `apps/estimator` (new) · **Demotes:** `apps/slicer-service` to a pluggable backend
**Companion docs:** [`PRICING-ENGINE-SPEC.md`](./PRICING-ENGINE-SPEC.md) · [`TARGET-ARCHITECTURE.md`](./TARGET-ARCHITECTURE.md)

> **Validated and amended 2026-09-17.** The §3 layer-profile algorithm was
> prototyped and measured against 25 real CuraEngine slices
> ([`FDM-COSTING-RESEARCH.md`](./FDM-COSTING-RESEARCH.md)): 6.9 % time /
> 3.1 % material error without supports. Eight amendments to §3 (offsets,
> wall band, infill multipliers, min-layer-time rule, no sampling, stitching,
> support recursion, warnings) are listed in that doc's §7.2 and override
> this text where they conflict. **Decided 2026-09-19: build it.** The
> `machine`/`parameters` blocks of the §2 contract are now the single
> source of settings for *both* tiers — Tier 2 receives them as CuraEngine
> `-s` overrides on stock defaults (no profile-formula evaluation). Work
> items: `TEAM-TASKS.md` FC-1…FC-8.

---

## 1. Purpose and the accuracy strategy

The estimator answers one question for any process:

> Given this mesh, in this orientation, with these parameters — **how much material
> will it consume, how much support will it need, and how long will the machine be
> busy?**

### 1.0 Two tiers, one contract — *the key architectural decision*

The requirement is **not to be dependent on CuraEngine**, which is different from
never using a slicer. A slicer gives the most realistic FDM number available, and
we keep it for exactly that. What changes is its status: it stops being the only
path to a price and becomes **one pluggable backend behind a single contract.**

> **The policy, stated plainly: for FDM, CuraEngine is primary and the parametric
> estimator is the fallback.** Live preview uses the parametric tier because a
> slice is too slow to sit behind a slider, but whenever a slice is available the
> binding number is the slice. For SLA/DLP/SLS/MJF/DMLS there is no slicer to
> call, so the parametric tier is the only engine.
>
> The wire-level contract, including the fallback response block and the required
> policy for handling it, is [`contracts/estimate.md`](./contracts/estimate.md).
> **A fallback that silently produces a different number is a new problem, not a
> solution** — read §4 there before implementing it.

| | **Tier 1 — geometry estimator** | **Tier 2 — slicer backend** |
|---|---|---|
| Built on | FDM: mesh cross-sections · everything else: **volume + bounding box** (§4.2) | CuraEngine (swappable) |
| Latency | sub-second | seconds to minutes |
| Processes | FDM, SLA, DLP, SLS, MJF, DMLS | **FDM only** |
| Used for | live feedback while configuring; every non-FDM quote; fallback when Tier 2 is unavailable | the binding FDM number on the saved quote |
| Dependency | none | optional — the system fully functions without it |

**How they work together on an FDM part:**

```
customer changes material / infill / quality
      └─▶ Tier 1  ~400 ms  ▶ price updates live, labelled "estimate"

customer clicks Calculate  (or the quote is saved / an order is confirmed)
      └─▶ Tier 2  slicer   ▶ authoritative number, labelled "sliced"
            │
            ├─ succeeds  ▶ QuoteLine records source="slicer"
            └─ fails / times out
                         ▶ fall back to Tier 1, record source="estimator",
                           lower the confidence band, and flag for review
                           if the delta policy says so
```

This buys three things at once:

1. **Realistic FDM quotes** — the binding number still comes from a real slice.
2. **No lock-in** — a slicer outage degrades quality, never availability. Swapping
   CuraEngine for PrusaSlicer, OrcaSlicer, or nothing at all is a backend change
   behind an unchanged contract.
3. **A free, continuous accuracy signal** — every Tier 2 run is a labelled sample
   for Tier 1's calibration. The estimator gets measurably better every time
   somebody quotes an FDM part, without anyone doing extra work.

The rest of this document specifies Tier 1, because Tier 2 already exists
(`apps/slicer-service`) and needs only to be moved behind the shared contract.

### 1.1 Why the naive version fails, and what we do instead

The failure mode to design against is the one that made Phasio unusable: pricing
from bulk properties. `time ≈ volume ÷ some_rate` and `mass ≈ volume × density`
ignore the two things that actually drive FDM cost — **surface area topology** and
**layer count** — so they are wildly wrong in opposite directions on a thin-walled
enclosure versus a solid block of the same volume.

The fix is not to add fudge factors. It is to compute the quantities that actually
determine cost.

**This section is about FDM.** For the volume-based processes (§4.2) the failure
mode does not apply the same way: SLA/SLS/MJF/DMLS cost genuinely *is* dominated
by volume and chamber occupancy, which is why bureaus price them that way. The
table below is the FDM path.

| Bulk estimate (fails) | This engine |
|---|---|
| `volume × density` | extruded volume from **per-layer wall, skin and infill line lengths** |
| `volume ÷ rate` | per-layer time from **path length ÷ feature speed**, de-rated for acceleration |
| `height ÷ layer_height` only | layer count **and** per-layer cross-section area and perimeter |
| fixed support fraction | support volume from **ray-cast overhang projection** |
| — | **minimum-layer-time (cooling) floor** — the top cause of error on small parts |
| — | **per machine/material calibration fitted to shop actuals** |

Cross-sectioning a mesh with a plane is elementary computational geometry
(`trimesh.intersections.mesh_multiplane`) — it is *not* slicing in the CuraEngine
sense. There is no toolpath planner, no G-code generation, no vendored binary.
We compute the geometric quantities a toolpath would have, and never generate one.

### 1.2 What Tier 1 approximates

A real slicer accounts for things Tier 1 approximates: seam placement, coasting,
exact combing paths, adaptive layers, per-feature flow compensation, and
slicer-specific support geometry. Expect a **residual time error the calibration
layer absorbs.** Material volume is much tighter, because that computation is
near-exact.

That residual is precisely why Tier 2 stays for FDM. On the processes where no
slicer exists for us to call — SLA, DLP, SLS, MJF, DMLS — Tier 1 is the only
engine there is, and the calibration loop (§3.6) is what keeps it honest.

---

## 2. Service contract

One endpoint, process-dispatched.

```http
POST /estimate
```

```jsonc
{
  "fileRef": "s3://models/9f2c….stl",     // or multipart upload
  "orientation": {                         // from the DFM service; identity if absent
    "rotationXDeg": 0, "rotationYDeg": 90, "rotationZDeg": 0
  },
  "process": "fdm",                        // fdm | sla | dlp | sls | mjf | dmls
  "parameters": {                          // resolved by the backend from admin config
    "layerHeightMm": 0.2,
    "lineWidthMm": 0.42,
    "wallCount": 3,
    "topLayers": 4, "bottomLayers": 3,
    "infillPercent": 20, "infillPattern": "gyroid",
    "supportEnabled": true, "supportAngleDeg": 50, "supportDensityPercent": 15
  },
  "machine": {                             // from the admin Machine record
    "buildVolumeMm": [280, 280, 300],
    "speeds": { "wall": 45, "innerWall": 60, "skin": 40, "infill": 80, "travel": 150 },
    "accelerationMmS2": 2000, "jerkMmS": 12,
    "minLayerTimeS": 5, "startupTimeS": 240
  },
  "material": { "densityGCm3": 1.24, "speedMultiplier": 1.0, "wasteFactor": 0.05 },
  "mode": "fast",                          // fast (sampled) | exact (every layer)
  "backend": "auto"                        // auto | estimator | slicer
}
```

`backend` selects the tier (§1.0):

| Value | Behaviour |
|---|---|
| `estimator` | Tier 1 only. Always available, sub-second. |
| `slicer` | Tier 2 only. FDM only; errors if unavailable. |
| `auto` *(default)* | Tier 2 when the process is FDM **and** the slicer is healthy **and** the caller is willing to wait; otherwise Tier 1. |

The backend is an implementation detail of the response, not of the caller. The
frontend asks for an estimate and reads `source` to label it.

```jsonc
{
  "geometry": {
    "volumeMm3": 12432.5, "surfaceAreaMm2": 9821.3,
    "boundingBoxMm": [84.1, 40.2, 22.0],          // AABB in the print orientation
    "boundingBoxVolumeMm3": 74387.0,              // ← billing basis for powder beds
    "orientedBoundingBoxMm": [84.1, 40.2, 21.4],  // minimal OBB, reference only
    "orientedBoundingBoxVolumeMm3": 72354.6,
    "heightMm": 22.0,                             // → layer count
    "packingRatio": 0.167,                        // partVolume / bboxVolume
    "triangleCount": 18204, "isWatertight": true,
    "geometryHash": "sha256:…"
  },
  "estimate": {
    "printTimeSeconds": 15120,
    "layers": 110,
    "partVolumeMm3": 11890.2,                 // extruded, excluding support
    "supportVolumeMm3": 2140.7,
    "massGrams": 34.2, "supportMassGrams": 6.1,
    "buildSharePercent": null,                // powder-bed processes only
    "timeByFeature": { "wall": 6420, "skin": 3110, "infill": 3980, "support": 1180, "travel": 430 },
    "volumeByFeature": { "wall": 5210, "skin": 2980, "infill": 3700 }
  },
  "source": "slicer",                       // slicer | estimator
  "confidence": {
    "level": "calibrated",                    // uncalibrated | calibrated | extrapolating | measured
    "expectedErrorPercent": 8,
    "calibrationSamples": 63,
    "warnings": ["part height exceeds calibrated range (max 180 mm)"]
  },
  "engineVersion": "estimator-1.0.0",
  "computeMs": 620
}
```

**Design notes**

- **Both tiers return this identical shape.** That is what makes the slicer
  swappable and the fallback transparent — `source` is the only field that says
  which one ran. `source: "slicer"` implies `confidence.level: "measured"`.
- Tier 1 is **stateless and pure** — same inputs, same output. Calibration
  coefficients are passed *in* by the backend, not looked up here, so an estimate
  is always reproducible from its own recorded inputs.
- `geometryHash` + parameters + `source` key the result cache. Re-estimating an
  unchanged part is a cache hit; the expensive Tier 2 slice is cached hardest.
- `confidence` is a first-class output. The pricing engine routes low-confidence
  estimates to a human instead of guessing (see `PRICING-ENGINE-SPEC.md` §6).
- **Every Tier 2 result is logged as a Tier 1 training sample** — same geometry,
  same parameters, two numbers. This is the free calibration signal from §1.0.

---

## 3. The core: layered cross-section analysis

Every process model is built on one shared primitive, computed once per
(mesh, orientation) and cached.

### 3.1 The layer profile

```
1. Apply the orientation rotation; translate so z_min = 0.
2. n_layers = ceil(height / layerHeight)
3. Sample heights:
     exact mode → every layer
     fast  mode → K sample planes (K = clamp(n_layers, 24, 160)),
                  with A(z) and P(z) linearly interpolated between samples
4. cross_sections = trimesh.intersections.mesh_multiplane(mesh, [0,0,0], [0,0,1], heights)
5. For each section, from its closed polygons:
     A_i        signed area (mm²)  — holes subtract
     P_i        total contour length (mm) — outer + inner boundaries
     N_i        number of disjoint islands
     H_i        number of holes
```

**Cost.** `mesh_multiplane` is vectorised over faces. A 100k-triangle mesh at 120
sample planes runs in roughly 200–500 ms. Fast mode is the default for interactive
quoting; exact mode is used for order confirmation and for the calibration corpus.

**Why sampling is safe.** `A(z)` and `P(z)` are piecewise-smooth for
manufacturable parts. Interpolation error concentrates at abrupt section changes;
we detect those (a >40 % jump between adjacent samples) and **adaptively refine**
around them rather than accept the interpolation.

### 3.2 Feature decomposition per layer

```
wall_area_i    = L_wall_i × lineWidth
L_wall_i       ≈ Σ(k=1..wallCount) P_i(inset (k−0.5)·lineWidth)
                 with P_i(δ) ≈ P_i − 2πδ·(N_i − H_i)      [offset shrinks by turning]

skin_area_i    = uncovered_above_i + unsupported_below_i
                 uncovered_above_i   = max(0, A_i − A_{i+topLayers})
                 unsupported_below_i = max(0, A_i − A_{i−bottomLayers})
                 (exact mode uses shapely booleans instead of the area difference)

infill_area_i  = max(0, A_i − wall_area_i − skin_area_i)

L_skin_i       = skin_area_i   / lineWidth
L_infill_i     = infill_area_i × infillDensity / lineWidth × patternFactor
```

`patternFactor` accounts for path length per unit volume by pattern —
grid 1.00, triangles 1.05, gyroid 1.12, cubic 1.15. One admin-editable row each.

### 3.3 Volume — the near-exact part

```
V_extruded = Σ_i (L_wall_i + L_skin_i + L_infill_i) × lineWidth × layerHeight
mass_g     = V_extruded × density_g_cm3 / 1000 × (1 + wasteFactor)
```

**Built-in self-check.** At 100 % infill, `V_extruded` must converge to the mesh's
own `mesh.volume`. The engine asserts this on every estimate and emits a warning
when the divergence exceeds 5 % — that condition means the cross-section profile is
wrong (usually a non-watertight mesh), and it is exactly the signal that should
route the part to a human rather than produce a confident wrong price.

### 3.4 Support volume — ray-cast, not a fudge factor

```
1. Down-facing faces: normal · (0,0,−1) > cos(supportAngle)
2. For each such face, cast a ray downward from its centroid.
   drop_i = distance to the first surface hit, else distance to the build plate.
3. V_support = Σ (projected_area_i × drop_i) × supportDensity × interfaceFactor
4. Discard columns with drop_i < 3·layerHeight — those self-bridge.
   (This is the same 3 mm-gap rule apps/dfm already learned the hard way:
    without it, every small hole's inner surface reads as needing support.)
```

`trimesh.ray` with the `embreex` backend is already a dependency of the DFM work,
so this is proven machinery, not new risk.

### 3.5 Time — where accuracy is won or lost

Per feature type `f`, with path length `L_f` and nominal speed `v_f`:

**(a) Acceleration de-rating.** Short segments never reach nominal speed. For a
segment of length `s` with acceleration `a` from rest, the peak velocity is
`v_peak = min(v_f, sqrt(a·s))` and the traverse time is `(s + v_peak²/a) / v_peak`.
We estimate a mean segment length per feature — walls from `P_i ÷ corner count`,
infill from the line spacing across the region — and derive an effective speed
factor `η_f ∈ (0, 1]`.

> Skipping this term is the single largest source of error on small, detailed
> parts, where nominal speed is essentially never reached and naive estimates come
> in 40–60 % low.

**(b) Travel and retraction.** Per layer,
`t_travel_i ≈ (N_i + infill_regions_i) × mean_travel_distance / v_travel + retractions × t_retract`.

**(c) Per-layer overhead.** Layer change, Z-hop, and fan ramp — one constant.

**(d) Minimum layer time (cooling floor).**

```
t_i = max( Σ_f L_f,i / (η_f · v_f) + t_travel_i + t_layer_overhead,  minLayerTimeS )
```

For small cross-sections the machine is *deliberately slowed* so the layer can
cool. Ignoring this floor makes tall thin parts look far faster than they print.

**(e) Total.** `T = Σ_i t_i + startupTimeS` (heat-up, prime line, bed probe).

### 3.6 Calibration — the thing that makes it trustworthy

Model output is corrected per `(machine, material)` pair:

```
T_final    = a_time × T_model + b_time
mass_final = a_mass × mass_model
```

`a` and `b` are fitted by least squares from `JobActual` rows captured on the shop
floor (`ROADMAP.md` P3-3). Defaults are `a = 1, b = 0` — an uncalibrated pair
behaves exactly as the raw model, never worse.

| Calibration samples | `confidence.level` | Behaviour |
|---|---|---|
| 0 | `uncalibrated` | quote, flag the wider error band in the UI |
| 1–19 | `uncalibrated` | as above; fit is not yet trusted |
| ≥ 20 | `calibrated` | apply the fit; report residual std-dev |
| any, but part outside the fitted envelope | `extrapolating` | route to human review |

The envelope check is deliberate: a calibration fitted on 20–80 mm parts says
nothing about a 400 mm one, and the engine should say so rather than extrapolate
into a wrong price. **This is the structural answer to "the equations hallucinate":
the engine knows when it is guessing, and refuses.**

---

## 4. Per-process models

All five share §3's layer profile. They differ in what they do with it.

### 4.1 FDM — the layer-profile path

Exactly §3.2 – §3.6: wall/skin/infill decomposition, extruded volume, ray-cast
support, acceleration-de-rated time with the cooling floor. The only process where
all of that matters simultaneously, and the only one with a slicer (Tier 2) to
check it against.

**Multi-material / dual extruder:** per-extruder volumes and a tool-change time
constant. Deferred until single-extruder FDM is calibrated.

### 4.2 Everything else — the volume path

**SLA, DLP, SLS, MJF and DMLS are quoted from volume.** They do **not** use the
layer profile. The estimator returns geometric quantities; the pricing engine
applies admin-set rates (`PRICING-ENGINE-SPEC.md` §3.2).

This is a deliberate simplification, and a large one: **§3's cross-section
machinery is needed only for FDM.** For the other five processes the estimator is
a thin, fast, well-understood geometry summary.

#### 4.2.1 What the estimator returns

```
partVolumeMm3              mesh.volume  (watertight; else convex-hull fallback + warning)
boundingBoxVolumeMm3       AABB in the print orientation — X × Y × Z
orientedBoundingBoxMm3     minimal OBB, reported for reference/nesting
boundingBoxMm              [x, y, z] in the print orientation
heightMm                   Z extent → layer count
surfaceAreaMm2             finishing, MJF detailing agent
packingRatio               partVolume / boundingBoxVolume
```

All of it is a handful of trimesh calls. No sectioning, no ray casting, **no
slicer**, sub-100 ms on any mesh we accept.

#### 4.2.2 Why both volumes

They price different things, and the distinction is the whole model:

| Volume | Pays for |
|---|---|
| **Part volume** | material actually consumed — resin cured, powder fused, metal melted |
| **Bounding-box volume** | space blocked in the build chamber, whether solid or hollow |

A hollow enclosure with `packingRatio = 0.13` consumes little powder and blocks a
lot of chamber. On a powder bed the occupancy term is frequently **larger than the
material term** — see the worked example in `PRICING-ENGINE-SPEC.md` §4.5. Pricing
such a part on part volume alone loses money on every unit.

> ⚠️ **The bounding box is orientation-dependent.** A part rotated 45° can double
> its bbox and therefore its price. The **axis-aligned box in the print
> orientation** is the billing basis; the minimal OBB is reported for reference
> only. One more reason the orientation must be recorded on the quote
> (`RISKS-AND-GOTCHAS.md` G-2).

#### 4.2.3 Machine time is derived, not measured

The estimator returns the geometry; the pricing engine derives time from two
admin rates so it scales correctly with part size:

```
layers       = heightMm / layerHeightMm
machineTime  = layers × timePerLayerSeconds        ← recoat, peel, lift, spread
             + partVolumeCc × timePerCcSeconds     ← laser / scan work
             + setupTimeSeconds
```

Setting `timePerCcSeconds = 0` expresses "this process is height-driven only" —
which is exactly true for **DLP** (the projector cures a whole layer at once) and
**MJF** (a full-width carriage pass). No special-casing in code.

The estimator may return `estimatedMachineTimeSeconds` as a convenience using the
rates passed in, but **the pricing engine is authoritative** — it owns the rates.

#### 4.2.4 Per-process notes

| Process | Volume basis | Support | Height term | Volume term | Notes |
|---|---|---|---|---|---|
| **SLA** | part volume | touch-point pillars, ≈15 % of part volume | peel + recoat + lift | laser trace | resin priced per litre; wash + UV cure per part |
| **DLP** | part volume | as SLA | exposure + lift + settle | **0** | nesting copies is nearly free — expose that commercially |
| **SLS** | **bbox** for occupancy, part volume for powder | **none** — the bed supports | spread + heat | scan | `refreshFactor` ≈1.5; depowder + blast |
| **MJF** | **bbox** for occupancy, part volume for powder | **none** | carriage pass | **0** | plus fusing (₹/cc) and detailing (₹/cm²) agents; `refreshFactor` ≈1.25 |
| **DMLS** | **bbox** for occupancy, part volume for metal | **structural, expensive, same metal** | recoat | laser scan | argon, build plate, stress relief, plate removal, hours of manual support removal |

#### 4.2.5 Quantity and packing

Powder-bed quantity is not linear:

```
partsPerBuild = floor(buildVolumeCc × packingEfficiency / bboxCc)
buildsNeeded  = ceil(quantity / partsPerBuild)
```

The estimator returns `partsPerBuild` so the pricing engine can allocate per-build
costs and surface "quantity 47 costs the same as 50" (G-13). A **project-level
batch pass** packs parts sharing a process and material into one estimated build
rather than charging each a full share (G-12).

#### 4.2.6 Accuracy posture

Volume and bounding box are **near-exact** — this path's material cost is more
reliable than FDM's. The uncertainty lives entirely in the admin's rates, which is
where it belongs and where it can be calibrated against real invoices.

Machine time is the weak term, because `timePerLayerSeconds` and
`timePerCcSeconds` start as engineering estimates. Capture actuals on the first
jobs of each process and tune them (`ROADMAP.md` P4-7). Until a process has
samples it ships **quote-on-request**, and DMLS keeps that posture regardless.

*Upgrade path, not v1:* the §3 layer profile could later supply true per-layer
area to SLA and DMLS scan-time models. Volume-based is deliberately what ships
first — it is simpler, it is what bureaus actually use, and it is good enough once
the rates are calibrated.

### 4.7 Summary of what drives cost per process

| Process | Path | Time driver | Support | Billing volume | Dominant cost |
|---|---|---|---|---|---|
| **FDM** | slicer (Tier 2), layer profile (Tier 1) | path length ÷ speed, cooling floor | consumable, cheap | mass from extruded volume | machine time |
| **SLA** | volume | layers × (peel+recoat) + cc × laser | touch-point pillars | part volume | machine time + resin |
| **DLP** | volume | layers only | touch-point pillars | part volume | machine time |
| **SLS** | volume | layers × spread + cc × scan | **none** | **bbox** (occupancy) + part (powder) | powder + occupancy |
| **MJF** | volume | layers only | **none** | **bbox** + part | powder + agents |
| **DMLS** | volume | layers × recoat + cc × scan | structural, expensive | **bbox** + part | metal + machine + finishing |

**The whole non-FDM engine is four numbers:** part volume, bounding-box volume,
height, surface area. Everything else is an admin-set rate.

---

## 5. Where the DFM engine fits

DFM moves to **its own repository** and returns a score. The estimator and pricing
engine consume that result; neither reimplements geometry checks.

```
upload
  └─▶ backend
        ├─▶ DFM service (separate repo)  ──▶ { score, verdict, orientation, checks[], flags[] }
        │                                          │
        │            recommended orientation ──────┘
        ▼
      estimator  (estimates IN that orientation)
        │
        ▼
      pricing engine ──▶ price · or · route to a human
```

### 5.1 The contract we consume

```jsonc
{
  "score": 46,                       // 0–100 composite
  "verdict": "warn",                 // pass | warn | fail
  "orientation": { "rotationXDeg": 0, "rotationYDeg": 90, "rotationZDeg": 0,
                   "scoreInThisOrientation": 71 },
  "checks": [ { "id": "thin_wall", "severity": "warning", "count": 3,
                "detail": "3 regions below 2.0 mm" } ],
  "flags": ["non_manifold"],         // hard flags that block automated pricing
  "engineVersion": "dfm-2.4.0"
}
```

**Orientation matters to price, not just printability.** Rotating a part changes
its Z height, its overhang area, and therefore its layer count, support volume and
print time — often by 30 % or more. The estimator must estimate *in the
recommended orientation*, and the quote must record which orientation it assumed
so the shop floor prints the part the way it was priced.

### 5.2 Coupling rules

- The estimator **never calls** the DFM service. The backend orchestrates both and
  passes DFM's orientation into the estimate. Two independent services, one
  coordinator — either can be replaced without touching the other.
- Both are versioned; both versions are recorded on the `QuoteLine` snapshot.
- If DFM is unreachable, the estimator still runs in the identity orientation, and
  the quote is marked `dfmUnavailable` → routed to human review rather than sent
  out unchecked.

---

## 6. What happens to `apps/slicer-service`

It **stays**, and keeps doing real FDM slicing — but it moves behind the §2
contract as the Tier 2 backend rather than being called directly by the frontend.

| Asset | Disposition |
|---|---|
| CuraEngine CLI pipeline + G-code parsing | **Keep** — this is Tier 2. Now reached only via the estimator's `/estimate` with `backend=slicer` |
| `geometry.py` (trimesh volume/bbox/area) | **Move** into the estimator; both tiers share one geometry summary |
| `materials.py` (`.xml.fdm_material` parsing) | **Keep and promote** — real Fracktal-authored material physics. Becomes a seed importer for the admin Material table *and* still feeds Tier 2 |
| Quality profiles under `profiles/quality/` | **Mine, keep both ways** — extract speeds and layer heights into admin parameter sets (which drive Tier 1) while Tier 2 keeps reading them directly |
| `bin/squashfs-root/**` (vendored Cura AppImage) | **Keep, but isolate** — confined to the Tier 2 container so the estimator image stays small and the rest of the stack builds without it |
| `test_geometry.py` | **Keep and extend** into the estimator's shared test suite |

### 6.1 What must actually be sent to CuraEngine

Today `/analyze` accepts nine fields — `file`, `printerId`, `infillPercent`,
`layerHeight`, `qualityType`, `speedPrint`, `supportEnabled`, `materialKey`,
`materialDensity` — and `materialKey` is **never sent by any caller.** Now that
Tier 2 is the *binding* number, every gap here is a pricing-correctness bug.

| Missing parameter | Impact if wrong |
|---|---|
| **Mesh orientation** — nothing rotates the mesh before slicing today | 30 %+ on time and support |
| **Scale / units** — no units concept exists in the live flow | catastrophic (16,387× on volume) |
| `materialKey` | 10–25 % on time for engineering materials |
| Wall count | 15–30 % |
| Top/bottom layer count | 10–20 % |
| Support angle / density / pattern / type *(only a boolean today)* | up to 2× on support material |
| Build-plate adhesion (skirt/brim/raft) | up to 20 % on small parts |
| Nozzle diameter, initial layer settings | line width, hence everything |

Two rules that must ship with the parameter set:

1. **An unknown parameter is a `400`, never a silent default.** Silent-ignore is
   how the `materialKey` bug survived for months.
2. **Verify the settings took effect.** Parse the G-code header after each slice
   and compare against what was requested. `TEAM-TASKS.md` B0 records byte-identical
   G-code from `infillPercent=5` and `infillPercent=80` — CuraEngine will ignore
   settings it does not recognise and report success. A slicer that silently
   ignores input is worse than one that crashes.

Full field list and error semantics: [`contracts/estimate.md`](./contracts/estimate.md)
§2 and §5. Rationale and severity: [`RISKS-AND-GOTCHAS.md`](./RISKS-AND-GOTCHAS.md)
G-1, G-2, G-10, G-11.

**Also carried over:** native per-variant quality profiles for the eight Julia
machines borrowing `julia_extended`, and dropping the upload-time preview's
hardcoded 20 % / 0.2 mm — that job belongs to Tier 1 now, which is faster and
actually reflects the customer's parameters.

**Net effect:** the deployment keeps four services, the estimator becomes the
single entry point for "how long, how much", and the frontend stops calling the
slicer directly.

---

## 7. Validation and accuracy targets

Accuracy is a *measured property with a regression gate*, not a promise.

### 7.1 The reference corpus

Assemble **~30 real parts** spanning the space where estimators fail: a thin-walled
enclosure, a solid block, a tall thin column, a lattice, a part with large
overhangs, a many-island plate, a tiny part (cooling-floor dominated), a
near-build-volume part, and organic/scanned meshes.

For each, record ground truth from **both** sources:

1. **Shop actuals** — measured print time and part mass. Authoritative.
2. **A Tier 2 slice** — cheap and repeatable, for corpus parts with no shop
   actuals yet.

Because Tier 2 runs in production on FDM quotes, the corpus grows on its own:
every real slice is a labelled `(geometry, parameters) → time, mass` sample that
Tier 1 can be scored against. **Tier 1's FDM accuracy improves as a side effect of
normal business.**

### 7.2 Targets

| Quantity | Tier 1 uncalibrated | Tier 1 calibrated (≥ 20 samples) | Tier 2 (slicer) |
|---|---|---|---|
| Part volume / mass | ± 5 % | ± 3 % | ± 2 % |
| Support volume | ± 25 % | ± 15 % | ± 5 % |
| Print time — FDM | ± 20 % | ± 8 % | **± 5 %** *(the binding number)* |
| Print time — SLA/DLP | ± 15 % | ± 7 % | n/a |
| Build time — SLS/MJF | ± 20 % | ± 10 % | n/a |
| Print time — DMLS | ± 25 % | ± 12 % *(quote-on-request until proven)* | n/a |

These are **targets to validate against**, not claims. The first calibration run
will move them, and the numbers here should be updated with measured results.

**The Tier 1 ↔ Tier 2 delta is itself a monitored metric.** When Tier 1 disagrees
with the slicer by more than its stated band on an FDM part, that is a defect in
Tier 1 — logged, alerted, and worked. It is also the trigger for a live quote to
be flagged: if the customer saw an estimate and the slice comes back materially
higher, the delta policy in `PRICING-ENGINE-SPEC.md` §6.3 decides whether to
re-price silently or surface it.

### 7.3 Regression gate

`test_estimator_corpus.py` asserts every corpus part stays inside tolerance. Any
change to the model that pushes a part outside its band fails CI. This is what
stops slow accuracy drift as coefficients get tuned — and it is the discipline
that separates this from the parametric engines that lose people's trust.

### 7.4 Continuous accuracy monitoring

Once actuals capture is live, the admin **Calibration** tab reports rolling
quoted-vs-actual error per machine, per material, per process — with alerts when a
pair drifts beyond its band. Pricing accuracy becomes a monitored production
metric rather than an article of faith.

---

## 8. Build plan

| Step | Scope | Est. |
|---|---|---|
| **E1** | Service scaffold, `/estimate` contract, geometry summary, result cache | 2 d |
| **E2** | Layer profile: cross-sections, `A_i`/`P_i`/`N_i`, adaptive sampling | 3 d |
| **E3** | FDM feature decomposition + volume, with the 100 %-infill self-check | 3 d |
| **E4** | FDM time model: acceleration de-rate, travel, cooling floor | 3 d |
| **E5** | Support model via ray-cast projection | 2 d |
| **E6** | Reference corpus + regression gate + accuracy report | 3 d |
| **E7** | Calibration layer, confidence levels, envelope check | 2 d |
| **E8** | SLA + DLP models on the shared profile | 2 d |
| **E9** | SLS + MJF powder-bed allocation model | 3 d |
| **E10** | DMLS model + its post-processing chain | 3 d |
| **E11** | Move `apps/slicer-service` behind the `/estimate` contract as Tier 2; auto-fallback; log every slice as a Tier 1 sample | 3 d |
| **E12** | Fix the carried-over slicer bugs: send `materialKey`, native Julia quality profiles, drop the hardcoded preview config | 3 d |

**≈ 32 engineer-days.** E1–E7 plus E11 (FDM end to end — both tiers, validated,
calibratable) is **~21 days and is the critical path**; everything else reuses the
same layer profile.

FDM first, as you said. E8–E10 are additive and land per process as each becomes
commercially ready.

---

## 9. File ingestion, repair and splitting

Three capabilities that sit in front of the estimator. All three are on the
roadmap (`ROADMAP.md` P3-8 and Phase 4); specced here because they are geometry
work and belong with the geometry engine.

### 9.1 STEP / IGES ingestion — *the biggest commercial unlock*

Today `.step`, `.stp`, `.iges`, `.igs` are **accepted by the upload endpoint and
then never analysed** — DFM is `.stl`-only, and the slicer needs a mesh. Every
serious B2B customer sends STEP. This is the single highest-value gap in the
ingestion path.

```
STEP / IGES  ──▶ CAD kernel (OpenCascade via pythonocc / cadquery)
                   ├── B-rep solid  ──▶ exact volume, area, bbox, units
                   ├── tessellate at a controlled deviation  ──▶ mesh for Tier 1/Tier 2
                   ├── assembly tree  ──▶ split into parts, each quoted separately
                   └── feature data  ──▶ true wall thickness, hole Ø, fillet radii
```

**Why this is better than mesh, not merely equivalent:**

- **Exact geometry.** Volume and area come from the B-rep, not a tessellation —
  no triangulation error, and watertightness is guaranteed by construction, so
  the whole class of manifold defects simply cannot occur.
- **Units are explicit.** STEP carries them; STL does not. The "is this part in mm
  or inches?" ambiguity that produces 25× wrong quotes disappears.
- **Assemblies quote as assemblies.** One uploaded STEP becomes N project parts
  with correct quantities — matching how customers actually think about a job.
- **Better DFM.** True wall thickness from the solid beats ray-cast sampling on a
  mesh; hole diameters and fillet radii are exact, which SLA/DMLS rules need.

**Risks to plan for:** the CAD kernel is a heavy native dependency (containerise
it separately, exactly as we do for the slicer); tessellation deviation is a real
accuracy knob that must be an admin setting; and IGES is a surface format that
often needs stitching into a solid and sometimes fails — degrade to
surface-tessellation with a warning rather than rejecting the upload.

**Est. 8 d** — STEP first (well-specified, dominant in practice), IGES after.

### 9.2 Mesh repair

Today the DFM engine *detects* non-manifold geometry, holes, inverted normals and
degenerate faces, and then the quote stops. Repair converts those rejections into
orders.

| Defect | Repair |
|---|---|
| Holes / boundary edges | hole filling, planar and curved |
| Inverted normals | consistent re-orientation from winding |
| Degenerate / duplicate faces | merge and remove |
| Self-intersections | voxel remesh at a controlled resolution |
| Multiple shells | keep the largest, or split (§9.3) |

**Rules that keep this honest:**

- Repair is **offered, never silent.** The customer sees before/after — score,
  volume change, and a 3D diff — and chooses.
- Repair produces a **new file with its own geometry hash.** The quote references
  the repaired file, and the shop floor prints exactly what was priced.
- **Re-run DFM after repair.** A repaired part is a different part; its score is
  not the original's.
- Volume changing by more than a few percent means the repair changed the design
  intent → route to a human rather than auto-accept.

Voxel remeshing is the reliable general fallback (trimesh has it), at the cost of
losing sharp features — so try targeted repairs first and remesh only as a last
resort. **Est. 8 d.**

### 9.3 Part splitting

Two distinct cases that share machinery:

**(a) Multi-body files** — one upload containing several disconnected shells.
Detect via connected components; offer "split into N parts", each becoming its own
project item with its own quote. Cheap, common, and a good quality-of-life win.
**Est. 2 d.**

**(b) Oversize parts** — a part larger than every available build volume. Rather
than rejecting it, propose a split plan:

```
1. Detect: oriented bbox exceeds the largest eligible machine's build volume.
2. Search cut planes that (a) yield sections that all fit, (b) minimise the
   section count, (c) prefer flat cuts through low-detail cross-sections.
3. Report: section count, seam area, per-section estimates.
4. Price: Σ section estimates + a joining charge per seam from the
   PostProcessingCharge catalogue.
5. Optionally add registration features (dowel holes / puzzle joints) — a
   later refinement, not v1.
```

The cut-plane search is the hard part; v1 should offer **axis-aligned cuts with a
manual override in the internal portal**, not a general optimiser. Seam quality is
a judgement call a human should keep for now. **Est. 5 d**, and it depends on auto
machine selection (`ROADMAP.md` P2-5) to know what "too big" means.
