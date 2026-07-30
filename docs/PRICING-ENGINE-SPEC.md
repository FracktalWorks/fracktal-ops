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
   print time      seconds             × machine rate      → machine cost
   part volume     mm³                 × material price    → material cost
   support volume  mm³                 × support price     → support cost
   layers          count               → per-layer charges
   build share     %                   × build cost        → allocated machine cost
   surface area    mm²                 × agent / finish    → consumables, finishing
                                       + labour, overhead, post-processing
                                       × margin  → price
```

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
  1  material        part mass  × material price/g × (1 + waste)
  2  support         support mass × support price/g          [0 for powder bed]
  3  machine         machine time × machine rate
                     machine rate = depreciation/h + power_kW × electricity + overhead/h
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

### 3.2 SLA — laser vat photopolymerisation

```
material    = (partVolume + supportVolume) × resinDensity × resinPricePerGram
              + vatResiduePerJob
machine     = printTimeHours × machineRate
consumables = vatFilmAmortisation (₹ per print) + IPA/wash consumption per part
setup       = setupCost / quantity
post        = washMinutes + cureMinutes + supportRemovalMinutes, × labourRate
scrap       = ÷ (1 − slaScrapRate)                  (typ. 5–8 % — adhesion failures)
```

Resin is priced per litre commercially; the admin form takes ₹/L and converts —
staff should never have to do that arithmetic.

### 3.3 DLP / MSLA

Identical to SLA except **machine time is area-independent** — it depends only on
Z height. The commercial consequence is worth surfacing in the internal portal:
**nesting copies on a DLP build is nearly free.** Quantity pricing should reflect
that with a `nestingDiscount` when parts fit one build.

### 3.4 SLS — polymer powder bed

```
buildShare  = from the estimator (§4.4 of ESTIMATION-ENGINE.md)
machine     = buildCost × buildShare
              buildCost = buildTimeHours × machineRate
                        + inertGasPerBuild + buildChamberPrepPerBuild
material    = partMass × refreshFactor × powderPricePerGram
support     = 0                                   ← the powder bed is the support
consumables = sievingLabourPerBuild × buildShare + filterCostPerBuild × buildShare
post        = depowderMinutes + beadBlastMinutes + optional dye/seal, × labourRate
scrap       = ÷ (1 − slsScrapRate)
```

The two numbers that dominate SLS margin, both admin-set:
**`packingEfficiency`** (how much of the build volume real parts occupy — typically
8–12 %) and **`refreshFactor`** (virgin powder blended in per build — typically
1.4–1.6). Get these wrong and every SLS quote is wrong in the same direction.

> **Recommendation:** show internal staff the *build economics* alongside the part
> price — "this part occupies 6 % of a build costing ₹42,000". It makes the
> allocation legible and lets sales batch intelligently.

### 3.5 MJF

SLS structure, three differences:

```
machine     = buildCost × buildShare        (build time ∝ height only, not area)
agents      = partVolumeCm3 × fusingAgentPerCm3
            + surfaceAreaCm2 × detailingAgentPerCm2      ← MJF-specific
material    = partMass × refreshFactor × powderPricePerGram   (refresh ≈ 1.25)
```

### 3.6 DMLS — metal

The most complex model and the one where a mistake is most expensive.

```
machine     = printTimeHours × machineRate        (₹2,500–6,000/h)
material    = (partMass + supportMass) × metalPowderPricePerGram × (1 + refreshLoss)
support     = supportMass × metalPowderPricePerGram        ← support is the same metal
consumables = argonPerBuildHour × buildHours × buildShare
            + buildPlateCost × buildShare
            + filterAndSievePerBuild × buildShare
post        = stressReliefPerBuild × buildShare            (furnace cycle)
            + plateRemovalPerBuild × buildShare            (wire EDM / bandsaw)
            + supportRemovalHours × skilledLabourRate      ← per part, often hours
            + optional HIP  (per build, toggled per quote)
            + optional machining / surface finish (from the charge catalogue)
scrap       = ÷ (1 − dmlsScrapRate)                        (typ. 8–15 %)
```

**Support is not a rounding error in DMLS.** It is the same expensive metal, it is
structurally required for thermal management, and removing it is skilled manual
work. A model that treats metal support like FDM support under-prices by a wide
margin.

**Launch posture: quote-on-request.** The engine computes the number; a human
approves it before it reaches the customer, until calibration data exists. This is
enforced by the process go-live checklist, not by convention.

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

### 4.3 Worked example — how a number reaches the customer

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
