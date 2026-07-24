"""
Warping Risk (S3) — largest contiguous build-plate contact area
================================================================================
A materially different physical concern from Sharp Corners (S1): warping is
driven by differential thermal contraction across a large FLAT area cooling
unevenly (the classic ABS corner-lift), not by stress concentration at a
sharp geometric edge. An external reference DFM tool we reviewed bundles
"sharp corners & warping" under one check ID -- deliberately kept separate
here, since a part can have either problem without the other (a smooth,
finned heatsink has zero sharp corners but a huge warp-prone flat base; a
small bracket can have sharp internal corners with no flat base large enough
to warp at all).

Groups connected build-plate-contact faces (same convention as
orientation.py's on_plate_mask: face centroid within 0.1mm of the mesh's own
minimum Z) into regions via face-adjacency clustering (same pattern as
support_risk.py's, duplicated rather than imported so this module stays
independently testable), takes the LARGEST contiguous region's total area,
and compares it against the material's warp_safe_area_mm2 threshold
(material_thresholds.py) -- PLA tolerates a much larger flat base before
corner-lifting becomes a real risk than ABS/ASA/Nylon/PC do.
"""

from collections import defaultdict
from typing import List

import numpy as np
import trimesh

from models import WarpingRiskResult


def _cluster_faces(mesh: trimesh.Trimesh, qualifying_mask: np.ndarray) -> List[List[int]]:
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


def check_warping_risk(
    mesh: trimesh.Trimesh,
    warp_safe_area_mm2: float = 5000.0,
) -> WarpingRiskResult:
    face_areas = mesh.area_faces
    plate_z = float(mesh.bounds[0][2])
    on_plate_mask = mesh.triangles_center[:, 2] < (plate_z + 0.1)

    clusters = _cluster_faces(mesh, on_plate_mask)
    if not clusters:
        return WarpingRiskResult(
            has_warping_risk=False, largest_flat_base_area_mm2=0.0,
            safe_area_threshold_mm2=warp_safe_area_mm2, location=None,
        )

    cluster_areas = [float(np.sum(face_areas[c])) for c in clusters]
    largest_idx = int(np.argmax(cluster_areas))
    largest_area = cluster_areas[largest_idx]
    largest_cluster = clusters[largest_idx]

    vert_indices = np.unique(mesh.faces[largest_cluster].flatten())
    centroid = mesh.vertices[vert_indices].mean(axis=0)

    return WarpingRiskResult(
        has_warping_risk=largest_area > warp_safe_area_mm2,
        largest_flat_base_area_mm2=round(largest_area, 2),
        safe_area_threshold_mm2=warp_safe_area_mm2,
        location=[round(float(c), 2) for c in centroid],
        face_indices=[int(f) for f in largest_cluster],
    )
