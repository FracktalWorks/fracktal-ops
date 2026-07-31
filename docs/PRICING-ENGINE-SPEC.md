# Fracktal OPS — Pricing Engine Specification

**Date:** 2026-07-30 · **Status:** specification · supersedes the V2 proposal's scope
**Processes at launch:** FDM *(primary)* · SLA · SLS · MJF · DMLS
**Companion docs:** [`ESTIMATION-ENGINE.md`](./ESTIMATION-ENGINE.md) · [`UX-SPEC.md`](./UX-SPEC.md) · [`TARGET-ARCHITECTURE.md`](./TARGET-ARCHITECTURE.md)

---

## 1. The seam

Two engines, one clean boundary. Getting this seam right is what makes the whole
thing configurable.

```
   ESTIMATION ENGINE                    PRICING ENGINE
   "how much, how long"        ──▶      "what does that cost"
   ─────────────────────               ────────────────────────
   part volume       mm³               × cost per cc       → material cost
   bounding-box vol  mm³               × build-volume ₹/cc → chamber occupancy
   height            mm                → layers × ₹/layer-time
   surface area      mm²               × agent / finish    → consumables, finishing
   print time        seconds           × cost per hour     → machine cost   [FDM]
   support volume    mm³               × support ₹/cc      → support cost
                                       + labour, overhead, post-processing
                                       × margin  → price
```

**Two derivation paths, one cost skeleton:**

| | Time & material come from | Processes |
|---|---|---|
| **Slicer-derived** | a real CuraEngine slice (parametric fallback) | **FDM** |
| **Volume-derived** | part volume, bounding-box volume, height, area | **SLA · DLP · SLS · MJF · DMLS** |

Both produce the same eight cost terms in §2. The pricing engine does not care
which path fed it — it multiplies quantities by admin-set rates either way.

**The rule:** the estimator knows physics and geometry and **nothing about money**.
The pricing engine knows money and **nothing about geometry**. Every number the
pricing engine multiplies by is admin-configurable; every number it receives is
measured or estimated. Neither engine has a hardcoded price, and neither has a
hardcoded physical constant.

This is the existing architecture's stated principle — *physics in code, policy in
the database* — carried to its conclusion.

---

## 2. The universal cost skeleton

Every process computes the same eight terms. Processes differ in **how** each term
is derived, never in which terms exist. That uniformity is what lets one admin UI
configure five technologies.

```
  1  material        FDM     part mass  × material price/g × (1 + waste)
                     volume  volume_basis_cc × cost per cc  × (1 + waste)
  2  support         FDM     support mass × support price/g
                     volume  part_cc × supportVolumeFactor × support ₹/cc
                                                             [0 for powder bed]
  3  machine         machine time × machine rate
                     machine rate = depreciation/h + power_kW × electricity + overhead/h
                     FDM     time from the slicer
                     volume  time = layers × ₹/layer-time + part_cc × s/cc
  3b occupancy       bbox_cc × build-volume cost per cc      [powder bed only]
  4  consumables     process-specific: agents, argon, build plate, vat/tank wear,
                     powder refresh, filters
  5  setup           per-job: file prep, machine setup, plate prep
                     amortised across quantity
  6  post-processing Σ enabled steps: support removal, wash/cure, depowder,
                     bead blast, stress relief, machining, finishing
                     each per-part or per-build
  7  overhead        time × overhead rate                     [if not folded into 3]
  8  quality/scrap   expected-yield uplift: cost ÷ (1 − scrapRate)
 ────────────────────────────────────────────────────────────────────────────
     cost            = Σ (1..8)
     margin          = cost × marginPercent
     unit price      = max(cost + margin, minimumUnitPrice)
     line total      = unit price × quantity
                       − customer discount
                       + one-off charges (splitting/joining, rush, custom finish)
     order total     = Σ lines + shipping + tax
```

**Notes that matter commercially**

- **Setup amortises, machine time does not.** Ten copies share one setup but need
  ten prints. This is what makes quantity discounts real rather than arbitrary,
  and it is already modelled correctly in the current engine.
- **Scrap rate is a first-class term.** DMLS and SLA have real failure rates; a
  quoting engine that assumes 100 % yield systematically under-prices them.
- **Minimum price applies per unit, after margin.** When it binds, say so on the
  breakdown — silent floors read as pricing errors (`UX-SPEC.md` §1.4).

---

## 3. Per-process cost models

### 3.1 FDM — the primary process

```
material    = massGrams × pricePerGram × (1 + wasteFactor)
support     = supportMassGrams × pricePerGram × supportCostFactor
machine     = printTimeHours × machineRate
consumables = nozzleWearPerHour × printTimeHours + buildSurfaceWearPerJob
setup       = setupCost / quantity
post        = supportRemovalMinutes × labourRate  (if supports)
            + Σ optional finishing steps
scrap       = ÷ (1 − fdmScrapRate)                  (typ. 2–5 %)
```

Time and mass come from the slicer when available, the geometry estimator
otherwise (`ESTIMATION-ENGINE.md` §1.0). **The quote records which**, because a
sliced number and an estimated number carry different confidence and the customer
sees a different label.

### 3.2 Volume-based processes — SLA · DLP · SLS · MJF · DMLS

**Everything that is not FDM is quoted from volume.** No slicing, no toolpath
estimation. The estimator returns four geometric quantities and the pricing engine
turns them into money using rates the admin sets.

#### 3.2.1 The four inputs

| Quantity | Symbol | What it drives |
|---|---|---|
| **Part volume** | `part_cc` | material actually consumed |
| **Bounding-box volume** | `bbox_cc` | space occupied in the build chamber |
| **Height** (Z in print orientation) | `height_mm` | layer count → machine time |
| **Surface area** | `area_cm2` | finishing, MJF detailing agent |

`packingRatio = part_cc / bbox_cc` is reported alongside — a hollow enclosure at
0.08 and a solid block at 0.95 have very different economics on a powder bed, and
staff should be able to see which they are looking at.

> **Bounding box is orientation-dependent.** A part rotated 45° can double its
> bbox volume and therefore its powder-bed price. The engine uses the
> **axis-aligned box in the print orientation** as the billing basis and reports
> the minimal oriented box for reference. This is another reason orientation must
> be a recorded, priced parameter (`RISKS-AND-GOTCHAS.md` G-2).

#### 3.2.2 The cost model

```
part_cc   = partVolumeMm3   / 1000
bbox_cc   = boundingBoxVolumeMm3 / 1000

material  = volume_basis × materialCostPerCc × (1 + wasteFactor)
support   = part_cc × supportVolumeFactor × supportCostPerCc     [SLA/DLP/DMLS]
                                                                  [0 for SLS/MJF]
occupancy = bbox_cc × buildVolumeCostPerCc                        [powder bed]
machine   = machineHours × machineCostPerHour
              machineHours = ( height_mm / layerHeightMm × timePerLayerSeconds
                             + part_cc × timePerCcSeconds
                             + setupTimeSeconds ) / 3600
agents    = part_cc × fusingAgentCostPerCc
          + area_cm2 × detailingAgentCostPerCm2                   [MJF]
labour    = Σ enabled post-processing steps
overhead  = machineHours × overheadCostPerHour
scrap     = ÷ (1 − scrapRate)
```

`volume_basis` is itself configurable — see §3.2.4.

#### 3.2.3 Machine time from height and volume

Machine time is **not** an admin-entered constant; it is derived from geometry
using admin-entered rates, so it scales correctly with part size:

```
layers        = height_mm / layerHeightMm
time_layers   = layers × timePerLayerSeconds      ← recoat, peel, lift, spread
time_volume   = part_cc × timePerCcSeconds        ← laser/scan work, ∝ material fused
machineHours  = (time_layers + time_volume + setupTimeSeconds) / 3600
```

The two terms let one formula cover processes with very different physics:

| Process | `timePerLayerSeconds` | `timePerCcSeconds` | Why |
|---|---|---|---|
| **SLA** (laser) | peel + recoat + lift | laser trace time | both matter |
| **DLP / MSLA** | exposure + lift + settle | **0** | the whole layer cures at once — time depends on height alone |
| **SLS** | powder spread + heat | scan time | both matter |
| **MJF** | full-width carriage pass | **0** | area-independent per layer |
| **DMLS** | recoat | laser scan | scan dominates; layers are 0.03–0.06 mm so counts are large |

Setting `timePerCcSeconds = 0` is how an admin expresses "this process is
height-driven only". No code change, no special case.

#### 3.2.4 Costing mode — *read this before configuring anything*

The most common way to get volume pricing wrong is **double-counting**: charging
`buildVolumeCostPerCc` for chamber occupancy *and* `machineCostPerHour` for time,
when the occupancy rate already had machine cost baked into it. Each process
therefore declares a **costing mode**:

| `costingMode` | Formula | When to use |
|---|---|---|
| `volume_only` | material + occupancy, **machine term disabled** | simplest. One blended ₹/cc that already includes machine and overhead. How most bureaus start. |
| `volume_plus_time` *(recommended)* | material by volume + machine by derived time | separates consumables from capacity. Accurate and still easy to reason about. |
| `build_allocation` | full build economics: `buildCost × part_share` | most accurate for powder beds once real build data exists. Needs `packingEfficiency` measured, not guessed. |

The admin UI **greys out the fields that the selected mode does not use**, so it is
structurally impossible to configure a double-count.

#### 3.2.5 Volume basis — which volume do we bill?

Industry practice differs, and both are defensible, so it is configurable per
process:

| `costBasis` | `volume_basis` = | Typical use |
|---|---|---|
| `part_volume` | `part_cc` | SLA/DLP — you pay for the resin you cure |
| `bounding_box` | `bbox_cc` | SLS/MJF — you pay for the chamber space you block |
| `max_of_both` | `max(part_cc × k, bbox_cc)` | protects against both a dense small part and a sparse large one |
| `blend` | `w × part_cc + (1−w) × bbox_cc` | with `blendPartWeight` = `w` |

**Defaults:** SLA/DLP → `part_volume`. SLS/MJF/DMLS → `bounding_box` for the
occupancy term and `part_volume` for the material term (they are separate lines,
which is why the model has both).

#### 3.2.6 Quantity and build packing

Powder-bed quantity is not linear — parts share builds:

```
parts_per_build = floor( buildVolumeCc × packingEfficiency / bbox_cc )
builds_needed   = ceil( quantity / parts_per_build )
per_build_costs = (setup + inert gas + chamber prep + plate) × builds_needed
```

Two consequences worth surfacing to the customer, both genuinely useful:

- **"Quantity 47 costs the same as 50"** when the last build is partly empty.
- **A project-level batch pass**: ten parts sharing a process and material are
  packed into one estimated build and re-allocated, rather than each carrying its
  own full share. Quoting them independently over-charges badly, and customers who
  know the process will notice (`RISKS-AND-GOTCHAS.md` G-12, G-13).

#### 3.2.7 Per-process notes on top of the shared model

**SLA / DLP** — supports are thin touch-point pillars; `supportVolumeFactor`
defaults ~0.15. Resin is bought per litre, so the admin form takes ₹/L and
converts to ₹/cc. Add a per-job vat residue allowance and per-part wash + UV cure
labour. Scrap rate 5–8 % is realistic (adhesion failures).

**SLS / MJF** — `supportCostPerCc` is **zero**: the powder bed is the support, and
that is a real commercial advantage worth showing on the breakdown. Powder
consumed is `part_cc × refreshFactor` (≈1.5 SLS, ≈1.25 MJF). MJF adds the two
agent terms. Depowder + bead blast labour per part; optional dye or vapour smooth.

**DMLS** — same volume model, but the extras dominate and none of them are
optional:

| Term | Basis |
|---|---|
| Metal powder | ₹8,000–25,000/kg — `materialCostPerCc` is large; convert from ₹/kg × density |
| Support | **same expensive metal**, structurally required, higher `supportVolumeFactor` |
| Support removal | manual, skilled, **hours per part** — not minutes |
| Argon | per build hour |
| Build plate | consumed/refaced per build |
| Stress relief, plate removal (wire EDM) | per build, allocated |
| HIP, machining, finishing | optional per quote, from the charge catalogue |
| Machine rate | ₹2,500–6,000/h, an order above FDM |
| Scrap | 8–15 % |

**DMLS ships as quote-on-request.** The engine computes; a human approves before
the customer sees it. Enforced by the go-live checklist (§5.3), not by convention.

### 3.7 What each process needs from the customer

Configuration surfaces differ, and the configurator should show only what applies:

| Process | Customer chooses |
|---|---|
| **FDM** | material · colour · layer height · infill % · supports · finish |
| **SLA** | resin · layer height · finish (as-printed / sanded / painted) |
| **DLP** | resin · layer height · finish |
| **SLS** | polymer · finish (raw / bead-blasted / dyed / sealed) |
| **MJF** | polymer · finish (raw / dyed black / vapour-smoothed) |
| **DMLS** | alloy · layer height · heat treatment · machined faces · finish |

Infill and support settings are **meaningless for powder-bed processes** and must
not appear. This is driven by a per-process `visibleParameters` config, not by
frontend conditionals.

---

## 4. The configuration model

This is the part that makes the admin dashboard real: **every multiplier in §3 is
a row in a table, resolved through one precedence chain.**

### 4.1 Six levels, one rule

```
      quote-line override          (internal staff, requires a reason, audited)
   ▲  customer agreement           (negotiated discount / margin / terms)
   │  material                     (this material's own rate, waste, overrides)
   │  machine                      (this machine's rate, power, depreciation)
   │  process                      (this technology's parameters)
      global                       (company defaults)
```

**First non-null value wins, top down.** One rule, applied everywhere, so an
engineer never has to guess where a number came from — and the breakdown can show
*which level supplied each term*, which is the feature that makes pricing
debuggable.

### 4.2 Tables

| Table | Holds | Admin screen |
|---|---|---|
| `EngineSetting` | global scalars: default margin, minimum price, labour rate, electricity ₹/kWh, overhead ₹/h, tax %, currency, shipping | Pricing → Global |
| `Process` | a technology: family, estimator model, `isLive`, `visibleParameters`, multiplier | Pricing → Technologies |
| `ProcessParameter` | that technology's physics + cost coefficients (recoat time, exposure, packing efficiency, refresh factor, scrap rate…) | Pricing → ⟨tech⟩ → Parameters |
| `Machine` *(was `Printer`)* | build volume, `processId`, slicer/estimator profile key, depreciation ₹/h, power W, availability, auto-select eligibility | Pricing → ⟨tech⟩ → Machines |
| `MachineMaterial` | which materials each machine can run, with optional per-pair rate overrides | Pricing → ⟨tech⟩ → Machines |
| `Material` | `processId`, density, ₹/kg, waste factor, colours, per-material overrides, DFM thresholds, agent costs (MJF) | Pricing → ⟨tech⟩ → Materials |
| `ParameterSet` | selectable quality tiers: layer height, speeds, wall count, multiplier — per process | Pricing → ⟨tech⟩ → Parameter sets |
| `InfillOption` | selectable infill densities and patterns — FDM only | Pricing → FDM → Parameter sets |
| `PostProcessingStep` | catalogue: name, process, per-part or per-build, cost basis, default-on | Pricing → ⟨tech⟩ → Post-processing |
| `PostProcessingCharge` | one-off charges: splitting/joining, rush, custom finish | Pricing → Charges |
| `DfmRule` | threshold → severity → action (pass/warn/surcharge/consult/block), per process and optionally per material | Pricing → ⟨tech⟩ → DFM gate |
| `MachineMaterialCalibration` | fitted `a`, `b`, sample count, residual — feeds the estimator | Pricing → Calibration *(read-mostly)* |
| `CustomerPricingAgreement` | per-customer margin, discount %, payment terms, validity | Customers → ⟨customer⟩ → Pricing |
| `EngineConfigAudit` | who changed what, when, old → new, revert | Pricing → History |

**Migration note:** `Printer` → `Machine` is a rename plus a `processId`, because
an SLA vat and a DMLS system are not "printers" in the FDM sense but occupy the
same role. `PricingConfiguration` (the duplicate from the `backend` branch) is
deleted after reconciliation.

### 4.3 Every rate the admin sets — the complete list

**Nothing below is hardcoded.** If a number multiplies a quantity to produce
money, it lives in one of these rows and is editable in the admin console. This
is the authoritative checklist for the config schema.

#### Global — `EngineSetting`

| Key | Unit | Used by |
|---|---|---|
| `default_margin_percent` | % | all |
| `minimum_unit_price` | ₹ | all |
| `labour_rate_per_hour` | ₹/h | post-processing steps |
| `skilled_labour_rate_per_hour` | ₹/h | DMLS support removal, machining |
| `electricity_rate_per_kwh` | ₹/kWh | machine rate |
| `overhead_cost_per_hour` | ₹/h | machine rate |
| `gst_percent`, place-of-supply table | % | tax |
| `shipping_rate_per_kg`, `shipping_minimum`, `packaging_buffer`, `volumetric_divisor` | ₹, ratio | shipping |
| `fallback_margin_buffer_percent` | % | Cura-fallback policy |
| `fallback_manual_review_threshold` | ₹ | Cura-fallback policy |
| `quote_validity_days` | days | quote expiry |

#### Per process — `ProcessParameter`

| Key | Unit | Applies to | Notes |
|---|---|---|---|
| `costing_mode` | enum | volume-based | `volume_only` / `volume_plus_time` / `build_allocation` — §3.2.4 |
| `cost_basis` | enum | volume-based | `part_volume` / `bounding_box` / `max_of_both` / `blend` |
| `blend_part_weight` | ratio | volume-based | only when `cost_basis = blend` |
| **`layer_height_mm`** | mm | volume-based | drives layer count |
| **`time_per_layer_seconds`** | s/layer | volume-based | recoat + peel + lift + spread |
| **`time_per_cc_seconds`** | s/cc | volume-based | scan/laser work; **0** for DLP and MJF |
| `setup_time_seconds` | s | all | per build |
| **`build_volume_cost_per_cc`** | ₹/cc | powder bed | chamber occupancy |
| `packing_efficiency` | ratio | powder bed | measure it; do not leave defaulted |
| `refresh_factor` | × | powder bed | virgin powder blended per build |
| `support_volume_factor` | ratio | SLA/DLP/DMLS | support as a fraction of part volume |
| `fusing_agent_cost_per_cc` | ₹/cc | MJF | |
| `detailing_agent_cost_per_cm2` | ₹/cm² | MJF | |
| `inert_gas_cost_per_build_hour` | ₹/h | SLS, DMLS | |
| `build_plate_cost_per_build` | ₹ | DMLS | |
| `chamber_prep_cost_per_build` | ₹ | powder bed | |
| `scrap_rate` | % | all | FDM 2–5, SLA 5–8, DMLS 8–15 |
| `dfm_auto_threshold`, `dfm_warn_threshold` | score | all | gate thresholds, per process |

#### Per machine — `Machine`

| Field | Unit | Notes |
|---|---|---|
| **`machine_cost_per_hour`** | ₹/h | *or* derived from the two below |
| `depreciation_per_hour` | ₹/h | split form — preferred, easier for staff to validate |
| `power_watts` | W | × `electricity_rate_per_kwh` |
| `build_volume_cc` | cc | drives `parts_per_build` |
| `build_volume_mm` | mm | fit check and auto-selection |
| `layer_height_range` | mm | validates the parameter set |

#### Per material — `Material`

| Field | Unit | Notes |
|---|---|---|
| **`cost_per_cc`** | ₹/cc | volume-based processes. Entry may be ₹/L or ₹/kg — the form converts using density |
| `price_per_gram` | ₹/g | FDM |
| `density_g_cm3` | g/cm³ | conversions, and FDM re-massing |
| `support_cost_per_cc` | ₹/cc | when support material differs from part material |
| `waste_factor` | ratio | purge, prime, failed-layer allowance |
| overrides: `margin_percent`, `machine_cost_per_hour`, `startup_cost` | | exceptions, not the norm |

#### Per parameter set / post-processing / charges

`ParameterSet` — layer height, quality tier, multiplier.
`PostProcessingStep` — name, per-part or per-build, minutes or flat ₹, default-on.
`PostProcessingCharge` — one-off catalogue: joining, rush, custom finish.
`CustomerPricingAgreement` — per-customer margin, discount %, terms.

> **Rule for reviewers:** a PR that introduces a numeric constant into a cost path
> is rejected. It belongs in one of the tables above, with a unit, a valid range,
> and a description.

### 4.4 Worked example — how a number reaches the customer

*A CF-Nylon bracket, FDM, quantity 2.*

| Term | Value | Resolved from |
|---|---|---|
| Material price | ₹8.50/g | `Material` CF-Nylon |
| Waste factor | 8 % | `Material` CF-Nylon *(global default 5 %)* |
| Machine rate | ₹120/h | `Machine` Julia Advanced #2: ₹95 depreciation + 0.35 kW × ₹8 + ₹45 overhead |
| Support factor | 0.5 | `EngineSetting` global |
| Setup cost | ₹100 | `EngineSetting` global |
| Margin | **35 %** | `Material` CF-Nylon override *(global is 25 %)* |
| Scrap rate | 3 % | `ProcessParameter` fdm |
| Minimum price | ₹150 | `EngineSetting` global |

```
time 4 h 12 min (sliced) · part 34.2 g · support 6.1 g

material     34.2 × 8.50 × 1.08              = ₹  314.0
support       6.1 × 8.50 × 0.5               = ₹   25.9
machine       4.2 × 120                      = ₹  504.0
setup         100 / 2                        = ₹   50.0
post          8 min × ₹300/h                 = ₹   40.0
                                               ─────────
subtotal                                     = ₹  933.9
scrap         ÷ (1 − 0.03)                   = ₹  962.8
margin        × 35 %                         = ₹  337.0
                                               ─────────
unit price                                   = ₹ 1,299.8
× 2                                          = ₹ 2,599.6
```

Every one of those eleven numbers is editable in the admin panel, and the
breakdown records which level supplied each.

### 4.5 Worked example — volume-based (SLS)

*A PA12 housing, SLS, quantity 3. `costingMode = volume_plus_time`,
`costBasis = bounding_box` for occupancy, `part_volume` for material.*

| Input | Value | From |
|---|---|---|
| Part volume | 62.4 cc | estimator |
| Bounding-box volume | 486.0 cc (120 × 90 × 45 mm) | estimator |
| Height | 45 mm | estimator |
| Surface area | 384 cm² | estimator |
| Packing ratio | 0.13 | derived — a hollow part |

| Rate | Value | Resolved from |
|---|---|---|
| Powder cost per cc | ₹7.60/cc | `Material` PA12 |
| Refresh factor | 1.50 × | `ProcessParameter` sls |
| Build-volume cost per cc | ₹1.90/cc | `ProcessParameter` sls |
| Layer height | 0.12 mm | `ProcessParameter` sls |
| Time per layer | 10.0 s | `ProcessParameter` sls |
| Time per cc | 4.0 s | `ProcessParameter` sls |
| Machine cost per hour | ₹400/h | `Machine` SLS #1 |
| Depowder + blast | 12 min @ ₹300/h | `PostProcessingStep` |
| Scrap rate | 4 % | `ProcessParameter` sls |
| Margin | 25 % | global |

```
material    62.4 cc × ₹7.60 × 1.50 refresh        = ₹  711.4
support     powder bed is the support             = ₹    0.0
occupancy   486.0 cc × ₹1.90                      = ₹  923.4
machine     layers = 45 / 0.12          = 375
            time   = 375 × 10 s + 62.4 × 4 s
                   = 3750 + 250 = 4000 s = 1.11 h
            1.11 h × ₹400/h                       = ₹  444.4
post        12 min × ₹300/h                       = ₹   60.0
                                                    ─────────
subtotal                                          = ₹ 2139.2
scrap       ÷ (1 − 0.04)                          = ₹ 2228.3
margin      × 25 %                                = ₹  557.1
                                                    ─────────
unit price                                        = ₹ 2785.4
× 3                                               = ₹ 8356.2
```

Two things this example shows that a naive `volume × rate` model cannot:

- **Occupancy is the largest single term** (₹923 vs ₹711 of powder) because the
  part is hollow — it blocks 486 cc of chamber while consuming 62 cc of powder.
  Pricing this part on part volume alone would lose money on every unit.
- **Machine time is derived, not entered.** 375 layers came from height ÷ layer
  height; the volume term added 250 s of scan time. An admin who shortens the
  layer height sees the time and the price move, correctly, with no code change.

---

## 5. Admin dashboard — configuring five technologies

Answers the requirement directly: *set the correct pricing for different
technologies, and different parameters and materials within those technologies.*

### 5.1 Structure

```
/admin/pricing
  ├── Global          margin · minimum · labour ₹/h · electricity ₹/kWh · overhead ₹/h
  │                   tax · currency · shipping · quantity-break rules
  │
  ├── Technologies    ┌ FDM ┐ ┌ SLA ┐ ┌ SLS ┐ ┌ MJF ┐ ┌ DMLS ┐   ← one tab each
  │     └── per technology:
  │           Parameters      physics + cost coefficients for this process
  │           Machines        the fleet running it, with rates and profiles
  │           Materials       what it can run, with prices and properties
  │           Parameter sets  quality tiers / layer heights / infill offered
  │           Post-processing steps, cost basis, default-on
  │           DFM gate        thresholds and actions for this process
  │           Go-live         readiness checklist ─▶ [ Publish to customers ]
  │
  ├── Charges         one-off catalogue: joining, rush, custom finish
  ├── Calibration     quoted vs actual per machine × material; fitted coefficients
  └── History         audit log, old → new, one-click revert
```

**One tab per technology, identical inner structure.** An admin who learns FDM can
configure DMLS. The inner forms are generated from `ProcessParameter` rows, so
adding a sixth technology is a data migration, not a frontend project.

### 5.2 The technology tab

```
┌──────────────────────────────────────────────────────────────────────────┐
│  Pricing Engine ▸ Technologies                                           │
│  [ FDM ● live ] [ SLA ● live ] [ SLS ○ draft ] [ MJF ○ draft ] [ DMLS ○ ]│
├──────────────────────────────────────────────────────────────────────────┤
│  SLS  ·  Selective Laser Sintering            Status ⟨Draft ▾⟩           │
│  [Parameters] [Machines] [Materials] [Parameter sets] [Post] [DFM] [Live]│
├──────────────────────────────────────────────────────────────────────────┤
│  PARAMETERS                                                              │
│  ┌────────────────────────────────────────────────────────────────────┐  │
│  │ Layer height           ⟨0.12⟩ mm        range 0.06–0.18            │  │
│  │ Recoat time            ⟨10.0⟩ s/layer   spread + heat per layer    │  │
│  │ Packing efficiency     ⟨ 10 ⟩ %         how much of the build real │  │
│  │                                          parts occupy. Drives cost │  │
│  │                                          allocation — measure it.  │  │
│  │ Powder refresh factor  ⟨1.50⟩ ×         virgin powder per build    │  │
│  │ Inert gas per build    ⟨ 800⟩ ₹                                    │  │
│  │ Scrap rate             ⟨ 4.0⟩ %                                    │  │
│  │ Build chamber prep     ⟨1200⟩ ₹/build                              │  │
│  └────────────────────────────────────────────────────────────────────┘  │
│                                                                          │
│  ── IMPACT PREVIEW ────────────────────────────────────────────────────  │
│  Sample ⟨housing.stl ▾⟩ PA12 · 6 % build share                          │
│      current ₹3,120        with your changes ₹3,405   (+9.1 %)          │
│      Build economics: ₹42,000/build · this part 6 % · 17 parts/build     │
│                                                                          │
│                                 [Discard]  [ ▪ Save 3 changes ]          │
└──────────────────────────────────────────────────────────────────────────┘
```

Three properties every config screen must have:

1. **Unit, valid range, and a plain-language explanation on every field.** The
   database columns for these already exist and are currently unused by the UI.
2. **Staged edits, one atomic Save.** A multi-field change is one auditable event,
   not N silent PATCHes.
3. **Impact preview before saving** — re-price a sample part, and backtest the last
   30 days of quotes. This is what separates a pricing console from a settings form.

### 5.3 Go-live checklist

A technology cannot be published to customers until it passes:

```
  SLS — readiness
  ✓  At least one material configured with a real ₹/kg
  ✓  At least one available machine with build volume and rate
  ✓  Parameter set defined
  ✗  Packing efficiency measured, not defaulted        ← blocking
  ✗  Post-processing steps priced                      ← blocking
  ✓  DFM rules defined for this process
  ✗  ≥ 10 calibration samples, or "quote-on-request" enabled   ← blocking

  3 blocking items remain.        [ Enable quote-on-request ]  [Publish ▪]
```

This is the mechanism that stops an uncalibrated process quietly quoting
customers — the failure mode that hurts most in DMLS. "Quote-on-request" is the
safe intermediate state: the engine computes, a human approves, the customer never
sees an unreviewed metal price.

---

## 6. DFM integration and the human hand-off

DFM lives in **its own repository** and returns a score. The pricing engine
consumes it and decides one of three things.

### 6.1 The gate

```
     DFM result ──▶ hard flag?  (non-manifold, oversize, wrong units)
                        │ yes ──▶ BLOCK — no price. Explain, offer repair (§9.2)
                        │         or splitting (§9.3), or a human.
                        ▼ no
                    score ≥ autoThreshold (default 70)
                        │ yes ──▶ AUTO-PRICE. Show the quote.
                        ▼ no
                    score ≥ warnThreshold (default 50)
                        │ yes ──▶ PRICE WITH WARNING. Apply any DfmRule surcharge,
                        │         name it in the breakdown, offer a human.
                        ▼ no
                              ──▶ ROUTE TO HUMAN. No automated price.
                                  Chat · call · email, with the part and its
                                  report attached.
```

Both thresholds are `EngineSetting` rows, **per process** — a 55 on FDM is
recoverable, a 55 on DMLS is not.

### 6.2 Orientation feeds price, not just printability

The DFM engine returns a recommended orientation. That orientation changes Z
height, overhang area, support volume and therefore **price** — often by 30 % or
more. So:

- the estimator runs **in the recommended orientation**,
- the `QuoteLine` **records the orientation it priced**,
- and the shop floor prints it that way. A part printed in a different orientation
  than it was quoted in is a margin leak, and this closes it.

### 6.3 Confidence, and when the engine refuses

Three conditions route to a human regardless of DFM score:

| Condition | Why |
|---|---|
| `confidence.level = extrapolating` | the part is outside the calibrated envelope; the model is guessing |
| Tier 1 ↔ Tier 2 delta beyond the stated band | the estimator and the slicer disagree — one is wrong, find out which |
| DFM service unreachable | never quote a part nothing has checked |

**This is the direct answer to the Phasio failure mode.** The engine is not
required to always produce a number. It is required to produce a number *it can
stand behind*, and to hand off cleanly when it cannot. A quote that says "let's
talk" is infinitely better than a confident wrong price.

### 6.4 The hand-off

When routed to a human, the customer sees the options — **chat, call, email** —
with an SLA, and the internal team gets a lead containing the part, its DFM
report, the failed checks, and whatever the engine *did* manage to compute. Staff
open it in the quote builder pre-populated, so the human starts from the engine's
work rather than from nothing.

---

## 7. API contract

```http
POST /api/pricing/quote
```

```jsonc
{
  "fileId": "uuid",
  "processId": "uuid|fdm",
  "materialId": "uuid",
  "machineId": "uuid|null",              // null → auto-select cheapest that fits
  "parameters": { "layerHeightMm": 0.2, "infillPercent": 20,
                  "supportEnabled": true, "finish": "as_printed" },
  "quantity": 2,
  "customerId": "uuid|null",             // applies any pricing agreement
  "preferSliced": true                   // FDM: wait for Tier 2
}
```

```jsonc
{
  "quoteLineId": "uuid",
  "estimate": { "printTimeSeconds": 15120, "massGrams": 34.2,
                "supportMassGrams": 6.1, "layers": 110,
                "buildSharePercent": null, "source": "slicer",
                "orientation": { "rotationYDeg": 90 } },
  "breakdown": [
    { "term": "material",  "amount": 31400, "basis": "34.2 g × ₹8.50 × 1.08",
      "resolvedFrom": "material:CF-Nylon" },
    { "term": "machine",   "amount": 50400, "basis": "4.20 h × ₹120/h",
      "resolvedFrom": "machine:Julia Advanced #2" }
    /* … all eight terms, every one showing its basis and source level … */
  ],
  "cost": 96280, "marginPercent": 35, "margin": 33700,      // paise
  "unitPrice": 129980, "quantity": 2, "lineTotal": 259960,
  "minimumApplied": false,
  "charges": [], "discounts": [],
  "confidence": { "level": "measured", "expectedErrorPercent": 5 },
  "gate": { "action": "auto", "dfmScore": 92, "reasons": [] },
  "expiresAt": "2026-08-29T00:00:00Z",
  "engineVersion": "pricing-3.0.0", "estimatorVersion": "slicer-1.4.2",
  "dfmVersion": "dfm-2.4.0"
}
```

**Contract rules**

- All money is **integer paise**. No floats anywhere near currency.
- `resolvedFrom` on every term — this is what makes a quote explainable to a
  customer and debuggable by an engineer.
- The response **persists a `QuoteLine`** with a full input snapshot including
  every config value used (`TARGET-ARCHITECTURE.md` §3). Order creation accepts
  only `quoteLineId + quantity`; the client never asserts a price.
- All three engine versions are recorded, so any historical quote can be
  explained, reproduced, or defended.

---

## 8. Build plan

| # | Scope | Owner | Est. |
|---|---|---|---|
| **PE1** | Config schema: `Machine` rename, `ParameterSet`, `PostProcessingStep`, `MachineMaterial`, `CustomerPricingAgreement`, `EngineConfigAudit` | BE | 3 d |
| **PE2** | Resolution chain (§4.1) with `resolvedFrom` provenance on every term | BE | 2 d |
| **PE3** | Universal cost skeleton (§2) replacing the current FDM-shaped calculator | BE | 3 d |
| **PE4** | FDM model + estimator/slicer integration + `QuoteLine` persistence | BE | 4 d |
| **PE5** | DFM gate, confidence routing, human hand-off (§6) | BE+FE | 3 d |
| **PE6** | Admin: Global + technology tab shell, generated from `ProcessParameter` | FE | 4 d |
| **PE7** | Admin: machines, materials, parameter sets, post-processing per technology | FE | 4 d |
| **PE8** | Impact preview + 30-day backtest + audit log with revert | BE+FE | 4 d |
| **PE9** | SLA + DLP models | BE | 2 d |
| **PE10** | SLS + MJF models incl. build-share allocation and build economics view | BE+FE | 3 d |
| **PE11** | DMLS model + post-processing chain + quote-on-request flow | BE+FE | 4 d |
| **PE12** | Go-live checklist per technology (§5.3) | BE+FE | 2 d |
| **PE13** | Customer pricing agreements and quantity-break rules | BE+FE | 3 d |

**≈ 41 engineer-days.** PE1–PE8 is FDM fully configurable end to end — **27 days,
the critical path.** PE9–PE11 add one technology at a time and can ship
independently as each becomes commercially ready.

Sequenced against the phases in `ROADMAP.md`: PE1–PE5 land in Phase 2 alongside
the estimator, PE6–PE8 complete the admin console, PE9–PE13 run through Phase 3.
