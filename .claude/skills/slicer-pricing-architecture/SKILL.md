---
name: slicer-pricing-architecture
description: The proposed (not yet built) architecture connecting apps/dfm, apps/slicer-service, and apps/backend's pricing engine — auto machine selection, the Printer/Material schema additions, and how admin-configured variables flow through to a final price. Load before planning, discussing, or implementing auto printer selection, materialKey wiring, or any change spanning slicer-service + pricing_engine.py together. Distinct from the slicer-service skill (how slicing works today) — this one is about the target state and why it's designed this way.
---

# Slicer + Pricing Architecture — reference skill

This is the proposed-architecture layer, not the "how it works today" layer
— for that, load the `dfm-engine` or `slicer-service` skills instead. This
one is for anything that spans DFM → slicer-service → pricing_engine.py
together, or touches the new schema fields below.

**Source of truth, always verify against these before acting — they get
updated as decisions land:**
- `docs/SLICER-PRICING-ARCHITECTURE.md` — full proposal: pipeline, schema,
  machine tiers, formula reference, decisions made, reachability audit
  (deliberately pure markdown, not HTML — the user's explicit call)
- `docs/PRICING-ENGINE-V2-PROPOSAL.md` — the broader, all-7-processes
  umbrella this proposal is a concrete FDM-specific delivery of (mainly its
  Goal G2 — quote-time accuracy from a real slice at the customer's actual
  config — and part of G3, machine-fit). Nested, not a duplicate.
- **`docs/PRICING-ENGINE-SPEC.md` and `docs/ESTIMATION-ENGINE.md`** (founder,
  pulled 2026-07-31) — supersede most of both docs above for pipeline/schema/
  formula design (six-level config resolution chain, `Machine`/
  `MachineMaterial`, `POST /api/pricing/quote`). Both older docs are now
  headed with a superseded-except banner pointing at their still-unique
  sections (§3 machine tiers / §7 reachability audit in
  `SLICER-PRICING-ARCHITECTURE.md`; B10 open questions in
  `PRICING-ENGINE-V2-PROPOSAL.md`) — read the new docs first, fall back to
  the old ones only for those sections.

## Read this first: `docs/TEAM-TASKS.md` is the actual task tracker

This skill and `docs/SLICER-PRICING-ARCHITECTURE.md` are design rationale.
The checklist to work from is `docs/TEAM-TASKS.md`'s **B0/B3/B4/C1/E6**.

**The single highest-priority open item, found independently by an earlier
session and confirmed still unresolved (`TEAM-TASKS.md` B0.7)**:
`speed_print` and `infill_sparse_density` may not affect a CuraEngine slice
at all — varying `speed_print` 150→60mm/s directly produced byte-identical
output in a real test. If true, the entire Normal/High/Ultra quality-tier
plan below doesn't actually differentiate anything. A lead exists (a
printer definition can bake `speed_print` in as a forced `"value"` formula
that may resolve after CLI `-s` overrides, not before — untested) but
**resolve B0.7 before vendoring new machine tiers**, not after — new tiers
don't help if the setting they're supposed to change doesn't bind.

## The one-sentence version

Nothing in the pipeline is wired end-to-end today: `printerId` is never
varied from `julia_basic` by any real caller, `materialKey` is never sent
by any real pricing call, and `Printer`/`Material` DB rows are structurally
disconnected from the slicer's own machine/material identity system. This
proposal is entirely about closing those three disconnects — not adding
new slicing capability, CuraEngine already does everything needed.

## The 6 new schema fields (all additive, none built yet)

```
Printer + slicerPrinterId   (links DB row -> real .def.json, e.g. "julia_250")
        + processId         (FK -> Process, e.g. FDM)
        + qualityDirName     (vendored quality profile directory)
        + heatedChamber      (bool)
        + maxNozzleTempC     (nullable float)

Material + slicerMaterialKey (links DB row -> real .fdm_material XML, e.g. "cf-nylon")
```

`slicerMaterialKey` in particular closes the SAME gap found independently
on three different sides this pass: DFM's checker, slicer-service's real
pricing slice, and now the auto-selection logic — all three needed a way
to go from "which Material did the customer pick" to "what does that
material actually require," and none of them had one.

## Auto machine selection — the piece that makes everything else reachable

Server-side only (confirmed: customer never picks a printer). Filter:
`isAvailable AND processId=FDM AND bbox fits buildVolume (6 permutations)
AND material's real print temp <= maxNozzleTempC (+ heatedChamber check)`
→ cheapest `costPerHour` among survivors wins. No `PrinterMaterial` join
table — compatibility is auto-derived from physics, not admin-curated.

**Stale since the 2026-07-29 DFM repo split — re-decide before implementing:**
this originally planned to reuse the exact permutation-fit algorithm
`apps/dfm/checks/build_volume.py` had for "does this bbox fit" by direct
import — no longer a same-repo import now that DFM lives in
`FracktalWorks/DFM-Engine`. Pick one when this feature is actually built:
(a) reimplement the small 6-permutation bbox-fit check directly in
`apps/backend` (it's a short, self-contained algorithm, cheap to duplicate),
or (b) call DFM-Engine's `/build-volume` endpoint over HTTP (adds a network
hop to what should be a fast synchronous selection step). (a) is likely
simpler given the algorithm's small size — same problem, different purpose
(selecting a printer instead of validating one against a caller-supplied
bed size).

## The 3 confirmed machine tiers (real data, pulled from Fracktory-5.9)

| Tier | Machine | Build volume | Notes |
|---|---|---|---|
| Basic | `julia_250` | 250×250×300 | Standard, no special capability |
| High-temp | `volterra_300_alf` | 300×300×400 | Heated chamber + ring heater, 450°C ceiling — already has a real material override waiting in `fracktal_cf-nylon_175.xml.fdm_material`, inert only because this definition was never vendored |
| Large | `twin_dragon_600` | **on hold** | Vendored copy's depth/height diverge from upstream (700×260×390 vs. real 700×600×400) — nozzle choice (0.6mm) looks intentional, dims need a person who knows the physical unit to confirm. Not blocking the other two. |

## Precision tiers: Normal / High / Ultra, not draft/standard/high

Deliberately chosen because these 3 names already exist unchanged across
every quality directory seen so far (`julia_extended`, `julia_pro_dual`,
`base_fracktal_printer`) — zero file renaming, zero mapping table needed.
If a new machine family's quality dir doesn't have all three, that's a
real integration blocker to catch before vendoring, not after.

## Formula changes vs. today's `pricing_engine.py`

- `labor_cost` → renamed `post_processing_cost`, same formula
  (`surface_area × price_per_area + startup_cost`). No new "true labour"
  line item — considered and deliberately dropped.
- Material waste is scoped to **support printing specifically**, not a
  generic purge/skirt/brim %. The actual actionable fix:
  `geometry.py`'s G-code type parser has no `SKIRT` bucket, so skirt/brim
  extrusion silently bleeds into whichever type was active before it
  (often `SUPPORT`) — a real precision bug in the support-cost breakdown,
  not a missing formula term.
- `support_cost_factor` is still a fraction of the body material's own
  rate, not yet an independent support-material rate — flagged as open,
  not solved by this proposal.

## `profiles/` reachability (verified via CodeGraph, not assumed)

Checked every real caller — none ever vary `printerId` from `julia_basic`
or send any `materialKey`. Today, only 1 of 10 vendored printer
definitions, 1 of 13 extruders, 0 of 42 materials, and 7 of the many
quality files are actually reachable. This isn't waste — it's the exact
inventory this proposal's auto-selection + `slicerMaterialKey` make
reachable. One genuine prune candidate found: 7 loose `.inst.cfg` files
sitting directly in `quality/` (not in any machine subdirectory) are
unreachable by construction, regardless of this proposal — not on any
roadmap here.

## Status

Proposal stage — reviewed, several open decisions already resolved (see
`docs/SLICER-PRICING-ARCHITECTURE.md` §5), not yet broken into an
implementation task list. Don't start writing schema migrations or auto-
selection code until that task breakdown exists, per the user's explicit
sequencing (plan → discuss → doc → tasks → implementation).
