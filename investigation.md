# Slicer-Service Investigation Report

**Date:** 2026-08-05  
**Service:** `apps/slicer-service/`  
**CuraEngine Binary:** Cura_SteamEngine **v5.5.0** (`setting_version = 22`)  
**Status:** Root causes identified — **two blocking issues**, one architectural concern.

---

## Summary

The slicer-service crashes on every slice request. CuraEngine exits with a fatal error:

```
[error] Trying to retrieve setting with no value given: roofing_layer_count
```

This is preceded by ~150 warnings like:

```
[warning] JSON setting 'speed_print' has no [default_]value!
[warning] JSON setting 'wall_thickness' has no [default_]value!
[warning] JSON setting 'retraction_amount' has no [default_]value!
```

Investigation uncovered **two independent root causes** and **one architectural risk**. Both root causes must be fixed for slicing to work. Each is explained below.

---

## Issue 1: Missing Search Path — `base_fracktal_printer.def.json` Not Discoverable

### What happens

CuraEngine resolves definition file inheritance at runtime using the `CURA_ENGINE_SEARCH_PATH` environment variable. Every directory containing a `.def.json` file referenced in an `"inherits"` chain must be listed in this path.

The inheritance chain for all printers looks like:

```
julia_200.def.json          (12 overrides)
  └─ inherits: base_fracktal_printer
       base_fracktal_printer.def.json   (191 overrides)
         └─ inherits: fdmprinter
              fdmprinter.def.json       (~623-698 settings, the universal base)
```

For IDEX/Dual printers the chain is longer:

```
twin_dragon_300.def.json
  └─ inherits: base_fracktal_idex_printer
       └─ inherits: base_fracktal_dual_printer
            └─ inherits: base_fracktal_printer
                 └─ inherits: fdmprinter
```

### What is wrong

The current `Dockerfile` sets:

```dockerfile
ENV CURA_ENGINE_SEARCH_PATH="/app/resources/profiles/Extruders:/app/resources/process/FDM:/app/resources/profiles/Julia/Definition:..."
```

This is **missing** `/app/resources/base-configs/Definitions/` — the directory that contains:

| File | Role |
|:-----|:-----|
| `base_fracktal_printer.def.json` | Base definition for all single-extruder printers (191 overrides) |
| `base_fracktal_dual_printer.def.json` | Base for dual-gantry printers (40 overrides) |
| `base_fracktal_idex_printer.def.json` | Base for IDEX printers (20 overrides) |
| `base_penrose_pellet.def.json` | Penrose pellet printer base |

### The error this causes

```
[error] Couldn't find definition file with ID: base_fracktal_printer
[error] Inherited JSON file: base_fracktal_printer not found.
[error] Failed to load JSON file: /app/resources/profiles/Julia/Definition/julia_200.def.json
```

When CuraEngine can't find the parent definition, it loads `julia_200.def.json` in isolation. That file only has 12 machine-dimension overrides. The ~191 process settings from `base_fracktal_printer.def.json` and the ~623 base defaults from `fdmprinter.def.json` are never loaded.

Result: CuraEngine has no value for `roofing_layer_count`, `speed_print`, `wall_thickness`, `retraction_amount`, etc. → crash.

### Fix

Add `/app/resources/base-configs/Definitions` to `CURA_ENGINE_SEARCH_PATH` in the Dockerfile.

---

## Issue 2: `fdmprinter.def.json` Version Mismatch (setting_version 24 vs Engine v5.5 expecting 22)

### What happens

The `resources/process/FDM/` directory contains a **custom `fdmprinter.def.json`** with `setting_version = 24` (from Cura 5.8+). But the CuraEngine binary bundled in `bin/` is **v5.5.0**, which ships with `setting_version = 22`.

### Why this matters

| | `fdmprinter.def.json` v24 (in `resources/process/FDM/`) | `fdmprinter.def.json` v22 (bundled with CuraEngine 5.5) |
|:--|:--|:--|
| Total settings | ~698 | ~623 |
| Settings **added** in v24 that v22 engine doesn't know | 78 settings (e.g. `gradual_flow_enabled`, `max_flow_acceleration`, `brim_location`, `machine_max_print_speed`, etc.) | — |
| Settings **removed** from v24 that the v22 engine still expects | — | 3 settings: `brim_outside_only`, `machine_nozzle_head_distance`, `support_interface_skip_height` |

When the v22 engine loads the v24 definition file:
- It ignores the 78 new settings it doesn't understand (harmless but wasteful).
- It **crashes** when it tries to evaluate `brim_outside_only` — a setting that exists in the v22 engine's internal code but is **missing** from the v24 definition file.

### The error this causes

Even after fixing the search path (Issue 1), CuraEngine still crashes during the "export" phase:

```
[error] Trying to retrieve setting with no value given: brim_outside_only
```

or

```
[error] Unknown exception.
```

### Confirmed by testing

| Test Configuration | Result |
|:--|:--|
| Search path with `resources/process/FDM/` (v24 fdmprinter) | Exit code -11 or 1, crashes on `brim_outside_only` or `roofing_layer_count` |
| Search path with `bin/squashfs-root/share/cura/resources/definitions/` (v22 fdmprinter) | Same `roofing_layer_count` error — because v22 `fdmprinter.def.json` sets `roofing_layer_count` `default_value = 0` but CuraEngine needs it on the **extruder scope**, not just global |
| Manually passing `-e0 -s roofing_layer_count=1` + 15 other critical settings on extruder scope | **Exit code 0 — slicing succeeds**, gcode generated |

### Fix options

**Option A — Downgrade the definition file:** Replace `resources/process/FDM/fdmprinter.def.json` with the v22 version from `bin/squashfs-root/share/cura/resources/definitions/fdmprinter.def.json`. This guarantees compatibility with the v5.5 engine. Also copy `fdmextruder.def.json` from the same source.

**Option B — Upgrade the engine:** Replace the CuraEngine binary with v5.8+ that matches `setting_version = 24`. This preserves the newer features (gradual flow, etc.) but requires rebuilding and testing the entire binary+libs bundle.

**Option C (risky) — Hybrid:** Keep the v24 file but manually add back the 3 missing settings (`brim_outside_only`, `machine_nozzle_head_distance`, `support_interface_skip_height`) with their v22 defaults. Fragile — any other hidden incompatibility will cause crashes.

---

## Issue 3: Extruder-Scoped Settings Not Passed (Architectural Gap)

### What happens

CuraEngine treats certain settings as **extruder-scoped** — they must be passed using `-e0 -s key=value` syntax, not just `-s key=value`. The `cura_command.py` module currently passes only **3 settings** on the extruder scope:

```
-e0 -s machine_nozzle_size=0.4
-e0 -s line_width=0.4
-e0 -s material_print_temperature=205.0
```

Settings like `roofing_layer_count`, `roofing_monotonic`, `skin_monotonic`, `cool_min_temperature`, `retraction_amount`, `speed_print`, `material_flow`, `wall_thickness`, etc. are all extruder-scoped in Cura's data model. When CuraEngine loads the definition file through `inherits`, it normally resolves these automatically. But if the engine can't load the parent definitions (Issue 1) or the definition versions are mismatched (Issue 2), these settings have no value.

### Why it matters even after fixing Issues 1 and 2

Even with correct search paths and matching versions, the `base_fracktal_printer.def.json` uses **Cura expression formulas** — not fixed values — for most settings:

```json
"speed_topbottom": { "value": "min(round(speed_print * 0.8, 0),100)" },
"retraction_amount": { "value": "machine_heat_zone_length * 0.1" },
"cool_min_speed": { "value": "round(speed_wall_0 * 3 / 4) if cool_lift_head else round(speed_wall_0 / 5)" }
```

CuraEngine's internal expression engine evaluates these. The Python code in `cura_command.py` **does not** — it never reads or parses `base_fracktal_printer.def.json` at all.

This means:
- `cura_command.py` cannot independently verify what values CuraEngine will use.
- If any formula references a setting that is itself missing, the engine crashes silently.
- The Python layer has no way to override formula-computed values except by hardcoding them.

### Current workaround that works

Manually passing ~16 critical settings on both global and extruder scope produces a successful slice:

```
-s roofing_layer_count=1 -s speed_print=60 -s wall_thickness=1.2 ...
-e0 -s roofing_layer_count=1 -e0 -s speed_print=60 -e0 -s wall_thickness=1.2 ...
```

This was confirmed to produce valid gcode (exit code 0, 61 KB gcode output) for both single-extruder (Julia 200) and IDEX (Twin Dragon 300) printers.

---

## How CuraEngine Definition Resolution Actually Works

For reference, here is how CuraEngine resolves settings when everything is configured correctly:

```
1. Engine receives:  -j julia_200.def.json
2. Opens julia_200.def.json, sees "inherits": "base_fracktal_printer"
3. Searches CURA_ENGINE_SEARCH_PATH for base_fracktal_printer.def.json
4. Opens it, sees "inherits": "fdmprinter"
5. Searches CURA_ENGINE_SEARCH_PATH for fdmprinter.def.json
6. Loads fdmprinter.def.json (~623 settings with default_value)
7. Applies base_fracktal_printer.def.json overrides (191 settings)
8. Applies julia_200.def.json overrides (12 settings)
9. Applies any -s flags from the command line (highest priority)
```

The Python code does NOT need to walk this chain — CuraEngine does it internally. But the Python code DOES need to ensure `CURA_ENGINE_SEARCH_PATH` contains every directory where a file in the chain lives.

---

## File Inventory

### Inheritance Chain (Definition Files)

| File | Location | Inherits | Overrides | Role |
|:-----|:---------|:---------|:----------|:-----|
| `fdmprinter.def.json` | `resources/process/FDM/` | _(root)_ | ~698 settings (v24) | Universal FDM base — **version mismatch with engine** |
| `fdmprinter.def.json` | `bin/squashfs-root/.../definitions/` | _(root)_ | ~623 settings (v22) | Bundled with CuraEngine 5.5 — **correct version** |
| `base_fracktal_printer.def.json` | `resources/base-configs/Definitions/` | `fdmprinter` | 191 | Fracktal single-extruder base |
| `base_fracktal_dual_printer.def.json` | `resources/base-configs/Definitions/` | `base_fracktal_printer` | 40 | Fracktal dual-gantry base |
| `base_fracktal_idex_printer.def.json` | `resources/base-configs/Definitions/` | `base_fracktal_dual_printer` | 20 | Fracktal IDEX base |
| `julia_200.def.json` | `resources/profiles/Julia/Definition/` | `base_fracktal_printer` | 12 | Concrete printer |

### Extruder Definitions

| File | Inherits | Used By |
|:-----|:---------|:--------|
| `base_fracktal_extruder_0.def.json` | `fdmextruder` | All single-extruder printers |
| `base_fracktal_idex_extruder_0.def.json` | `fdmextruder` | IDEX printers (extruder 0) |
| `base_fracktal_idex_extruder_1.def.json` | `fdmextruder` | IDEX printers (extruder 1) |
| `base_fracktal_dual_extruder_0.def.json` | `fdmextruder` | Dual printers (extruder 0) |
| `base_fracktal_dual_extruder_1.def.json` | `fdmextruder` | Dual printers (extruder 1) |

---

## Recommended Fix Priority

| Priority | Issue | Effort | Impact |
|:---------|:------|:-------|:-------|
| **P0** | Add `/app/resources/base-configs/Definitions` to `CURA_ENGINE_SEARCH_PATH` | 1 line in Dockerfile | Fixes "file not found" crash |
| **P0** | Resolve `fdmprinter.def.json` version mismatch (v24 file vs v22 engine) | Either swap the file or upgrade the binary | Fixes `brim_outside_only` crash and ~78 unknown-setting warnings |
| **P1** | Pass critical settings on extruder scope (`-e0 -s`) in `cura_command.py` | Medium — requires deciding which settings need explicit extruder scope | Prevents `roofing_layer_count` crashes when engine can't resolve formulas |

---

## Reproduction Steps

```bash
# From repo root, run a test slice locally:
CURA_ENGINE_SEARCH_PATH="apps/slicer-service/resources/base-configs/Definitions:apps/slicer-service/resources/process/FDM:apps/slicer-service/resources/profiles/Extruders:apps/slicer-service/resources/profiles/Julia/Definition" \
apps/slicer-service/bin/CuraEngine slice -v -p \
  -j apps/slicer-service/resources/profiles/Julia/Definition/julia_200.def.json \
  -s layer_height=0.2 -s layer_height_0=0.3 -s material_bed_temperature=60.0 \
  -e0 -j apps/slicer-service/resources/profiles/Extruders/base_fracktal_extruder_0.def.json \
  -e0 -s machine_nozzle_size=0.4 -e0 -s line_width=0.4 -e0 -s material_print_temperature=205.0 \
  -s infill_sparse_density=20.0 -s infill_pattern=grid -s infill_line_distance=4.0 \
  -l apps/slicer-service/test_box.stl -o /tmp/test_out.gcode
```

**Expected result:** Crashes with `roofing_layer_count` error (Issue 2 — v24 fdmprinter vs v22 engine).

**Working workaround** (manually passing extruder-scoped settings):

```bash
CURA_ENGINE_SEARCH_PATH="apps/slicer-service/resources/base-configs/Definitions:apps/slicer-service/resources/process/FDM:apps/slicer-service/resources/profiles/Extruders:apps/slicer-service/resources/profiles/Julia/Definition" \
apps/slicer-service/bin/CuraEngine slice -p \
  -j apps/slicer-service/resources/profiles/Julia/Definition/julia_200.def.json \
  -s layer_height=0.2 -s layer_height_0=0.3 -s material_bed_temperature=60.0 \
  -s roofing_layer_count=1 -s roofing_monotonic=True -s skin_monotonic=True \
  -s cool_min_temperature=190.0 -s retraction_amount=1.2 -s retraction_speed=60 \
  -s speed_print=60 -s speed_wall=45 -s speed_topbottom=48 -s speed_travel=80 \
  -s speed_layer_0=24 -s material_flow=95 -s material_flow_layer_0=100 \
  -s wall_thickness=1.2 -s top_thickness=0.8 -s bottom_thickness=0.8 \
  -e0 -j apps/slicer-service/resources/profiles/Extruders/base_fracktal_extruder_0.def.json \
  -e0 -s machine_nozzle_size=0.4 -e0 -s line_width=0.4 -e0 -s material_print_temperature=205.0 \
  -e0 -s roofing_layer_count=1 -e0 -s roofing_monotonic=True -e0 -s skin_monotonic=True \
  -e0 -s cool_min_temperature=190.0 -e0 -s retraction_amount=1.2 -e0 -s retraction_speed=60 \
  -e0 -s speed_print=60 -e0 -s speed_wall=45 -e0 -s speed_topbottom=48 \
  -e0 -s speed_travel=80 -e0 -s speed_layer_0=24 -e0 -s material_flow=95 \
  -e0 -s material_flow_layer_0=100 -e0 -s wall_thickness=1.2 \
  -e0 -s top_thickness=0.8 -e0 -s bottom_thickness=0.8 \
  -s infill_sparse_density=20.0 -s infill_pattern=grid -s infill_line_distance=4.0 \
  -l apps/slicer-service/test_box.stl -o /tmp/test_out.gcode
```

**Result:** Exit code 0, valid gcode generated (61 KB).


Tomorrow --> Fixing plan 
4. The Crash Mechanism in C++
When CuraEngine parsed julia_200.def.json, it attempted to load "inherits": "base_fracktal_printer".
Because /app/resources/base-configs/Definitions was not in CURA_ENGINE_SEARCH_PATH, CuraEngine could not find base_fracktal_printer.def.json.
CuraEngine left the parent setting container uninstantiated.
When the slicing engine proceeded to evaluate required printer settings (e.g. machine_center_is_zero, gcode_flavor, mesh bounds), it called methods on an uninitialized/null parent structure.
This resulted in an unhandled C++ ABI violation: pure virtual method called and heap corruption malloc(): unsorted double linked list corrupted.