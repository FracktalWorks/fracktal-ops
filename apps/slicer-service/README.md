# Slicer Service

A high-performance FastAPI microservice responsible for 3D model geometry analysis and deterministic slicing via CuraEngine.

---

## 1. Overview & Architecture

The service exposes two primary endpoints:
- `GET /health`: Probes container health and executable availability of `CURA_ENGINE_BIN`.
- `POST /analyze`: Performs preflight mesh analysis, executes the **FC-2 Mesh Complexity Pre-Gate**, and slices the model via CuraEngine in a worker thread (`asyncio.to_thread`) to preserve event-loop responsiveness.

---

## 2. FC-2 Mesh Complexity Pre-Gate

### Why the Pre-Gate Runs Before CuraEngine
CuraEngine subprocess execution is CPU- and memory-intensive. Historical production incidents demonstrated two pathological mesh conditions:
1. **Dirty / Non-Watertight Meshes**: CuraEngine's `stitch()` phase closing holes up to 10mm scales $O(n^3)$ in open polyline count. Dirty meshes with >43k triangles take 50–83 seconds on CPU.
2. **Support-Complexity Explosion (Production Incident #232)**: An ~81,920-triangle watertight organic mesh with Gaussian surface noise generated over 15,000 boundary edges and thousands of overhang islands. When sliced with tree supports, support generation stalled on Cloud Run vCPUs and exceeded the 180s timeout (`504 Gateway Timeout`).

The **FC-2 Pre-Gate** evaluates geometric signals **immediately after file upload and before CuraEngine is ever spawned**, immediately rejecting unsupported or pathological models with HTTP 413 or 422 and machine-readable error details.

### Pre-Gate Order of Operations
```text
1. Content-Length Header Check
   └─ If > 50MB (max_file_size_bytes) ──> Reject HTTP 413 (FILE_TOO_LARGE)

2. Stream File to Temp STL
   └─ While reading chunks, if bytes > 50MB ──> Reject HTTP 413 (FILE_TOO_LARGE)

3. Pre-Load Triangle Ceiling (check_mesh_complexity_preload)
   └─ Reads 84-byte binary STL header or streams ASCII lines
   └─ If declared triangles > 3,000,000 ──> Reject HTTP 422 (MESH_COMPLEXITY_LIMIT_EXCEEDED)

4. Load & Validate Mesh (trimesh.load)
   └─ Rejects empty or corrupted geometry

5. Bounded Repair (optional, attempt_bounded_repair)
   └─ If non-watertight with tiny open edge ratio (<0.001), attempts bounded topological repair

6. Geometric Analysis (analyze_geometry_from_mesh)
   └─ Measures: triangleCount, vertexCount, boundingBox, surfaceAreaMm2, volumeMm3, isManifold, fileSizeBytes

7. FC-2 Feasibility Checks (check_slicing_feasibility)
   ├─ If triangleCount > max_triangles (3,000,000) ──> Reject HTTP 422 (MESH_COMPLEXITY_LIMIT_EXCEEDED)
   ├─ If vertexCount > max_vertices (1,500,000) ──> Reject HTTP 422 (MESH_VERTEX_LIMIT_EXCEEDED)
   ├─ If NOT watertight AND triangleCount > non_watertight_triangle_limit (20,000) ──> Reject HTTP 422 (MESH_NON_WATERTIGHT_LIMIT_EXCEEDED)
   └─ If supportEnabled:
        └─ Evaluates multi-signal support complexity:
           - Overhang faces (Z < -0.5, >60° overhang)
           - Boundary edges between overhang and non-overhang
           - Roughness ratio (boundary_edges / overhang_faces)
           - Composite complexity score: (boundary_edges * overhang_faces) / 100,000
        └─ If mode in ('provisional', 'enforce') and score > 5,000.0 ──> Reject HTTP 422 (SUPPORT_COMPLEXITY_EXCEEDED)

8. Complexity Classification (classify_mesh_complexity)
   └─ Classifies as 'normal', 'high', or 'rejected'
   └─ Emits structured observability log: fc2_gate_evaluation

9. CuraEngine Slicing (slice_object)
   └─ Applies accepted auto-orient rotations (Rz * Ry * Rx)
   └─ Grounds unrotated or rotated mesh so lowest point touches Z=0
   └─ Executes subprocess with wall-clock timeout (60s default, 180s with support)
   └─ On TimeoutExpired ──> Clean up temp G-code, return HTTP 504 (SLICER_TIMEOUT)
   └─ On Process Error ──> Clean up temp G-code, return HTTP 500

10. Output Parsing & Temp File Sweep (parse_print_statistics)
    └─ Parses filament meters, mass, layer count, wall/infill/support print times
    └─ Deletes temp G-code and rotated/uploaded STLs in try/finally
```

---

## 3. Configuration Variables & Defaults

All thresholds are configurable via typed `MeshGateConfig` and environment variables.

| Environment Variable | Fallback Keys | Default | Unit | Production Rationale & Evidence |
|---|---|---|---|---|
| `SLICER_MAX_TRIANGLES` | `MAX_TRIANGLES` | `3000000` | count | Bounds parent process RAM during `trimesh.load` and child memory. Legitimate sub-50MB STLs rarely exceed 1,000,000 faces. |
| `SLICER_MAX_FILE_SIZE_BYTES` | `MAX_FILE_SIZE_BYTES`, `MAX_UPLOAD_BYTES` | `50000000` | bytes (50MB) | Matches Supabase upload bucket limit and backend product upload cap. |
| `SLICER_MAX_VERTICES` | `MAX_VERTICES` | `1500000` | count | For closed 2-manifold triangular meshes, Euler characteristic yields $F \approx 2V$. 3M faces corresponds to ~1.5M vertices. Prevents abnormal vertex allocations. |
| `SLICER_NON_WATERTIGHT_TRIANGLES` | `NON_WATERTIGHT_TRIANGLE_LIMIT` | `20000` | count | CuraEngine `stitch()` scales $O(n^3)$ on leaky meshes. Dirty 43k-triangle meshes take 50–83s in research corpus. |
| `SLICE_TIMEOUT_S` | `SLICER_TIMEOUT_S` | `60` | seconds | Median legitimate slice takes 1.5s; 99th percentile without supports takes <12s. 60s protects against hangs. |
| `SLICE_TIMEOUT_SUPPORT_S` | - | `180` | seconds | Tree supports increase slicing duration by ~3x. 180s allows legitimate support-heavy parts while staying below backend 300s timeout. |
| `REQUEST_DEADLINE_S` | - | `240` | seconds | Cloud Run deploy timeout (`--timeout=240s`). Leaves headroom above slicer timeout. |
| `SUPPORT_COMPLEXITY_MODE` | - | `shadow` | enum | Rollout mode: `shadow` (log only), `provisional` (route to manual review via HTTP 422), or `enforce` (hard gate). |
| `SUPPORT_COMPLEXITY_SCORE_THRESHOLD` | - | `5000.0` | float | Composite score $(B \times F_{ov}) / 100,000$. Incident #232 measured ~8,300+ score. |
| `SUPPORT_COMPLEXITY_MIN_TRIANGLES` | - | `40000` | count | Minimum triangle count before overhang risk evaluation triggers. |
| `SUPPORT_COMPLEXITY_MIN_OVERHANG_FACES` | - | `10000` | count | Minimum downward-facing triangles ($Z < -0.5$) to evaluate. |
| `SUPPORT_COMPLEXITY_MIN_BOUNDARY_EDGES` | - | `15000` | count | Minimum overhang boundary edges indicating fragmented support islands. |
| `SUPPORT_COMPLEXITY_MIN_ROUGHNESS` | - | `0.8` | ratio | Boundary edges per overhang face ($B / F_{ov}$). Smooth spheres measure $<0.05$; incident #232 measured $>1.5$. |

---

## 4. Complexity Classification

The classification is deterministic and returned in error responses and telemetry:
- **`normal`**: Mesh is watertight, under 40k triangles, under 25MB, with low overhang roughness. Slices rapidly (<5s).
- **`high`**: Valid mesh with elevated triangle count (40k–3M), non-watertight under 20k triangles, or complex overhangs. Slices with warning telemetry.
- **`rejected`**: Exceeds hard triangle ceiling (>3M), vertex ceiling (>1.5M), file size (>50MB), non-watertight ceiling (>20k), or support complexity in provisional/enforce mode. CuraEngine is **never** invoked.

---

## 5. Machine-Readable Error Responses

All rejections and timeouts return machine-readable structured payloads.

### Rejection Example: Mesh Triangle Ceiling Exceeded (HTTP 422)
```json
{
  "error_code": "MESH_COMPLEXITY_LIMIT_EXCEEDED",
  "message": "This mesh has 3,500,000 triangles, above the 3,000,000-triangle limit this service can slice — please simplify/decimate the mesh, or contact support if this is a legitimate part that needs to be quoted.",
  "detail": "This mesh has 3,500,000 triangles, above the 3,000,000-triangle limit this service can slice — please simplify/decimate the mesh, or contact support if this is a legitimate part that needs to be quoted.",
  "measured_values": {
    "triangle_count": 3500000,
    "vertex_count": 1750000,
    "file_size_bytes": 175000000,
    "is_watertight": true
  },
  "configured_limits": {
    "max_triangles": 3000000,
    "max_vertices": 1500000,
    "max_file_size_bytes": 50000000,
    "non_watertight_triangle_limit": 20000
  },
  "complexity_classification": "rejected",
  "remediation": "Please decimate or simplify the mesh in your CAD or 3D modeling tool."
}
```

### Rejection Example: Support-Complexity Intercept (HTTP 422)
Headers: `X-Slicer-Decision: provisional`, `X-Slicer-Reason: support_complexity`
```json
{
  "error_code": "SUPPORT_COMPLEXITY_EXCEEDED",
  "message": "This part takes too long to slice automatically with these settings, so it needs a manual review.",
  "detail": "This part takes too long to slice automatically with these settings, so it needs a manual review.",
  "measured_values": {
    "triangle_count": 81920,
    "overhang_face_count": 24108,
    "overhang_boundary_edge_count": 26412,
    "roughness": 1.095,
    "complexity_score": 6367.4,
    "is_watertight": true
  },
  "configured_limits": {
    "max_triangles": 3000000,
    "support_complexity_score_threshold": 5000.0,
    "support_complexity_min_triangles": 40000,
    "support_complexity_min_overhang_faces": 10000,
    "support_complexity_min_boundary_edges": 15000,
    "support_complexity_min_roughness": 0.8
  },
  "complexity_classification": "rejected",
  "remediation": "This part has complex overhang regions that take too long to slice automatically. Consider re-orienting the model or contacting support for manual review."
}
```

### Timeout Example: Slicer Execution Timeout (HTTP 504)
```json
{
  "error_code": "SLICER_TIMEOUT",
  "message": "CuraEngine did not finish within 180s -- the model is likely too complex or the geometry has a problem.",
  "detail": "CuraEngine did not finish within 180s -- the model is likely too complex or the geometry has a problem (e.g. degenerate faces from format conversion). Command: /app/bin/CuraEngine slice ...",
  "measured_values": {
    "slice_timeout_seconds": 180
  },
  "configured_limits": {
    "slice_timeout_seconds": 180
  },
  "complexity_classification": "high",
  "remediation": "Try disabling supports or simplifying intricate features that may cause the slicer to stall."
}
```

---

## 6. Observability & Logging

Structured log entries are rendered directly through the production `uvicorn` logger for Cloud Run ingestion.

1. **Pre-Gate Evaluation**:
   ```text
   fc2_gate_evaluation request_id=req-123 file_name=bracket.stl triangles=12400 vertices=6200 file_size=620000 is_watertight=True classification=normal decision=allow reason="Pre-gate passed"
   ```
2. **Support Complexity Evaluation**:
   ```text
   support_complexity_evaluation request_id=req-123 triangles=81920 overhang_faces=24108 overhang_face_ratio=0.2943 overhang_area_mm2=4821.50 overhang_area_ratio=0.3120 boundary_edges=26412 roughness=1.0956 score=6367.44 decision=provisional mode=provisional reason="High support complexity" rotation=(0,0,0)
   ```
3. **Execution Outcome**:
   ```text
   fc2_slice_outcome request_id=req-123 outcome=success slice_duration_s=2.45 triangles=12400 file_size=620000 classification=normal reason="Slice completed"
   ```

---

## 7. Operator Remediation Guide

When a customer part is rejected by FC-2:
1. **`MESH_COMPLEXITY_LIMIT_EXCEEDED` (>3M triangles)**: Customer should use polygon reduction / decimation in Blender, Meshmixer, or CAD export settings to export under 1,000,000 triangles.
2. **`MESH_NON_WATERTIGHT_LIMIT_EXCEEDED` (>20k triangles with gaps)**: Customer must close open boundaries or fix self-intersections in CAD before upload.
3. **`SUPPORT_COMPLEXITY_EXCEEDED`**: In `provisional` mode, the backend automatically routes the quote to application engineers for review without failing the customer or tripping the circuit breaker. Engineers can optimize part orientation or slice with customized Cura parameters.
4. **`FILE_TOO_LARGE` (>50MB)**: Customer should re-export with binary STL formatting rather than ASCII, or reduce mesh density.

