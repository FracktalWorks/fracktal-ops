"""
DFM Logic — Core Analysis Engine
==================================
Implements the 4 core DFM checks for 3D printing manufacturability:

  1. analyze_overhangs()  — detect overhanging surfaces and compute %
  2. auto_orient()        — find optimal print orientation to reduce overhangs
  3. check_thin_walls()   — ensure no features thinner than a minimum limit
  4. check_manifold()     — validate mesh integrity (watertight, no holes, etc.)

Dependencies:
  - trimesh: mesh loading and geometry analysis
  - numpy: vector math for face normals, angles, ray casting
  - httpx: async HTTP client for slicer-service calls (auto-orient only)
"""

import asyncio
import math
import tempfile
import os
from typing import List, Optional, Dict, Any, Tuple

import numpy as np
import trimesh

from models import (
    OverhangResult,
    OrientationCandidate,
    AutoOrientResult,
    ThinRegion,
    ThinWallResult,
    ManifoldResult,
)


def ensure_nonempty_mesh(mesh: trimesh.Trimesh, context: str = "uploaded file") -> None:
    """trimesh.load() can succeed but return a mesh with zero vertices (e.g. a
    corrupted/empty STL export) — mesh.bounds is then None, and every check
    below subscripts it directly (mesh.bounds[0][2] etc.), which crashes with
    a raw 'NoneType' object is not subscriptable instead of a clear error.
    Call this right after loading any mesh from user input."""
    if mesh.bounds is None or len(mesh.vertices) == 0:
        raise ValueError(
            f"The {context} has no valid geometry (empty or corrupted mesh) — "
            "re-export the STL and try again."
        )


# ═══════════════════════════════════════════════════════════════════════════════
# 1. OVERHANG DETECTION
# ═══════════════════════════════════════════════════════════════════════════════

def analyze_overhangs(
    mesh: trimesh.Trimesh,
    threshold_angle_deg: float = 45.0,
) -> OverhangResult:
    """
    Analyze the mesh for overhanging surfaces.

    An overhanging face is one whose normal points significantly downward —
    specifically, where the angle between the face normal and the build
    direction (positive Z) exceeds (180° - threshold_angle_deg).

    In FDM 3D printing, faces angled more than ~45° from vertical
    (i.e. the face normal makes an angle > 135° with the Z-up vector)
    require support material.

    Algorithm:
        1. Get all face normals (unit vectors).
        2. Compute the dot product of each normal with [0, 0, 1] (Z-up).
        3. dot < 0 means the face points downward.
        4. angle_from_z = arccos(dot). A face is overhanging if
           angle_from_z > (180° - threshold_angle_deg).
        5. Weight by face area to get the overhanging surface area percentage.

    Args:
        mesh: A trimesh.Trimesh object.
        threshold_angle_deg: Overhang angle threshold in degrees.
            Default 45° — faces angled more than 45° from vertical are flagged.

    Returns:
        OverhangResult with overhang percentage, areas, and face counts.
    """
    face_normals = mesh.face_normals  # (N, 3) unit vectors
    face_areas = mesh.area_faces      # (N,) area of each face

    # Build direction is Z-up
    build_direction = np.array([0.0, 0.0, 1.0])

    # Dot product of each face normal with Z-up
    # dot = 1.0 → face points straight up (no overhang)
    # dot = 0.0 → face is vertical (borderline)
    # dot = -1.0 → face points straight down (maximum overhang)
    dots = np.dot(face_normals, build_direction)

    # Clamp to [-1, 1] for numerical safety
    dots = np.clip(dots, -1.0, 1.0)

    # Angle of each face normal from the Z-up vector (in degrees)
    angles_from_z_deg = np.degrees(np.arccos(dots))

    # A face is overhanging if its normal points downward enough:
    # angle_from_z > (180 - threshold) means the face is tilted beyond threshold
    # from vertical. For threshold=45°, this means angle_from_z > 135°.
    overhang_angle_limit = 180.0 - threshold_angle_deg
    overhang_mask = angles_from_z_deg > overhang_angle_limit

    # Exclude bottom-touching faces (faces that sit on the build plate)
    # These are faces pointing straight down at Z ≈ mesh minimum Z
    # We don't count them as overhangs since they rest on the plate.
    face_centroids = mesh.triangles_center  # (N, 3)
    min_z = mesh.bounds[0][2]
    on_plate_tolerance = 0.1  # mm
    on_plate_mask = face_centroids[:, 2] < (min_z + on_plate_tolerance)

    # Final overhang mask: overhanging AND not on the build plate
    final_overhang_mask = overhang_mask & ~on_plate_mask

    total_surface_area = float(np.sum(face_areas))
    overhang_surface_area = float(np.sum(face_areas[final_overhang_mask]))

    if total_surface_area > 0:
        overhang_percentage = (overhang_surface_area / total_surface_area) * 100.0
    else:
        overhang_percentage = 0.0

    return OverhangResult(
        overhang_percentage=round(overhang_percentage, 2),
        total_surface_area_mm2=round(total_surface_area, 2),
        overhang_surface_area_mm2=round(overhang_surface_area, 2),
        threshold_angle_deg=threshold_angle_deg,
        total_face_count=len(face_normals),
        overhang_face_count=int(np.sum(final_overhang_mask)),
    )


# ═══════════════════════════════════════════════════════════════════════════════
# 2. AUTO-ORIENT
# ═══════════════════════════════════════════════════════════════════════════════

def _rotation_matrix(rx_deg: float, ry_deg: float, rz_deg: float) -> np.ndarray:
    """Build a 4×4 rotation matrix from Euler angles (degrees) in XYZ order."""
    rx = math.radians(rx_deg)
    ry = math.radians(ry_deg)
    rz = math.radians(rz_deg)

    # Rotation around X
    cx, sx = math.cos(rx), math.sin(rx)
    Rx = np.array([
        [1, 0, 0, 0],
        [0, cx, -sx, 0],
        [0, sx, cx, 0],
        [0, 0, 0, 1],
    ])

    # Rotation around Y
    cy, sy = math.cos(ry), math.sin(ry)
    Ry = np.array([
        [cy, 0, sy, 0],
        [0, 1, 0, 0],
        [-sy, 0, cy, 0],
        [0, 0, 0, 1],
    ])

    # Rotation around Z
    cz, sz = math.cos(rz), math.sin(rz)
    Rz = np.array([
        [cz, -sz, 0, 0],
        [sz, cz, 0, 0],
        [0, 0, 1, 0],
        [0, 0, 0, 1],
    ])

    return Rz @ Ry @ Rx


def _generate_candidate_rotations(mesh: trimesh.Trimesh) -> List[Dict[str, float]]:
    """
    Generate a set of candidate orientations to evaluate.
    
    Instead of fixed angles, we find the largest planar surfaces on the mesh
    and generate rotations that align them flat against the build plate (Z=0).
    """
    import trimesh.transformations as tf
    
    candidates = [{"rx": 0.0, "ry": 0.0, "rz": 0.0}]
    seen = {(0.0, 0.0, 0.0)}
    
    # 1. Group faces by rounded normal
    normals = np.round(mesh.face_normals, decimals=3)
    unique_normals, inverse_indices = np.unique(normals, axis=0, return_inverse=True)
    
    # 2. Sum areas for each unique normal
    area_sums = np.zeros(len(unique_normals))
    np.add.at(area_sums, inverse_indices, mesh.area_faces)
    
    # 3. Sort by area descending and take top N
    top_n = 6
    sorted_indices = np.argsort(area_sums)[::-1]
    best_normals = unique_normals[sorted_indices[:top_n]]
    
    target_down = np.array([0.0, 0.0, -1.0])
    
    for n in best_normals:
        norm = np.linalg.norm(n)
        if norm < 1e-6:
            continue
        n_unit = n / norm
        
        # Matrix to align the face normal to point straight down
        matrix = trimesh.geometry.align_vectors(n_unit, target_down)
        
        # Extract Euler angles
        angles = tf.euler_from_matrix(matrix, 'sxyz')
        rx, ry, rz = np.degrees(angles)
        
        rx_r = round(rx) % 360
        ry_r = round(ry) % 360
        rz_r = round(rz) % 360
        
        key = (rx_r, ry_r, rz_r)
        if key not in seen:
            seen.add(key)
            candidates.append({"rx": float(rx_r), "ry": float(ry_r), "rz": float(rz_r)})

    # Add the standard 45-degree incremental fallbacks to ensure organic shapes are also covered
    fallback_angles = [0, 45, 90, 135, 180, 270]
    for rx in fallback_angles:
        for ry in fallback_angles:
            key = (rx, ry, 0.0)
            if key not in seen:
                seen.add(key)
                candidates.append({"rx": float(rx), "ry": float(ry), "rz": 0.0})

    return candidates


def _place_on_build_plate(mesh: trimesh.Trimesh) -> trimesh.Trimesh:
    """
    Translate the mesh so its lowest Z point sits at Z=0 (on the build plate).
    """
    min_z = mesh.bounds[0][2]
    if min_z != 0.0:
        mesh.apply_translation([0, 0, -min_z])
    return mesh


async def auto_orient(
    stl_path: str,
    threshold_angle_deg: float = 45.0,
    slicer_service_url: Optional[str] = None,
    slicer_config: Optional[Dict[str, Any]] = None,
) -> AutoOrientResult:
    """
    Find the optimal print orientation to minimize overhangs and print time.

    Algorithm:
        1. Load the original mesh and compute its overhang %.
        2. Generate N candidate rotations (combinations of X and Y axis rotations).
        3. For each candidate:
           a. Rotate the mesh by the candidate angles.
           b. Place it on the build plate (Z=0).
           c. Compute overhang %.
           d. (Optional) If slicer_service_url is provided, export the rotated
              mesh to a temp STL and call POST /analyze to get print time +
              support volume.
        4. Rank candidates by composite score:
           - If slicer data: 0.6 × normalized_overhang + 0.4 × normalized_time
           - If no slicer data: 1.0 × overhang_percentage
        5. Return the best orientation and all candidates.

    Args:
        stl_path: Path to the original STL file.
        threshold_angle_deg: Overhang angle threshold.
        slicer_service_url: Optional URL of the slicer-service (e.g. http://localhost:8002).
            If provided, each candidate orientation will be sliced to get print time.
        slicer_config: Optional slicer configuration dict (printerId, layerHeight, etc.).

    Returns:
        AutoOrientResult with the best orientation and all candidates.
    """
    import httpx

    original_mesh = trimesh.load(stl_path, force="mesh")
    ensure_nonempty_mesh(original_mesh, "STL file")

    # Compute original overhang
    original_result = analyze_overhangs(original_mesh.copy(), threshold_angle_deg)
    original_overhang = original_result.overhang_percentage

    # ── Pass 1: cheap, local, geometry-only overhang score for every candidate ──
    # (rotation + overhang analysis is fast trimesh/numpy math — no slicer involved)
    rotation_defs = _generate_candidate_rotations(original_mesh)
    geo_results: List[Tuple[dict, "trimesh.Trimesh", float, float, float]] = []

    for rot in rotation_defs:
        rx, ry, rz = rot["rx"], rot["ry"], rot["rz"]
        rotated = original_mesh.copy()
        rotated.apply_transform(_rotation_matrix(rx, ry, rz))
        _place_on_build_plate(rotated)
        oh_result = analyze_overhangs(rotated, threshold_angle_deg)
        
        # Calculate Z height and footprint area for stability scoring
        z_height = rotated.bounds[1][2] - rotated.bounds[0][2]
        face_centroids = rotated.triangles_center
        on_plate_mask = face_centroids[:, 2] < (rotated.bounds[0][2] + 0.1)
        footprint_area = float(np.sum(rotated.area_faces[on_plate_mask]))
        
        geo_results.append((rot, rotated, oh_result.overhang_percentage, z_height, footprint_area))

    # ── Pass 2: only slice-score the best few candidates by overhang, concurrently ──
    # A full slice is the expensive part (each is a real CuraEngine invocation via the
    # slicer-service); scoring all ~36 candidates sequentially is what made this take
    # 1-6 minutes. Since the top-K by overhang are already the most likely to also win
    # on the combined score, slicing only those (concurrently, bounded) preserves the
    # recommendation quality while cutting both the number of slices and their latency.
    SLICER_SCORE_TOP_K = 5
    SLICER_MAX_CONCURRENCY = 3

    slicer_scores: Dict[int, Tuple[Optional[float], Optional[float]]] = {}
    if slicer_service_url:
        geo_results_sorted_idx = sorted(
            range(len(geo_results)), key=lambda i: geo_results[i][2]
        )[:SLICER_SCORE_TOP_K]

        semaphore = asyncio.Semaphore(SLICER_MAX_CONCURRENCY)
        config = slicer_config or {}

        async def _score_with_slicer(idx: int) -> Tuple[int, Optional[float], Optional[float]]:
            rotated = geo_results[idx][1]
            tmp_stl = None
            async with semaphore:
                try:
                    fd, tmp_stl = tempfile.mkstemp(suffix=".stl")
                    os.close(fd)
                    rotated.export(tmp_stl, file_type="stl")

                    async with httpx.AsyncClient() as client:
                        with open(tmp_stl, "rb") as f:
                            files = {"file": ("rotated.stl", f, "application/octet-stream")}
                            data = {
                                "printerId": config.get("printerId", "julia_basic"),
                                "infillPercent": str(config.get("infillPercent", 20)),
                                "layerHeight": str(config.get("layerHeight", 0.2)),
                                "qualityType": config.get("qualityType", "normal"),
                                "supportEnabled": str(config.get("supportEnabled", True)),
                            }
                            resp = await client.post(
                                f"{slicer_service_url}/analyze",
                                files=files,
                                data=data,
                                timeout=120.0,
                            )
                            if resp.status_code == 200:
                                slicer_data = resp.json()
                                return (
                                    idx,
                                    slicer_data.get("slicer", {}).get("printTimeSeconds"),
                                    slicer_data.get("slicer", {}).get("supportVolumeMm3"),
                                )
                except Exception:
                    # Slicer call failed for this candidate — it falls back to
                    # geometry-only scoring below.
                    pass
                finally:
                    if tmp_stl and os.path.exists(tmp_stl):
                        os.remove(tmp_stl)
            return (idx, None, None)

        results = await asyncio.gather(*(_score_with_slicer(i) for i in geo_results_sorted_idx))
        slicer_scores = {idx: (est_time, support_vol) for idx, est_time, support_vol in results}

    candidates: List[OrientationCandidate] = []
    for i, (rot, _rotated, overhang_pct, z_height, footprint_area) in enumerate(geo_results):
        est_time, support_vol = slicer_scores.get(i, (None, None))
        candidates.append(OrientationCandidate(
            rotation_x_deg=rot["rx"],
            rotation_y_deg=rot["ry"],
            rotation_z_deg=rot["rz"],
            overhang_percentage=overhang_pct,
            estimated_print_time_sec=est_time,
            support_volume_mm3=support_vol,
            z_height_mm=z_height,
            footprint_area_mm2=footprint_area,
            composite_score=0.0,  # will be computed below
            is_recommended=False,
        ))

    # ── Compute composite scores ──────────────────────────────────────────
    overhangs = [c.overhang_percentage for c in candidates]
    max_oh = max(overhangs) if overhangs else 1.0
    min_oh = min(overhangs) if overhangs else 0.0
    oh_range = max_oh - min_oh if max_oh > min_oh else 1.0

    z_heights = [c.z_height_mm for c in candidates if c.z_height_mm is not None]
    max_z_h = max(z_heights) if z_heights else 1.0
    min_z_h = min(z_heights) if z_heights else 0.0
    z_range = max_z_h - min_z_h if max_z_h > min_z_h else 1.0
    
    total_surface_area = float(original_mesh.area)

    times = [c.estimated_print_time_sec for c in candidates if c.estimated_print_time_sec is not None]
    has_times = len(times) > 0
    if has_times:
        max_time = max(times)
        min_time = min(times)
        time_range = max_time - min_time if max_time > min_time else 1.0

    for c in candidates:
        normalized_oh = (c.overhang_percentage - min_oh) / oh_range
        normalized_z = (c.z_height_mm - min_z_h) / z_range if c.z_height_mm is not None else 0.0
        footprint_ratio = (c.footprint_area_mm2 / total_surface_area) if c.footprint_area_mm2 is not None and total_surface_area > 0 else 0.0
        
        # Massive penalty if the footprint is practically zero (e.g. balancing on an edge/vertex)
        footprint_penalty = 2.0 if footprint_ratio < 0.005 else 0.0
        
        # Maximize footprint: 1.0 - footprint_ratio (since lower score is better)
        normalized_footprint = 1.0 - min(footprint_ratio * 5.0, 1.0) # cap the benefit at 20% footprint

        if has_times and c.estimated_print_time_sec is not None:
            normalized_time = (c.estimated_print_time_sec - min_time) / time_range
            c.composite_score = round(0.5 * normalized_oh + 0.3 * normalized_time + 0.1 * normalized_z + 0.1 * normalized_footprint + footprint_penalty, 4)
        else:
            c.composite_score = round(0.7 * normalized_oh + 0.2 * normalized_z + 0.1 * normalized_footprint + footprint_penalty, 4)

    # Sort by composite score (lower = better)
    candidates.sort(key=lambda c: c.composite_score)

    # Mark the best
    if candidates:
        candidates[0].is_recommended = True

    best = candidates[0] if candidates else OrientationCandidate(
        rotation_x_deg=0, rotation_y_deg=0, rotation_z_deg=0,
        overhang_percentage=original_overhang,
        composite_score=1.0, is_recommended=True,
    )

    # Improvement
    if original_overhang > 0:
        improvement = ((original_overhang - best.overhang_percentage) / original_overhang) * 100.0
    else:
        improvement = 0.0

    return AutoOrientResult(
        original_overhang_percentage=original_overhang,
        best_orientation=best,
        candidates=candidates,
        improvement_percent=round(max(improvement, 0.0), 2),
    )


# ═══════════════════════════════════════════════════════════════════════════════
# 3. THIN WALL CHECK
# ═══════════════════════════════════════════════════════════════════════════════

def check_thin_walls(
    mesh: trimesh.Trimesh,
    limit_mm: float = 0.4,
    sample_count: int = 1000,
    max_reported_regions: int = 20,
) -> ThinWallResult:
    """
    Check the mesh for thin wall features below a minimum thickness.

    Algorithm:
        1. Sample N points uniformly on the mesh surface.
        2. For each sample point, get the face normal at that point.
        3. Cast a ray from the sample point inward (opposite to the face normal).
        4. If the ray hits the opposite wall, the distance = wall thickness.
        5. Flag regions where thickness < limit_mm.

    The inward ray approach measures the actual material thickness at each
    point — if the ray crosses a short distance before hitting the opposite
    inner wall, that feature is thin.

    Args:
        mesh: A trimesh.Trimesh object (should be watertight for best results).
        limit_mm: Minimum acceptable wall thickness in mm (default = 0.4 mm,
            typical FDM nozzle diameter).
        sample_count: Number of surface points to sample.
        max_reported_regions: Maximum number of thin regions to include in the result.

    Returns:
        ThinWallResult with thickness measurements and flagged thin regions.
    """
    # Sample points on the surface with their face indices
    points, face_indices = trimesh.sample.sample_surface(mesh, sample_count)
    normals = mesh.face_normals[face_indices]

    # Ray origins: slightly offset inward from the surface to avoid self-intersection
    offset = 0.01  # mm
    ray_origins = points - normals * offset
    ray_directions = -normals  # shoot inward (opposite to outward normal)

    # Cast rays to find the opposite wall
    # intersector for the mesh
    locations, index_ray, index_tri = mesh.ray.intersects_location(
        ray_origins=ray_origins,
        ray_directions=ray_directions,
        multiple_hits=False,
    )

    # Compute distances for rays that hit something
    thicknesses = np.full(len(points), float("inf"))
    if len(locations) > 0:
        hit_origins = ray_origins[index_ray]
        distances = np.linalg.norm(locations - hit_origins, axis=1)
        thicknesses[index_ray] = distances

    # Filter out infinite (no-hit) and very small (self-intersection noise) values
    valid_mask = (thicknesses < 1e6) & (thicknesses > offset * 2)
    valid_thicknesses = thicknesses[valid_mask]
    valid_points = points[valid_mask]

    if len(valid_thicknesses) == 0:
        # No valid measurements — can't assess thin walls
        return ThinWallResult(
            has_thin_walls=False,
            min_wall_thickness_mm=0.0,
            thin_wall_percentage=0.0,
            limit_mm=limit_mm,
            sample_count=sample_count,
            thin_sample_count=0,
            thin_regions=[],
        )

    # Find thin samples
    thin_mask = valid_thicknesses < limit_mm
    thin_count = int(np.sum(thin_mask))
    thin_percentage = (thin_count / len(valid_thicknesses)) * 100.0

    min_thickness = float(np.min(valid_thicknesses))

    # Collect representative thin regions (up to max_reported_regions)
    thin_regions: List[ThinRegion] = []
    if thin_count > 0:
        thin_points = valid_points[thin_mask]
        thin_thicks = valid_thicknesses[thin_mask]

        # Sort by thickness (thinnest first)
        sort_idx = np.argsort(thin_thicks)
        for i in range(min(len(sort_idx), max_reported_regions)):
            idx = sort_idx[i]
            thin_regions.append(ThinRegion(
                location=[round(float(thin_points[idx][j]), 2) for j in range(3)],
                measured_thickness_mm=round(float(thin_thicks[idx]), 3),
            ))

    return ThinWallResult(
        has_thin_walls=thin_count > 0,
        min_wall_thickness_mm=round(min_thickness, 3),
        thin_wall_percentage=round(thin_percentage, 2),
        limit_mm=limit_mm,
        sample_count=len(valid_thicknesses),
        thin_sample_count=thin_count,
        thin_regions=thin_regions,
    )


# ═══════════════════════════════════════════════════════════════════════════════
# 4. MANIFOLD CHECK
# ═══════════════════════════════════════════════════════════════════════════════

def check_manifold(mesh: trimesh.Trimesh) -> ManifoldResult:
    """
    Validate the mesh for manifold integrity and common STL issues.

    Checks performed:
        1. **Watertight** — mesh.is_watertight: no boundary edges (holes).
        2. **Volume** — mesh.is_volume: encloses a valid positive volume.
        3. **Winding consistency** — mesh.is_winding_consistent: all face
           normals point outward consistently.
        4. **Degenerate faces** — faces with zero or near-zero area.
        5. **Boundary edges** — edges shared by only one face (indicates holes).

    Args:
        mesh: A trimesh.Trimesh object.

    Returns:
        ManifoldResult with detailed integrity information and a list of issues.
    """
    issues: List[str] = []

    # ── Watertight check ──
    is_watertight = bool(mesh.is_watertight)
    if not is_watertight:
        issues.append("Mesh is not watertight — it has open boundaries (holes).")

    # ── Volume check ──
    has_volume = bool(mesh.is_volume)
    try:
        volume = float(mesh.volume)
    except Exception:
        volume = 0.0
        has_volume = False

    if not has_volume:
        issues.append("Mesh does not enclose a valid volume.")
    elif volume < 0:
        issues.append(
            f"Mesh volume is negative ({volume:.2f} mm³) — face normals may be inverted."
        )

    # ── Winding consistency (inverted normals) ──
    try:
        is_winding_consistent = bool(mesh.is_winding_consistent)
    except Exception:
        is_winding_consistent = True  # assume OK if check fails

    has_inverted_normals = not is_winding_consistent
    if has_inverted_normals:
        issues.append(
            "Face winding is inconsistent — some normals point inward. "
            "Recalculate normals in your CAD/mesh editor."
        )

    # ── Degenerate faces (zero-area triangles) ──
    face_areas = mesh.area_faces
    degenerate_threshold = 1e-10  # mm²
    degenerate_count = int(np.sum(face_areas < degenerate_threshold))
    if degenerate_count > 0:
        issues.append(
            f"Found {degenerate_count} degenerate (zero-area) triangle(s). "
            "These can cause slicing artifacts."
        )

    # ── Boundary edges (holes) ──
    # Boundary edges are edges that belong to only one face.
    # In a watertight mesh, every edge is shared by exactly 2 faces.
    try:
        # trimesh exposes edges_unique and edges_sorted
        # Count edges shared by fewer than 2 faces
        edges = mesh.edges_sorted
        from collections import Counter
        edge_tuples = [tuple(e) for e in edges]
        edge_counts = Counter(edge_tuples)
        boundary_edges = [e for e, count in edge_counts.items() if count == 1]
        hole_count = len(boundary_edges) // 3  # approximate: 3 boundary edges ≈ 1 hole
        if hole_count < 0:
            hole_count = 0
    except Exception:
        hole_count = 0 if is_watertight else 1  # fallback estimate

    if hole_count > 0 and is_watertight:
        # Trim conflicting results — trust trimesh's watertight check
        hole_count = 0

    if hole_count > 0:
        issues.append(
            f"Detected approximately {hole_count} hole(s) in the mesh. "
            "Repair with Netfabb, MeshMixer, or your CAD software."
        )

    # ── Determine overall manifold status ──
    # A mesh is manifold if it's watertight, has consistent winding, and no degenerate faces
    is_manifold = is_watertight and is_winding_consistent and degenerate_count == 0

    if not issues:
        issues.append("No issues detected — mesh is valid for 3D printing.")

    return ManifoldResult(
        is_manifold=is_manifold,
        is_watertight=is_watertight,
        has_volume=has_volume,
        has_inverted_normals=has_inverted_normals,
        hole_count=hole_count,
        degenerate_face_count=degenerate_count,
        volume_mm3=round(volume, 2),
        triangle_count=len(mesh.faces),
        issues=issues,
    )


# ═══════════════════════════════════════════════════════════════════════════════
# COMBINED ANALYSIS — runs all 4 checks
# ═══════════════════════════════════════════════════════════════════════════════

async def run_full_analysis(
    stl_path: str,
    overhang_threshold_deg: float = 45.0,
    thin_wall_limit_mm: float = 0.4,
    thin_wall_samples: int = 1000,
    run_auto_orient: bool = False,
    slicer_service_url: Optional[str] = None,
    slicer_config: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """
    Run all 4 DFM checks on an STL file and return a combined result.

    Args:
        stl_path: Path to the STL file.
        overhang_threshold_deg: Overhang angle threshold.
        thin_wall_limit_mm: Minimum wall thickness limit.
        thin_wall_samples: Number of surface samples for thin wall check.
        run_auto_orient: Whether to run auto-orient analysis.
        slicer_service_url: Optional slicer service URL for auto-orient.
        slicer_config: Optional slicer config for auto-orient.

    Returns:
        Dict with keys: overhang, auto_orient, thin_wall, manifold,
        printability_score, recommendations.
    """
    mesh = trimesh.load(stl_path, force="mesh")
    ensure_nonempty_mesh(mesh, "STL file")

    # Run the 3 geometry-only checks
    overhang_result = analyze_overhangs(mesh, overhang_threshold_deg)
    thin_wall_result = check_thin_walls(mesh, thin_wall_limit_mm, thin_wall_samples)
    manifold_result = check_manifold(mesh)

    # Optionally run auto-orient
    orient_result = None
    if run_auto_orient:
        orient_result = await auto_orient(
            stl_path, overhang_threshold_deg,
            slicer_service_url, slicer_config,
        )

    # ── Compute printability score (0.0 to 1.0) ──
    score = 1.0
    recommendations: List[str] = []

    # Manifold issues
    if not manifold_result.is_manifold:
        score -= 0.4
        recommendations.append(
            "⛔ CRITICAL: Mesh is not manifold. Repair the model before printing "
            "(use Netfabb, MeshMixer, or PrusaSlicer's repair feature)."
        )
    if manifold_result.has_inverted_normals:
        score -= 0.1
        recommendations.append(
            "⚠️ Face normals are inconsistent. Recalculate normals in your CAD software."
        )
    if manifold_result.degenerate_face_count > 0:
        score -= 0.05
        recommendations.append(
            f"⚠️ Found {manifold_result.degenerate_face_count} degenerate triangles. "
            "Clean up the mesh to avoid slicing artifacts."
        )

    # Overhang severity
    if overhang_result.overhang_percentage > 50:
        score -= 0.25
        recommendations.append(
            f"⚠️ High overhang detected ({overhang_result.overhang_percentage:.1f}% of surface). "
            "Enable support structures or re-orient the model."
        )
    elif overhang_result.overhang_percentage > 25:
        score -= 0.1
        recommendations.append(
            f"ℹ️ Moderate overhang detected ({overhang_result.overhang_percentage:.1f}%). "
            "Consider enabling supports for best results."
        )

    # Auto-orient suggestion
    if orient_result and orient_result.improvement_percent > 10:
        recommendations.append(
            f"💡 Auto-orient found a better orientation that reduces overhang by "
            f"{orient_result.improvement_percent:.1f}%. "
            f"Rotate X={orient_result.best_orientation.rotation_x_deg}°, "
            f"Y={orient_result.best_orientation.rotation_y_deg}°."
        )

    # Thin wall severity
    if thin_wall_result.has_thin_walls:
        if thin_wall_result.thin_wall_percentage > 20:
            score -= 0.2
            recommendations.append(
                f"⛔ Significant thin walls detected ({thin_wall_result.thin_wall_percentage:.1f}% "
                f"of sampled points below {thin_wall_limit_mm}mm). "
                "Thicken walls to at least the nozzle diameter."
            )
        elif thin_wall_result.thin_wall_percentage > 5:
            score -= 0.1
            recommendations.append(
                f"⚠️ Some thin wall features found (min: {thin_wall_result.min_wall_thickness_mm:.2f}mm, "
                f"limit: {thin_wall_limit_mm}mm). These may not print correctly."
            )
        else:
            score -= 0.05
            recommendations.append(
                f"ℹ️ Minor thin wall features detected (min: {thin_wall_result.min_wall_thickness_mm:.2f}mm). "
                "Review and thicken if structurally important."
            )

    score = max(round(score, 2), 0.0)

    if not recommendations:
        recommendations.append("✅ Model looks great — ready for 3D printing!")

    return {
        "overhang": overhang_result,
        "auto_orient": orient_result,
        "thin_wall": thin_wall_result,
        "manifold": manifold_result,
        "printability_score": score,
        "recommendations": recommendations,
    }
