"""
Cavity / Trapped Volume — C1 (cavity accessibility), C2 (trapped volumes)
================================================================================
A hollowed part with no drain/escape hole is topologically two (or more)
disconnected watertight shells — an outer shell and one or more inner shells —
that share no geometry. A shelled part *with* a drain hole is a single
connected shell. trimesh.split() does the face-adjacency connected-component
decomposition -- NOTE: despite an earlier version of this docstring's claim,
this genuinely requires the networkx package whenever any resulting component
isn't already watertight (trimesh's fill_holes() uses networkx.cycle_basis
internally to find hole loops) -- confirmed missing from this service's
dependencies and silently swallowed by the broad except below, meaning this
check likely never worked on any hollow-with-a-hole test case. Fixed by
adding networkx to pyproject.toml.

check_cavities() (C2): split into components; for every pair, use bounding-box
containment as a cheap first filter, then trimesh's ray-cast-based
Trimesh.contains() to confirm one component's vertices genuinely sit inside
another's volume -- this only catches FULLY SEALED voids (no opening at all).

check_cavity_access() (C1): a DIFFERENT, complementary failure mode -- a
cavity *with* an opening that's too narrow to be practically useful (can't
drain resin/powder, can't fit a support-removal tool through it). Finds
boundary-loop openings (same graph-walk grouping as mesh_integrity.py's hole
detection, duplicated here rather than shared to keep each check module
independently testable), estimates each opening's diameter from its loop
vertices, and ray-casts inward from the opening to measure how deep the
cavity behind it goes. A hole whose cavity depth is many times its own
diameter (default 5x, matching the "blind hole" heuristic: a 1mm hole into a
20mm-deep cavity is unusable, a 1mm hole into a 2mm-deep dimple is fine) is
flagged as a narrow opening.
"""

from collections import defaultdict
from typing import List, Tuple

import numpy as np
import trimesh
from trimesh import grouping

from models import CavityResult, NarrowOpening, TrappedCavity

MAX_FACE_INDICES = 10_000  # generous cap for plain-int lists (cheap vs. [x,y,z] location arrays)
MIN_CAVITY_VOLUME_MM3 = 1.0  # noise floor -- a ~0mm3 "cavity" is numerical debris, not a real manufacturing concern
MAX_REPORTED_CAVITIES = 20  # bound marker/payload size, same convention as every other capped list


def _bbox_contains(outer: trimesh.Trimesh, inner: trimesh.Trimesh) -> bool:
    o_min, o_max = outer.bounds
    i_min, i_max = inner.bounds
    return bool(np.all(i_min >= o_min) and np.all(i_max <= o_max))


def check_cavities(mesh: trimesh.Trimesh) -> CavityResult:
    try:
        components = mesh.split(only_watertight=False)
    except Exception:
        components = [mesh]

    if len(components) < 2:
        # No fully-sealed cavity possible with a single component -- but a
        # single shell can still have a narrow-but-open hole into its own
        # hollow interior (the common case: one shell, one small drain hole,
        # never splits into 2 components since it's still one connected
        # mesh), so cavity ACCESS still needs checking on this path.
        narrow_openings, narrow_opening_count, narrow_opening_faces = check_cavity_access(mesh)
        return CavityResult(
            has_trapped_cavity=False, cavity_count=0, total_trapped_volume_mm3=0.0,
            cavities=[], narrow_opening_count=narrow_opening_count, narrow_openings=narrow_openings,
            narrow_opening_face_indices=narrow_opening_faces,
        )

    trapped_indices: set[int] = set()
    cavities: List[TrappedCavity] = []

    for i, outer in enumerate(components):
        if not outer.is_watertight:
            continue
        for j, inner in enumerate(components):
            if i == j or j in trapped_indices:
                continue
            if not _bbox_contains(outer, inner):
                continue
            # A non-watertight inner component's .volume is documented by
            # trimesh itself as "garbage" (base.py's own volume docstring).
            # mesh.split() on a badly fragmented/non-manifold mesh can produce
            # hundreds of disconnected shards -- treating every one of these
            # as a genuine trapped cavity produced dozens/hundreds of false
            # "0.0mm3 trapped" results on a real test file (a mesh with 52
            # non-manifold edges split into 479 components, only 11 of them
            # actually watertight) that were really just broken-mesh debris,
            # not an intentional hollow void a designer created. Requiring
            # the inner component to be watertight makes its volume
            # meaningful; requiring a real minimum volume filters out
            # numerical-noise near-zero "cavities" that aren't a
            # manufacturing concern either way.
            if not inner.is_watertight:
                continue
            try:
                # Sample a handful of the inner component's vertices — if the
                # majority sit inside the outer shell's volume, it's trapped.
                sample = inner.vertices[:: max(1, len(inner.vertices) // 50)]
                inside = outer.contains(sample)
                if inside.mean() > 0.9:
                    inner_volume = abs(float(inner.volume))
                    if inner_volume < MIN_CAVITY_VOLUME_MM3:
                        continue
                    trapped_indices.add(j)
                    cavities.append(TrappedCavity(
                        volume_mm3=round(inner_volume, 2),
                        centroid=[round(float(c), 2) for c in inner.centroid],
                    ))
            except Exception:
                continue  # a malformed component shouldn't crash the whole check

    # total_volume and cavity_count reflect ALL genuine trapped cavities found
    # -- cavities (the marker list) is capped afterward for payload/render
    # size, same capped-list-vs-true-count pattern as every other check in
    # this service (see HOW_IT_WORKS.md §6).
    total_volume = sum(c.volume_mm3 for c in cavities)
    true_cavity_count = len(cavities)
    cavities.sort(key=lambda c: c.volume_mm3, reverse=True)
    cavities = cavities[:MAX_REPORTED_CAVITIES]

    narrow_openings, narrow_opening_count, narrow_opening_faces = check_cavity_access(mesh)
    return CavityResult(
        has_trapped_cavity=true_cavity_count > 0,
        cavity_count=true_cavity_count,
        total_trapped_volume_mm3=round(total_volume, 2),
        cavities=cavities,
        narrow_opening_count=narrow_opening_count,
        narrow_openings=narrow_openings,
        narrow_opening_face_indices=narrow_opening_faces,
    )


def _boundary_loops(mesh: trimesh.Trimesh) -> list[list[int]]:
    """Group boundary edges (edges belonging to exactly one face) into
    connected vertex loops -- one loop per hole. Same graph-walk approach as
    mesh_integrity.py's hole-location detection (duplicated rather than
    imported, so each check module stays independently testable)."""
    try:
        # Vectorized boundary-edge detection (see mesh_integrity.py for the
        # same fix and the measured ~27x speedup) -- converting every edge
        # to a Python tuple and running collections.Counter over all of them
        # costs real seconds on a large mesh, paid even when there are zero
        # holes. Only the (usually much smaller) boundary subset gets
        # tuple-converted, since the graph walk below expects tuples.
        edges = mesh.edges_sorted
        boundary_indices = grouping.group_rows(edges, require_count=1)
        boundary_edges = [tuple(e) for e in edges[boundary_indices]]
    except Exception:
        return []

    adjacency: dict[int, list[tuple[int, int]]] = {}
    for e in boundary_edges:
        adjacency.setdefault(e[0], []).append(e)
        adjacency.setdefault(e[1], []).append(e)

    visited_edges: set[tuple[int, int]] = set()
    loops: list[list[int]] = []
    for start_edge in boundary_edges:
        if start_edge in visited_edges:
            continue
        loop_vertices = [start_edge[0]]
        visited_edges.add(start_edge)
        current_vertex = start_edge[1]
        max_steps = len(boundary_edges) + 1
        steps = 0
        while current_vertex != loop_vertices[0] and steps < max_steps:
            loop_vertices.append(current_vertex)
            next_edges = [ne for ne in adjacency.get(current_vertex, []) if ne not in visited_edges]
            if not next_edges:
                break
            next_edge = next_edges[0]
            visited_edges.add(next_edge)
            current_vertex = next_edge[0] if next_edge[1] == current_vertex else next_edge[1]
            steps += 1
        loops.append(loop_vertices)
    return loops


def check_cavity_access(
    mesh: trimesh.Trimesh,
    min_depth_to_diameter_ratio: float = 5.0,
    max_reported: int = 20,
) -> Tuple[List[NarrowOpening], int, List[int]]:
    """For each hole (boundary loop) in the mesh, estimate the opening's
    diameter and ray-cast inward to measure how deep the cavity behind it
    goes. Flags openings where depth >> diameter -- practically inaccessible
    even though, unlike check_cavities()'s fully-sealed case, there IS an
    opening here. Returns (capped list for markers, TRUE total count, ALL
    incident face indices for solid-highlight rendering) -- the true count
    must be used for severity/scoring, since the returned list is capped at
    max_reported for payload size."""
    loops = _boundary_loops(mesh)
    if not loops:
        return [], 0, []

    # Build incident-faces lookup only for the (typically tiny) subset of
    # vertices that actually sit on a boundary loop, instead of trimesh's
    # mesh.vertex_faces -- that computes a table for EVERY vertex in the
    # mesh, and falls back to a slow per-vertex Python loop whenever the
    # mesh has degenerate faces (common on messy real-world uploads). We
    # only ever look up a handful of loop vertices, so there's no reason to
    # pay for the whole-mesh table.
    loop_vertex_ids: set[int] = set()
    for loop in loops:
        loop_vertex_ids.update(int(v) for v in loop)

    vertex_to_faces: dict[int, list[int]] = defaultdict(list)
    if loop_vertex_ids:
        faces = mesh.faces
        relevant_mask = np.isin(faces, list(loop_vertex_ids)).any(axis=1)
        for face_idx in np.where(relevant_mask)[0]:
            for v in faces[face_idx]:
                v = int(v)
                if v in loop_vertex_ids:
                    vertex_to_faces[v].append(int(face_idx))

    results: List[NarrowOpening] = []
    all_incident_faces: set[int] = set()
    for loop in loops:
        if len(loop) < 3:
            continue
        loop_vertices = mesh.vertices[loop]
        centroid = loop_vertices.mean(axis=0)
        radii = np.linalg.norm(loop_vertices - centroid, axis=1)
        diameter = 2.0 * float(np.mean(radii))
        if diameter < 1e-6:
            continue

        # Inward direction: average normal of faces touching this loop's
        # vertices, negated -- those faces' outward normals point away from
        # the solid, so travelling opposite them heads into the cavity.
        incident_faces: set[int] = set()
        for v in loop:
            for f in vertex_to_faces.get(int(v), []):
                incident_faces.add(f)
        if not incident_faces:
            continue
        avg_normal = mesh.face_normals[list(incident_faces)].mean(axis=0)
        norm = np.linalg.norm(avg_normal)
        if norm < 1e-9:
            continue
        inward_direction = -avg_normal / norm

        # Start just past the opening plane so the ray doesn't immediately
        # self-intersect the boundary edge it originated from.
        origin = centroid + inward_direction * (diameter * 0.1 + 0.05)
        try:
            locations, _, _ = mesh.ray.intersects_location(
                ray_origins=[origin], ray_directions=[inward_direction],
            )
        except Exception:
            continue
        if len(locations) == 0:
            continue  # ray found nothing -- opening leads to open space, not a cavity

        depth = float(np.min(np.linalg.norm(locations - origin, axis=1)))
        if depth / diameter >= min_depth_to_diameter_ratio:
            results.append(NarrowOpening(
                location=[round(float(c), 2) for c in centroid],
                estimated_diameter_mm=round(diameter, 2),
                estimated_depth_mm=round(depth, 2),
            ))
            all_incident_faces.update(incident_faces)

    results.sort(key=lambda o: o.estimated_depth_mm / max(o.estimated_diameter_mm, 1e-6), reverse=True)
    true_count = len(results)
    return results[:max_reported], true_count, sorted(all_incident_faces)[:MAX_FACE_INDICES]
