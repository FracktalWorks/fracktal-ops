"""
Sharp Corners / Fillets — S1 (unfilleted concave-edge stress risers)
================================================================================
For every pair of adjacent faces (an internal mesh edge), trimesh already
classifies convex vs. concave (face_adjacency_convex) and gives the angle
between the two face normals (face_adjacency_angles). Only CONCAVE edges are
flagged here -- a sharp CONVEX edge is an external corner, which isn't a
mechanical stress riser the way an unfilleted internal corner is. (A public
reference DFM tool we reviewed doesn't distinguish convex from concave at
all, which over-reports external corners that are mechanically fine.)

Why a single sharp edge is a reasonable proxy for "no fillet", without real
curvature analysis: a genuinely filleted transition, once triangulated, is
tessellated as many small-angle steps spread across a strip of narrow faces.
A hard, unfilleted corner is tessellated as ONE edge carrying the entire turn
angle. So a single concave edge with a large turn angle is strong evidence of
an abrupt, unfilleted transition -- a smooth fillet would never concentrate
that much turn into one edge.

Connected sharp edges (sharing a vertex) are grouped into one cluster/location
via a graph walk, same pattern as mesh_integrity.py's boundary loops and
cavity.py's boundary loops -- so one physical corner line (made of many small
triangulated edges) is reported once, not as dozens of near-duplicate points.
"""

from collections import defaultdict
from typing import List

import numpy as np
import trimesh

from models import SharpCorner, SharpCornerResult

MAX_FACE_INDICES = 10_000  # generous cap for plain-int lists (cheap vs. [x,y,z] location arrays)


def check_sharp_corners(
    mesh: trimesh.Trimesh,
    min_angle_deg: float = 30.0,
    full_severity_angle_deg: float = 90.0,
    max_reported: int = 20,
) -> SharpCornerResult:
    """Flag concave mesh edges sharper than min_angle_deg (a genuine internal
    corner, not curved-surface tessellation noise), severity-ramped up to
    full_severity_angle_deg (a hard right-angle corner with no fillet at all)."""
    try:
        adjacency = mesh.face_adjacency
        angles_deg = np.degrees(mesh.face_adjacency_angles)
        convex = mesh.face_adjacency_convex
        edge_vertices = mesh.face_adjacency_edges
    except Exception:
        return SharpCornerResult(has_sharp_corners=False, sharp_corner_percentage=0.0, corner_count=0, corners=[])

    total_edges = len(adjacency)
    if total_edges == 0:
        return SharpCornerResult(has_sharp_corners=False, sharp_corner_percentage=0.0, corner_count=0, corners=[])

    concave_mask = ~convex
    ramp_span = max(full_severity_angle_deg - min_angle_deg, 1e-6)
    severity = np.clip((angles_deg - min_angle_deg) / ramp_span, 0.0, 1.0)
    severity = np.where(concave_mask, severity, 0.0)
    sharp_mask = concave_mask & (angles_deg >= min_angle_deg)

    sharp_percentage = float(np.sum(severity)) / total_edges * 100.0

    corners: List[SharpCorner] = []
    sharp_indices = np.where(sharp_mask)[0]

    # A genuinely messy/degenerate mesh (self-intersecting, noisy scan data,
    # widespread bad normals) can flag an enormous number of "sharp" edges --
    # this is a public, anonymous-upload service, so worst-case latency must
    # stay bounded regardless of how bad the input is. Full graph clustering
    # only matters for merging a handful of edges into one physical corner;
    # past this many candidates it's cheaper (and still useful) to just take
    # the individually sharpest edges directly, since only max_reported get
    # returned either way.
    max_edges_to_cluster = 20_000
    if len(sharp_indices) > max_edges_to_cluster:
        top_k = sharp_indices[np.argsort(angles_deg[sharp_indices])[::-1][:max_reported]]
        for idx in top_k:
            idx = int(idx)
            v0, v1 = edge_vertices[idx]
            centroid = mesh.vertices[[int(v0), int(v1)]].mean(axis=0)
            corners.append(SharpCorner(
                location=[round(float(c), 2) for c in centroid],
                angle_deg=round(float(angles_deg[idx]), 1),
                edge_count=1,
            ))
        # corner_count is the TRUE number of sharp edges found (not clustered
        # into physical corners in this fallback path, and NOT the length of
        # the capped `corners` marker list) -- reporting len(corners) here
        # would silently plateau at max_reported regardless of how many
        # sharp edges actually exist, which previously made severity look
        # identical for a mesh with 21 sharp edges and one with 2,000.
        all_face_indices = sorted(set(int(f) for pair in adjacency[sharp_indices] for f in pair))
        return SharpCornerResult(
            has_sharp_corners=len(sharp_indices) > 0,
            sharp_corner_percentage=round(sharp_percentage, 2),
            corner_count=int(len(sharp_indices)),
            corners=corners,
            corner_face_indices=all_face_indices[:MAX_FACE_INDICES],
        )

    if len(sharp_indices) > 0:
        # Group connected sharp edges (sharing a vertex) into clusters via a
        # graph walk -- one physical corner line shouldn't be reported as
        # dozens of near-identical points.
        vertex_to_edges: dict[int, list[int]] = defaultdict(list)
        for idx in sharp_indices:
            v0, v1 = edge_vertices[idx]
            vertex_to_edges[int(v0)].append(int(idx))
            vertex_to_edges[int(v1)].append(int(idx))

        visited: set[int] = set()
        clusters: List[list[int]] = []
        for start in sharp_indices:
            start = int(start)
            if start in visited:
                continue
            stack = [start]
            visited.add(start)
            cluster = [start]
            while stack:
                current = stack.pop()
                for v in edge_vertices[current]:
                    for neighbor in vertex_to_edges[int(v)]:
                        if neighbor not in visited:
                            visited.add(neighbor)
                            cluster.append(neighbor)
                            stack.append(neighbor)
            clusters.append(cluster)

        # Report the sharpest clusters first when capped.
        clusters.sort(key=lambda c: max(angles_deg[i] for i in c), reverse=True)
        true_cluster_count = len(clusters)
        for cluster in clusters[:max_reported]:
            verts: set[int] = set()
            for idx in cluster:
                v0, v1 = edge_vertices[idx]
                verts.add(int(v0))
                verts.add(int(v1))
            centroid = mesh.vertices[list(verts)].mean(axis=0)
            max_angle = max(angles_deg[i] for i in cluster)
            corners.append(SharpCorner(
                location=[round(float(c), 2) for c in centroid],
                angle_deg=round(float(max_angle), 1),
                edge_count=len(cluster),
            ))
    else:
        true_cluster_count = 0

    # corner_count is the TRUE number of clustered corners found, computed
    # BEFORE the `corners` marker list gets capped at max_reported -- using
    # len(corners) here would silently plateau at 20 regardless of whether
    # a mesh has 21 real corners or 2,000, which is exactly what happened
    # before this fix (severity, score deduction, and the "N unfilleted
    # corner(s) found" recommendation text were all reading the capped
    # count instead of the true one).
    # corner_face_indices covers EVERY sharp edge found (not just the capped
    # `corners` markers) -- for solid-highlight rendering of the true extent.
    all_face_indices = sorted(set(int(f) for pair in adjacency[sharp_indices] for f in pair)) if len(sharp_indices) > 0 else []
    return SharpCornerResult(
        has_sharp_corners=true_cluster_count > 0,
        sharp_corner_percentage=round(sharp_percentage, 2),
        corner_count=true_cluster_count,
        corners=corners,
        corner_face_indices=all_face_indices[:MAX_FACE_INDICES],
    )
