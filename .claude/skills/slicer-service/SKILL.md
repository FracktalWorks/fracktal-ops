---
name: slicer-service
description: Reference knowledge for apps/slicer-service (the CuraEngine wrapper — geometry analysis, printer/quality/material profile resolution, the CuraEngine CLI pipeline, print-statistics parsing). Load before reading, editing, or answering questions about apps/slicer-service, print time/mass/filament calculation, printer or quality profiles, or how slicing config reaches (or doesn't reach) CuraEngine. Also load when asked how slicer-service correlates with admin config or pricing.
---

# Slicer Service — reference skill

Fast-recall layer for `apps/slicer-service`. A full visual walkthrough exists
as a published Artifact (Slicer Service Field Manual) — ask the user for the
link if a diagram-level pass would help; don't regenerate it speculatively.
This skill is the text-first summary.

## What it is

FastAPI service (`main.py`, port 8002), one endpoint: `POST /analyze`. Real
CuraEngine slice, not an estimate formula — a vendored, patchelf'd
`CuraEngine` binary is invoked via `subprocess`. Stateless, no DB, no cache,
no rate limiting (unlike `apps/dfm`) — it's not a public-facing surface,
reached only over the internal Docker network or a frontend Vite proxy.

## Request flow

1. `geometry.py::analyze_geometry` — plain `trimesh` summary (volume,
   surface area, bbox, triangle count, `is_watertight`). NOT a printability
   check — that's entirely `apps/dfm`'s job. Note `isManifold` here is
   watertight-only, not the fuller manifold definition apps/dfm uses (also
   requires consistent winding + zero degenerate faces) — the two services
   can legitimately disagree on the same file.
2. `materials.py::load_material(materialKey)` — resolves a
   `.xml.fdm_material` profile (density, diameter, print/bed temp, and a
   `<cura:setting>` block of raw CuraEngine overrides like `speed_print`/
   `cool_fan_speed`). Resolution order: `fracktal_{key}_175` →
   `generic_{key}_175` → `generic_{key}` → PLA default.
3. `slicer.py::slice_object` — assembles one long CuraEngine CLI command
   from 4 layered sources, later wins: **printer/extruder definitions →
   quality profile → material `<cura:setting>` overrides → explicit caller
   overrides** (speedPrint, etc.).
4. `geometry.py::parse_print_statistics` — regexes CuraEngine's stdout log
   (`Print time (s):`, `Filament (mm^3):`) AND scans the generated G-code
   for `;LAYER:`/`;TYPE:` comments + `G1`/`G92` E-axis deltas, to get a
   per-type (support/infill/shell) extrusion breakdown the stdout log alone
   doesn't have.

## The one CLI ordering rule that matters most

**`layer_height` and `material_bed_temperature` MUST be set with `-s` before
any `-e0`/`-j` extruder flag.** CuraEngine attaches every `-s` to "the last
supplied object" — after `-e0`, a `-s` lands in that extruder's own scope,
and both these settings are `settable_per_extruder:false` (genuinely
global-only), so setting them late silently no-ops. This was a real,
confirmed bug (2026-07-16): identical output across layer heights 0.1/0.2/
0.3 before the fix. If print time ever stops responding to layer height
again, check flag order first.

**The other half of the rule (verified on the real binary 2026-09-21,
`docs/research/fdm-costing/fc1-real-binary-check.csv`): almost everything
else must be `-e<N> -s`, NOT global.** The flattened extruder definition
(`-eN -j`) carries all ~690 settings with stock `default_value`s and the
engine resolves mesh-level settings through the extruder train first, so a
global `-s` is silently shadowed (speeds, top/bottom layers, infill density/
pattern/distance, `support_enable`, `support_structure` — FC-1 as first
merged shipped them global: infill % and supports had zero effect). Only
`layer_height[_0]`, `material_bed_temperature`, `machine_acceleration/jerk`
are scene-only (`cura_command._GLOBAL_SCOPE_ONLY_KEYS`).
`settable_per_extruder:false` does NOT predict this (`support_enable` has it
and is still shadowed). Also: the engine reads *child* settings whose
`value` formulas never evaluate headless — set `speed_print_layer_0`/
`skirt_brim_speed`, `initial_bottom_layers`, `retraction_retract/prime_speed`,
`speed_support_infill/roof/bottom`, `speed_roofing`, `support_roof/bottom_
enable`, line-width children, not just the parent. Tree supports also need
an explicit `min_wall_line_width` or the slice aborts. Always prove a new
setting with a G-code echo (feedrate/layer-count/support volume), not by
reading the CLI.

## Mass/time/filament math

- `filamentVolumeMm3` (from CuraEngine stdout, density-independent) is the
  primary quantity — `massGrams = filamentVolumeMm3 × (density_g_cm3/1000)`.
  This is WHY pricing can re-mass a slice for any material after the fact
  without re-slicing: the volume doesn't depend on which material was
  assumed during slicing, only the final multiply does.
- `filamentMeters` needs filament diameter too (cross-section area), so
  it's NOT density-independent the way volume is.
- G-code header fallback (`;Filament used: X.XXm`) covers CuraEngine builds/
  flag combos that omit the stdout volume line.

## Printer definitions

9 machines, 2 quality-speed families (a real per-variant authoring gap, see
CLAUDE.md backlog #20):

| Printer ID(s) | Quality speed family |
|---|---|
| julia_basic, julia_intermediate, julia_advanced, julia_plus, julia_pro_single, snowflake | julia_extended |
| julia_pro_dual | julia_pro_dual |
| twin_dragon_600 | julia_extended (shim, no dedicated profile yet) |
| volterra_dual | julia_pro_dual (shim, no dedicated profile yet) |

Nozzle size is NOT regex-parsed from `preferred_variant_name` (that
description is stale — corrected 2026-08-24). The live path
(`extruders.py::resolve_extruder_setup` → `nozzle_selector.py::select_nozzle`)
resolves it via a quality-tier/layer-height compatibility matrix
(`NOZZLE_MATRIX` in `nozzle_selector.py`: each nozzle size has a valid
layer-height range and FDM physics bounds, `h_min = 0.20 × d_nozzle` /
`h_max = 0.75 × d_nozzle`), then matches the resolved nozzle size directly
against a `.inst.cfg` filename pattern
(`profiles.py::resolve_variant_path`, `{variant_prefix}_model_{nozzle}.inst.cfg`)
— not by reading/regexing `preferred_variant_name` at all.

## Admin config — verified, not assumed (2026-07-27)

**Two separate calls reach this service, neither is what you'd expect:**

- **Upload-time** (`upload.py::analyze_slicer`, fires immediately on file
  upload): sends ONLY `printerId` (env var or hardcoded `"julia_basic"`),
  `infillPercent="20"`, `layerHeight="0.2"` — no `qualityType`,
  `materialKey`, or `supportEnabled` at all. Every upload previews as PLA,
  normal quality, no supports, unconditionally.
- **Calculate-time** (`InlinePartCard.tsx::handleCalculate`, the real
  pricing-determining slice): DOES correctly derive `infillPercent`/
  `layerHeight`/`qualityType` from the customer's actual InfillOption/
  PrecisionOption selection — but despite its own comment claiming
  otherwise, **never sends `materialKey`**. Mass still ends up correct
  (pricing re-masses `filamentVolumeMm3` with the DB material's real
  density afterward), but print TIME is always PLA's speed/cooling
  behavior — wrong for CF-Nylon, TPU, PC, or anything with a real speed cap
  or different cooling need. This is the still-open CLAUDE.md item "wire
  materialKey into the live analyze calls."

**DB `Printer`/`Material` tables are fully admin-CRUD'd but structurally
disconnected from this service.** `Printer.costPerHour` feeds pricing math
only — editing a Printer row has zero effect on which CuraEngine machine
definition slices the part (that's always the hardcoded/default
`printerId` string above). Same for `Material.density` vs. `materialKey` —
two separate "material" concepts today, connected nowhere.
`EngineSetting`/`ProcessParameter` (pricing engine v2, `AdminEngine.tsx`)
are pricing economics only, unrelated to slicing config.

## Known gaps (don't re-discover these — they're documented, not fixed)

- **Formula-valued settings are never evaluated headless (found 2026-09-17,
  `docs/FDM-COSTING-RESEARCH.md` §4).** CuraEngine only reads
  `default_value`; `def_json_resolver.py` converts numeric-looking `value`
  strings but leaves real formulas (`speed_wall`, `speed_wall_0`,
  `speed_topbottom`, `top_layers`/`bottom_layers` via `top_bottom_thickness`,
  `infill_pattern`, `support_structure`, `line_width`…) untouched, so the
  engine silently uses stock `fdmprinter` defaults: outer wall 30 mm/s,
  skin 30 mm/s, 8 top + 6 bottom layers, normal (not tree) supports. Likely
  root cause of the 2026-08-04 1.3–3× print-time gap vs the Fracktory app.
  Fix = `TEAM-TASKS.md` FC-1 — **decided 2026-09-19: not a formula
  evaluator** but an explicit machine-class settings record (~15 fields,
  seed in `resources/machine_classes/`) passed as `-s` overrides on stock
  defaults and shared with the Tier 1 estimator. Until it lands, don't
  treat a slice as "the Julia profile's number".
- CuraEngine 5.x needs only `libArcus.so`, `libpolyclipping.so.22`,
  `libssl.so.3`, `libcrypto.so.3` (9.4 MB) from the AppImage; the Dockerfile
  copies ~1.3 GB. `TEAM-TASKS.md` FC-2.
- `materialKey` missing from the real calculate-time slice call (above).
- Real per-material, per-nozzle-size quality profiles are vendored under
  `resources/quality/base_fracktal_printer/` (corrected path 2026-09-17 —
  the `profiles/quality/` path this bullet previously named no longer
  exists) as `.inst.cfg` files, matched dynamically by
  `material_quality.py::resolve_fracktal_material_quality()` — but
  **verified 2026-09-17 the vendored files themselves carry almost
  nothing**: dumped the actual settings for PLA @ 0.4mm across all 4
  tiers (low/normal/high/ultra) and each one contains *only*
  `layer_height`, zero material-specific settings. Since `layer_height`
  is explicitly excluded from re-application in `cura_command.py`
  (already set from the caller's own value), **quality tiers today only
  ever change the raw layer-height number** — no speed/wall/top-bottom
  differentiation the way a real Cura quality preset implies. See
  `docs/TEAM-TASKS.md`'s 2026-09-17 precision entry for the full
  writeup, including a related pricing.py bug (a magic-number threshold
  that infers the CuraEngine tier from the raw mm value, which breaks the
  moment the currently-wrong `PrecisionOption` seed data — 0.12mm for
  "High" instead of the real 0.15mm — gets corrected on its own).
- A material XML's `<machine>` override block (machine-specific tuning) is
  parsed out of scope — never applied.
- `twin_dragon_600`/`volterra_dual` have no dedicated quality profiles,
  borrowing another machine's speeds via a shim map.
- No rate limiting/auth — acceptable only because this isn't a public
  surface; don't copy this posture if this service's exposure ever changes.
- **Auto machine selection likely always resolves to the same machine for
  ordinary parts** (found 2026-09-17, `apps/backend/app/services/
  machine_selection.py`, not this service, but the effect is felt here
  since it decides which printer profile actually slices) — all 3 seeded
  `Machine` rows share an identical placeholder `costPerHour` (100.0/hr),
  so the "pick cheapest fitting machine" tie-break is deterministic-but-
  meaningless for any normal-sized, standard-temperature part (the large
  majority of real uploads) — every one of them is a 3-way tie, always
  resolved the same way. Genuinely different machines (Volterra for
  >250°C materials, Twin Dragon for oversized parts) aren't tied and
  should still select correctly, but that half wasn't independently
  confirmed live. Full writeup: `docs/TEAM-TASKS.md`'s matching
  2026-09-17 entry.

## Testing guidance

- Confirm print time genuinely differs by material at the same infill/
  layer height/quality (if not, `materialKey` isn't reaching the call).
- Confirm layer height 0.1 vs 0.2 vs 0.3mm produce genuinely different
  times (the exact regression already fixed once — watch for it coming back).
- Don't expect upload-time preview numbers to match calculate-time numbers
  once a non-default material/quality is selected — they're different calls.
- Multi-extruder printers (`julia_pro_dual`/`volterra_dual`) load 2 extruder
  defs via 2× `-j` — verify both apply and the nozzle regex still resolves.
