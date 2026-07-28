# Fracktal OPS — Team Task Breakdown

**Status:** ready to assign · 2026-07-10
**Rule for every task:** done = subtasks checked + tests green (`unittest` / `tsc`) + verified live on the running stack + PR reviewed by one teammate.
Owner keys: **BE** backend · **FE** frontend · **AM** DFM/geometry (dfm-engine author) · **OPS** devops-leaning dev · **PM** you.

---

## WORKSTREAM A — Stabilize the customer flow *(this week, blocks everything)*

### A1. Fix the end-to-end customer quote journey — `FE + BE pair` · 2–3 days · ⛔ blocker
- [x] A1.1 (2026-07-14, Claude) Bring up all 4 services; confirm health: backend `:8001/`, slicer `:8002/health`, dfm `:8005/health`, frontend `:8080`
- [x] A1.2 (2026-07-14, Claude — verified via dev-server-transformed bundle) In browser devtools confirm `import.meta.env.VITE_API_URL` is set in the bundle (restart vite after any `.env` change; hard refresh)
- [ ] A1.3 Walk the journey and log every failure with console + network + backend log evidence: drop STL → card renders → 3D preview → DFM panel → material/infill/precision → Calculate → breakdown → cart → checkout → order row in DB
- [ ] A1.4 Fix each break found (CORS origin, request/response shape mismatch, duplicate-upload skip leaving card without `rawFile`, blob-URL expiry, etc.)
- [x] A1.5 (2026-07-14, Claude — API-level via scripts/smoke.py, 20/20) Verify Calculate hits `POST /api/pricing/calculate` (Network tab) and the breakdown shows non-zero machine time + margin
- [ ] A1.6 Verify changing material/precision changes the price (re-slice path)
- [ ] A1.7 Record a screen capture of the working journey; attach to the PR
- [x] A1.8 (2026-07-14, Claude) TESTS: commit `docs/SMOKE-TEST.md` checklist + `scripts/smoke.py` (API-level: register → upload → price → margin-override → checkout → cleanup) so anyone verifies in 2 min

### A2. Purge every remaining mock/demo data path — `FE` · 1 day
- [x] A2.1 (2026-07-15, Claude) `grep -rn "MOCK\|mock\|DEMO\|setTimeout" apps/frontend/src` — 13 files hit;
      real dead-mock cases were `InternalDashboard.tsx` (`mockPendingQuotes`/`mockRecentOrders` +
      hardcoded stat numbers, real store data destructured but unused) and `QuoteDetailPage.tsx`
      (fell back to a fabricated `mockQuotes` quote when a real quote id wasn't found). Every other
      hit was a legitimate `setTimeout` debounce/timer (`use-toast`, `projectStore` patch debounce,
      splash screen, thumbnail render queue, etc.) or the guard comment in `InlinePartCard.tsx`.
- [x] A2.2 (2026-07-15, Claude) `InternalDashboard.tsx` rewired to fetch real data
      (`GET /api/quotes/`, `GET /api/customers/orders/all`) — pending quotes = quote line items with
      no `orderId` yet, pipeline value/active-orders/quotes-this-week all derived from real rows, empty
      states added. `QuoteDetailPage.tsx`'s `mockQuotes` fallback deleted outright — unknown quote id
      now always shows "Quote Not Found" instead of a fake ₹11,770 quote. `generateMockSlicerOutput`
      kept (justified, pre-slice estimator, already commented).
- [x] A2.3 (2026-07-15, Claude, code-level only) `InternalQuoteBuilder.tsx::handleAnalyzeItem` calls
      `analyzeFile()` (`@/lib/api` → real slicer-service `/analyze`) — confirmed by reading the call
      site, **not yet watched in a live Network tab** (needs a human browser pass, same gap as A1.3/A1.7).
- [x] A2.4 (2026-07-15, Claude) grepped for `calculateMockPricing`/`calculateInternalPricing`/
      `pricingEngine` client calculator — zero live call sites; only the `generateMockSlicerOutput`
      pre-slice estimator and the `InlinePartCard.tsx` guard comment remain.
- [x] A2.5 (2026-07-15, Claude) `npx tsc -b --force` → 0 errors (NOT `--noEmit`, which is vacuous here).

### A3. One-command local dev environment — `OPS` · 1–2 days
- [ ] A3.1 `scripts/dev.ps1` (or compose profile): starts backend + dfm locally, slicer via docker, prints health matrix
- [ ] A3.2 Helper to kill stale port holders (8001/8002/8006/8080) before start
- [ ] A3.3 Commit `apps/frontend/.env.example` documenting `VITE_API_URL`, `VITE_BACKEND_URL`, `VITE_SLICER_API`, `VITE_DFM_API`
- [ ] A3.4 README "Local development" section: prerequisites, the one command, common failures (Docker down, zombie vite, missing .env)
- [ ] A3.5 VERIFY: fresh-clone simulation → stack up in <10 min → `scripts/smoke.py` passes

---

## WORKSTREAM B — FDM quoting accuracy

### B0. layer_height/precision now fixed; infill_sparse_density/speed_print still open — `BE + AM` · found + partially fixed 2026-07-16
Confirmed live against a real slicer-service container (not a theory): sliced the same box
STL with `infillPercent=5` vs `infillPercent=80` (everything else equal) — **byte-identical
G-code** (`diff` = 0 lines, same `Print time (s): 4755`, same `Filament (mm^3): 2031`). Same
result for `layerHeight` 0.1 vs 0.2 vs 0.3mm and `qualityType` draft/normal/high — all
produced the exact same `printTimeSeconds`. Ran CuraEngine directly (bypassing our Python
G-code parser entirely) to rule out a parsing bug — confirmed the **engine itself** produces
identical output; our settings overrides aren't reaching it.
Partial lead: adding a `-g` (global scope reset) flag before the infill/layer-height `-s`
overrides in `apps/slicer-service/slicer.py::slice_object` DID change the output (proving
`-e0` scope from the earlier nozzle-size override was leaking into later settings — those
were never being applied at all) — but infill specifically was **still** insensitive even
with `-g` (2638s/2199mm³ regardless of 5% vs 80%). Leading theory: CuraEngine's standalone
CLI expects fully-resolved settings (e.g. `infill_line_distance`) rather than the
GUI-computed `infill_sparse_density` percentage — the percentage→distance conversion
normally happens in Cura's Python frontend (SettingFunction/value-function layer), which
headless CuraEngine CLI calls don't get. Needs an engineer who's driven CuraEngine CLI
directly (or the Fracktool/Fracktory team, who presumably get correct infill-sensitive
results through the desktop GUI) to confirm the right way to pass fully-resolved settings.
**This means every FDM quote today is likely NOT actually reflecting the customer's/internal
user's selected infill, layer height, or quality tier** — a bigger accuracy gap than B1-B4
below. Fix this before investing further in B1-B4.

**Scope narrowed (2026-07-16)**: `supportEnabled` verified working correctly and is NOT
part of this bug — sliced a T-shaped overhang STL (genuine unsupported cantilever) with
`supportEnabled=false` vs `true`: 0mm³ support / 6260s vs 2505.76mm³ support / 12713s. Real,
geometry-responsive, roughly doubles time as expected. So DFM/overhang/support-consumption
is sound; the bug is isolated to `infill_sparse_density` and `layer_height` specifically —
narrower than originally feared, but support_enable (a boolean) responding correctly while
layer_height (a plain float, not a percentage) doesn't means the `-g`-scope theory alone
doesn't fully explain it either — some settings clearly resolve fine regardless of
extruder/global scope, others don't. Needs someone to actually check each setting's
`settable_per_extruder`/`settable_per_mesh` metadata in the printer/extruder `.def.json`
files against what CuraEngine's CLI is being given.
- [x] B0.1 (2026-07-16, Claude) Got the real reference: cloned
      `github.com/FracktalWorks/Fracktory-5` — the actual full Cura desktop app the shop floor
      uses (a branded fork), not just a profile export. Confirmed:
      - Printer inheritance: `julia_extended.def.json` (and presumably the other Julia variants)
        `inherits`/`quality_definition` → `base_fracktal_printer`, not itself. Real quality
        profiles live under `resources/quality/base_fracktal_printer/`, not per-variant dirs.
      - Real global quality tiers (`base_fracktal_printer_global_normal.inst.cfg` etc.) are tiny
        — `layer_height` only. Our ported `julia_extended_global_normal.inst.cfg` has
        `speed_print`/`brim_width`/retraction settings baked into the *global* tier that
        shouldn't be there (someone flattened/merged layers when porting).
      - Real per-material *quality* files (`PLA/Model 0.4 mm/..._normal.inst.cfg` etc.) are
        essentially empty at most tiers — **not** where per-material speed differences live,
        contrary to my first hypothesis.
      - **Actual root cause of "material has no effect on print time" found**: per-material
        speed/cooling overrides live as `<cura:setting>` tags directly inside the
        `.xml.fdm_material` files we already vendor (e.g. `fracktal_cf-nylon_175.xml.fdm_material`
        has `<cura:setting key="speed_print">60</cura:setting>` and
        `<cura:setting key="cool_fan_speed">0</cura:setting>`, both real, deliberate,
        materially different from PLA's `cool_fan_speed=100` / no `speed_print` override).
        `apps/slicer-service/materials.py::_parse_fdm_material` only queries the `m:` (base
        Ultimaker) XML namespace for `print temperature`/`heated bed temperature` — it never
        looks at the `cura:` namespace at all, so `speed_print`/`cool_fan_speed`/
        `cool_fan_speed_max`/`support_fan_enable`/`brim_line_count` are silently dropped. This
        is why CF-Nylon and PLA sliced to the identical time in the earlier repro — the one
        setting that would have actually slowed CF-Nylon down never reached CuraEngine.
      - Separate from the above: `infill_sparse_density`/`layer_height` insensitivity (the
        original repro) is still unexplained by this — likely still the CLI settings-scope issue
        noted below, needs its own fix.
      - Naming mismatch also found: Fracktory-5's real printer ids are `julia_200`/`julia_250`/
        `julia_advanced`/`julia_extended`/`julia_intermediate`/`julia_plus`/`julia_pro_dual`/
        `julia_pro_single` — no `julia_basic`. Needs reconciling against the `Printer` table's
        ids (`julia_basic` is used throughout our backend/tests today).
- [x] B0.1b (2026-07-16, Claude) Fixed `materials.py` to parse the `cura:` namespace (added it
      to `_NS`, added `MaterialProfile.extra_settings`), and `slicer.py::slice_object` forwards
      them as `-s key=value` after the quality profile so material wins (matches real Cura's
      material > quality precedence). Also re-synced 11 of our vendored `.xml.fdm_material`
      files from Fracktory-5 verbatim (PLA/ABS/CF-Nylon/HIPS/Nylon/PC/PETG/PVA/TPU85A/TPU95A/
      Breakaway — exact filename matches only; the divergent ones are B0.6) — **ours had quietly
      drifted from the real data**: our CF-Nylon file had no `<cura:setting>` block at all, and
      temps were off (PLA print temp 205 vs real 190; CF-Nylon bed 95 vs real 90). Added
      `test_cura_namespace_settings_are_parsed` + fixed the two temp assertions that encoded the
      stale values. Full suite green (15/15, `apps/slicer-service`).
      **Re-ran the PLA vs CF-Nylon repro after the fix**: confirmed live (command-line inspection)
      that material overrides now correctly reach CuraEngine — CF-Nylon's command shows
      `cool_fan_speed=0 cool_fan_speed_max=30 support_fan_enable=true speed_print=60`, PLA's shows
      `cool_fan_speed=100 cool_fan_speed_max=100`, genuinely different. Mass now correctly differs
      too (2.305g PLA vs 2.143g CF-Nylon, same volume, different density — was already working).
      **printTimeSeconds is still identical between the two** — but for a *different*, narrower
      reason than before: our current quality profiles (all borrowed/unmeasured, B4) already
      cap speed_print at 50-60mm/s at every tier, and CF-Nylon's real cap is also 60, so on
      today's data the cap never actually binds. This is now a real "not enough differentiated
      quality data yet" situation, not a code bug — B4's real per-variant profiles matter more
      than I'd ranked them.
- [ ] B0.6 Reconcile the divergent/missing vendored materials against Fracktory-5's real set:
      ours has `fracktal_aquatek-bvoh_175` (theirs: `fracktal_bvoh_175` — renamed?) and
      `fracktal_cpe_175` (not in their set at all); theirs has `abs+`, `cf-abs`, `cf-pc`,
      `cf-petg`, `peek`, `plapluss`, `ultem9085` that we don't carry. Needs a decision on
      whether to add these to the DB `Material` table, not just sync files.
- [ ] B0.7 ⛔ Deeper CuraEngine issue found while testing B0.1b, separate from B0.1b and
      possibly from the original infill/layer-height repro too: ran multiple direct CuraEngine
      invocations tonight varying `speed_print` alone (150 vs 60, with and without `-g`, with
      and without a quality profile loaded) — **print time came back byte-for-bit identical in
      every variation**, even though `speed_wall`/`speed_infill`/`speed_topbottom` all have
      correct `value` formulas deriving from `speed_print` in `fdmprinter.def.json` (confirmed
      by reading the definition directly — this isn't a missing-formula problem). `support_enable`
      and the `cura:setting` material overrides (B0.1b) both visibly changed behavior in their
      own tests, so this isn't "nothing works" — specifically `speed_print`/`layer_height`/
      `infill_sparse_density` (the three settings a customer's infill/precision selection would
      actually change) appear inert regardless of scope handling. This now looks less like our
      CLI scope bug and more like something specific to this compiled CuraEngine binary. Next
      step: try the same repro against a different/known-good CuraEngine build (or ask the
      Fracktory team to run the equivalent slice in their desktop app and compare) before
      spending more time on our own CLI invocation code.
      **Root cause found (2026-07-16, same session)**: our vendored binary is
      `Cura_SteamEngine 5.5.0` (confirmed via `CuraEngine --version` inside the running
      container). Fracktory-5's release notes (`RELEASE_NOTES_5.9.10.md`) state production runs
      `CuraEngine 5.9.2`; their own `latest.json` even has a `cura-beta` channel pinned to
      `5.5.0-beta.1` — **we are running their old beta engine, not the production one.** Also
      confirmed `fdmprinter.def.json`'s `setting_version` is stale (22 vs Fracktory-5's real 24)
      — same "vendored data quietly drifted" pattern as B0.1b's materials, just for the engine
      binary itself this time. This is a strong, well-evidenced candidate for explaining the
      `speed_print`/`layer_height`/`infill_sparse_density` insensitivity — a 4-minor-version-old
      engine build paired with newer-schema JSON definitions.
      **Not yet fixed — needs a decision**: `curaengine/5.9.2` isn't on upstream Ultimaker's
      public releases (closest is `5.9.1`) — Fracktory-5's version is almost certainly their own
      fork/build (they vendor the full Cura source + their own `CMakeLists.txt`/`conandata.yml`),
      so grabbing a generic upstream AppImage risks swapping in a *different* mismatch, not
      necessarily the exact engine on the shop's machines. No C++ build toolchain (cmake/conan/
      gcc) available in this environment to build Fracktory-5's actual fork from source. Options
      to get a real fix, in order of confidence: (a) get a genuine Linux build of Fracktal's
      CuraEngine 5.9.2 from the Fracktory team/their CI, (b) build it from the
      already-cloned Fracktory-5 source in a proper Linux+conan build environment, (c) try
      upstream Ultimaker CuraEngine 5.9.1 as a stand-in and re-run this repro — closer than 5.5.0
      but not guaranteed identical to Fracktal's fork.

      **Actually resolved (2026-07-16, same session, no new binary needed)** — the version
      mismatch was a real finding but a red herring for *this* specific bug. `CuraEngine help`
      spells out the real rule: `-s` attaches to "the last supplied object" — `-g` is NOT a
      "reset to global scope" flag (it means "switch to the current MESH GROUP, for
      one-at-a-time sequential printing"), it just happened to redirect settings somewhere
      *different*, which is why earlier `-g` experiments changed behavior without fixing it.
      True general/global settings are whatever comes **before any `-e`/`-g`/`-l` flag at all**.
      `slice_object()` was putting every setting (including `layer_height`) *after* `-e0` (added
      for nozzle size), so `layer_height` was landing in extruder-0's settings container instead
      of general/scene settings — and per `fdmprinter.def.json`, `layer_height` is
      `settable_per_extruder:false, settable_per_mesh:false` (global-only), so CuraEngine never
      saw the override. Verified directly: `layer_height` at 0.1mm vs 0.3mm, placed before `-e0`,
      now gives 4755s vs 1947s (was byte-identical before). **Fixed in `slicer.py::slice_object`**
      — `layer_height` and `material_bed_temperature` (also settable_per_extruder:false,
      settable_per_mesh:false) now emitted before the extruder-loading block. Re-verified through
      the real `/analyze` endpoint (not just raw CLI): `layerHeight=0.1` → 4736s vs
      `layerHeight=0.3` → 1928s, mass also correctly differs. Added
      `TestSliceObjectSettingScope` (mocked-subprocess, asserts command ordering) so this can't
      silently regress again. Full suite green, 17/17.

      **`infill_sparse_density` and `speed_print` remain genuinely unresolved** — tested
      exhaustively (general/scene scope, `-e0` scope, per-mesh scope after `-l`, with and without
      explicit `infill_extruder_nr=0`) and none of them made a difference, even though
      `support_enable` (also `settable_per_mesh:true`, same as `infill_sparse_density`) responds
      correctly from plain `-e0` scope. So "settable_per_mesh" isn't the differentiator either —
      this is a real, still-open mystery specific to these two settings, not explained by
      anything found so far. Left in their original (extruder) scope since moving them didn't
      help and didn't hurt. Next step if picked back up: probably needs actual CuraEngine source
      debugging or the Fracktory team directly, not more CLI experimentation from our side —
      diminishing returns on that path tonight.
      **New lead (2026-07-28, Claude, not yet tested — flagging, not claiming solved)**:
      `julia_basic.def.json` bakes `speed_print` in as `"value": "50"` — a forced formula at
      the SKU-definition level (Cura's schema distinguishes `"value"`, always recomputed, from
      `"default_value"`, only a fallback). If CuraEngine's container-stack precedence resolves
      a definition's baked-in `"value"` formula *after* CLI `-s` overrides rather than before,
      that exactly explains B0.7: the quality profile's `-s speed_print=60` would be silently
      discarded regardless of scope, because the definition itself keeps recomputing its own
      forced value. Untested — the concrete next step is slicing the same STL with two
      different `-s speed_print=` values while watching the actual per-move `F` values in the
      output G-code (not just `printTimeSeconds`), to see whether the CLI value ever reaches
      the toolpath at all. If confirmed, the fix is likely either (a) don't bake `speed_print`
      as a forced `"value"` in per-SKU definitions, leave it to the quality profile, or (b) some
      CuraEngine-specific override syntax this repo hasn't found yet. `infill_sparse_density`
      doesn't have an equivalent baked `"value"` in `julia_basic.def.json` (checked — it's not
      overridden there at all), so this lead may only explain half of B0.7; worth checking the
      other Julia SKU files for the same pattern before assuming it's the whole answer.
- [x] B0.2 (2026-07-16, Claude) `support_enable` confirmed genuinely working (see scope-narrowed
      note above). Material temps (`material_print_temperature`/`material_bed_temperature`)
      still unverified against a geometry sensitive to them (the flat-box test used for B0's
      main repro can't show a temperature-driven time difference even if it worked — see B0's
      note on why a solid box doesn't trigger Cura's cooling/min-layer-time logic; needs a
      thin-wall/small-cross-section STL to test properly).
- [ ] B0.3 Fix `slice_object`'s settings-scope handling for `infill_sparse_density`/`layer_height`
      once root cause is confirmed (separate from B0.1b's material-settings gap)
- [ ] B0.4 TEST: extend `test_geometry.py` or add an integration test that slices the same
      geometry at two different infill/layer-height/material values and asserts the outputs
      differ — this class of bug had zero test coverage because no existing test compares two
      configs
- [ ] B0.5 Reconcile `julia_basic` (used throughout our DB/tests) against Fracktory-5's real
      printer ids (`julia_200`/`julia_250`/etc.) — confirm which real machine `julia_basic` is
      supposed to represent, or whether it's a placeholder that needs replacing
      **Research done (2026-07-28, Claude), decision still open**: pulled the live
      `Fracktory-5.9` branch's `resources/definitions/` (29 files) — confirmed `julia_basic`
      has no upstream equivalent at all. Two real machines are exact/near matches for the two
      tiers discussed with PM: `julia_250` (250×250×300, single extruder, 0.4mm, no heated
      bed — worth flagging, its `preferred_material` list includes ABS/Nylon/PC despite that)
      and `volterra_300_alf` (300×300×400, **heated chamber + ring heater, 450°C print-temp
      ceiling** — genuinely built for engineering materials, not just a naming coincidence).
      `volterra_300_alf` is a real find beyond what B4.1's original list named: our own
      `fracktal_cf-nylon_175.xml.fdm_material` already has a `<machine>` override block
      targeting it by id, sitting inert since this printer definition was never vendored.
      Full detail + a 3rd (currently blocked) large-format tier: `docs/SLICER-PRICING-
      ARCHITECTURE.md` §3. Decision still needed: replace `julia_basic` outright, or keep it
      as an internal placeholder id and add these as additional real rows?

### B1. Slice-result cache + estimate→measured UX — `BE + FE` · 3 days · needs A1
- [ ] B1.1 Prisma: `SliceCache` table (cacheKey unique, result Json, createdAt) — additive push
- [ ] B1.2 Cache key = sha256(geometryHash|orientation|materialKey|infill|layerHeight|printerId|quality)
- [ ] B1.3 Card Calculate consults cache before slicing (backend endpoint or direct)
- [ ] B1.4 FE: price badge `estimate` (upload defaults) vs `measured` (config slice); spinner "refining price…" while slicing; debounce double-clicks
- [ ] B1.5 TESTS: cache key construction unit tests; hit/miss behavior; smoke: repeat Calculate <1 s

### B2. Per-TYPE time split from G-code — `BE or AM` · 2–3 days
- [ ] B2.1 `parse_print_statistics`: track modal feedrate (F on G0/G1); integrate distance/feedrate per `;TYPE:` section
- [ ] B2.2 Add `wallTimeS/infillTimeS/supportTimeS` to SlicerOutput (additive) + frontend types
- [ ] B2.3 pricing_engine FDM path: support machine-time as explicit cost line
- [ ] B2.4 TESTS: synthetic G-code fixtures with known F/distances → exact seconds; no-F fallback; per-type sum within 15% of Cura total on the reference box
- [ ] B2.5 (decision made 2026-07-28, not yet implemented) Rename `pricing_engine.py`'s
      `labor_cost` → `post_processing_cost` (same formula: surface-area finishing +
      startup fee) — a separate "true machine-tending labour" line item was considered and
      deliberately dropped, the existing formula already represents post-processing.
      **Coordinate the rename with every frontend consumer of the `labor_cost` field name**
      (`InlinePartCard.tsx`'s price breakdown, `types/index.ts`'s `PricingBreakdown`) in the
      same PR so the UI doesn't silently break.

### B3. Orientation persisted quote → production — `FE + BE` · 2 days · needs B1
*(2026-07-28, Claude: confirmed this is the right existing task for "DFM's auto-orient
recommendation never reaches the real slice" — found independently while reviewing
`InlinePartCard.tsx::handleCalculate`, which sends the as-uploaded file unrotated regardless
of what `apps/dfm`'s auto-orient recommends. No new task needed, B3.1/B3.2 already scope it.)*
- [ ] B3.1 Slicer `/analyze`: optional `rotationX/Y/Z` form fields; apply trimesh rotation to temp STL pre-slice
- [ ] B3.2 Store DFM best-orientation (or user override) on item config; include in cache key; pass to Calculate slice
- [ ] B3.3 Persist orientation on OrderItem; show on internal order detail
- [ ] B3.4 TESTS: mocked-subprocess slicer test asserting transformed STL; cone point-up vs base-down → different support g + price

### B4. Real per-variant quality profiles — `AM + shop floor` · ~1 wk elapsed
- [ ] B4.1 Measure/confirm real speeds per variant: julia_basic, intermediate, advanced, plus, pro_single, snowflake, twin_dragon_600, volterra_dual
- [ ] B4.1b (2026-07-28, Claude, research only) `julia_250`/`volterra_300_alf` (B0.5) don't
      use per-Julia-variant quality dirs at all — both declare `quality_definition:
      "base_fracktal_printer"` upstream, a dir we don't vendor yet. Its 7 global tiers
      (`coarse/extra_coarse/high/low/micro/normal/ultra`) fetched and confirmed to exist —
      not yet copied into `profiles/quality/`. **Naming decision made with PM**: adopt
      `Normal/High/Ultra` as the canonical 3-tier precision set (not draft/standard/high) —
      these 3 filenames already exist unchanged across every quality dir checked so far
      (`julia_extended`, `julia_pro_dual`, `base_fracktal_printer`), so this needs zero
      per-machine mapping/renaming, unlike any draft/standard/high scheme would have.
- [ ] B4.2 Author `profiles/quality/<variant>/<variant>_global_{draft,normal,fast,high,coarse}.inst.cfg` per variant
- [ ] B4.3 Remove each variant's shim entry from `slicer.py::_PRINTER_QUALITY_DIR` as its dir lands
      **Better fix found (2026-07-28, Claude)**: don't just remove shim entries one at a time —
      `_PRINTER_QUALITY_DIR` duplicates data already present in every vendored `.def.json`'s own
      `metadata.quality_definition` field. Read it from there at runtime instead of maintaining
      a parallel hardcoded Python dict — removes the whole "forgot to add the new machine to the
      map" failure mode this shim list is exposed to as more machines land.
- [ ] B4.4 TESTS: parametrized slice of reference box across ALL printerIds → 200 + plausible time (catches profile syntax errors)
- [ ] B4.5 (new, 2026-07-28) `geometry.py`'s G-code `;TYPE:` parser has no `SKIRT` bucket —
      skirt/brim extrusion silently accumulates into whichever of SUPPORT/INFILL/SHELL was
      active before it in the G-code, rather than being excluded or its own category. Real
      precision bug in the support-cost breakdown specifically (materials like CF-Nylon set
      `brim_line_count=8`, often printed right after/near a support section). Add a `SKIRT`
      state and a regression test reproducing the misattribution.

---

## WORKSTREAM C — Fit-check, split plan, DFM rules & charges (Pricing V2 Phase 2)

### C1. Machine-fit analyzer + split plan — `BE` · 2–3 days
- [ ] C1.1 Prisma `Printer` += `processFamily` (default "fdm"), `slicerId`, `bedMarginMm` (additive); seed julia variants with real build volumes + slicer ids
      **Additional fields proposed (2026-07-28, Claude) — reconcile before implementing**:
      `qualityDirName` (which vendored quality dir this machine reads — B4.1b found this isn't
      always the same as `slicerId`, e.g. `julia_250`'s quality dir is `base_fracktal_printer`,
      not `julia_250`), `heatedChamber` (bool), `maxNozzleTempC` (nullable float) — both needed
      for the material-compatibility filter in C1.2 below. Also propose `Material +=
      slicerMaterialKey` (links a DB Material row to its real `.fdm_material` XML profile —
      today nothing connects them, so a material's real required print temp is unreachable
      from pricing code at all). Full schema + rationale: `docs/SLICER-PRICING-
      ARCHITECTURE.md` §2.
- [ ] C1.2 `app/services/machine_fit.py`: 6-permutation bbox fit vs usable bed; sorted fits by costPerHour
      **Scope addition proposed**: also filter by material compatibility —
      `material.print_temperature_c <= printer.maxNozzleTempC` (+ `heatedChamber` check where
      the material profile calls for one) — confirmed with PM as auto-derived, not an explicit
      admin-curated join table. Reuses the exact same permutation-fit algorithm already proven
      in `apps/dfm/checks/build_volume.py` (written for a different purpose — validating a
      caller-supplied bed size — same underlying geometry problem as selecting one here).
- [ ] C1.3 Split plan: best-permutation ceil-division per axis → segments, seams, reference printer
- [ ] C1.4 TESTS: pure-function suite — permutations, margins, exact-fit edge, degenerate bbox, multi-axis split counts

### C2. Wire DfmRule actions + charges into quoting — `BE + FE` · 3 days · needs C1
- [ ] C2.1 `app/services/dfm_policy.py`: measurements → configured action (pass/warn/surcharge/consult/block); `*` family fallback
- [ ] C2.2 `/pricing/calculate` response += `dfmVerdict`, `fitReport`, `charges[]`; charges enter cost before margin
- [ ] C2.3 `support_burn` rule evaluated post-slice (supportVol/partVol vs threshold)
- [ ] C2.4 FE: verdict banners; split-plan notice ("printed in N sections — joining ₹X"); `consult` → project `needs_help`
- [ ] C2.5 VERIFY live: flip oversize rule consult→surcharge in admin → behavior changes with no deploy
- [ ] C2.6 TESTS: rule→action matrix; charge math per chargeType (flat/per_seam); pricing suite extended

---

## WORKSTREAM D — Calibration + multi-process hardening

### D1. Actuals capture + quoted-vs-actual report — `BE + FE` · 3–4 days
- [ ] D1.1 Prisma `OrderItem` += actualMachineMinutes, actualMaterialGrams, actualLaborMinutes, actualsRecordedAt/By (additive)
- [ ] D1.2 `POST /api/internal/orders/:id/actuals` (internal role)
- [ ] D1.3 Internal order-detail mini-form, visible from status `quality_check`
- [ ] D1.4 `GET /api/admin/calibration/report?from&to` → per process/material: mean & P90 error, quoted vs actual
- [ ] D1.5 Admin Calibration tab: report table + deep links to the parameter rows
- [ ] D1.6 TESTS: report math on fixtures → exact percentages; role guards

### D2. Tune process parameters with real shop numbers — `AM + finance` · first pass 2–3 days
- [ ] D2.1 Fill a source sheet per parameter: resin/powder ₹/g from invoices; machine ₹/hr from utilization + depreciation; SLA/SLS recoat s/layer measured; VC mold costs from casting bench
- [ ] D2.2 Enter values via Admin → Pricing Engine (validation ranges will catch typos)
- [ ] D2.3 Back-test: 2–3 known past jobs per process re-quoted → within ±20% of what was actually charged; record deltas
- [ ] D2.4 Set `Process.multiplier` per process only AFTER parameters are honest (it's the last-resort knob)

### D3. Per-process DFM rules — `AM` · 4–5 days
- [ ] D3.1 SLA/DLP: min-wall threshold per DfmRule row; suction-cup / trapped-volume detection (layer sweep over Z)
- [ ] D3.2 SLS/MJF: powder-escape-hole check for hollow parts; min clearance between features
- [ ] D3.3 PolyJet: min feature size
- [ ] D3.4 Thresholds read from `DfmRule` (processFamily-keyed — table ready)
- [ ] D3.5 TESTS: synthetic failure meshes (hollow cube w/o escape hole, 0.1 mm wall, bowl suction cup) → correct flags; existing 20 dfm tests stay green

---

## WORKSTREAM E — Hygiene, CI, deployment *(parallel, start now)*

### E1. Reconcile `pricing_configurations` vs `EngineSetting` — `BE (backend-branch author) + PM` · 1 day · ⚠ before `backend` branch merges
- [ ] E1.1 30-min decision: canonical config store (recommendation: `EngineSetting` — validated, cached, admin UI live)
- [ ] E1.2 Migrate any newer values from `pricing_configurations` row; drop or repurpose the table
- [ ] E1.3 Rebase/align the `backend` branch on the decision

### E2. CI pipeline — `OPS` · 1–2 days · *(mostly done 2026-07-15: claude-pr-review.yml + @claude workflows + local pr-reviewer agent landed; unittest-on-PR now covered via the deploy-*.yml workflows below; tsc/build CI still open)*
- [x] E2.1 (2026-07-15, Claude) GitHub Actions on PR: backend unittest (`deploy-backend.yml`,
      pre-existing), slicer unittest (`deploy-slicer.yml`, new — `test_geometry.py`), dfm unittest
      (`deploy-dfm.yml`, new — `test_dfm.py`, 20/20 passing). All three trigger on `pull_request` to
      main with a path filter, deploy job only runs on push to main after tests pass.
- [ ] E2.2 Frontend: `npx tsc -b` (NOT --noEmit: vacuous with this tsconfig) + `npm run build`
- [ ] E2.3 `prisma validate` on schema changes
- [ ] E2.4 Branch protection: merge blocked on red (would have caught the ₹50.42 mock and the missing `materials.py`)

### E3. Staging deploy + secret hygiene — `OPS` · 1 day
- [x] E3.0 (2026-07-15, Claude) Fresh start — nothing had actually deployed successfully yet.
      Found and fixed the real reason: `apps/backend/Dockerfile` assumed repo-root build context
      (`COPY apps/backend/pyproject.toml ...`) while `docker-compose.yml` and `deploy-backend.yml`'s
      `--root-directory apps/backend` both actually build with `apps/backend`-scoped context —
      confirmed locally with `docker build -f apps/backend/Dockerfile ./apps/backend`, which failed
      with exactly that COPY error. Rewrote the Dockerfile for `apps/backend`-scoped context and
      deleted the stale, contradictory root-level `railway.json`. Also added `apps/dfm/Dockerfile`
      (didn't exist — dfm couldn't be containerized at all), `apps/dfm/railway.json`,
      `apps/slicer-service/railway.json`, fixed slicer-service's dockerfile to bind `${PORT:-8002}`
      instead of a hardcoded 8002, and added `deploy-slicer.yml`/`deploy-dfm.yml` CI workflows
      mirroring `deploy-backend.yml`. Verified: `docker build` succeeds for all three services now
      (`backend`, `slicer-service`, `dfm`); booted the `dfm` image and confirmed `GET /health` → 200.
      All three use the same convention — Root Directory = `apps/<service>` in the Railway dashboard,
      one `railway.json` per service, Dockerfile paths relative to it.
      (2026-07-16) Added `frontend` too, not containerized before: multi-stage
      `apps/frontend/Dockerfile` (Node build → nginx serve static `dist/`), `nginx.conf` with SPA
      fallback for React Router, `.dockerignore`, `railway.json`, `.env.example` (didn't exist —
      documents the 4 `VITE_*` vars), and `deploy-frontend.yml` (typecheck via `tsc -b`, not the
      vacuous `--noEmit`). Found a real gotcha: the frontend calls slicer-service/dfm *directly* from
      the browser (`src/lib/api.ts`), not proxied through backend, so `VITE_SLICER_API`/`VITE_DFM_API`
      must be **public** Railway domains, not private-networking ones, and — since Vite bakes
      `VITE_*` at build time — they have to be known before frontend's first build. Verified locally:
      `docker build` succeeds for all four services now; booted `dfm` (`GET /health` → 200) and
      `frontend` (root → 200, deep client route `/internal/quotes` → 200 via SPA fallback, confirmed
      build-arg URLs are actually baked into the served JS). Deploy order + the backend↔frontend CORS
      bootstrapping step are written up in `docs/RAILWAY-DEPLOY.md` §2. Still open: actually creating
      the Railway services and deploying — needs a human with dashboard access.
- [ ] E3.1 Railway env: fresh `JWT_SECRET_KEY`, `CORS_ALLOWED_ORIGINS`=frontend URL, `SLICER_SERVICE_URL`, `DFM_SERVICE_URL`
- [ ] E3.2 Deploy branch; run `seed_config.py` once against prod DB (idempotent)
- [ ] E3.3 Run `scripts/smoke.py` against staging
- [ ] E3.4 **Rotate the Supabase service_role key** (it transited a chat); update Railway + all local `.env`s
- [ ] E3.5 Confirm slicer image includes `materials.py` (fixed in dockerfile — verify built image)

### E4. Frontend test foundation — `FE` · 2–3 days
- [ ] E4.1 Vitest + React Testing Library setup; `npm test` script
- [ ] E4.2 Tests: `calculateRealPricing` adapter (mocked `calculatePrice`); `addToCart` skips unpriced items; InlinePartCard Calculate calls real endpoints (regression for the mock bug)
- [ ] E4.3 Add `npm test` to CI (E2)
- [ ] E4.4 Target: ≥10 meaningful tests on the money path

### E6. `apps/slicer-service` repo hygiene — `OPS` · <1 day · found 2026-07-28, Claude
- [ ] E6.1 Delete stray tracked files: `env_files.txt`/`usr_files.txt` (1.8MB each, a raw
      `find /` dump of the container filesystem from CuraEngine patchelf debugging, referenced
      nowhere), `requirements.txt` (0 bytes, dead — `uv sync` via `pyproject.toml`/`uv.lock` is
      the real dependency source), `tiny.stl` (unreferenced by any test), `.gitkeep` (contains
      stale placeholder text from before this service was actually built)
- [ ] E6.2 Delete the 7 loose `profiles/quality/*.inst.cfg` files sitting directly in
      `quality/` (not inside any machine-family subdirectory) — `slicer.py::
      _quality_profile_path()` always requires a subdirectory by construction, so these are
      unreachable by any code path today or in anything currently planned, not just "not yet
      wired up"
- [ ] E6.3 (informational, no action) Reachability audit against every real caller
      (`upload.py`, `InlinePartCard.tsx`, `CustomerHomePage.tsx`, `InternalQuoteBuilder.tsx`):
      today only 1 of 10 vendored printer defs (`julia_basic`), 1 of 13 extruders, 0 of 42
      materials, and 7 quality files are actually reachable — none of that is waste, it's
      exactly what B0.5/B4/C1 above make reachable, just worth knowing the current baseline.
      Full detail: `docs/SLICER-PRICING-ARCHITECTURE.md` §7.

### E5. DFM-failure UX decision — `PM + FE` · ½ day meeting + 1 day build
- [ ] E5.1 Decide: on `dfmError`/`analysisError`/low printability → block Calculate? banner? auto-`needs_help`?
- [ ] E5.2 Record decision in `docs/PRICING-ENGINE-V2-PROPOSAL.md` §B10
- [ ] E5.3 Implement (fields already reach the FE); add to smoke checklist

---

## WORKSTREAM F — DFM Checker (new, standalone public product)

Full plan: `C:\Users\ADMIN\.claude\plans\squishy-conjuring-thimble.md`. Isolated from
`apps/dfm` deliberately — see the plan's "isolation trade-off" note. `apps/dfm` is
untouched and keeps driving all live pricing/`DfmRule` actions; this is a new,
separate, public-facing product plus (later) an optional richer report inside the
existing quote flow.

### F1. `apps/dfm-v2` backend — checks + report + service scaffold — `AM/BE`
- [x] F1.1 (2026-07-17, Claude) Scaffolded `apps/dfm-v2` (pyproject.toml, uv.lock,
      Dockerfile, railway.json, `.dockerignore`) following the same per-service
      pattern as every other service this repo got tonight.
- [x] F1.2 (2026-07-17, Claude) Ported mesh integrity (M1 watertight, M2 non-manifold/
      inverted normals, M4 degenerate faces), wall thickness (W1, ray-cast), and
      overhang (O1, face-normal-vs-Z) — same proven algorithms as `apps/dfm/dfm_logic.py`,
      reimplemented (not imported) to keep the two services genuinely independently
      deployable. Added M8 (format validation) — new, `checks/mesh_integrity.py` now
      owns the initial STL parse so a garbage upload fails fast with a clear message.
- [x] F1.3 (2026-07-17, Claude) Ported the auto-orient engine (`checks/orientation.py`)
      — geometry-only candidate search (largest-face alignment + 45° grid fallback),
      same weighted composite scoring as `apps/dfm`. Deliberately drops `apps/dfm`'s
      optional slicer-verified scoring pass — would require calling slicer-service,
      which breaks isolation and has no place in a public anonymous-upload endpoint.
- [x] F1.4 (2026-07-17, Claude) Built the two genuinely new checks:
      **cavity/trapped-volume** (`checks/cavity.py` — `mesh.split(only_watertight=False)`
      connected-component decomposition + bounding-box/convex-hull containment between
      component pairs; found live that trimesh's `split()` needs a graph backend —
      added `scipy` as a dependency, not networkx, keeping it a math library not
      infrastructure) and **build-volume-fit** (`checks/build_volume.py` — tries all 6
      axis permutations of the part's bounding box against a supplied bed size).
- [x] F1.5 (2026-07-17, Claude) `scoring.py` — composite 0-100 score (rescaled from
      `apps/dfm`'s 0.0-1.0), Pass/Warn/Fail verdict per check, recommendation text.
      `main.py` wires it all into `POST /analyze` (full report) plus individual
      per-check endpoints mirroring `apps/dfm`'s pattern. Public-endpoint abuse
      guard: 50MB upload cap enforced during the chunked read, before anything
      touches trimesh.
- [x] F1.6 (2026-07-17, Claude) `test_dfm_v2.py` — 15 tests, synthetic trimesh
      fixtures per check (including a genuine nested-sphere cavity fixture and an
      oversized-part-fits-only-after-axis-swap build-volume fixture). All green.
      Verified live end-to-end twice: natively (`uv run uvicorn`) and via a real
      `docker build` + boot + `/analyze` call against the actual container — not
      just "the tests pass."
- [ ] F1.7 Rate limiting for the public endpoint (file-size cap is done; per-IP
      request rate limiting is not — needed before this is publicly linked anywhere)

### F2. Public `/dfm-check` frontend route — `FE`
- [ ] F2.1 New top-level route in `App.tsx`, outside the authenticated customer/
      internal/admin route groups
- [ ] F2.2 Reuse the existing upload flow + `ModelViewer.tsx` 3D viewer
- [ ] F2.3 Results panel: score + Pass/Warn/Fail per check + recommendations
- [ ] F2.4 `VITE_DFM_V2_API` env var, `.env.example` update
- [ ] F2.5 (stretch, fast-follow) Highlight flagged faces on the 3D model —
      needs `apps/dfm-v2` to return face-index lists per issue first

### F3. Per-material DFM thresholds — `BE`
- [x] F3.1 `prisma/schema.prisma`: additive `materialId String? @db.Uuid` on `DfmRule`
- [x] F3.2 `app/services/dfm_policy.py`: resolution precedence material →
      process-family → global `"*"`, mirroring `pricing_engine.py`'s existing
      override-cascade pattern
- [x] F3.3 `AdminEngine.tsx` DFM Rules table: optional material column/filter
- [ ] F3.4 Seed reasonable engineering defaults per material — deliberately still
      open, needs real shop calibration input, not fabricated values

### F4. Quote-flow integration — `FE + BE` · needs F1-F3
- [x] F4.1 `InlinePartCard.tsx`: visible, optional "Full DFM Report" button —
      does NOT gate pricing/`DfmRule` actions
- [ ] F4.2 Promote specific DFM engine checks into the live `DfmRule` pipeline —
      deliberately deferred until its verdicts have been compared against enough
      real orders to trust (not part of the initial build)

### F5. Consolidation — promote to the one live DFM engine, retire the old service — `BE + FE`
- [x] F5.1 Shadow-mode evidence reviewed: 15 real comparisons, 11 clean
      agreements, remaining 4 explained by since-fixed bugs (a threshold
      mismatch, and the old service erroring pre-fix) — not genuine verdict
      conflicts. Full line-by-line logic audit confirmed the new engine is a
      faithful superset of the old one's checks.
- [x] F5.2 `app/services/dfm_adapter.py` (+ `dfm_engine.py`): reshapes the new
      engine's response into the legacy shape (`manifold`/`thin_wall`/
      `printability_score` 0.0-1.0) so `upload.py` and the frontend need zero
      contract changes.
- [x] F5.3 Found and fixed a real gap the initial consolidation missed:
      `CustomerHomePage.tsx`'s client-side `analyzeDFM()` call was hitting the
      old service directly from the browser (bypassing the backend adapter
      entirely) — the actual customer-visible "DFM Analysis" panel was
      unaffected by the first consolidation pass.
- [x] F5.4 Discovered fixing F5.3 the naive way (pointing the browser straight
      at the new engine) put real customer traffic behind its public
      anonymous-abuse rate limit (10 req/60s) — a limit the old service never
      had. Fixed by adding `POST /api/dfm/analyze` on `apps/backend` (reuses
      the existing internal-key exemption) and routing `analyzeDFM()` through
      it instead of calling the engine directly from the browser.
- [x] F5.5 Renamed `apps/dfm-v2` → `apps/dfm` (git mv, preserving history),
      deleted the old `apps/dfm` entirely (no longer kept for rollback —
      the consolidation is proven live end-to-end), renamed
      `DFM_V2_SERVICE_URL`/`DFM_V2_INTERNAL_KEY` → `DFM_SERVICE_URL`/
      `DFM_INTERNAL_KEY` and `/dfm-v2-api` → `/dfm-api` throughout, retargeted
      `deploy-dfm-v2.yml` → `deploy-dfm.yml` at the Railway service literally
      named `dfm` (the old service's deploy slot).

---

## Suggested schedule

| Week | Tasks |
|---|---|
| 1 | A1 (pair) · A2 · A3 · E1 (talk) · E2 |
| 2 | B1 · B2 · C1 · E3 · E5 |
| 3 | B3 · C2 · D1 · E4 · start B4 + D2 (measurement-bound, run alongside) |
| 4 | D3 · finish B4/D2 · buffer + staging hardening |

## Dependency map

```
A1 ──► B1 ──► B3          C1 ──► C2
A1 ──► everything FE-visible
E1 ──► backend-branch merge      E2 ──► protects all merges
D2 requires admin Engine page (done) · D1 independent
```
