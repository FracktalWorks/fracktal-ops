## Table of Contents

1. [Overview](#1-overview)
2. [The 4 Core Problems](#2-the-4-core-problems)
3. [System Architecture](#3-system-architecture)
4. [API Reference](#4-api-reference)
5. [Algorithm Deep-Dive](#5-algorithm-deep-dive)
6. [Data Models](#6-data-models)
7. [Configuration Reference](#7-configuration-reference)
8. [Slicer Service Integration](#8-slicer-service-integration)
9. [Examples & Edge Cases](#9-examples--edge-cases)
10. [Development & Testing](#10-development--testing)
11. [Deployment](#11-deployment)

---

## 1. Overview

The DFM (Design for Manufacturing) Service analyzes uploaded 3D models (STL files) **before production** to identify manufacturability issues specific to FDM 3D printing. It solves **4 critical problems** that directly impact print success, quality, and cost.

### What This Service Does

| # | Problem | Result |`
|---|---------|--------|
| 1 | **Overhang Detection** | Finds overhanging surfaces → gives **% of surface area** that needs support |
| 2 | **Auto-Orient** | Tests multiple orientations → recommends the one that **reduces overhangs and print time** |
| 3 | **Thin Wall Check** | Scans the model → ensures **no features are thinner** than the minimum printable limit |
| 4 | **Manifold Check** | Validates the STL → ensures the mesh has **no holes, inverted normals, or degenerate geometry** |

### What This Service Does NOT Do

- ❌ Does not slice the model (delegates to slicer-service when needed)
- ❌ Does not calculate pricing (handled by pricing-engine)
- ❌ Does not check build volume or material compatibility (scope reduced to 4 core geometry problems)
- ❌ Does not modify the STL file (reports issues + recommends fixes)

---

## 2. The 4 Core Problems

### 2.1 Overhang Detection

**Problem**: In FDM 3D printing, material is deposited layer by layer. If a surface extends outward at a steep angle without support underneath, it will droop, warp, or fail. These are called **overhangs**.

**What we detect**: Any mesh face whose normal vector points significantly downward — specifically, faces where the angle between the face normal and the build direction (Z-up) exceeds **180° - threshold**.

**Default threshold**: 45° from vertical (the industry standard for FDM). A face normal that makes an angle > 135° with the Z-up vector is classified as overhanging.

**Output**: Percentage of total surface area that is overhanging, plus face counts.

**Why it matters**:
- High overhang % → more support material → higher cost + longer print time
- Unsupported overhangs → print failures, poor surface finish
- Knowing the exact % lets operators decide whether to enable supports or re-orient

---

### 2.2 Auto-Orient

**Problem**: The orientation of a model on the build plate dramatically affects overhang area, support requirements, and print time. A small rotation can reduce support material by 50%+ and cut print time significantly.

**What we do**: Generate multiple candidate orientations (rotations around X and Y axes), evaluate each for overhang %, and optionally call the slicer-service to get print time estimates. Rank by a composite score and recommend the best orientation.

**Candidate rotations**: Combinations of X-axis and Y-axis rotations at 0°, 45°, 90°, 135°, 180°, 270° (up to 36 unique orientations).

**Scoring**:
- Geometry-only mode: rank by overhang % (lower = better)
- With slicer: `0.6 × normalized_overhang + 0.4 × normalized_print_time`

**Why it matters**:
- Operators don't manually test orientations for every part
- Automated orientation saves 15-60% on support material
- Reduces print time → reduces cost

---

### 2.3 Thin Wall Check

**Problem**: FDM printers have a minimum wall thickness dictated by the nozzle diameter. Features thinner than the nozzle cannot be printed — they either get skipped (leaving gaps) or merge into unpredictable shapes.

**What we detect**: Sample points on the mesh surface, cast rays inward (opposite to face normal), measure the distance to the opposite wall. If the distance is less than the configurable limit, that region is flagged as too thin.

**Default limit**: 0.4mm (standard FDM nozzle diameter). For 0.6mm nozzle printers (Julia Pro, Twin Dragon, Volterra), use 0.6mm.

**Output**: Whether thin walls exist, minimum thickness found, percentage of thin samples, and a list of thin region locations.

**Why it matters**:
- Walls thinner than the nozzle → missing features or failed prints
- Common in CAD designs not optimized for 3D printing
- Early detection saves failed prints and material waste

---

### 2.4 Manifold Check

**Problem**: STL files exported from CAD software can have mesh integrity issues — holes, inverted normals, degenerate triangles, non-watertight surfaces. These cause unpredictable slicing results: missing layers, internal voids, or complete print failures.

**What we check**:

| Check | Description |
|-------|-------------|
| **Watertight** | Every edge shared by exactly 2 faces → no holes |
| **Volume** | Mesh encloses a valid positive volume |
| **Winding Consistency** | All face normals point outward consistently |
| **Degenerate Faces** | No zero-area triangles |
| **Boundary Edges** | No edges belonging to only 1 face (indicates holes) |

**Output**: Boolean flags for each check, hole count, degenerate face count, volume, and a human-readable issues list.

**Why it matters**:
- Non-manifold meshes produce unpredictable G-code
- #1 cause of print failures from uploaded STL files
- Detection before slicing avoids wasted compute and failed prints

---

## 3. System Architecture

### 3.1 Service Topology

```mermaid
graph TD
    A["Client\n(Frontend / API Consumer)"] -->|"POST /analyze\nSTL + config"| B["DFM Service\n(FastAPI, port 8005)"]
    
    B -->|"trimesh\n(local)"| C["Overhang\nDetection"]
    B -->|"trimesh\n(local)"| D["Thin Wall\nCheck"]
    B -->|"trimesh\n(local)"| E["Manifold\nCheck"]
    B -->|"POST /analyze\n(per orientation)"| F["Slicer Service\n(FastAPI, port 8002)"]
    
    F -->|"print time +\nsupport volume"| G["Auto-Orient\nAnalysis"]
    
    C --> H["DFM Analysis\nResponse"]
    D --> H
    E --> H
    G --> H

    style B fill:#ff9800,stroke:#e65100,color:#fff
    style F fill:#2196f3,stroke:#1565c0,color:#fff
    style H fill:#4caf50,stroke:#2e7d32,color:#fff
```

### 3.2 Dependency Map

| Component | What | Used By |
|-----------|------|---------|
| **trimesh** | Mesh loading, face normals, ray casting, watertight checks | Overhang, Thin Wall, Manifold, Auto-Orient |
| **numpy** | Vector math, dot products, array operations | All 4 checks |
| **httpx** | Async HTTP client for slicer-service calls | Auto-Orient (optional) |
| **FastAPI** | REST API framework | All endpoints |
| **Pydantic** | Request/response data models | All endpoints |

### 3.3 Data Flow

```mermaid
sequenceDiagram
    participant Client
    participant DFM as DFM Service
    participant TM as trimesh (local)
    participant SS as Slicer Service

    Client->>DFM: POST /analyze (STL file + config)
    
    DFM->>TM: Load mesh from STL
    TM-->>DFM: trimesh.Trimesh object
    
    par Parallel Geometry Checks
        DFM->>DFM: analyze_overhangs(mesh, threshold)
        DFM->>DFM: check_thin_walls(mesh, limit)
        DFM->>DFM: check_manifold(mesh)
    end

    alt autoOrient = true
        loop For each candidate orientation
            DFM->>DFM: Rotate mesh → compute overhang %
            opt useSlicer = true
                DFM->>SS: POST /analyze (rotated STL)
                SS-->>DFM: printTimeSeconds + supportVolumeMm3
            end
        end
        DFM->>DFM: Rank candidates → select best
    end

    DFM->>DFM: Compute printability score + recommendations
    DFM-->>Client: DFMAnalysisResponse (JSON)
```

---

## 4. API Reference

### Base URL

```
http://localhost:8005
```

### 4.1 Health Check

```
GET /health
```

**Response:**
```json
{
    "status": "ok",
    "service": "dfm-service",
    "version": "2.0.0"
}
```

---

### 4.2 Full Analysis

```
POST /analyze
```

Runs all 4 DFM checks on the uploaded STL file.

**Request** (multipart/form-data):

| Field | Type | Default | Description |
|-------|------|---------|-------------|
| `file` | File | *required* | STL file to analyze |
| `overhangThreshold` | float | 45.0 | Overhang angle threshold in degrees |
| `thinWallLimit` | float | 0.4 | Minimum wall thickness in mm |
| `thinWallSamples` | int | 1000 | Number of surface samples for thin wall check |
| `autoOrient` | bool | false | Whether to run auto-orient analysis |
| `printerId` | string | "julia_basic" | Printer ID for slicer (auto-orient only) |
| `layerHeight` | float | 0.2 | Layer height in mm (auto-orient only) |
| `infillPercent` | int | 20 | Infill percentage (auto-orient only) |

**Response** (`DFMAnalysisResponse`):

```json
{
    "overhang": {
        "overhang_percentage": 32.5,
        "total_surface_area_mm2": 2400.0,
        "overhang_surface_area_mm2": 780.0,
        "threshold_angle_deg": 45.0,
        "total_face_count": 5120,
        "overhang_face_count": 1664
    },
    "auto_orient": null,
    "thin_wall": {
        "has_thin_walls": false,
        "min_wall_thickness_mm": 2.5,
        "thin_wall_percentage": 0.0,
        "limit_mm": 0.4,
        "sample_count": 987,
        "thin_sample_count": 0,
        "thin_regions": []
    },
    "manifold": {
        "is_manifold": true,
        "is_watertight": true,
        "has_volume": true,
        "has_inverted_normals": false,
        "hole_count": 0,
        "degenerate_face_count": 0,
        "volume_mm3": 5230.45,
        "triangle_count": 5120,
        "issues": ["No issues detected — mesh is valid for 3D printing."]
    },
    "printability_score": 0.9,
    "recommendations": [
        "ℹ️ Moderate overhang detected (32.5%). Consider enabling supports for best results."
    ]
}
```

**cURL Example:**

```bash
curl -X POST http://localhost:8005/analyze \
  -F "file=@model.stl" \
  -F "overhangThreshold=45" \
  -F "thinWallLimit=0.4" \
  -F "autoOrient=false"
```

---

### 4.3 Overhang Detection

```
POST /overhang
```

**Request** (multipart/form-data):

| Field | Type | Default | Description |
|-------|------|---------|-------------|
| `file` | File | *required* | STL file |
| `threshold` | float | 45.0 | Overhang angle threshold in degrees |

**Response** (`OverhangResult`):

```json
{
    "overhang_percentage": 28.3,
    "total_surface_area_mm2": 1200.0,
    "overhang_surface_area_mm2": 339.6,
    "threshold_angle_deg": 45.0,
    "total_face_count": 2048,
    "overhang_face_count": 580
}
```

---

### 4.4 Auto-Orient

```
POST /auto-orient
```

**Request** (multipart/form-data):

| Field | Type | Default | Description |
|-------|------|---------|-------------|
| `file` | File | *required* | STL file |
| `threshold` | float | 45.0 | Overhang angle threshold in degrees |
| `useSlicer` | bool | false | Use slicer-service for print time estimates |
| `printerId` | string | "julia_basic" | Printer ID for slicer |
| `layerHeight` | float | 0.2 | Layer height in mm |
| `infillPercent` | int | 20 | Infill percentage |

**Response** (`AutoOrientResult`):

```json
{
    "original_overhang_percentage": 45.2,
    "best_orientation": {
        "rotation_x_deg": 90.0,
        "rotation_y_deg": 0.0,
        "rotation_z_deg": 0.0,
        "overhang_percentage": 12.8,
        "estimated_print_time_sec": null,
        "support_volume_mm3": null,
        "composite_score": 0.0,
        "is_recommended": true
    },
    "candidates": [ "... sorted list of all evaluated orientations ..." ],
    "improvement_percent": 71.68
}
```

> **Performance Note**: Without slicer (`useSlicer=false`), auto-orient runs in **< 5 seconds**. With slicer, each candidate requires a full slice (5-30 sec each), so expect **1-6 minutes** for the full analysis.

---

### 4.5 Thin Wall Check

```
POST /thin-walls
```

**Request** (multipart/form-data):

| Field | Type | Default | Description |
|-------|------|---------|-------------|
| `file` | File | *required* | STL file |
| `limit` | float | 0.4 | Minimum wall thickness in mm |
| `samples` | int | 1000 | Number of surface sample points |

**Response** (`ThinWallResult`):

```json
{
    "has_thin_walls": true,
    "min_wall_thickness_mm": 0.25,
    "thin_wall_percentage": 8.5,
    "limit_mm": 0.4,
    "sample_count": 978,
    "thin_sample_count": 83,
    "thin_regions": [
        {"location": [12.5, -3.2, 8.0], "measured_thickness_mm": 0.25},
        {"location": [12.8, -3.1, 8.5], "measured_thickness_mm": 0.28}
    ]
}
```

---

### 4.6 Manifold Check

```
POST /manifold
```

**Request** (multipart/form-data):

| Field | Type | Default | Description |
|-------|------|---------|-------------|
| `file` | File | *required* | STL file |

**Response** (`ManifoldResult`):

```json
{
    "is_manifold": false,
    "is_watertight": false,
    "has_volume": true,
    "has_inverted_normals": false,
    "hole_count": 2,
    "degenerate_face_count": 0,
    "volume_mm3": 4500.0,
    "triangle_count": 3200,
    "issues": [
        "Mesh is not watertight — it has open boundaries (holes).",
        "Detected approximately 2 hole(s) in the mesh. Repair with Netfabb, MeshMixer, or your CAD software."
    ]
}
```

---

## 5. Algorithm Deep-Dive

### 5.1 Overhang Detection Algorithm

```
Input:  mesh (trimesh.Trimesh), threshold_angle (degrees)
Output: OverhangResult

1. Extract face_normals (N×3 unit vectors) and face_areas (N,)
2. Define build_direction = [0, 0, 1]  (Z-up)
3. For each face i:
   a. dot_i = face_normals[i] · build_direction
   b. angle_from_z_i = arccos(dot_i) in degrees
   c. overhang_limit = 180° - threshold_angle
   d. is_overhang[i] = (angle_from_z_i > overhang_limit)
4. Exclude build-plate faces:
   a. face_centroid_z < mesh_min_z + 0.1mm → on_plate
   b. final_overhang[i] = is_overhang[i] AND NOT on_plate[i]
5. overhang_area = Σ(face_areas[i] where final_overhang[i])
6. overhang_% = (overhang_area / total_area) × 100
```

**Angle diagram:**

```
        Z (up)
        |
        |  θ = 0° (pointing up, no overhang)
        |
   ─────┼───── θ = 90° (vertical face, borderline)
        |
        |  θ = 135° (45° overhang — at default threshold)
        |
        ▼  θ = 180° (pointing straight down, maximum overhang)
```

### 5.2 Auto-Orient Algorithm

```
Input:  stl_path, threshold_angle, slicer_url (optional)
Output: AutoOrientResult

1. Load original mesh, compute original_overhang_%
2. Generate candidate rotations:
   angles = [0°, 45°, 90°, 135°, 180°, 270°]
   candidates = [(rx, ry, 0) for rx in angles for ry in angles]  # up to 36 unique
3. For each candidate (rx, ry, rz):
   a. rotated_mesh = apply_rotation(mesh, rx, ry, rz)
   b. Place on build plate (translate so min_z = 0)
   c. overhang_% = analyze_overhangs(rotated_mesh)
   d. If slicer_url:
      - Export rotated mesh to temp STL
      - POST to slicer-service /analyze
      - Get print_time and support_volume
4. Compute composite scores:
   a. Normalize overhang % to [0, 1] range across candidates
   b. Normalize print time to [0, 1] range (if available)
   c. score = 0.6 × normalized_overhang + 0.4 × normalized_time
5. Sort by score (ascending), mark best as recommended
6. improvement = (original_% - best_%) / original_% × 100
```

### 5.3 Thin Wall Algorithm

```
Input:  mesh, limit_mm, sample_count
Output: ThinWallResult

1. Sample N points uniformly on mesh surface → (points, face_indices)
2. Get face normals at sampled points
3. For each sample point:
   a. ray_origin = point - normal × 0.01  (offset inward slightly)
   b. ray_direction = -normal  (shoot inward, opposite to outward normal)
   c. Cast ray → find intersection with mesh
   d. thickness = distance(ray_origin, hit_point)
4. Filter valid measurements (exclude misses and self-hits)
5. thin_mask = thickness < limit_mm
6. thin_% = count(thin_mask) / count(valid) × 100
7. Collect thin regions sorted by thickness (thinnest first, up to 20)
```

**Ray casting visualization:**

```
    Outside          Wall          Inside          Wall          Outside
    ─────────────│██████████│──────────────│██████████│─────────────
                 │          │              │          │
         ←───── ray origin  ◄──────────────► hit point
                 │          │   thickness  │          │
                 │  face    │              │ opposite │
                 │  normal→ │              │   wall   │
```

### 5.4 Manifold Check Algorithm

```
Input:  mesh (trimesh.Trimesh)
Output: ManifoldResult

1. Watertight check:     mesh.is_watertight → bool
2. Volume check:         mesh.is_volume + mesh.volume → float
3. Winding consistency:  mesh.is_winding_consistent → bool (inverted normals?)
4. Degenerate faces:     count(face_areas < 1e-10) → int
5. Boundary edges:       count edges shared by only 1 face → estimate hole_count
6. Manifold verdict:     watertight AND consistent_winding AND no_degenerates
7. Compile issues list with human-readable descriptions
```

---

## 6. Data Models

### 6.1 Response Models

#### OverhangResult

| Field | Type | Description |
|-------|------|-------------|
| `overhang_percentage` | float | % of surface area that is overhanging (0-100) |
| `total_surface_area_mm2` | float | Total mesh surface area in mm² |
| `overhang_surface_area_mm2` | float | Overhanging surface area in mm² |
| `threshold_angle_deg` | float | Threshold angle used (degrees from vertical) |
| `total_face_count` | int | Total triangles in mesh |
| `overhang_face_count` | int | Triangles classified as overhanging |

#### OrientationCandidate

| Field | Type | Description |
|-------|------|-------------|
| `rotation_x_deg` | float | X-axis rotation in degrees |
| `rotation_y_deg` | float | Y-axis rotation in degrees |
| `rotation_z_deg` | float | Z-axis rotation in degrees |
| `overhang_percentage` | float | Overhang % at this orientation |
| `estimated_print_time_sec` | float? | Print time from slicer (if used) |
| `support_volume_mm3` | float? | Support volume from slicer (if used) |
| `composite_score` | float | Ranking score (lower = better) |
| `is_recommended` | bool | True for the best orientation |

#### AutoOrientResult

| Field | Type | Description |
|-------|------|-------------|
| `original_overhang_percentage` | float | Overhang % at original orientation |
| `best_orientation` | OrientationCandidate | The recommended orientation |
| `candidates` | List[OrientationCandidate] | All evaluated orientations, sorted |
| `improvement_percent` | float | Overhang reduction (0-100) |

#### ThinRegion

| Field | Type | Description |
|-------|------|-------------|
| `location` | List[float] | [x, y, z] centroid of thin region (mm) |
| `measured_thickness_mm` | float | Wall thickness at this location |

#### ThinWallResult

| Field | Type | Description |
|-------|------|-------------|
| `has_thin_walls` | bool | Whether any thin features were found |
| `min_wall_thickness_mm` | float | Minimum thickness measured (mm) |
| `thin_wall_percentage` | float | % of samples below limit (0-100) |
| `limit_mm` | float | Thickness limit used (mm) |
| `sample_count` | int | Valid samples analyzed |
| `thin_sample_count` | int | Samples below limit |
| `thin_regions` | List[ThinRegion] | Up to 20 thin region locations |

#### ManifoldResult

| Field | Type | Description |
|-------|------|-------------|
| `is_manifold` | bool | Overall manifold status |
| `is_watertight` | bool | No boundary edges |
| `has_volume` | bool | Encloses valid volume |
| `has_inverted_normals` | bool | Inconsistent face winding |
| `hole_count` | int | Estimated number of holes |
| `degenerate_face_count` | int | Zero-area triangle count |
| `volume_mm3` | float | Mesh volume (may be negative) |
| `triangle_count` | int | Total triangles |
| `issues` | List[str] | Human-readable issue list |

#### DFMAnalysisResponse (Full Analysis)

| Field | Type | Description |
|-------|------|-------------|
| `overhang` | OverhangResult | Overhang detection results |
| `auto_orient` | AutoOrientResult? | Auto-orient (null if not requested) |
| `thin_wall` | ThinWallResult | Thin wall check results |
| `manifold` | ManifoldResult | Manifold check results |
| `printability_score` | float | 0.0 (unprintable) to 1.0 (perfect) |
| `recommendations` | List[str] | Actionable recommendations |

### 6.2 Printability Score Calculation

The printability score starts at 1.0 and is reduced based on issues found:

| Condition | Score Penalty |
|-----------|---------------|
| Non-manifold mesh | -0.40 |
| High overhang (>50%) | -0.25 |
| Significant thin walls (>20% of samples) | -0.20 |
| Moderate overhang (25-50%) | -0.10 |
| Inverted normals | -0.10 |
| Some thin walls (5-20%) | -0.10 |
| Degenerate faces | -0.05 |
| Minor thin walls (<5%) | -0.05 |

Score is clamped to [0.0, 1.0].

---

## 7. Configuration Reference

### 7.1 Environment Variables

| Variable | Default | Description |
|----------|---------|-------------|
| `SLICER_SERVICE_URL` | `http://localhost:8002` | URL of the slicer-service for auto-orient |

### 7.2 Default Parameters

| Parameter | Default | Range | Description |
|-----------|---------|-------|-------------|
| `overhangThreshold` | 45.0° | 0-90° | Faces angled more than this from vertical are overhangs |
| `thinWallLimit` | 0.4 mm | 0.1-2.0 mm | Minimum acceptable wall thickness |
| `thinWallSamples` | 1000 | 100-10000 | Number of surface points to sample |
| `autoOrient` | false | true/false | Whether to run auto-orient |

### 7.3 Recommended Settings Per Printer

| Printer Family | Nozzle | Thin Wall Limit | Notes |
|----------------|--------|-----------------|-------|
| Julia Basic/Extended/Advanced/Plus | 0.4 mm | 0.4 mm | Standard nozzle |
| Snowflake | 0.4 mm | 0.4 mm | Standard nozzle |
| Julia Pro Single/Dual | 0.6 mm | 0.6 mm | Larger nozzle |
| Twin Dragon 600 | 0.6 mm | 0.6 mm | Larger nozzle |
| Volterra Dual | 0.6 mm | 0.6 mm | Larger nozzle |

---

## 8. Slicer Service Integration

### 8.1 Which Checks Use the Slicer

| DFM Check | Slicer Required? | What It Gets |
|-----------|-------------------|--------------|
| Overhang Detection | ❌ No | Pure geometry (trimesh) |
| Auto-Orient | ⚡ Optional | `printTimeSeconds`, `supportVolumeMm3` per orientation |
| Thin Wall Check | ❌ No | Pure geometry (trimesh) |
| Manifold Check | ❌ No | Pure geometry (trimesh) |

### 8.2 Slicer API Call (Auto-Orient)

For each candidate orientation, the DFM service:

1. Rotates the mesh using the candidate Euler angles
2. Places it on the build plate (Z=0)
3. Exports to a temporary STL file
4. Calls `POST /analyze` on the slicer-service:

```
POST http://localhost:8002/analyze
Content-Type: multipart/form-data

file:             rotated.stl
printerId:        julia_basic
infillPercent:    20
layerHeight:      0.2
qualityType:      normal
supportEnabled:   true
```

5. Extracts `printTimeSeconds` and `supportVolumeMm3` from the response
6. Cleans up the temp file

### 8.3 Slicer Response Schema (from slicer-service)

```json
{
    "geometry": {
        "volumeMm3": 5230.45,
        "surfaceAreaMm2": 2400.0,
        "boundingBox": [30.0, 25.0, 40.0],
        "triangleCount": 5120,
        "isManifold": true
    },
    "slicer": {
        "printTimeSeconds": 7200,
        "filamentGrams": 45.2,
        "filamentMeters": 15.3,
        "massGrams": 45.2,
        "layers": 200,
        "supportVolumeMm3": 1200.0,
        "infillVolumeMm3": 3500.0,
        "shellVolumeMm3": 800.0
    }
}
```

---

## 9. Examples & Edge Cases

### 9.1 Example: Simple Cube

A 20×20×20mm cube sitting flat on the build plate:

| Check | Expected Result |
|-------|-----------------|
| Overhang | ~0% — no faces point significantly downward (except the bottom on the plate) |
| Auto-Orient | Minimal improvement — cube is symmetric |
| Thin Wall | No thin walls — 20mm thick in every direction |
| Manifold | ✅ Perfectly manifold |

### 9.2 Example: Sphere

A 20mm diameter sphere:

| Check | Expected Result |
|-------|-----------------|
| Overhang | ~25-35% — lower hemisphere has overhanging faces |
| Auto-Orient | No improvement — sphere is rotationally symmetric |
| Thin Wall | No thin walls — solid sphere |
| Manifold | ✅ Manifold |

### 9.3 Example: T-Shaped Bracket (Common DFM Challenge)

A T-shaped part with the top crossbar overhanging:

| Check | Expected Result |
|-------|-----------------|
| Overhang | 40-60% — bottom of crossbar is a large flat overhang |
| Auto-Orient | Significant improvement — rotating 90° may eliminate overhang |
| Thin Wall | Depends on design — thin ribs may be flagged |
| Manifold | Usually ✅ if exported cleanly from CAD |

### 9.4 Edge Cases

| Case | Behavior |
|------|----------|
| **Empty/corrupt STL** | Returns HTTP 400: "Failed to parse STL file" |
| **Non-STL file** | Returns HTTP 400: "Only STL files are supported" |
| **Zero-volume mesh** | Manifold check flags `has_volume: false` |
| **Very large mesh (>1M triangles)** | Works but may be slow (>10 sec for thin wall check) |
| **Mesh with holes** | Manifold check catches it; thin wall check may have ray misses |
| **Inverted normals** | Manifold check catches it; overhang results may be incorrect |

---

## 10. Development & Testing

### 10.1 Project Structure

```
apps/dfm/
├── main.py          # FastAPI app with 5 endpoints
├── dfm_logic.py     # Core analysis engine (4 functions)
├── models.py        # Pydantic data models
├── test_dfm.py      # Unit tests
├── pyproject.toml   # Dependencies
├── DFM_Document.md  # This documentation
└── .venv/           # Virtual environment
```

### 10.2 Setup

```bash
cd fracktal-ops/apps/dfm

# Create virtual environment
uv venv
source .venv/bin/activate

# Install dependencies
uv sync
```

### 10.3 Running Tests

```bash
# Run all tests
python -m pytest test_dfm.py -v

# Run specific test class
python -m pytest test_dfm.py::TestOverhangDetection -v
python -m pytest test_dfm.py::TestThinWallCheck -v
python -m pytest test_dfm.py::TestManifoldCheck -v
python -m pytest test_dfm.py::TestAutoOrient -v
```

### 10.4 Running the Service

```bash
# Development mode with auto-reload
python main.py

# Or using uvicorn directly
uvicorn main:app --host 0.0.0.0 --port 8005 --reload
```

### 10.5 Testing with cURL

```bash
# Health check
curl http://localhost:8005/health

# Full analysis
curl -X POST http://localhost:8005/analyze \
  -F "file=@test_model.stl" \
  -F "overhangThreshold=45" \
  -F "thinWallLimit=0.4"

# Overhang only
curl -X POST http://localhost:8005/overhang \
  -F "file=@test_model.stl" \
  -F "threshold=45"

# Manifold only
curl -X POST http://localhost:8005/manifold \
  -F "file=@test_model.stl"

# Thin walls only
curl -X POST http://localhost:8005/thin-walls \
  -F "file=@test_model.stl" \
  -F "limit=0.4"

# Auto-orient (geometry only — fast)
curl -X POST http://localhost:8005/auto-orient \
  -F "file=@test_model.stl" \
  -F "threshold=45" \
  -F "useSlicer=false"

# Auto-orient (with slicer — slow but accurate)
curl -X POST http://localhost:8005/auto-orient \
  -F "file=@test_model.stl" \
  -F "threshold=45" \
  -F "useSlicer=true" \
  -F "printerId=julia_basic"
```

---

## 11. Deployment

### 11.1 Docker

The DFM service can be containerized alongside the slicer-service:

```dockerfile
FROM python:3.12-slim

WORKDIR /app
COPY . .

RUN pip install --no-cache-dir .

ENV SLICER_SERVICE_URL=http://slicer-service:8002

EXPOSE 8005
CMD ["uvicorn", "main:app", "--host", "0.0.0.0", "--port", "8005"]
```

### 11.2 Docker Compose Integration

```yaml
services:
  dfm-service:
    build: ./apps/dfm
    ports:
      - "8005:8005"
    environment:
      - SLICER_SERVICE_URL=http://slicer-service:8002
    depends_on:
      - slicer-service

  slicer-service:
    build: ./apps/slicer-service
    ports:
      - "8002:8003"
```

### 11.3 Service Dependencies

```mermaid
graph LR
    DFM["DFM Service\n:8005"] -->|"auto-orient only"| SLICER["Slicer Service\n:8002"]
    SLICER -->|"uses"| CURA["CuraEngine Binary"]
    
    style DFM fill:#ff9800,stroke:#e65100,color:#fff
    style SLICER fill:#2196f3,stroke:#1565c0,color:#fff
    style CURA fill:#9e9e9e,stroke:#616161,color:#fff
```

---

> **End of Document**  
> DFM Service v2.0 — Fracktal OPS  
> Solving 4 core 3D printing manufacturability problems: Overhang Detection, Auto-Orient, Thin Wall Check, Manifold Validation.
