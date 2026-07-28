"""
Bridge Span (O3) & Trapped/Unsupportable Overhang (O4)
================================================================================
Both concern whether an overhang can actually be built/supported, distinct
from Overhang (O1)'s per-face angle percentage:

check_bridge_span() (O3): groups connected NEAR-HORIZONTAL overhanging faces
(within near_horizontal_deg of straight down -- a true FDM "bridge" spans
unsupported between two anchor points, a materially different failure mode
from a merely-angled overhang wall O1 already catches) into regions via
face-adjacency clustering (same graph-walk pattern as sharp_corners.py's edge
clustering, applied to faces here instead), and flags any region whose
horizontal (XY) extent exceeds the material's max bridge distance -- O1's
per-face angle test alone can't see this, since a bridge's individual faces
are all "flat" (near 180 degrees from Z) regardless of how far the bridge
spans.

check_trapped_overhang() (O4): for every overhanging face (the same general
angle test as O1, not just the near-horizontal subset), ray-casts straight
down from its centroid. If the first hit is other solid geometry rather than
the build plate, a vertical support column can never reach this face from
below, in ANY orientation that keeps this geometry above it -- strictly
worse than an ordinary overhang, which can always be supported with enough
material. This is a genuinely different question from "is this face
overhanging" (O1) or "how far does it span" (O3): it's "can support material
even reach it".
"""

from collections import defaultdict
from typing import List, Tuple

import numpy as np
import trimesh

from models import Bridge, SupportRiskResult, TrappedOverhang

MAX_FACE_INDICES = 10_000  # generous cap for plain-int lists (cheap vs. [x,y,z] location arrays)


def _face_angles_from_z_deg(mesh: trimesh.Trimesh) -> np.ndarray:
    dot = np.clip(mesh.face_normals[:, 2], -1.0, 1.0)
    return np.degrees(np.arccos(dot))


def _cluster_faces(mesh: trimesh.Trimesh, qualifying_mask: np.ndarray) -> List[List[int]]:
    """Group connected qualifying faces (sharing a face-adjacency edge) into
    clusters via a graph walk -- same pattern as sharp_corners.py's edge
    clustering, applied to faces instead of mesh edges."""
    qualifying_indices = set(np.where(qualifying_mask)[0].tolist())
    if not qualifying_indices:
        return []

    neighbor_map: dict[int, list[int]] = defaultdict(list)
    for a, b in mesh.face_adjacency:
        a, b = int(a), int(b)
        if a in qualifying_indices and b in qualifying_indices:
            neighbor_map[a].append(b)
            neighbor_map[b].append(a)

    visited: set[int] = set()
    clusters: List[List[int]] = []
    for start in qualifying_indices:
        if start in visited:
            continue
        stack = [start]
        visited.add(start)
        cluster = [start]
        while stack:
            current = stack.pop()
            for neighbor in neighbor_map.get(current, []):
                if neighbor not in visited:
                    visited.add(neighbor)
                    cluster.append(neighbor)
                    stack.append(neighbor)
        clusters.append(cluster)
    return clusters


def check_bridge_span(
    mesh: trimesh.Trimesh,
    max_bridge_span_mm: float = 30.0,
    near_horizontal_deg: float = 15.0,
    min_face_area_mm2: float = 0.05,
    max_reported: int = 20,
) -> Tuple[List[Bridge], int, List[int]]:
    """Returns (capped list for markers, TRUE total bridge count, ALL bridge
    face indices for solid-highlight rendering) -- the true count must be
    used for severity/scoring, since the returned list is capped at
    max_reported for payload size."""
    angles = _face_angles_from_z_deg(mesh)
    face_areas = mesh.area_faces
    on_plate_mask = mesh.triangles_center[:, 2] < (mesh.bounds[0][2] + 0.1)
    near_horizontal_mask = (
        (angles > (180.0 - near_horizontal_deg))
        & ~on_plate_mask
        & (face_areas >= min_face_area_mm2)
    )

    clusters = _cluster_faces(mesh, near_horizontal_mask)
    bridges: List[Bridge] = []
    bridge_face_indices: List[int] = []
    for cluster in clusters:
        cluster_area = float(np.sum(face_areas[cluster]))
        if cluster_area < 1.0:
            continue  # noise floor -- a couple of stray flat faces isn't a real bridge
        vert_indices = np.unique(mesh.faces[cluster].flatten())
        pts = mesh.vertices[vert_indices]
        xy = pts[:, :2]
        span = float(np.linalg.norm(xy.max(axis=0) - xy.min(axis=0)))
        if span >= max_bridge_span_mm:
            bridges.append(Bridge(
                location=[round(float(c), 2) for c in pts.mean(axis=0)],
                span_mm=round(span, 2),
                area_mm2=round(cluster_area, 2),
            ))
            bridge_face_indices.extend(int(f) for f in cluster)

    bridges.sort(key=lambda b: b.span_mm, reverse=True)
    true_count = len(bridges)
    return bridges[:max_reported], true_count, sorted(set(bridge_face_indices))[:MAX_FACE_INDICES]


def check_trapped_overhang(
    mesh: trimesh.Trimesh,
    overhang_angle_limit_deg: float = 45.0,
    min_face_area_mm2: float = 0.05,
    max_reported: int = 20,
    min_gap_mm: float = 3.0,
) -> Tuple[List[TrappedOverhang], int, List[int]]:
    """Returns (capped list for markers, TRUE total trapped-overhang count,
    ALL trapped-overhang face indices for solid-highlight rendering) -- the
    true count must be used for severity/scoring, since the returned list is
    capped at max_reported for payload size.

    min_gap_mm filters out faces where the "blocking" geometry is only a
    few mm below -- e.g. the top-inner surface of a small hole printed with
    its axis horizontal ray-casts straight down onto the opposite side of
    the SAME hole, which is a completely normal, self-bridging FDM feature
    (any circular hole prints this way) and not a real "no support column
    can ever reach this" defect. Only a gap large enough that a genuine
    void/cavity separates the face from anything to lean/bridge onto counts
    as truly unsupportable.
    """
    angles = _face_angles_from_z_deg(mesh)
    face_areas = mesh.area_faces
    overhang_limit = 180.0 - overhang_angle_limit_deg
    on_plate_mask = mesh.triangles_center[:, 2] < (mesh.bounds[0][2] + 0.1)
    overhang_mask = (angles > overhang_limit) & ~on_plate_mask & (face_areas >= min_face_area_mm2)

    overhang_indices = np.where(overhang_mask)[0]
    if len(overhang_indices) == 0:
        return [], 0, []

    centroids = mesh.triangles_center[overhang_indices]
    normals = mesh.face_normals[overhang_indices]
    plate_z = float(mesh.bounds[0][2])

    # Nudge each ray's origin along the FACE'S OWN normal (not a fixed axis)
    # by the same 0.01mm epsilon wall_thickness.py uses -- an overhang face's
    # normal points outward/away from the solid, so this reliably starts the
    # ray in open air just off its own surface instead of immediately
    # re-hitting the originating triangle.
    offset = 0.01
    ray_origins = centroids + normals * offset
    ray_directions = np.tile(np.array([0.0, 0.0, -1.0]), (len(ray_origins), 1))

    try:
        locations, index_ray, _ = mesh.ray.intersects_location(
            ray_origins=ray_origins, ray_directions=ray_directions, multiple_hits=False,
        )
    except Exception:
        return [], 0, []

    hit_z_by_ray: dict[int, float] = {}
    for loc, ray_idx in zip(locations, index_ray):
        ray_idx = int(ray_idx)
        z = float(loc[2])
        # Keep the highest hit per ray -- multiple_hits=False should already
        # give one, but guard defensively.
        if ray_idx not in hit_z_by_ray or z > hit_z_by_ray[ray_idx]:
            hit_z_by_ray[ray_idx] = z

    results: List[TrappedOverhang] = []
    trapped_face_indices: List[int] = []
    for i, face_idx in enumerate(overhang_indices):
        hit_z = hit_z_by_ray.get(i)
        if hit_z is None:
            continue  # nothing below -- open air straight down to the plate/past it, not trapped
        if hit_z <= plate_z + 0.5:
            continue  # hit is effectively bed level -- a straight column can still land there
        gap_mm = float(centroids[i][2] - hit_z)
        if gap_mm < min_gap_mm:
            continue  # blocking surface is right there -- self-bridges, not a real support blocker
        results.append(TrappedOverhang(
            location=[round(float(c), 2) for c in centroids[i]],
            blocked_at_z_mm=round(hit_z, 2),
            gap_mm=round(gap_mm, 2),
        ))
        trapped_face_indices.append(int(face_idx))

    results.sort(key=lambda t: t.gap_mm, reverse=True)
    true_count = len(results)
    return results[:max_reported], true_count, trapped_face_indices[:MAX_FACE_INDICES]


def check_support_risk(
    mesh: trimesh.Trimesh,
    overhang_angle_limit_deg: float = 45.0,
    max_bridge_span_mm: float = 30.0,
) -> SupportRiskResult:
    bridges, bridge_count, bridge_face_indices = check_bridge_span(mesh, max_bridge_span_mm=max_bridge_span_mm)
    trapped, trapped_count, trapped_face_indices = check_trapped_overhang(mesh, overhang_angle_limit_deg=overhang_angle_limit_deg)
    return SupportRiskResult(
        has_bridge_risk=bridge_count > 0,
        has_trapped_overhang=trapped_count > 0,
        bridge_count=bridge_count,
        trapped_overhang_count=trapped_count,
        bridges=bridges,
        trapped_overhangs=trapped,
        bridge_face_indices=bridge_face_indices,
        trapped_overhang_face_indices=trapped_face_indices,
    )
