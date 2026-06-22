# Design for Manufacturing (DFM) Document

## Fracktal OPS — DFM Intelligence Engine (MVP)

> **Version**: 1.0 — Draft  
> **Date**: 2026-06-15  
> **Status**: Planning / Documentation Phase  
> **Author**: Auto-generated from codebase analysis

---

## Table of Contents

1. [Purpose](#1-purpose)
2. [Objectives](#2-objectives)
3. [System Architecture Overview](#3-system-architecture-overview)
4. [Current Analysis Pipeline](#4-current-analysis-pipeline)
5. [Machine Fleet — Detailed Specifications](#5-machine-fleet--detailed-specifications)
6. [Supported Materials](#6-supported-materials)
7. [Quality Profiles](#7-quality-profiles)
8. [DFM Check Categories](#8-dfm-check-categories)
9. [Error Catalog — Per Machine](#9-error-catalog--per-machine)
10. [DFM → Pricing Engine Integration](#10-dfm--pricing-engine-integration)
11. [Data Models](#11-data-models)
12. [DFM Analysis Flow](#12-dfm-analysis-flow)
13. [Future Enhancements](#13-future-enhancements)

---

## 1. Purpose

The DFM (Design for Manufacturing) Engine automatically analyzes uploaded 3D models **before pricing and production** to identify manufacturability issues, estimate print complexity, and provide actionable recommendations.

The objective is to:

- **Improve quote accuracy** — by surfacing geometry and machine constraint issues early
- **Help operators identify risky designs** — via automated warnings before production
- **Provide customers with design feedback** — actionable recommendations to improve printability
- **Feed manufacturability metrics into the pricing engine** — for cost adjustments based on complexity, support needs, and risk

---

## 2. Objectives

| # | Objective | Description |
|---|-----------|-------------|
| 1 | **Detect geometry issues** | Non-manifold meshes, zero volume, degenerate triangles, excessive polygon counts |
| 2 | **Validate machine constraints** | Bounding box vs. build volume, nozzle compatibility, extruder count requirements |
| 3 | **Estimate print complexity** | Overhang analysis, support requirements, bridging detection, thin wall warnings |
| 4 | **Generate warnings & recommendations** | Actionable feedback with severity levels (Error, Warning, Info) |
| 5 | **Supply metrics to pricing engine** | Support volume, surface area complexity, print time, filament usage → cost adjustments |
| 6 | **Per-machine DFM profiles** | Machine-specific constraint validation using actual printer definition files |

---

## 3. System Architecture Overview

```mermaid
graph TD
    A["Customer/Operator<br/>Uploads STL"] --> B["Slicer Service<br/>(FastAPI, port 8002)"]
    B --> C["Geometry Analyzer<br/>(trimesh)"]
    B --> D["CuraEngine Slicer<br/>(/app/bin/CuraEngine)"]
    C --> E["GeometryOutput"]
    D --> F["SlicerOutput"]
    E --> G["DFM Engine<br/>(Planned)"]
    F --> G
    G --> H["DFM Report<br/>Warnings & Recommendations"]
    G --> I["Pricing Engine<br/>(FastAPI, port 8001)"]
    I --> J["Price Breakdown"]

    style G fill:#ff9800,stroke:#e65100,color:#fff
    style H fill:#4caf50,stroke:#2e7d32,color:#fff
```

### Current Service Architecture

| Service | Port | Role |
|---------|------|------|
| **Slicer Service** | 8002 | STL geometry analysis + CuraEngine slicing |
| **Pricing Engine** | 8001 | Cost calculation from geometry + slicer data |
| **Backend** | — | FastAPI + Prisma ORM (database layer) |
| **Frontend** | — | React + Vite (Customer / Internal / Admin portals) |

---

## 4. Current Analysis Pipeline

### 4.1 Geometry Analysis (Existing)

The current [geometry.py](file:///Users/sandhanam/Documents/Projects/fractal/fractal-ops/fracktal-ops/apps/slicer-service/geometry.py) uses **trimesh** to extract:

| Metric | Field | Description | DFM Relevance |
|--------|-------|-------------|---------------|
| Volume | `volumeMm3` | Mesh volume in mm³ | Material cost estimation; zero/negative = non-manifold |
| Surface Area | `surfaceAreaMm2` | Total surface area in mm² | Surface complexity → finish cost |
| Bounding Box | `boundingBox` | `[X, Y, Z]` extents in mm | Build volume constraint check |
| Triangle Count | `triangleCount` | Number of mesh faces | Mesh complexity; very high = slow slicing |
| Manifold Check | `isManifold` | `mesh.is_watertight` | Non-watertight = slicing errors |

### 4.2 Slicer Analysis (Existing)

The current [slicer.py](file:///Users/sandhanam/Documents/Projects/fractal/fractal-ops/fracktal-ops/apps/slicer-service/slicer.py) + [geometry.py](file:///Users/sandhanam/Documents/Projects/fractal/fractal-ops/fracktal-ops/apps/slicer-service/geometry.py) parse CuraEngine output:

| Metric | Field | Source | DFM Relevance |
|--------|-------|--------|---------------|
| Print Time | `printTimeSeconds` | CuraEngine stdout | Machine cost; unusually long = complexity flag |
| Filament Mass | `filamentGrams` | Computed from volume × PLA density (1.24 g/cm³) | Material cost |
| Filament Length | `filamentMeters` | Computed from volume ÷ cross-section | Spool usage estimation |
| Mass | `massGrams` | `filament_volume_mm³ × 0.00124 g/mm³` | Weight-based pricing |
| Layer Count | `layers` | G-code `;LAYER:` markers | Print complexity indicator |
| Support Volume | `supportVolumeMm3` | G-code extrusion tracking (`;TYPE:SUPPORT`) | Support cost; high = design issue |
| Infill Volume | `infillVolumeMm3` | G-code extrusion tracking (`;TYPE:FILL`) | Infill cost component |
| Shell Volume | `shellVolumeMm3` | G-code extrusion tracking (`;TYPE:WALL/SKIN`) | Wall thickness analysis |

### 4.3 API Endpoint

**`POST /analyze`** — [main.py](file:///Users/sandhanam/Documents/Projects/fractal/fractal-ops/fracktal-ops/apps/slicer-service/main.py)

```
Input:  STL file + printerId + infillPercent + layerHeight + qualityType + speedPrint + supportEnabled
Output: { geometry: GeometryOutput, slicer: SlicerOutput }
```

---

## 5. Machine Fleet — Detailed Specifications

### 5.1 Machine Comparison Table

| Machine | Profile ID | Category | Build Volume (W×D×H mm) | Extruders | Nozzle Default | Heated Bed | Acceleration (mm/s²) |
|---------|------------|----------|------------------------|-----------|----------------|------------|---------------------|
| **Snowflake** | `snowflake` | Julia Series | 200 × 200 × 210 | 1 | 0.4 mm | ✅ | 1000 |
| **Julia Basic** | `julia_basic` | Julia Series | 200 × 200 × 210 | 1 | 0.4 mm | ❌ | 1000 |
| **Julia Extended** | `julia_extended` | Julia Series | 250 × 250 × 300 | 1 | 0.4 mm | ✅ | 1000 |
| **Julia Advanced** | `julia_advanced` | Julia Series | 200 × 200 × 210 | 1 | 0.4 mm | ✅ | 1000 |
| **Julia Classic** | `julia_intermediate` | Julia Series | 200 × 200 × 210 | 1 | 0.4 mm | ✅ | 1000 |
| **Julia Plus** | `julia_plus` | Legacy Machines | 210 × 250 × 260 | 1 | 0.4 mm | ✅ | 2000 |
| **Julia Pro Single** | `julia_pro_single` | Julia Pro Series | 400 × 395 × 400 | 1 | 0.6 mm | ✅ | 600 |
| **Julia Pro Dual** | `julia_pro_dual` | Julia Pro Series | 370 × 395 × 400 | 2 | 0.6 mm | ✅ | 600 |
| **Twin Dragon 600** | `twin_dragon_600` | IDEX Series | 600 × 260 × 390 | 2 (IDEX) | 0.6 mm | ✅ | 800 |
| **Volterra Dual** | `volterra_dual` | Volterra Series | 402 × 400 × 402 | 2 | 0.6 mm | ✅ | 800 |

> [!NOTE]
> **Apollo 250** and **MDS-1** do not have definition files in the current slicer-service profiles. These machines need profile creation before DFM support can be enabled.

### 5.2 Detailed Machine Profiles

---

#### 🔹 Snowflake

| Property | Value |
|----------|-------|
| **Profile ID** | `snowflake` |
| **Inherits** | `julia_extended` |
| **Category** | Julia Series |
| **Build Volume** | 200 × 200 × 210 mm |
| **Extruders** | 1 (`snowflake_extruder_0`) |
| **Default Nozzle** | 0.4 mm |
| **Heated Bed** | ✅ Yes |
| **G-code Flavor** | RepRap (Marlin/Sprinter) |
| **Filament Diameter** | 1.75 mm |
| **Default Print Speed** | 50 mm/s |
| **Travel Speed** | 100 mm/s |
| **Material Flow** | 90% |
| **Acceleration** | Print: 1000, Travel: 1000, Z: 50 mm/s² |
| **Max Feedrate** | X: 200, Y: 200, Z: 20, E: 45 mm/s |
| **Jerk** | XY: 10, Z: 0.4, E: 10 mm/s |
| **Default Infill** | 20%, Triangles pattern, Zig-zag |
| **Adhesion** | Brim (2mm width) |
| **Overhang Angle** | 40° (speed reduced to 60%) |
| **ABL (Auto Bed Leveling)** | ✅ Yes (G29 in start G-code) |
| **Quality Profile Dir** | `julia_extended` |

**Machine-Specific DFM Constraints:**
- Max part size: 200 × 200 × 210 mm
- Single extruder — no soluble support capability
- Lower nozzle (0.4mm) — better detail but slower for large parts
- Bridge settings enabled with custom flow rates

---

#### 🔹 Julia (Series: Basic, Extended, Advanced, Classic/Intermediate, Plus)

**Julia Basic:**
| Property | Value |
|----------|-------|
| **Profile ID** | `julia_basic` |
| **Build Volume** | 200 × 200 × 210 mm |
| **Heated Bed** | ❌ **No** |
| **Notes** | No heated bed limits material to PLA and similar low-warp filaments |

**Julia Extended:**
| Property | Value |
|----------|-------|
| **Profile ID** | `julia_extended` |
| **Build Volume** | 250 × 250 × 300 mm |
| **Heated Bed** | ✅ Yes |
| **Notes** | Base definition for Julia series; largest standard Julia build volume |

**Julia Advanced:**
| Property | Value |
|----------|-------|
| **Profile ID** | `julia_advanced` |
| **Build Volume** | 200 × 200 × 210 mm |
| **Heated Bed** | ✅ Yes |
| **ABL** | ✅ Yes |

**Julia Classic (Intermediate):**
| Property | Value |
|----------|-------|
| **Profile ID** | `julia_intermediate` |
| **Build Volume** | 200 × 200 × 210 mm |
| **Heated Bed** | ✅ Yes |
| **ABL** | ❌ No (no G29 in start G-code) |
| **Notes** | Plays melody (M300 beeps) on print completion |

**Julia Plus:**
| Property | Value |
|----------|-------|
| **Profile ID** | `julia_plus` |
| **Category** | Legacy Machines |
| **Build Volume** | 210 × 250 × 260 mm |
| **Heated Bed** | ✅ Yes |
| **Acceleration** | **2000 mm/s²** (highest in Julia series) |
| **Max Feedrate** | X: **300**, Y: **300**, Z: **40** mm/s (fastest in Julia series) |
| **Max Accel** | X: **6000**, Y: **6000**, Z: 75 mm/s² |
| **Jerk** | XY: **5**, Z: 0.4, E: **5** mm/s (lowest jerk) |
| **Notes** | Fastest Julia variant; legacy machine; plays melody on completion |

---

#### 🔹 Dragon / Twin Dragon 600

| Property | Value |
|----------|-------|
| **Profile ID** | `twin_dragon_600` |
| **Inherits** | `julia_pro_dual` |
| **Category** | IDEX Series |
| **Build Volume** | **600 × 260 × 390 mm** |
| **Extruders** | **2 (IDEX)** — `twin_dragon_600_extruder_0`, `twin_dragon_600_extruder_1` |
| **Default Nozzle** | 0.6 mm |
| **Heated Bed** | ✅ Yes |
| **G-code Flavor** | RepRap (Marlin/Sprinter) |
| **Filament Diameter** | 1.75 mm |
| **Default Print Speed** | 50 mm/s |
| **Travel Speed** | 100 mm/s |
| **Material Flow** | 90% |
| **Acceleration** | Print: 800, Travel: 800, Z: 50 mm/s² |
| **Max Feedrate** | X: 200, Y: 200, Z: 20, E: 45 mm/s |
| **Jerk** | XY: 10, Z: 0.4, E: 10 mm/s |
| **Prime Tower** | ✅ Enabled (position: X=40, Y=20) |
| **Quality Profile Dir** | `julia_pro_dual` |

**Machine-Specific DFM Constraints:**
- **IDEX (Independent Dual Extrusion)** — two independent print heads
- Largest X-axis in fleet (**600mm**) but narrow Y (260mm)
- Dual extruder enables soluble support (BVOH, PVA)
- Prime tower required for dual-material prints (wastes material)
- Lower acceleration (800) than Julia series — affects print time on complex geometries
- Nozzle offset at X=-19 (start G-code references negative X)

---

#### 🔹 Volterra (Dual)

| Property | Value |
|----------|-------|
| **Profile ID** | `volterra_dual` |
| **Inherits** | `julia_pro_dual` |
| **Category** | Volterra Series |
| **Build Volume** | **402 × 400 × 402 mm** |
| **Extruders** | **2** — `volterra_dual_extruder_0`, `volterra_dual_extruder_1` |
| **Default Nozzle** | 0.6 mm |
| **Heated Bed** | ✅ Yes |
| **G-code Flavor** | RepRap (Marlin/Sprinter) |
| **Filament Diameter** | 1.75 mm |
| **Default Print Speed** | 50 mm/s |
| **Travel Speed** | 100 mm/s |
| **Material Flow** | 90% |
| **Acceleration** | Print: 800, Travel: 800, Z: 50 mm/s² |
| **Max Feedrate** | X: 200, Y: 200, Z: 20, E: 45 mm/s |
| **Jerk** | XY: 10, Z: 0.4, E: 10 mm/s |
| **Prime Tower** | ✅ Enabled (position: X=40, Y=20) |
| **Quality Profile Dir** | `julia_pro_dual` |

**Machine-Specific DFM Constraints:**
- **Largest cubic build volume** in the fleet (~402³ mm)
- Dual extruder — soluble support capable
- Prime tower enabled (material waste factor for dual prints)
- Lower acceleration (800) — larger bed requires slower movement to reduce vibration
- ABL with EEPROM save (M500)

---

#### 🔹 Apollo 250

> [!WARNING]
> **No profile definition found** in the slicer-service profiles directory.
> A `.def.json` file needs to be created at `profiles/definitions/apollo_250.def.json` before DFM analysis can be performed for this machine.

**Expected specifications (to be confirmed):**
- Build volume: ~250 × 250 × 250 mm (based on name)
- Need: extruder definition, quality profiles, material compatibility list

---

#### 🔹 MDS-1

> [!WARNING]
> **No profile definition found** in the slicer-service profiles directory.
> A `.def.json` file needs to be created at `profiles/definitions/mds_1.def.json` before DFM analysis can be performed for this machine.

**Expected specifications (to be confirmed):**
- Likely a specialized/industrial machine
- Need: complete machine profile, extruder definitions, quality profiles

---

### 5.3 Machine Inheritance Hierarchy

```mermaid
graph TD
    FDM["fdmprinter.def.json<br/>(Base FDM Definition)"]
    
    FDM --> JE["julia_extended<br/>250×250×300, 1 ext"]
    FDM --> JPD["julia_pro_dual<br/>370×395×400, 2 ext"]
    
    JE --> SF["snowflake<br/>200×200×210, 1 ext"]
    JE --> JB["julia_basic<br/>200×200×210, 1 ext, no heated bed"]
    JE --> JA["julia_advanced<br/>200×200×210, 1 ext"]
    JE --> JI["julia_intermediate<br/>200×200×210, 1 ext"]
    JE --> JP["julia_plus<br/>210×250×260, 1 ext"]
    
    JPD --> JPS["julia_pro_single<br/>400×395×400, 1 ext"]
    JPD --> TD["twin_dragon_600<br/>600×260×390, 2 ext IDEX"]
    JPD --> VD["volterra_dual<br/>402×400×402, 2 ext"]

    style FDM fill:#1565c0,stroke:#0d47a1,color:#fff
    style JE fill:#2196f3,stroke:#1565c0,color:#fff
    style JPD fill:#2196f3,stroke:#1565c0,color:#fff
    style SF fill:#4caf50,stroke:#2e7d32,color:#fff
    style TD fill:#ff9800,stroke:#e65100,color:#fff
    style VD fill:#ff9800,stroke:#e65100,color:#fff
```

### 5.4 Quality Profile Mapping (Slicer)

The slicer uses `_PRINTER_QUALITY_DIR` to map printer IDs to quality profile directories:

| Printer ID | Quality Profile Directory | Notes |
|------------|--------------------------|-------|
| `julia_basic` | `julia_extended` | Shared quality profiles |
| `julia_extended` | `julia_extended` | Base quality profiles |
| `julia_intermediate` | `julia_extended` | Shared quality profiles |
| `julia_advanced` | `julia_extended` | Shared quality profiles |
| `julia_plus` | `julia_extended` | Shared quality profiles |
| `julia_pro_single` | `julia_extended` | Shared quality profiles |
| `julia_pro_dual` | `julia_pro_dual` | Own quality profiles |
| `snowflake` | `julia_extended` | Shared quality profiles |
| `twin_dragon_600` | *(not mapped — falls back to own ID)* | ⚠️ May need mapping |
| `volterra_dual` | *(not mapped — falls back to own ID)* | ⚠️ May need mapping |

---

## 6. Supported Materials

### 6.1 Fracktal-Specific Materials (1.75mm filament)

| Material | Profile ID | Key Properties |
|----------|------------|----------------|
| PLA | `fracktal_pla_175` | Standard, easy to print, good detail |
| ABS | `fracktal_abs_175` | High temp, warping risk, needs heated bed |
| PETG | `fracktal_petg_175` | Chemical resistant, moderate difficulty |
| TPU 85A | `fracktal_tpu85a_175` | Flexible, very slow printing, stringing |
| TPU 95A | `fracktal_tpu95a_175` | Semi-flexible, slow printing |
| Nylon | `fracktal_nylon_175` | Strong, hygroscopic, warping |
| CF Nylon | `fracktal_cf-nylon_175` | Carbon fiber reinforced, abrasive |
| PC | `fracktal_pc_175` | High temp, strong, warping risk |
| CPE | `fracktal_cpe_175` | Chemical resistant |
| HIPS | `fracktal_hips_175` | Soluble in limonene, support material |
| PVA | `fracktal_pva_175` | Water-soluble support material |
| BVOH | `fracktal_aquatek-bvoh_175` | Water-soluble support (faster dissolve) |
| Breakaway | `fracktal_breakaway_175` | Mechanical breakaway support |

### 6.2 Material-Machine Compatibility Matrix

| Material | Julia Basic | Snowflake | Julia Extended | Julia Advanced | Julia Plus | Julia Pro | Twin Dragon | Volterra |
|----------|:-----------:|:---------:|:--------------:|:--------------:|:----------:|:---------:|:-----------:|:--------:|
| PLA | ✅ | ✅ | ✅ | ✅ | ✅ | ✅ | ✅ | ✅ |
| ABS | ❌ (no bed) | ✅ | ✅ | ✅ | ✅ | ✅ | ✅ | ✅ |
| PETG | ⚠️ | ✅ | ✅ | ✅ | ✅ | ✅ | ✅ | ✅ |
| TPU | ✅ | ✅ | ✅ | ✅ | ✅ | ✅ | ✅ | ✅ |
| Nylon | ❌ (no bed) | ✅ | ✅ | ✅ | ✅ | ✅ | ✅ | ✅ |
| CF Nylon | ❌ | ⚠️ (0.4 nozzle) | ⚠️ | ⚠️ | ⚠️ | ✅ (0.6) | ✅ (0.6) | ✅ (0.6) |
| PC | ❌ (no bed) | ✅ | ✅ | ✅ | ✅ | ✅ | ✅ | ✅ |
| PVA (support) | N/A (1 ext) | N/A (1 ext) | N/A (1 ext) | N/A (1 ext) | N/A (1 ext) | ✅ (dual) | ✅ (dual) | ✅ (dual) |
| BVOH (support) | N/A | N/A | N/A | N/A | N/A | ✅ (dual) | ✅ (dual) | ✅ (dual) |

> [!IMPORTANT]
> - **Julia Basic** has **no heated bed** — eliminates ABS, Nylon, PC, and any material requiring >60°C bed temp.
> - **CF Nylon is abrasive** — recommends hardened nozzle ≥0.6mm; 0.4mm nozzles wear quickly.
> - **Soluble supports (PVA/BVOH)** require **dual extruder** machines only.

---

## 7. Quality Profiles

### Available Quality Types (Julia Extended Family)

| Quality Type | Layer Height | Speed | Use Case |
|-------------|-------------|-------|----------|
| `ultra` | 0.06 mm | Slow | Miniatures, fine detail |
| `fine` | 0.1 mm | Slow | High quality visible surfaces |
| `high` | 0.12 mm | Moderate | Good quality, reasonable time |
| `normal` | 0.2 mm | 60 mm/s | Default — best balance |
| `fast` | 0.25 mm | Fast | Prototyping |
| `draft` | 0.3 mm | Fast | Quick concept validation |
| `coarse` | 0.35 mm | Fast | Large structural parts |

### DFM Impact of Quality Selection

| Quality | Print Time Impact | Material Usage | Surface Finish | Strength |
|---------|------------------|----------------|----------------|----------|
| Ultra/Fine | +200-400% | Slightly higher | Excellent | High |
| Normal | Baseline | Baseline | Good | Good |
| Fast/Draft | -30-50% | Slightly lower | Visible layers | Adequate |
| Coarse | -50-60% | Lower | Very visible layers | Lower |

---

## 8. DFM Check Categories

### 8.1 Mesh Integrity Checks

| Check ID | Check Name | Severity | Condition | Impact |
|----------|-----------|----------|-----------|--------|
| `MESH_001` | Non-Manifold Mesh | 🔴 Error | `isManifold == false` | Slicing will produce unpredictable results; holes in print |
| `MESH_002` | Zero Volume | 🔴 Error | `volumeMm3 <= 0` | Cannot determine material usage; likely corrupt file |
| `MESH_003` | Negative Volume | 🟡 Warning | `volumeMm3 < 0` | Inverted normals; mesh inside-out |
| `MESH_004` | Excessive Triangles | 🟡 Warning | `triangleCount > 500,000` | Slow slicing; consider mesh decimation |
| `MESH_005` | Very Low Triangles | ℹ️ Info | `triangleCount < 100` | Very simple geometry; may have faceting artifacts |
| `MESH_006` | File Type Unsupported | 🔴 Error | Not `.stl` | Only STL files supported by slicer service |

### 8.2 Build Volume Checks (Per Machine)

| Check ID | Check Name | Severity | Condition |
|----------|-----------|----------|-----------|
| `VOL_001` | Part Exceeds Build Width | 🔴 Error | `boundingBox[0] > machine_width` |
| `VOL_002` | Part Exceeds Build Depth | 🔴 Error | `boundingBox[1] > machine_depth` |
| `VOL_003` | Part Exceeds Build Height | 🔴 Error | `boundingBox[2] > machine_height` |
| `VOL_004` | Part Near Build Limits (>90%) | 🟡 Warning | Any dimension > 90% of machine limit |
| `VOL_005` | Very Small Part | ℹ️ Info | All dimensions < 10mm |
| `VOL_006` | Large Print (>50% Volume) | ℹ️ Info | Part volume > 50% of build envelope |

**Build Volume Limits per Machine:**

| Machine | Max X (mm) | Max Y (mm) | Max Z (mm) | Volume (L) |
|---------|-----------|-----------|-----------|------------|
| Snowflake | 200 | 200 | 210 | 8.4 |
| Julia Basic | 200 | 200 | 210 | 8.4 |
| Julia Extended | 250 | 250 | 300 | 18.75 |
| Julia Advanced | 200 | 200 | 210 | 8.4 |
| Julia Classic | 200 | 200 | 210 | 8.4 |
| Julia Plus | 210 | 250 | 260 | 13.65 |
| Julia Pro Single | 400 | 395 | 400 | 63.2 |
| Julia Pro Dual | 370 | 395 | 400 | 58.46 |
| Twin Dragon 600 | 600 | 260 | 390 | 60.84 |
| Volterra Dual | 402 | 400 | 402 | 64.64 |

### 8.3 Geometry Complexity Checks

| Check ID | Check Name | Severity | Condition | Recommendation |
|----------|-----------|----------|-----------|----------------|
| `GEO_001` | High Overhang Risk | 🟡 Warning | Faces with angle > 40° from vertical | Enable supports or redesign; overhang threshold set to 40° in all machines |
| `GEO_002` | Bridge Detection | 🟡 Warning | Unsupported horizontal spans detected | Bridge settings are auto-enabled; review flow rates |
| `GEO_003` | Thin Wall Warning | 🟡 Warning | Wall thickness < nozzle diameter | Walls thinner than nozzle cannot be printed; min 0.4mm (0.4 nozzle) or 0.6mm (0.6 nozzle) |
| `GEO_004` | High Surface Complexity | ℹ️ Info | `surfaceAreaMm2 / volumeMm3 > threshold` | High SA:Volume ratio = complex geometry, longer print time |
| `GEO_005` | Very Tall Aspect Ratio | 🟡 Warning | Height > 5× min(width, depth) | Risk of toppling during print; consider brim/raft |
| `GEO_006` | Extremely Large Part | ℹ️ Info | Volume > 1,000,000 mm³ | Long print time; high material usage; consider splitting |

### 8.4 Support Analysis Checks

| Check ID | Check Name | Severity | Condition | Impact |
|----------|-----------|----------|-----------|--------|
| `SUP_001` | High Support Volume | 🟡 Warning | `supportVolumeMm3 > 0.3 × totalVolume` | >30% of material is wasted support; redesign or reorient |
| `SUP_002` | Support Required (Not Enabled) | 🟡 Warning | Overhangs detected but `supportEnabled == false` | Part may fail without support |
| `SUP_003` | Internal Support Cavities | 🟡 Warning | Support generated inside enclosed cavities | Support may be impossible to remove |
| `SUP_004` | Dual Extruder Support Recommended | ℹ️ Info | Complex support detected on single-extruder machine | Suggest soluble support on dual-extruder machine |

### 8.5 Material Compatibility Checks

| Check ID | Check Name | Severity | Condition |
|----------|-----------|----------|-----------|
| `MAT_001` | Material Requires Heated Bed | 🔴 Error | ABS/Nylon/PC selected for Julia Basic (no heated bed) |
| `MAT_002` | Abrasive Material + Small Nozzle | 🟡 Warning | CF Nylon selected with 0.4mm nozzle |
| `MAT_003` | Soluble Support on Single Extruder | 🔴 Error | PVA/BVOH selected on single-extruder machine |
| `MAT_004` | Flexible Material Speed Warning | ℹ️ Info | TPU selected — print speed should be ≤30 mm/s |

### 8.6 Print Parameter Checks

| Check ID | Check Name | Severity | Condition |
|----------|-----------|----------|-----------|
| `PRM_001` | Layer Height > Nozzle × 0.8 | 🟡 Warning | Layer height too high for nozzle size |
| `PRM_002` | Layer Height < Nozzle × 0.1 | 🟡 Warning | Layer height extremely fine; very long print time |
| `PRM_003` | Infill Too Low for Structural Part | ℹ️ Info | < 15% infill with high SA:Vol ratio |
| `PRM_004` | 100% Infill Selected | ℹ️ Info | Solid fill; longest print time, heaviest, strongest |

---

## 9. Error Catalog — Per Machine

### 9.1 Slicer Engine Errors

These errors originate from CuraEngine (subprocess call in [slicer.py](file:///Users/sandhanam/Documents/Projects/fractal/fractal-ops/fracktal-ops/apps/slicer-service/slicer.py)):

| Error Code | Error Description | Cause | Resolution |
|-----------|-------------------|-------|------------|
| `SLICER_001` | CuraEngine non-zero exit code | Corrupt/invalid STL, missing printer def | Check STL integrity; verify printer ID exists |
| `SLICER_002` | Printer definition not found | Invalid `printerId` parameter | Verify printer ID matches a file in `profiles/definitions/` |
| `SLICER_003` | Extruder definition not found | Missing extruder `.def.json` file | Check `machine_extruder_trains` in printer def |
| `SLICER_004` | Quality profile not found | Quality type not available for printer | Fall back to default quality; check `_PRINTER_QUALITY_DIR` mapping |
| `SLICER_005` | Zero print time returned | Empty/degenerate mesh produced no layers | Check mesh integrity; may be 2D surface, not solid |
| `SLICER_006` | Zero filament usage | No extrusion generated | Mesh likely has no volume or is too small for nozzle |
| `SLICER_007` | G-code parse failure | Unexpected G-code format | CuraEngine version mismatch; check binary compatibility |

### 9.2 Geometry Analysis Errors

| Error Code | Error Description | Cause | Resolution |
|-----------|-------------------|-------|------------|
| `GEOM_001` | trimesh load failure | Corrupt STL file | Re-export STL from CAD software |
| `GEOM_002` | Volume calculation exception | Non-manifold or degenerate mesh | Repair mesh using MeshMixer/Netfabb |
| `GEOM_003` | File too large for analysis | STL > 40MB | Decimate mesh; reduce triangle count |

### 9.3 Machine-Specific Error Scenarios

#### Snowflake / Julia Basic / Julia Advanced / Julia Classic

| Scenario | Error | Machine Constraint | DFM Action |
|----------|-------|--------------------|------------|
| Part > 200mm in X or Y | `VOL_001`/`VOL_002` | 200×200 build area | Suggest Julia Extended (250×250) or Pro (400×395) |
| Part > 210mm tall | `VOL_003` | 210mm Z height | Suggest Julia Extended (300mm) or Pro (400mm) |
| ABS on Julia Basic | `MAT_001` | No heated bed | Suggest Snowflake, Julia Advanced, or any other heated-bed machine |
| Dual material needed | `MAT_003` | Single extruder | Suggest Julia Pro Dual, Twin Dragon, or Volterra |

#### Julia Extended

| Scenario | Error | Machine Constraint | DFM Action |
|----------|-------|--------------------|------------|
| Part > 250mm in X or Y | `VOL_001`/`VOL_002` | 250×250 build area | Suggest Julia Pro Single (400×395) or Volterra (402×400) |
| Part > 300mm tall | `VOL_003` | 300mm Z height | Suggest Julia Pro (400mm) or Volterra (402mm) |

#### Julia Plus

| Scenario | Error | Machine Constraint | DFM Action |
|----------|-------|--------------------|------------|
| Part > 210mm in X | `VOL_001` | 210mm width | Suggest Julia Extended or Pro |
| Part > 250mm in Y | `VOL_002` | 250mm depth | Suggest Pro or Volterra |
| High-detail TPU print | `MAT_004` | High acceleration (2000) may cause quality issues with flex | Reduce speed to ≤25 mm/s |

#### Julia Pro Single / Julia Pro Dual

| Scenario | Error | Machine Constraint | DFM Action |
|----------|-------|--------------------|------------|
| Part > 400mm | `VOL_001`-`VOL_003` | 400×395×400 (single) / 370×395×400 (dual) | Suggest Volterra (402³) or Twin Dragon (600mm X) |
| Fine detail (0.1mm layers) | `PRM_002` + slow | 0.6mm default nozzle | Layer height vs nozzle ratio warning; time estimate will be very high |
| Large thin-wall part | `GEO_003` | 0.6mm nozzle | Walls < 0.6mm cannot be printed; suggest 0.4mm nozzle variant |

#### Twin Dragon 600

| Scenario | Error | Machine Constraint | DFM Action |
|----------|-------|--------------------|------------|
| Part > 600mm in X | `VOL_001` | 600mm max X | Part too large for any machine in fleet |
| Part > 260mm in Y | `VOL_002` | **260mm depth limit** | Narrow depth — suggest rotation or Volterra (400mm depth) |
| Part > 390mm in Z | `VOL_003` | 390mm max Z | Suggest Volterra (402mm) |
| Single-material but using IDEX | ℹ️ Info | 2 extruders available | Opportunity for mirror/duplicate mode to double throughput |
| Prime tower material waste | ℹ️ Info | Prime tower at X=40, Y=20 | Dual-material prints waste material on prime tower; factor into cost |

#### Volterra Dual

| Scenario | Error | Machine Constraint | DFM Action |
|----------|-------|--------------------|------------|
| Part > 402mm in any axis | `VOL_001`-`VOL_003` | 402×400×402mm | Largest machine — part must be split if it exceeds |
| Very large dual-material print | ℹ️ Info | Large build volume + dual | Prime tower waste significant on very tall prints |
| Fast print on large bed | ℹ️ Info | 800 mm/s² acceleration | Lower acceleration = longer travel time on large parts |

---

## 10. DFM → Pricing Engine Integration

### 10.1 Current Pricing Formula

From [price.py](file:///Users/sandhanam/Documents/Projects/fractal/fractal-ops/fracktal-ops/apps/pricing-engine/price.py):

```
cost_price = material_cost
           + machine_time_cost
           + support_cost
           + surface_area_cost
           + startup_cost

unit_price = cost_price × (1 + marginPercent / 100)
total_price = unit_price × quantity
```

### 10.2 DFM Metrics That Feed Into Pricing

| DFM Metric | Pricing Component | How It Affects Cost |
|------------|-------------------|---------------------|
| `filamentGrams` | Material Cost | `filament_grams × rate_per_gram` |
| `printTimeSeconds` | Machine Time Cost | `(time / 3600) × printer_cost_per_hour × precision_mul` |
| `supportVolumeMm3` | Support Cost | `support_grams × rate × 0.5 (waste factor)` |
| `surfaceAreaMm2` | Surface Area Cost | `area × price_per_area` (complexity surcharge) |
| Precision/Quality | Startup + Machine Cost | Precision multiplier: Draft=0.85, Standard=1.0, High=1.40 |
| Quantity | Startup Cost | Amortized: `startup_base × precision_mul ÷ quantity` |

### 10.3 Proposed DFM-Driven Price Adjustments

| DFM Finding | Price Impact | Multiplier |
|-------------|-------------|------------|
| Non-manifold mesh | ⚠️ Quote accuracy reduced | Flag for manual review |
| High support ratio (>30%) | +15-25% surcharge | Support waste premium |
| Extreme overhang angles | +10% risk premium | Post-processing / failure risk |
| Very tall aspect ratio | +5-10% | Failure risk; may need pause/resume |
| Near build volume limits | +5% | Reduced batch capability; slower travel |
| CF Nylon with nozzle wear | +15% | Hardened nozzle cost amortization |
| Dual-material (prime tower) | +8-12% | Prime tower material waste |

### 10.4 Pricing Variables Per Material

| Material | Rate/g (₹) | Margin (%) | Startup (₹) | Machine Cost/hr (₹) | SA Cost (₹/mm²) |
|----------|-----------|-----------|-------------|---------------------|-----------------|
| PLA | 8.0 | 25% | 50 | 75 | 0.01 |
| ABS | 9.0 | 25% | 75 | 100 | 0.01 |
| PETG | 2.8 | 30% | 75 | 100 | 0.01 |
| TPU | 4.0 | 50% | 100 | 125 | 0.02 |
| Nylon | 10.0 | 30% | 100 | 125 | 0.015 |
| CF PA12 | 6.5 | 20% | 100 | 150 | 0.015 |
| Resin (SLA) | 12.0 | 35% | 100 | 150 | 0.02 |

> **Minimum unit price: ₹150 INR**

---

## 11. Data Models

### 11.1 Current Models (from [models.py](file:///Users/sandhanam/Documents/Projects/fractal/fractal-ops/fracktal-ops/apps/slicer-service/models.py))

```python
class GeometryOutput(BaseModel):
    volumeMm3: float
    surfaceAreaMm2: float
    boundingBox: list[float]    # [X, Y, Z] extents
    triangleCount: int
    isManifold: bool

class SlicerOutput(BaseModel):
    printTimeSeconds: float
    filamentGrams: float
    filamentMeters: float
    massGrams: float
    layers: int
    supportVolumeMm3: float
    infillVolumeMm3: float
    shellVolumeMm3: float

class AnalyzeResponse(BaseModel):
    geometry: GeometryOutput
    slicer: SlicerOutput
```

### 11.2 Proposed DFM Output Model

```python
class DFMCheck(BaseModel):
    checkId: str              # e.g., "MESH_001"
    category: str             # e.g., "mesh_integrity", "build_volume", "geometry", "support", "material"
    severity: str             # "error" | "warning" | "info"
    message: str              # Human-readable description
    recommendation: str       # Actionable fix suggestion
    affectedMachines: list[str]  # Machine IDs where this applies
    metadata: dict            # Extra data (e.g., dimension that exceeds, ratio values)

class DFMReport(BaseModel):
    overallStatus: str        # "pass" | "warnings" | "fail"
    checks: list[DFMCheck]
    machineCompatibility: dict[str, bool]  # { "snowflake": true, "julia_basic": false, ... }
    complexityScore: float    # 0.0 - 1.0 normalized complexity
    supportRatio: float       # supportVolume / totalVolume
    printabilityScore: float  # 0.0 - 1.0 overall printability
    suggestedMachines: list[str]  # Recommended machines for this part

class FullAnalyzeResponse(BaseModel):
    geometry: GeometryOutput
    slicer: SlicerOutput
    dfm: DFMReport            # NEW — DFM analysis results
```

---

## 12. DFM Analysis Flow

```mermaid
sequenceDiagram
    participant C as Customer/Operator
    participant API as Slicer Service API
    participant GEO as Geometry Analyzer
    participant DFM as DFM Engine
    participant SLICER as CuraEngine
    participant PRICE as Pricing Engine

    C->>API: POST /analyze (STL + config)
    API->>GEO: analyze_geometry(stl_path)
    GEO-->>API: GeometryOutput

    API->>DFM: run_dfm_checks(geometry, config)
    Note over DFM: Mesh integrity checks
    Note over DFM: Build volume checks (all machines)
    Note over DFM: Material compatibility checks
    Note over DFM: Geometry complexity analysis

    alt DFM has critical errors
        DFM-->>API: DFMReport (status: "fail")
        API-->>C: Response with DFM errors (no slicing)
    else DFM passes or has only warnings
        API->>SLICER: slice_object(stl, config)
        SLICER-->>API: G-code + logs
        API->>DFM: post_slice_checks(slicer_output)
        Note over DFM: Support ratio analysis
        Note over DFM: Print time warnings
        Note over DFM: Machine-specific checks
        DFM-->>API: Updated DFMReport

        API->>PRICE: calculate_price(geometry + slicer + dfm)
        PRICE-->>API: PriceBreakdown

        API-->>C: FullAnalyzeResponse (geometry + slicer + dfm + price)
    end
```

---

## 13. Future Enhancements

### Phase 2 — Advanced Geometry Analysis
- **Overhang detection** — per-face angle analysis using trimesh normals
- **Thin wall detection** — ray-casting to measure actual wall thickness
- **Island detection** — identify disconnected mesh components
- **Hole/feature detection** — small holes that may be unprintable
- **Orientation optimization** — suggest optimal print orientation to minimize support

### Phase 3 — Machine Intelligence
- **Auto machine selection** — recommend best machine based on part geometry, material, and deadline
- **Batch optimization** — group parts for shared build plates
- **Print failure prediction** — ML model trained on historical print outcomes
- **Real-time machine status integration** — schedule DFM checks against available machines

### Phase 4 — Customer Feedback Loop
- **Interactive DFM report** — visual 3D model highlighting problem areas
- **Design modification suggestions** — fillet sharp edges, thicken walls, add draft angles
- **Cost comparison** — show price impact of different orientations/support strategies
- **Re-analyze button** — let customer iterate on design and re-check DFM

### Missing Machine Profiles (Required)
- **Apollo 250** — needs `apollo_250.def.json` + extruder definitions + quality profiles
- **MDS-1** — needs `mds_1.def.json` + extruder definitions + quality profiles

---

> [!IMPORTANT]
> **This document is for planning and documentation purposes only — no code has been implemented.**  
> The DFM Engine described here is the proposed MVP specification that will integrate with the existing slicer-service and pricing-engine.
