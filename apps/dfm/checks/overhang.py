"""
Overhang Detection — O1 (overhang angle)
================================================================================
Same face-normal-vs-Z-angle algorithm as apps/dfm/dfm_logic.py::analyze_overhangs
— ported rather than imported (see the DFM Checker plan's isolation trade-off note).
"""

import numpy as np
import trimesh

from models import OverhangResult

MAX_FACE_INDICES = 10_000  # generous cap for plain-int lists (cheap vs. [x,y,z] location arrays)


def analyze_overhangs(
    mesh: trimesh.Trimesh,
    threshold_angle_deg: float = 45.0,
    min_face_area_mm2: float = 0.05,
) -> OverhangResult:
    """
    A face is overhanging if its normal points more than threshold_angle_deg
    away from vertical (build direction = +Z), excluding faces resting on the
    build plate. Returns the overhanging surface area as a percentage of total.

    Two refinements beyond a hard angle cutoff:
    - Borderline leniency: a face just past the limit (e.g. 1deg over) is
      ramped in gradually rather than counting identically to one at 90deg,
      so an otherwise-fine part that's marginally over the angle limit
      everywhere doesn't get scored as if it were a severe overhang.
    - Minimum face-area filter: a handful of sliver/degenerate faces
      shouldn't count the same as a real overhanging wall (this was the DFM
      risk-analysis's top-scored false-positive risk). Kept deliberately tiny
      (0.05mm^2, not the 5mm^2 a prior proposal suggested) -- checked against
      a normally-tessellated sphere fixture where every legitimate face is
      already under 1.2mm^2; a 5mm^2 cutoff silently zeroed out overhang
      detection on any moderately fine mesh, which is most real uploads.
    """
    face_normals = mesh.face_normals
    face_areas = mesh.area_faces

    build_direction = np.array([0.0, 0.0, 1.0])
    dots = np.clip(np.dot(face_normals, build_direction), -1.0, 1.0)
    angles_from_z_deg = np.degrees(np.arccos(dots))

    overhang_angle_limit = 180.0 - threshold_angle_deg

    face_centroids = mesh.triangles_center
    min_z = mesh.bounds[0][2]
    on_plate_tolerance = 0.1  # mm
    on_plate_mask = face_centroids[:, 2] < (min_z + on_plate_tolerance)

    # Ramp from 0 weight right at the limit to full weight 10deg past it,
    # instead of a hard 0/1 cutoff at the exact threshold angle.
    ramp_span_deg = 10.0
    angle_over_limit = angles_from_z_deg - overhang_angle_limit
    weight = np.clip(angle_over_limit / ramp_span_deg, 0.0, 1.0)
    weight = np.where(on_plate_mask, 0.0, weight)

    area_ok_mask = face_areas >= min_face_area_mm2
    weight = np.where(area_ok_mask, weight, 0.0)

    weighted_overhang_area = face_areas * weight
    total_surface_area = float(np.sum(face_areas))
    overhang_surface_area = float(np.sum(weighted_overhang_area))

    overhang_percentage = (
        (overhang_surface_area / total_surface_area) * 100.0 if total_surface_area > 0 else 0.0
    )

    # "Qualifies as overhang" for count/reporting purposes: any non-zero
    # weight (over the limit at all, off the plate, and not noise-filtered).
    final_overhang_mask = weight > 0

    # Cap reported centroids to the most significant overhanging faces
    # (weighted by severity * area, not just raw area) so the payload stays
    # bounded even on meshes with thousands of qualifying faces (mirrors
    # wall_thickness.py's max_reported_regions pattern).
    max_reported_faces = 20
    overhang_indices = np.where(final_overhang_mask)[0]
    overhang_face_centroids: list[list[float]] = []
    if len(overhang_indices) > 0:
        weighted_at_indices = weighted_overhang_area[overhang_indices]
        top_order = np.argsort(weighted_at_indices)[::-1][:max_reported_faces]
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
        overhang_face_indices=[int(i) for i in overhang_indices[:MAX_FACE_INDICES]],
    )
