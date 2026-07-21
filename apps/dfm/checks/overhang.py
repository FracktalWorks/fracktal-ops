"""
Overhang Detection — O1 (overhang angle)
================================================================================
Same face-normal-vs-Z-angle algorithm as apps/dfm/dfm_logic.py::analyze_overhangs
— ported rather than imported (see the DFM Checker plan's isolation trade-off note).
"""

import numpy as np
import trimesh

from models import OverhangResult


def analyze_overhangs(
    mesh: trimesh.Trimesh,
    threshold_angle_deg: float = 45.0,
) -> OverhangResult:
    """
    A face is overhanging if its normal points more than threshold_angle_deg
    away from vertical (build direction = +Z), excluding faces resting on the
    build plate. Returns the overhanging surface area as a percentage of total.
    """
    face_normals = mesh.face_normals
    face_areas = mesh.area_faces

    build_direction = np.array([0.0, 0.0, 1.0])
    dots = np.clip(np.dot(face_normals, build_direction), -1.0, 1.0)
    angles_from_z_deg = np.degrees(np.arccos(dots))

    overhang_angle_limit = 180.0 - threshold_angle_deg
    overhang_mask = angles_from_z_deg > overhang_angle_limit

    face_centroids = mesh.triangles_center
    min_z = mesh.bounds[0][2]
    on_plate_tolerance = 0.1  # mm
    on_plate_mask = face_centroids[:, 2] < (min_z + on_plate_tolerance)

    final_overhang_mask = overhang_mask & ~on_plate_mask

    total_surface_area = float(np.sum(face_areas))
    overhang_surface_area = float(np.sum(face_areas[final_overhang_mask]))

    overhang_percentage = (
        (overhang_surface_area / total_surface_area) * 100.0 if total_surface_area > 0 else 0.0
    )

    # Cap reported centroids to the largest-area overhanging faces so the
    # payload stays bounded even on meshes with thousands of qualifying
    # faces (mirrors wall_thickness.py's max_reported_regions pattern).
    max_reported_faces = 20
    overhang_indices = np.where(final_overhang_mask)[0]
    overhang_face_centroids: list[list[float]] = []
    if len(overhang_indices) > 0:
        areas_at_indices = face_areas[overhang_indices]
        top_order = np.argsort(areas_at_indices)[::-1][:max_reported_faces]
        top_indices = overhang_indices[top_order]
        overhang_face_centroids = [
            [round(float(c), 2) for c in face_centroids[idx]] for idx in top_indices
        ]

    return OverhangResult(
        overhang_percentage=round(overhang_percentage, 2),
        total_surface_area_mm2=round(total_surface_area, 2),
        overhang_surface_area_mm2=round(overhang_surface_area, 2),
        threshold_angle_deg=threshold_angle_deg,
        total_face_count=len(face_normals),
        overhang_face_count=int(np.sum(final_overhang_mask)),
        overhang_face_centroids=overhang_face_centroids,
    )
