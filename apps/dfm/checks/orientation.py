"""
Auto-Orient — geometry-only candidate search
================================================================================
Same candidate-generation and overhang/z-height/footprint scoring as
apps/dfm/dfm_logic.py::auto_orient — ported rather than imported (see the DFM
Checker plan's isolation trade-off note).

Deliberately DOES NOT include apps/dfm's optional slicer-verified scoring pass:
that requires calling out to slicer-service, which would break this service's
isolation and is inappropriate for a public, unauthenticated, anonymous-upload
tool (no reason to let anonymous traffic trigger real CuraEngine slices). Pure
geometry scoring only — fast, self-contained, no external calls.
"""

import math
from typing import Dict, List

import numpy as np
import trimesh
import trimesh.transformations as tf

from checks.overhang import analyze_overhangs
from models import AutoOrientResult, OrientationCandidate


def _rotation_matrix(rx_deg: float, ry_deg: float, rz_deg: float) -> np.ndarray:
    rx, ry, rz = math.radians(rx_deg), math.radians(ry_deg), math.radians(rz_deg)

    cx, sx = math.cos(rx), math.sin(rx)
    Rx = np.array([[1, 0, 0, 0], [0, cx, -sx, 0], [0, sx, cx, 0], [0, 0, 0, 1]])

    cy, sy = math.cos(ry), math.sin(ry)
    Ry = np.array([[cy, 0, sy, 0], [0, 1, 0, 0], [-sy, 0, cy, 0], [0, 0, 0, 1]])

    cz, sz = math.cos(rz), math.sin(rz)
    Rz = np.array([[cz, -sz, 0, 0], [sz, cz, 0, 0], [0, 0, 1, 0], [0, 0, 0, 1]])

    return Rz @ Ry @ Rx


def _generate_candidate_rotations(mesh: trimesh.Trimesh) -> List[Dict[str, float]]:
    """Align the largest planar faces flat against the build plate, plus a
    45-degree grid fallback for organic shapes with no dominant flat face."""
    candidates = [{"rx": 0.0, "ry": 0.0, "rz": 0.0}]
    seen = {(0.0, 0.0, 0.0)}

    normals = np.round(mesh.face_normals, decimals=3)
    unique_normals, inverse_indices = np.unique(normals, axis=0, return_inverse=True)
    area_sums = np.zeros(len(unique_normals))
    np.add.at(area_sums, inverse_indices, mesh.area_faces)

    top_n = 6
    sorted_indices = np.argsort(area_sums)[::-1]
    best_normals = unique_normals[sorted_indices[:top_n]]
    target_down = np.array([0.0, 0.0, -1.0])

    for n in best_normals:
        norm = np.linalg.norm(n)
        if norm < 1e-6:
            continue
        n_unit = n / norm
        matrix = trimesh.geometry.align_vectors(n_unit, target_down)
        angles = tf.euler_from_matrix(matrix, "sxyz")
        rx, ry, rz = np.degrees(angles)
        key = (round(rx) % 360, round(ry) % 360, round(rz) % 360)
        if key not in seen:
            seen.add(key)
            candidates.append({"rx": float(key[0]), "ry": float(key[1]), "rz": float(key[2])})

    fallback_angles = [0, 45, 90, 135, 180, 270]
    for rx in fallback_angles:
        for ry in fallback_angles:
            key = (rx, ry, 0.0)
            if key not in seen:
                seen.add(key)
                candidates.append({"rx": float(rx), "ry": float(ry), "rz": 0.0})

    return candidates


def _place_on_build_plate(mesh: trimesh.Trimesh) -> trimesh.Trimesh:
    min_z = mesh.bounds[0][2]
    if min_z != 0.0:
        mesh.apply_translation([0, 0, -min_z])
    return mesh


def _estimate_support_volume_mm3(mesh: trimesh.Trimesh, threshold_angle_deg: float) -> float:
    """Rough support-material volume for this pose: for every overhang face,
    ray-cast straight down from its centroid and treat the drop to whatever's
    below (other solid geometry, or the plate) as a prism of support material
    (face_area x drop_height). This is the factor overhang_percentage alone
    can't capture -- two candidates can have identical overhang SURFACE AREA
    but very different support-material COST if one holds its overhangs close
    to the plate and the other suspends them high up."""
    dot = np.clip(mesh.face_normals[:, 2], -1.0, 1.0)
    angles_from_z_deg = np.degrees(np.arccos(dot))
    overhang_limit = 180.0 - threshold_angle_deg

    face_areas = mesh.area_faces
    plate_z = float(mesh.bounds[0][2])
    on_plate_mask = mesh.triangles_center[:, 2] < (plate_z + 0.1)
    overhang_mask = (angles_from_z_deg > overhang_limit) & ~on_plate_mask & (face_areas >= 0.05)

    overhang_indices = np.where(overhang_mask)[0]
    if len(overhang_indices) == 0:
        return 0.0

    centroids = mesh.triangles_center[overhang_indices]
    normals = mesh.face_normals[overhang_indices]
    ray_origins = centroids + normals * 0.01
    ray_directions = np.tile(np.array([0.0, 0.0, -1.0]), (len(ray_origins), 1))

    try:
        locations, index_ray, _ = mesh.ray.intersects_location(
            ray_origins=ray_origins, ray_directions=ray_directions, multiple_hits=False,
        )
    except Exception:
        return 0.0

    hit_z_by_ray: dict[int, float] = {}
    for loc, ray_idx in zip(locations, index_ray):
        hit_z_by_ray[int(ray_idx)] = float(loc[2])

    total_volume = 0.0
    for i, face_idx in enumerate(overhang_indices):
        origin_z = float(centroids[i][2])
        floor_z = hit_z_by_ray.get(i, plate_z)
        drop_height = max(origin_z - floor_z, 0.0)
        total_volume += float(face_areas[face_idx]) * drop_height

    return total_volume


MIN_STABLE_CONTACT_RATIO = 0.02  # below this, treat the pose as physically unprintable regardless of score


def auto_orient(mesh: trimesh.Trimesh, threshold_angle_deg: float = 45.0) -> AutoOrientResult:
    """Geometry-only orientation search: overhang % (heaviest weight) +
    estimated support-material volume + tip-over risk (width-to-height ratio)
    + base contact stability, ranked by weighted composite (lower = better).

    Overhang alone can't tell a genuinely flat, stable pose from one where
    the part is tipped up nearly vertical and balanced on a single corner --
    a mostly-vertical blade has almost no downward-facing surface (so its
    face-angle overhang% reads as ~0%), but it physically cannot stand like
    that during printing. base_contact_ratio (footprint area relative to
    THIS pose's own bounding-box X*Y shadow, not the part's total surface
    area) catches this: a stable flat-face rest has most of its footprint
    shadow actually touching the plate; a corner-balanced pose has almost
    none of it touching, no matter how wide the bounding box looks. Any
    candidate below MIN_STABLE_CONTACT_RATIO is excluded from being picked
    as the recommendation entirely -- a mild score penalty wasn't enough to
    reliably out-weigh a very low overhang%, since overhang carries the
    single heaviest weight (50%) in the composite.
    """
    original_result = analyze_overhangs(mesh.copy(), threshold_angle_deg)
    original_overhang = original_result.overhang_percentage

    rotation_defs = _generate_candidate_rotations(mesh)
    scored: List[tuple] = []

    for rot in rotation_defs:
        rotated = mesh.copy()
        rotated.apply_transform(_rotation_matrix(rot["rx"], rot["ry"], rot["rz"]))
        _place_on_build_plate(rotated)
        oh_result = analyze_overhangs(rotated, threshold_angle_deg)

        bbox_size = rotated.bounds[1] - rotated.bounds[0]
        z_height = bbox_size[2]
        face_centroids = rotated.triangles_center
        on_plate_mask = face_centroids[:, 2] < (rotated.bounds[0][2] + 0.1)
        footprint_area = float(np.sum(rotated.area_faces[on_plate_mask]))

        # Width-to-height ratio: an absolute tip-over risk measure (how wide
        # is the base relative to how tall the build is), not just "taller
        # than my other candidates" -- two parts with the same overhang %
        # but very different absolute proportions shouldn't be scored as
        # equally tippy just because they're compared within their own
        # candidate set. min(1.0, ...) matches: beyond a 1:1 width:height
        # ratio there's no further stability benefit worth rewarding.
        width_at_base = min(bbox_size[0], bbox_size[1])
        width_to_height_ratio = min(1.0, width_at_base / z_height) if z_height > 1e-9 else 1.0

        # How much of THIS pose's own bounding-box footprint shadow is
        # actually touching the plate -- a stable flat-face rest covers most
        # of its own shadow; a part balanced on a corner/edge covers almost
        # none of it, regardless of how wide the bounding box is.
        bbox_footprint_shadow = float(bbox_size[0] * bbox_size[1])
        base_contact_ratio = (footprint_area / bbox_footprint_shadow) if bbox_footprint_shadow > 1e-9 else 0.0

        support_volume = _estimate_support_volume_mm3(rotated, threshold_angle_deg)

        scored.append((rot, oh_result.overhang_percentage, width_to_height_ratio, z_height, footprint_area, support_volume, base_contact_ratio))

    candidates: List[OrientationCandidate] = []
    overhangs = [s[1] for s in scored]
    max_oh, min_oh = (max(overhangs), min(overhangs)) if overhangs else (1.0, 0.0)
    oh_range = max_oh - min_oh if max_oh > min_oh else 1.0

    support_volumes = [s[5] for s in scored]
    max_sv, min_sv = (max(support_volumes), min(support_volumes)) if support_volumes else (1.0, 0.0)
    sv_range = max_sv - min_sv if max_sv > min_sv else 1.0

    for rot, overhang_pct, width_to_height_ratio, z_height, footprint_area, support_volume, base_contact_ratio in scored:
        normalized_oh = (overhang_pct - min_oh) / oh_range
        # Support volume matters ALONGSIDE overhang percentage, not instead of
        # it -- two candidates can have identical overhang surface area but
        # very different support material cost (an overhang suspended high
        # above the plate needs far more support than one held close to it),
        # a distinction overhang_percentage alone can't make.
        normalized_sv = (support_volume - min_sv) / sv_range
        tip_over_risk = 1.0 - width_to_height_ratio
        # Continuous penalty that ramps up sharply as contact shrinks below
        # the stability floor -- on top of the hard exclusion below, so a
        # borderline-unstable candidate still loses to a comfortably-stable
        # one even before exclusion kicks in.
        instability_penalty = max(0.0, MIN_STABLE_CONTACT_RATIO * 5 - base_contact_ratio) * 20.0

        score = round(
            0.5 * normalized_oh + 0.2 * normalized_sv + 0.2 * tip_over_risk + instability_penalty,
            4,
        )
        candidates.append(OrientationCandidate(
            rotation_x_deg=rot["rx"], rotation_y_deg=rot["ry"], rotation_z_deg=rot["rz"],
            overhang_percentage=overhang_pct, z_height_mm=z_height, footprint_area_mm2=footprint_area,
            support_volume_mm3=round(support_volume, 2), base_contact_ratio=round(base_contact_ratio, 4),
            composite_score=score, is_recommended=False,
        ))

    candidates.sort(key=lambda c: c.composite_score)

    # Never recommend a pose that can't physically stand on its own -- a mild
    # score penalty isn't reliable enough to out-weigh overhang's 50% weight
    # in every case, so unstable candidates are excluded from the pick
    # entirely (they're still returned in `candidates` for transparency).
    stable_candidates = [c for c in candidates if (c.base_contact_ratio or 0.0) >= MIN_STABLE_CONTACT_RATIO]
    best_pool = stable_candidates or candidates
    best = best_pool[0] if best_pool else None
    if best is not None:
        best.is_recommended = True

    if best is None:
        best = OrientationCandidate(
            rotation_x_deg=0, rotation_y_deg=0, rotation_z_deg=0,
            overhang_percentage=original_overhang, composite_score=1.0, is_recommended=True,
        )

    improvement = (
        ((original_overhang - best.overhang_percentage) / original_overhang) * 100.0
        if original_overhang > 0 else 0.0
    )

    return AutoOrientResult(
        original_overhang_percentage=original_overhang,
        best_orientation=best,
        candidates=candidates,
        improvement_percent=round(max(improvement, 0.0), 2),
    )
