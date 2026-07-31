# Slicer + Pricing Engine — Proposed Architecture

> **[Superseded, 2026-07-31]** Mostly replaced by the founder's
> `docs/PRICING-ENGINE-SPEC.md` and `docs/ESTIMATION-ENGINE.md`. Two sections
> are still genuinely unique — nothing in the new docs covers this ground:
> - **§3 Machine tiers** — real Fracktory-5 hardware research (`julia_250`,
>   `volterra_300_alf` tiers, the `twin_dragon_600` build-volume mismatch
>   found by reading the actual machine specs).
> - **§7 `profiles/` reachability audit** — which quality/material profile
>   files are actually read by `slicer.py` vs. dead weight, verified via
>   CodeGraph.
>
> Read the new docs first for the pipeline/schema/formula design; come back
> here for §3/§7's hardware research.

**Status:** PROPOSAL — for team review before implementation
**Author:** Engineering (with Claude), 2026-07-28
**Reviewers:** _add yourselves_
**Companion docs:** `apps/dfm/HOW_IT_WORKS.md`, `docs/PRICING-ENGINE-V2-PROPOSAL.md`

---

## Summary

End-to-end: admin-configured variables → auto machine selection → the real
CuraEngine slice → the pricing formulas. This is the piece that connects
the DFM engine and slicer-service to the pricing engine — today those three
run mostly independently; this proposal is what actually wires them
together.

Legend used throughout: 🟢 live today, unchanged · 🟣 new, this build · 🟡 open decision / flagged gap.

---

## 1. Full pipeline

```mermaid
flowchart TD
    classDef adminNode fill:#a78bfa22,stroke:#a78bfa,color:#a78bfa,stroke-width:1.5px
    classDef liveNode fill:#34d39922,stroke:#34d399,color:#34d399,stroke-width:1.5px
    classDef newNode fill:#a78bfa22,stroke:#a78bfa,color:#a78bfa,stroke-width:2px
    classDef engineNode fill:#2dd4c422,stroke:#2dd4c4,color:#2dd4c4,stroke-width:1.5px

    subgraph ADMIN["ADMIN CONFIGURES"]
      direction LR
      A1["Printer rows<br/>slicerPrinterId, buildVolume,<br/>maxNozzleTempC, heatedChamber,<br/>qualityDirName, costPerHour"]:::adminNode
      A2["Material rows<br/>slicerMaterialKey, density,<br/>ratePerGram + overrides"]:::adminNode
      A3["Process rows<br/>FDM, multiplier"]:::liveNode
      A4["EngineSetting rows<br/>global fallback defaults"]:::liveNode
    end

    subgraph CUSTOMER["CUSTOMER"]
      C1["Upload STL +<br/>pick Material + precision<br/>(Normal / High / Ultra)"]:::liveNode
    end

    C1 --> D1
    subgraph DFM["DFM -- cheap geometry pass"]
      D1["mesh integrity, overhang %,<br/>auto-orient candidates"]:::liveNode
      D2{"genuine orientation<br/>improvement?"}:::liveNode
      D1 --> D2
    end

    D2 -->|yes, rotate mesh copy| SEL
    D2 -->|no| SEL

    subgraph SEL["AUTO MACHINE SELECTION -- new"]
      S1["compute oriented bbox"]:::newNode
      S2{"fits buildVolume?<br/>(6 permutations)<br/>AND material temp<br/>≤ maxNozzleTempC?"}:::newNode
      S3["cheapest costPerHour<br/>among survivors wins"]:::newNode
      S1 --> S2 --> S3
    end
    A1 -.reads.-> S2
    A2 -.reads temp.-> S2

    S3 --> SLICE
    subgraph SLICE["SLICER-SERVICE  POST /analyze"]
      SL1["printerId = resolved slicerPrinterId<br/>materialKey = Material.slicerMaterialKey -- new<br/>qualityType = Normal/High/Ultra<br/>infillPercent, layerHeight from customer"]:::newNode
      SL2["CLI assembly:<br/>printer+extruder def (-j, native inherits)<br/>→ quality .inst.cfg (-s)<br/>→ material cura:setting overrides (-s, wins)<br/>→ explicit overrides"]:::engineNode
      SL3["real CuraEngine subprocess"]:::engineNode
      SL4["parse: filamentVolumeMm3, massGrams,<br/>printTimeSeconds, layers,<br/>support/infill/shell breakdown"]:::engineNode
      SL1 --> SL2 --> SL3 --> SL4
    end

    SL4 --> PRICE
    subgraph PRICE["PRICING ENGINE  POST /pricing/calculate"]
      P1["resolve Material row<br/>(rate, density, overrides)"]:::liveNode
      P2["resolve Printer row<br/>(costPerHour, unless material<br/>override wins)"]:::liveNode
      P3["resolve Process.multiplier"]:::liveNode
      P4["resolve EngineSetting fallbacks"]:::liveNode
      P5["material_cost + machine_cost<br/>+ support_cost + post_processing_cost<br/>→ × process_multiplier → + margin<br/>→ floor at minimum_unit_price"]:::liveNode
      P1 & P2 & P3 & P4 --> P5
    end
    A2 -.-> P1
    A1 -.-> P2
    A3 -.-> P3
    A4 -.-> P4

    P5 --> CHG
    CHG{"DfmRule surcharge<br/>evaluation -- Phase 2/3,<br/>still open"}
    D1 -.structural findings.-> CHG

    CHG --> ORDER
    subgraph ORDER["ORDER -- once per order, not per part"]
      O1["Sum unit_price x qty across parts<br/>+ shipping (weight-based)<br/>+ GST 18% on subtotal"]:::liveNode
    end
```

Everything tagged **new** above doesn't exist today; everything else is
already live and unchanged by this proposal. The center column (auto
machine selection) is the one piece that makes the rest connect — without
it, `printerId` is never resolved and every quote falls back to a flat
global machine rate, which is the actual state of the system today.

---

## 2. Schema changes

Six new fields, all additive — no existing column changes, no data
migration needed beyond backfilling the new columns for existing rows.

```mermaid
erDiagram
    Printer ||--o{ QuoteLineItem : "priced via costPerHour"
    Printer }o--|| Process : "processId -- new"
    Material ||--o{ QuoteLineItem : "priced via ratePerGram"

    Printer {
        uuid id
        string name
        float buildVolumeX
        float buildVolumeY
        float buildVolumeZ
        float nozzleSizeMm
        float costPerHour
        boolean isAvailable
        string slicerPrinterId "NEW - links to .def.json"
        string processId "NEW - FK to Process"
        string qualityDirName "NEW - vendored quality dir"
        boolean heatedChamber "NEW"
        float maxNozzleTempC "NEW - nullable"
    }
    Material {
        uuid id
        string name
        float density
        float pricePerGram
        float marginPercent "nullable override"
        float pricePerArea "nullable override"
        float startupCostBase "nullable override"
        float printerCostPerHour "nullable override"
        string slicerMaterialKey "NEW - links to fdm_material XML"
    }
    Process {
        uuid id
        string name
        float multiplier
        boolean isActive
    }
```

| Field | Table | Closes |
|---|---|---|
| `slicerPrinterId` | `Printer` | The missing link between a DB row and a real CuraEngine machine definition — today nothing connects them |
| `processId` | `Printer` | The "under FDM → machine configs" hierarchy — today `Printer` and `Process` are unrelated tables |
| `qualityDirName` | `Printer` | Replaces the hardcoded `_PRINTER_QUALITY_DIR` Python dict in `slicer.py` — reads the same fact already present in each vendored `.def.json`'s own metadata (`quality_definition`) |
| `heatedChamber` / `maxNozzleTempC` | `Printer` | Feeds the auto-selection material-compatibility filter |
| `slicerMaterialKey` | `Material` | The same missing link on the material side — closes the `materialKey` gap found on both the DFM side and the real slicer-service pricing call this pass |

---

## 3. Machine tiers

Real data pulled from the live Fracktory-5.9 repo (`resources/definitions/`),
not invented.

| | Basic — Julia 250 | High-Temperature — Volterra 300 ALF | Large — Twin Dragon 600 |
|---|---|---|---|
| Status | 🟢 confirmed, ready to vendor | 🟢 confirmed, ready to vendor | 🟡 deferred, needs physical confirm |
| Build volume | 250 × 250 × 300 | 300 × 300 × 400 | Upstream: 700×600×400 · Vendored: 700×260×390 (drifted) |
| Nozzle | 0.4mm | 0.4mm | 0.6mm (intentional customization) |
| Max speed | 80 mm/s print | 150 mm/s feedrate | 120 mm/s |
| Heated chamber | no | **yes + ring heater** | — |
| Temp ceiling | stock | **450°C** | — |
| Extruders | 1 | 1 | 2 (IDEX) |

**Volterra 300 ALF** already has a real material override waiting for it —
`fracktal_cf-nylon_175.xml.fdm_material`'s `<machine>` block targets
`volterra_300_alf` by name. It's inert today only because this printer
definition was never vendored.

**Twin Dragon 600** is on hold: the depth/height numbers diverge from the
current public Fracktory-5.9 repo, but the 0.6mm nozzle override looks like
a deliberate shop customization, not an error. Needs someone who knows the
physical unit to confirm before either number is touched — not blocking
the other two tiers.

---

## 4. Formula reference

### Geometry (`trimesh`, independent of any slice)

| Formula | Notes |
|---|---|
| `boundingBox = [max(x)-min(x), max(y)-min(y), max(z)-min(z)]` | Raw min/max sweep over every vertex |
| `volumeMm3 = (1/6)·Σ p1·(p2×p3)` | Divergence theorem over every triangle. **Solid** volume — not material used. |

### Slicer (CuraEngine — measured, not estimated)

| Formula | Notes |
|---|---|
| `filamentVolumeMm3` | Direct from CuraEngine stdout — sum of every toolpath's cross-section × length |
| `massGrams = filamentVolumeMm3 × (density_g_cm3 ÷ 1000)` | The real basis for material cost |
| `filamentMeters = filamentVolumeMm3 ÷ (π×(diameter/2)²) ÷ 1000` | Needs filament diameter, unlike volume |
| `typeVolumeMm3 = typeExtrusionMm × crossSectionArea` | Per-type (support/infill/shell), from watching which `;TYPE:` block each `G1` move was in |
| `printTimeSeconds` | **Not a closed-form formula** — Σ(distance÷speed) per move, shaped by acceleration/jerk ramps and `cool_min_layer_time` enforcement |

### Pricing (per part)

| Formula | Notes |
|---|---|
| `material_cost = filament_grams × rate_per_gram` | |
| `machine_cost = (printTimeSeconds/3600) × printer_cost_per_hr × precision_mul` | Real time × the auto-selected machine's own rate |
| `support_cost = support_grams × rate_per_gram × support_cost_factor` | Still a fraction of body-material rate, not yet its own independent support-material rate — flagged as open |
| `post_processing_cost = (surface_area_mm2 × price_per_area) + startup_cost` | Renamed from `labor_cost` — surface-area finishing + flat setup fee |
| `startup_cost = startup_cost_base × precision_mul ÷ quantity` | Amortized across the batch |
| `cost_price = (material_cost + machine_cost + support_cost + post_processing_cost) × process_multiplier` | `Process.multiplier` scales the whole base |
| `unit_price = max(cost_price × (1 + margin_pct/100), minimum_unit_price)` | Floored |
| `total_price = unit_price × quantity` | |

### Order (once, not per part)

| Formula | Notes |
|---|---|
| `shipping_price = max(Σ(filament_grams × shipping_weight_buffer) × shipping_rate_per_kg ÷ 1000, shipping_minimum)` | Weight-based across the whole order |
| `tax_amount = (Σ total_price + shipping_price) × 0.18` | GST — confirmed already applied once per order, not per line item |
| `order_total = Σ total_price + shipping_price + tax_amount` | |

---

## 5. Decisions made this pass

1. **Precision tiers are Normal / High / Ultra**, not draft/standard/high.
   These three names already exist, unchanged, across every vendored
   quality directory seen so far (`julia_extended`, `julia_pro_dual`,
   `base_fracktal_printer`) — adopting them as canonical means **zero file
   renaming and zero mapping table**, the opposite of what a
   draft/standard/high scheme would have required.
2. **CuraEngine upgrade** from 5.5.0 to Fracktory-5.9's pinned 5.9.2 —
   direction confirmed, scoped as its own verification step (re-test every
   existing machine's slice before/after) rather than bundled silently into
   the new-machine work.
3. **Auto machine selection is server-side only.** The customer never picks
   a printer; `/pricing/calculate` resolves it authoritatively from the
   part's bounding box and the selected material's real print temperature.
4. **Material ↔ machine compatibility is auto-derived**, not an explicit
   admin-curated join table — `material.print_temperature_c ≤
   printer.maxNozzleTempC` (+ `heatedChamber` check where the material
   profile calls for one). No `PrinterMaterial` table needed.
5. **`labor_cost` is renamed `post_processing_cost`, no new line item
   added.** The existing surface-area-based formula already represents
   finishing/support-removal-adjacent work; a separate "true machine-tending
   labour" concept was considered and deliberately dropped as unnecessary
   complexity.
6. **Material waste factor is scoped to support printing**, not a generic
   purge/skirt/brim percentage on every print. The real, actionable gap
   found: `geometry.py`'s G-code type parser has no `SKIRT` bucket, so
   skirt/brim extrusion silently bleeds into whichever type (often
   `SUPPORT`) was active before it — a real precision bug in the support-cost
   breakdown specifically, not a missing formula term.

## 6. Known gaps carried into this proposal (from the DFM + slicer-service review)

- Auto-orient's recommendation is computed but never applied to the real,
  pricing-determining slice — the file sent to CuraEngine is always the
  as-uploaded orientation. Closed by step 2 of the pipeline above (§1).
- `materialKey` never reaches the real calculate-time slice call today,
  despite the code's own comment claiming it does — closed by `Material.
  slicerMaterialKey` (§2) actually being wired through.
- `PostProcessingCharge`/`DfmRule` surcharge evaluation is stored but never
  run — still open, called out explicitly in the pipeline (§1) as
  Phase 2/3, not solved by this proposal.

## 7. `profiles/` reachability audit (2026-07-28, verified via CodeGraph)

Checked every real caller of slicer-service — `upload.py`'s backend proxy,
`InlinePartCard.tsx`, `CustomerHomePage.tsx`, and `InternalQuoteBuilder.tsx`
(the last one calls `analyzeFile({ file })` — bare, doesn't even thread
infill/layer-height). **None of them ever send a `printerId` other than
the default `julia_basic`, or any `materialKey` at all.** This isn't a
"maybe" — confirmed against the current on-disk source, not a stale read.

| Folder | Vendored | Reachable today | Why |
|---|---|---|---|
| `definitions/` | 10 machine defs + 2 root schemas | 1 (`julia_basic`) | No caller ever varies `printerId` |
| `extruders/` | 13 files | 1 (`julia_basic_extruder_0`) | Tied 1:1 to the printer definition loaded |
| `materials/` | 42 XML profiles | 0 | `materialKey` never sent in the real pricing flow — `load_material(None)` always returns PLA |
| `quality/` | 7 loose top-level + `julia_extended/` (7 global + 12 per-material subdirs) + `julia_pro_dual/` (4 global) | 7 (`julia_extended`'s global tier files only) | Same story, plus two additional structurally-dead layers below |

**Two distinct dead layers inside `quality/`, not one:**
1. The 7 loose `.inst.cfg` files sitting directly in `quality/` (not inside any machine-family subdirectory) — `_quality_profile_path()` always requires a subdirectory by construction, so these are **unreachable regardless of which printer is ever selected**, not just "not yet reached." Not part of anything in this proposal either — reads like an abandoned earlier layout.
2. The 12 per-material "Model Nozzles" subdirectories inside `julia_extended/` — real, Cura-GUI-authored per-material/per-nozzle tuning that *would* become useful once `materialKey` is wired, but needs new lookup code (today's function only ever reads the generic global file) that isn't part of this proposal's scope.

**Consideration — not a decision made, just laid out:**
- Keep `definitions/`, `extruders/`, all of `materials/`, and `quality/julia_pro_dual/` — this is exactly the inventory §1's auto-selection and `slicerMaterialKey` make reachable. Deleting any of it now just means re-fetching it later.
- The 7 loose `quality/*.inst.cfg` files are the one genuine prune candidate — unreachable by construction, not on any roadmap here.
- Open question, not decided here: `julia_advanced`/`intermediate`/`plus`/`pro_single`/`snowflake` are real, correctly-vendored Fracktal machines outside the 3-tier plan (§3). Future additional tiers, or dormant/legacy? Changes what "essential" means for them.

---

## 8. Implementation task list

> **Superseded as the task tracker — kept here as design rationale only.**
> The actual checklist now lives in `docs/TEAM-TASKS.md` under **B0** (engine/
> settings bugs — including B0.7, a still-*unresolved* finding that
> `speed_print`/`infill_sparse_density` may not affect a slice at all, which
> should be resolved before any of the phases below), **B3** (orientation →
> real slice), **B4** (quality profiles, including the new `julia_250`/
> `volterra_300_alf` data), **C1** (machine-fit/auto-selection), and **E6**
> (this folder's hygiene). This phase list is preserved for the reasoning
> behind each phase, not as the thing to check boxes against.

Ordered by dependency, not by importance — earlier phases unblock later
ones. **File locations, confirmed 2026-07-28:** the pricing engine is
`apps/backend/app/services/pricing_engine.py` (+ `process_models.py`,
`config.py`), called via `apps/backend/app/api/routes/pricing.py`.
`apps/slicer-service` is a separate service — no pricing logic lives there.
The customer's real, pricing-determining slice call is **frontend-direct**
(`InlinePartCard.tsx` → slicer-service), not backend-proxied — several
tasks below are frontend changes for exactly that reason.

### Phase 0 — Cleanup (no dependencies, do first)
- [ ] Delete `apps/slicer-service/{env_files.txt, usr_files.txt, requirements.txt, tiny.stl, .gitkeep}`
- [ ] Delete the 7 loose `apps/slicer-service/profiles/quality/*.inst.cfg` files (unreachable by construction — §7)

### Phase 1 — Schema migration
- [ ] `apps/backend/prisma/schema.prisma`: add `Printer.slicerPrinterId/processId/qualityDirName/heatedChamber/maxNozzleTempC`, `Material.slicerMaterialKey`
- [ ] `prisma migrate dev` / `db push` — **needs a real `DATABASE_URL`**, same open item as every other pending migration in this repo (CLAUDE.md P0 #1, #7)
- [ ] Seed 2 `Printer` rows with real specs: `julia_250` (250×250×300, no heated chamber), `volterra_300_alf` (300×300×400, heatedChamber=true, maxNozzleTempC=450)
- [ ] Backfill `slicerMaterialKey` on existing `Material` rows (pla, abs, petg, tpu85a, tpu95a, nylon, cf-nylon, pc, cpe, hips, pva, aquatek-bvoh, breakaway — matches the vendored XML keys 1:1)

### Phase 2 — Vendor real machine data (from Fracktory-5.9)
- [ ] `profiles/definitions/julia_250.def.json`, `volterra_300_alf.def.json`
- [ ] `profiles/extruders/base_fracktal_extruder_0.def.json` (shared by both)
- [ ] `profiles/quality/base_fracktal_printer/` — all 7 global `.inst.cfg` files
- [ ] Sanity check: confirm `normal`/`high`/`ultra` filenames present (already verified yes — re-check after copy, not before)

### Phase 3 — slicer-service fixes (self-contained, testable in isolation)
- [ ] `slicer.py`: replace hardcoded `_PRINTER_QUALITY_DIR` dict with reading `quality_definition` from the printer's own `.def.json` metadata at runtime (§ finding from the definitions-folder walkthrough)
- [ ] Regression-verify every existing machine still resolves its correct quality dir after this change (`julia_basic`→`julia_extended`, `twin_dragon_600`→ whatever it currently maps to, etc.)
- [ ] `geometry.py`: add a `SKIRT` bucket to the G-code `;TYPE:` parser (or explicitly stop tracking under whichever state was previously active) so skirt/brim extrusion no longer bleeds into `SUPPORT`/`INFILL`/`SHELL`
- [ ] New test in `test_geometry.py` reproducing the bleed bug directly

### Phase 4 — CuraEngine version upgrade (isolated, own verification pass)
- [ ] Re-vendor CuraEngine 5.9.2 (matching Fracktory-5.9's pinned `curaengine/5.9.2`)
- [ ] Re-slice every existing machine (not just the 2 new ones) before/after and diff print time/mass — this can regress machines that already work today, treat it with the same care as any dependency bump
- [ ] Update `apps/dfm/HOW_IT_WORKS.md`'s tech-stack callouts if CuraEngine's behavior shift affects anything DFM cross-references

### Phase 5 — Auto machine selection (new code, backend)
- [ ] New module (e.g. `apps/backend/app/services/printer_selection.py`): port the permutation-fit algorithm from `apps/dfm/checks/build_volume.py`, add the material-temperature compatibility filter (`material.print_temperature_c <= printer.maxNozzleTempC`, `heatedChamber` check where required)
- [ ] Wire into `pricing.py`'s `/calculate`: resolve the printer server-side from geometry bbox + selected material, never trust a client-supplied `printerId`
- [ ] Handle the "nothing fits" case explicitly (visible failure, not a silent fallback — same principle as DFM's own build-volume check)

### Phase 6 — materialKey + orientation handoff (frontend)
- [ ] `InlinePartCard.tsx`'s `handleCalculate`: resolve the selected `Material.slicerMaterialKey` and pass it into `slicerAnalyze()` — the gap that's been flagged three times this pass, this is where it actually gets closed
- [ ] Apply DFM's auto-orient recommendation (when `improvement_percent > 0`) to a rotated mesh copy *before* it's sent to `slicerAnalyze()` — currently the real slice always uses the as-uploaded orientation regardless of what DFM recommended
- [ ] `InternalQuoteBuilder.tsx`'s bare `analyzeFile({ file })` call — decide if this needs the same treatment or is intentionally minimal for internal use

### Phase 7 — Pricing formula updates
- [ ] `pricing_engine.py`: rename `labor_cost` → `post_processing_cost` in the response — **coordinate with every frontend consumer of that field name** (`InlinePartCard.tsx`'s price breakdown, `types/index.ts`'s `PricingBreakdown`) so this doesn't silently break the UI
- [ ] No new formula terms — support waste is handled by Phase 3's `SKIRT` fix, not a new multiplier

### Phase 8 — Admin panel
- [ ] `AdminPrinters.tsx` (or a new nested view): add the 5 new `Printer` fields to the create/edit form — `slicerPrinterId` as a dropdown sourced from vendored `.def.json` ids, not free text
- [ ] Group printers under their `Process` (the "under FDM → machine configs" hierarchy from the earlier planning turn)
- [ ] Materials view: show auto-derived compatibility per machine (read-only, computed — no new join table)

### Phase 9 — Testing & verification
- [ ] Unit tests for `printer_selection.py` (fits/doesn't-fit, temp-compatible/not, cheapest-wins tie-break)
- [ ] Extend `test_pricing_engine.py` for the renamed field + auto-selected printer cost resolution
- [ ] Live end-to-end check: a CF-Nylon part auto-selects Volterra 300 ALF; a small PLA part auto-selects Julia 250; confirm print time actually differs by material (proof `materialKey` is really reaching the slice)

**Deliberately out of scope, don't pick up as part of this list:** Twin Dragon 600 (dimensions unconfirmed, §3), `PostProcessingCharge`/`DfmRule` surcharge evaluation (§6, Phase 2/3 of the older proposal, not this one), `julia_advanced`/`intermediate`/`plus`/`pro_single`/`snowflake` (§7's open question, not decided).

---
