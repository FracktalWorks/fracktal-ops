"""
Wall Thickness — W1 (thin wall)
================================================================================
Same ray-casting algorithm as apps/dfm/dfm_logic.py::check_thin_walls — ported
rather than imported (see the DFM Checker plan's isolation trade-off note).
"""

import numpy as np
import trimesh

from models import ThinRegion, ThinWallResult


def check_thin_walls(
    mesh: trimesh.Trimesh,
    limit_mm: float = 0.4,
    sample_count: int = 1000,
    max_reported_regions: int = 20,
) -> ThinWallResult:
    """
    Sample points on the mesh surface, cast rays inward, and measure the
    distance to the opposite wall. Flags regions thinner than limit_mm
    (default 0.4mm, a typical FDM nozzle diameter).
    """
    # Fixed seed: the same uploaded file must always report the same
    # measurement. Without this, sample_surface's unseeded RNG made two
    # calls on an identical mesh return different min_wall_thickness_mm
    # values, which looked like the DFM engine disagreeing with itself.
    points, face_indices = trimesh.sample.sample_surface(mesh, sample_count, seed=42)
    normals = mesh.face_normals[face_indices]

    offset = 0.01  # mm — avoid self-intersection at the origin point
    ray_origins = points - normals * offset
    ray_directions = -normals

    locations, index_ray, index_tri = mesh.ray.intersects_location(
        ray_origins=ray_origins,
        ray_directions=ray_directions,
        multiple_hits=False,
    )

    thicknesses = np.full(len(points), float("inf"))
    if len(locations) > 0:
        hit_origins = ray_origins[index_ray]
        distances = np.linalg.norm(locations - hit_origins, axis=1)
        thicknesses[index_ray] = distances

    valid_mask = (thicknesses < 1e6) & (thicknesses > offset * 2)
    valid_thicknesses = thicknesses[valid_mask]
    valid_points = points[valid_mask]

    if len(valid_thicknesses) == 0:
        return ThinWallResult(
            has_thin_walls=False,
            min_wall_thickness_mm=0.0,
            thin_wall_percentage=0.0,
            limit_mm=limit_mm,
            sample_count=sample_count,
            thin_sample_count=0,
            thin_regions=[],
        )

    thin_mask = valid_thicknesses < limit_mm
    thin_count = int(np.sum(thin_mask))
    thin_percentage = (thin_count / len(valid_thicknesses)) * 100.0
    min_thickness = float(np.min(valid_thicknesses))

    thin_regions: list[ThinRegion] = []
    if thin_count > 0:
        thin_points = valid_points[thin_mask]
        thin_thicks = valid_thicknesses[thin_mask]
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
