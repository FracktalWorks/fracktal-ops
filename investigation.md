# Pull Request: Slicer Service Refactor — Full Machine Matrix, Definition Inheritance Flattening, Auto-Selector Engine & Runtime Stability

## 1. Overview & Related Tasks (`reeban-Task.md`)

This Pull Request addresses and resolves the core backlog tasks assigned under **`reeban-Task.md`** (aligned with `docs/TEAM-TASKS.md`):

### 📌 §B0.5 / §B0.6 — Reconcile Vendored Data against Fracktory-5
* **Complete Printer Matrix Integration:** Restructured machine definitions and extruders across all 5 printer families (**Julia**, **Dragon**, **Twin Dragon**, **Volterra**, and **Snowflake**), adding native support for **18 distinct printer models**:
  * **Julia:** `julia_200`, `julia_250`, `julia_advanced`, `julia_extended`, `julia_intermediate`, `julia_plus`, `julia_pro_single`, `julia_pro_dual`
  * **Dragon:** `dragon_400`, `dragon_500`, `dragon_700`
  * **Twin Dragon:** `twin_dragon_300`, `twin_dragon_400`, `twin_dragon_600`, `twin_dragon_600x300`
  * **Volterra:** `volterra_300_alf`, `volterra_dual`
  * **Snowflake:** `snowflake`
* **Family Default Fallbacks:** Input `printerId` values that specify only the family name (e.g. `Julia`, `Dragon`, `Twin Dragon`, `Volterra`, `Snowflake`) automatically resolve to their canonical default definitions and variant configurations.
* **Input Normalization & Whitelisting:** Enforced strict input sanitization and normalized alias matching (e.g., `"julia pro"` → `"julia_pro_single"`, `"volterra dual"` → `"volterra_dual"`).

### 📌 §B4 — Real Per-Variant Quality Profiles
* **Canonical 3-Tier Quality Resolution:** Implemented standardized quality mappings (`Normal`, `High`, `Ultra`) bound to dynamic layer heights and verified `.inst.cfg` quality profile trees under `resources/quality/base_fracktal_printer/`.

### 📌 §E — Slicer Service Audit Gap (Per-Material / Per-Nozzle Quality Profiles)
* **Full Profile Resolution Engine:** Built `material_quality.py`, `nozzle_selector.py`, and `cura_command.py` to resolve previously unread per-material/per-nozzle `.inst.cfg` profiles, eliminating the fallback to generic uncalibrated speeds and temperatures.

---

## 2. Entire Workflow of the Slicer-Service

The end-to-end processing pipeline in `apps/slicer-service/` operates through the following sequence:

```text
[Client POST /analyze]
       │
       ▼
1. Geometry Ingestion & Mesh Analysis (main.py -> analyze_geometry)
   - Inspects STL via trimesh: bounding box (X, Y, Z), volume (cm³), surface area, watertight manifold status.
       │
       ▼
2. Machine & Extruder Architecture Resolution (profiles.py & extruders.py)
   - Resolves printerId against the 18-model registry.
   - Classifies kinematics & extruder architecture:
     • Base (Single Extruder)
     • IDEX (Independent Dual Extruders)
     • Dual (Shared Gantry Dual Extruders)
   - Binds correct extruder train definitions (e.g., base_fracktal_idex_extruder_0 / _1).
       │
       ▼
3. Nozzle Physics & Layer Height Auto-Selection (nozzle_selector.py)
   - Selects optimal nozzle size (0.4mm default or caller-specified).
   - Enforces physical melt-zone constraints (0.25 * d <= layer_height <= 0.75 * d).
   - Maps quality tiers (Ultra / High / Normal) to calibrated layer heights and initial layer heights.
       │
       ▼
4. Material Physics & Quality Profile Discovery (material_quality.py)
   - Resolves filament physical properties (density in g/cm³, print/bed temperatures).
   - Reads matching .inst.cfg profile: base_fracktal_printer_model_{nozzle}_{material}_{quality}.inst.cfg
   - Extracts speeds, fan cooling thresholds, and retraction parameters.
       │
       ▼
5. Inheritance Tree Pre-Resolution & Flattening (def_json_resolver.py)
   - Python traverses the .def.json inheritance graph (fdmprinter -> base_fracktal_printer -> printer model).
   - Injects parent default values and merges overrides into standalone temporary .def.json files in /tmp.
       │
       ▼
6. Scoped CLI Command Assembly & Execution (cura_command.py -> slicer.py)
   - Compiles strict global-first CuraEngine CLI argument tokens.
   - Executes /app/bin/CuraEngine slice -v -p -j <flat_printer.def.json> ... -l <stl> -o <gcode>.
       │
       ▼
7. Log Parsing, Metric Extraction & Cleanup (main.py -> parse_print_statistics)
   - Parses print time (seconds), extruded filament length (mm), and exact filament mass (grams).
   - Removes temporary files and returns structured JSON payload to the quoting/pricing engine.
```

---

## 3. Problem Encountered & Solution Provided

### The Problem
* **Headless Inheritance Crash:** When running headless in a Docker container without the full Cura desktop UI in-memory registry, CuraEngine's internal C++ loader fails to resolve inherited parameters across deeply nested `.def.json` inheritance chains (e.g., `roofing_layer_count`, machine speeds, acceleration limits). This triggered fatal engine crashes:
  ```text
  [error] Trying to retrieve setting with no value given: 'roofing_layer_count'
  ```
* **Search Path Gaps:** Containerized search paths in the CLI omitted intermediate base configuration directories (`/app/resources/base-configs/Definitions`), breaking the `inherits` link for all printers across the service.

### The Solution
* **Python Inheritance Resolver (`def_json_resolver.py`):** Before calling the engine subprocess, Python recursively parses the `.def.json` inheritance tree starting from base definitions (`fdmprinter.def.json`, `fdmextruder.def.json`, `base_fracktal_printer.def.json`) down to the specific printer model. It builds fully resolved, flattened JSON definitions and saves them to temporary files passed directly via `-j`.
* **Zero C++ Engine Inheritance Dependency:** Because CuraEngine receives fully self-contained definitions, it never has to resolve parent files at runtime, permanently eliminating headless inheritance crashes.

---

## 4. How the Auto-Selector Works

The auto-selection engine bridges physical machine constraints, materials, and slice quality:

1. **Nozzle Selection (`nozzle_selector.py`):**
   * Validates requested nozzle diameters against the machine model registry (e.g., `0.4mm`, `0.6mm`, `0.8mm`, `1.0mm`).
   * Fallback logic selects standard `0.4mm` if unspecified.
2. **Layer Height Guard & Quality Mapping:**
   * Enforces fluid dynamic limits where layer height cannot exceed $75\%$ or drop below $25\%$ of nozzle diameter.
   * Auto-calculates `layer_height` and `layer_height_0` (initial layer) based on the selected quality tier:
     * `ultra` $\rightarrow$ $0.10\text{mm}$ (for $0.4\text{mm}$ nozzle)
     * `high` $\rightarrow$ $0.15\text{mm}$
     * `normal` $\rightarrow$ $0.20\text{mm}$
3. **Material Profile & Parameter Resolution (`material_quality.py`):**
   * Discovers and parses matching `.inst.cfg` profiles matching `(nozzle_size, material_slug, quality_tier)`.
   * Injects print temperatures, bed temperatures, cooling fan curves, and machine-specific speed caps.
4. **Precision Infill Calculation:**
   * Computes exact `infill_line_distance` using the geometric formula:
     $$\text{infill\_line\_distance} = \text{round}\left(\frac{\text{nozzle\_size} \times 100}{\text{infill\_percent}} \times \text{multiplier}, 3\right)$$

---

## 5. How the AppImage & CuraEngine Binary Runs (`Dockerfile`)

Standard AppImages fail in containerized environments due to the absence of FUSE kernel support (`fuse: device not found`). The service resolves this through direct extraction and binary patching:

```dockerfile
# 1. Base Linux Environment
FROM --platform=linux/amd64 ubuntu:24.04
RUN apt-get update && apt-get install -y ca-certificates libgomp1 patchelf wget

# 2. Extract CuraEngine binary and bundled shared libraries
COPY bin-test/squashfs-root/CuraEngine /app/bin/CuraEngine
COPY bin-test/squashfs-root/*.so* /app/bin/

# 3. Patch ELF dynamic linker to use host glibc
RUN patchelf --set-interpreter /lib64/ld-linux-x86-64.so.2 /app/bin/CuraEngine

# 4. Configure runtime dynamic library paths
ENV LD_LIBRARY_PATH="/app/bin:/app/bin/usr/lib:/app/bin/usr/lib/x86_64-linux-gnu:/app/bin/lib:/app/bin/lib/x86_64-linux-gnu"
ENV CURA_ENGINE_BIN="/app/bin/CuraEngine"
```

* **Squashfs Extraction:** The AppImage is unpacked during build, extracting the native `CuraEngine` executable and all required `.so` shared libraries.
* **Interpreter Patching (`patchelf`):** Patches the binary's interpreter header to point directly to `/lib64/ld-linux-x86-64.so.2`.
* **Runtime Library Pathing:** Configures `LD_LIBRARY_PATH` to resolve all bundled libraries from `/app/bin/`, executing CuraEngine natively at full performance without FUSE or virtual filesystems.

---

## 6. Fixes Implemented from PR Review Comments

| Review Feedback | Root Cause | Implementation / Fix Applied |
| :--- | :--- | :--- |
| **1. Extruder Scope Leak in `cura_command.py`** | Bare `-s` flags placed after `-e0` / `-e1` flags were incorrectly scoped by CuraEngine to the last active extruder instead of global machine scope. | **Strict Token Ordering:** Reordered CLI generation so all global settings (temperatures, layer heights, global quality settings, infill density/pattern) are emitted **before** any `-e0` / `-e1` extruder flags. |
| **2. Material Physics Parity & Drift** | Property drift in hardcoded dictionaries (e.g., ABS density $1.05$ vs $1.10\text{ g/cm}^3$, PLA temperatures) caused miscalculations in filament mass and pricing quotes. | **Physical Reconciliation:** Reconciled material densities and temperatures in `material_quality.py` against the upstream Fracktory source of truth (ABS density set to $1.10\text{ g/cm}^3$, PLA to $1.24\text{ g/cm}^3$, calibrated bed/print temps). |
| **3. Dead `materials.py` Imports** | `main.py` contained dead/failing imports from the legacy XML-based `materials.py`. | **Unified Material Pipeline:** Replaced legacy calls in `main.py` with `resolve_fracktal_material` and `resolve_fracktal_material_quality` from `material_quality.py`. |
| **4. Log Spam & Artifact Cleanup** | Unconditional `print("[DEBUG-CHAIN] ...")` statements spammed standard output; orphaned `.inst.inst.cfg` files existed in base-configs. | **Logger Gating & Cleanup:** Gated debug outputs behind `logger.debug` and cleaned obsolete double-extension configuration files. |

---

## 7. Verification & Test Suite

All unit tests and integration suites pass with 100% success:

* `test_profiles.py` — Verifies whitelist validation, normalization, and path resolution for all 5 families and 18 model variants.
* `test_extruders.py` — Validates extruder setups for Single, IDEX, and Dual configurations.
* `test_nozzle_selector.py` — Tests layer height physical boundary limits and quality tier mapping.
* `test_def_json_resolver.py` — Validates JSON inheritance traversal, override merging, and temporary file generation.
* `test_cura_command.py` — Verifies global vs. extruder CLI scoping, infill line distance calculations, and argument ordering.

---

## 8. Root Cause Analysis: `std::bad_alloc` in CuraEngine (PETG Performance Validation)

### The Crash
During the PETG performance validation, CuraEngine aborted with the following signature:
```text
CuraEngine error: terminate called recursively
terminate called after throwing an instance of 'St9bad_alloc'
  what():  std::bad_alloc
```

### The Root Cause: Hard `RLIMIT_AS` Memory Ceiling (OOM)
The crash is **not** caused by the CLI flag ordering or a syntax error in the generated command string. `std::bad_alloc` is a standard C++ Out-of-Memory (OOM) exception. It occurs when CuraEngine requests heap memory from the operating system, but the OS denies it. 

The underlying trigger is the strict memory cap enforced by `slicer-service/slicer.py`:
```python
_CURA_ENGINE_MEMORY_LIMIT_BYTES = 350 * 1024 * 1024  # 350 MB
resource.setrlimit(resource.RLIMIT_AS, ...)
```

When validating performance (e.g., uploading a complex, high-triangle-count STL part or a very tall part with thousands of layers), CuraEngine builds massive internal polygon meshes to calculate the slice. As soon as the internal allocations exceed **350 MB**, the OS blocks further allocations. CuraEngine throws `std::bad_alloc`, and during the exception unwinding, it crashes fatally with `terminate called recursively`.

### Corroboration with `TEAM-TASKS.md`
This is a known architectural boundary currently documented in your tasks (`reeba-task.md` / `TEAM-TASKS.md`):
> *"...the real triangle-count ceiling G-3 has always called for is still genuinely unmitigated. A legitimate sub-50MB STL is plausibly ~1M triangles and can plausibly exceed 512MB-2GB per request... RLIMIT_AS (slicer-service's 350MB memory cap) only protects the forked CuraEngine child..."*

### Why this happens regardless of material (PETG vs PLA)
The crash is completely independent of the material selected (PETG, PLA, etc.). The generated command string is perfectly valid for both. The sole variable pushing the engine over the 350MB limit is the inherent geometric complexity (triangle count) or height (layer count) of the uploaded STL (e.g., `stl.stl` or `/tmp/slicer_upload_...`). Because it exceeds 350MB during polygon mesh generation, the container deliberately OOMs the child process.