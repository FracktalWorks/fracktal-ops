"""
Mesh Integrity — M1 (watertight), M2 (non-manifold/inverted normals),
M4 (degenerate faces), M8 (format validation, runs first)
================================================================================
Same algorithms as apps/dfm/dfm_logic.py::check_manifold — ported rather than
imported, since this service is deliberately isolated from apps/dfm (see the
DFM Checker plan's isolation trade-off note). M8 is new: this module owns the
initial STL load/parse so a garbage upload fails fast with a clear message
instead of an unhandled exception downstream.
"""

from collections import Counter
from typing import Optional

import numpy as np
import trimesh

from models import MeshIntegrityResult


def load_stl_or_none(stl_path: str) -> tuple[Optional[trimesh.Trimesh], Optional[str]]:
    """M8 — attempt to parse the file. Returns (mesh, None) on success or
    (None, error_message) on failure, so the caller can fail fast."""
    try:
        mesh = trimesh.load(stl_path, force="mesh")
        if not isinstance(mesh, trimesh.Trimesh) or len(mesh.faces) == 0:
            return None, "File parsed but contains no triangles."
        return mesh, None
    except Exception as e:
        return None, f"Failed to parse STL file: {e}"


def check_mesh_integrity(stl_path: str) -> tuple[MeshIntegrityResult, Optional[trimesh.Trimesh]]:
    """
    Validate the mesh for manifold integrity and common STL issues.

    Returns (result, mesh). mesh is None if the file failed to parse (M8) —
    callers must check is_valid_format before running any other check.
    """
    mesh, parse_error = load_stl_or_none(stl_path)
    if mesh is None:
        return MeshIntegrityResult(
            is_valid_format=False,
            is_watertight=False,
            is_manifold=False,
            has_inverted_normals=False,
            has_volume=False,
            hole_count=0,
            degenerate_face_count=0,
            volume_mm3=0.0,
            triangle_count=0,
            issues=[parse_error or "File could not be parsed."],
            hole_locations=[],
            degenerate_face_locations=[],
        ), None

    issues: list[str] = []

    # ── Unit-scale sanity check (M9) ──────────────────────────────────────
    # A very common real-world mistake: a model authored in inches (or some
    # other unit) gets uploaded as-is, silently becoming a 25.4x-scaled part.
    # Info-level only -- this is a heuristic nudge to double check, not a
    # verdict on the mesh itself.
    unit_scale_warning: Optional[str] = None
    try:
        max_dim = float(np.max(mesh.bounds[1] - mesh.bounds[0]))
        if max_dim > 2000.0:
            unit_scale_warning = (
                f"This part is {max_dim:.0f}mm on its largest side — unusually large for FDM. "
                "Double check it wasn't exported in the wrong units (e.g. meters instead of mm)."
            )
        elif max_dim < 0.5:
            unit_scale_warning = (
                f"This part is only {max_dim:.2f}mm on its largest side — unusually small. "
                "Double check it wasn't exported in the wrong units (e.g. inches read as mm)."
            )
    except Exception:
        pass

    # ── Watertight (M1) ──
    is_watertight = bool(mesh.is_watertight)
    if not is_watertight:
        issues.append("Mesh is not watertight — it has open boundaries (holes).")

    # ── Volume ──
    has_volume = bool(mesh.is_volume)
    try:
        volume = float(mesh.volume)
    except Exception:
        volume = 0.0
        has_volume = False

    if not has_volume:
        issues.append("Mesh does not enclose a valid volume.")
    elif volume < 0:
        issues.append(f"Mesh volume is negative ({volume:.2f} mm³) — face normals may be inverted.")

    # ── Winding consistency (inverted normals) ──
    try:
        is_winding_consistent = bool(mesh.is_winding_consistent)
    except Exception:
        is_winding_consistent = True

    has_inverted_normals = not is_winding_consistent
    if has_inverted_normals:
        issues.append(
            "Face winding is inconsistent — some normals point inward. "
            "Recalculate normals in your CAD/mesh editor."
        )

    # ── Degenerate faces (M4) ──
    max_reported_regions = 20  # bound payload size, same convention as wall_thickness.py
    face_areas = mesh.area_faces
    degenerate_threshold = 1e-10  # mm²
    degenerate_mask = face_areas < degenerate_threshold
    degenerate_count = int(np.sum(degenerate_mask))
    degenerate_face_locations: list[list[float]] = []
    if degenerate_count > 0:
        issues.append(
            f"Found {degenerate_count} degenerate (zero-area) triangle(s). "
            "These can cause slicing artifacts."
        )
        degenerate_indices = np.where(degenerate_mask)[0][:max_reported_regions]
        degenerate_face_locations = [
            [round(float(c), 2) for c in mesh.triangles_center[idx]] for idx in degenerate_indices
        ]

    # ── Boundary edges (holes) ──
    hole_locations: list[list[float]] = []
    hole_count_is_exact = False
    try:
        edges = mesh.edges_sorted
        edge_tuples = [tuple(e) for e in edges]
        edge_counts = Counter(edge_tuples)
        boundary_edges = [e for e, count in edge_counts.items() if count == 1]

        # Group boundary edges into connected loops (one per hole) via a
        # simple graph walk, so the count is exact (one loop == one hole)
        # and each hole gets a single representative centroid, instead of
        # the old len(boundary_edges)//3 heuristic (assumes every hole is
        # a triangular gap, which undercounts/overcounts anything bigger).
        try:
            adjacency: dict[int, list[tuple[int, int]]] = {}
            for e in boundary_edges:
                adjacency.setdefault(e[0], []).append(e)
                adjacency.setdefault(e[1], []).append(e)

            visited_edges: set[tuple[int, int]] = set()
            hole_loops: list[list[int]] = []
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
                hole_loops.append(loop_vertices)

            hole_count = len(hole_loops)
            hole_locations = [
                [round(float(c), 2) for c in mesh.vertices[loop].mean(axis=0)]
                for loop in hole_loops[:max_reported_regions]
            ]
            hole_count_is_exact = True
        except Exception:
            # Loop-grouping failed on some edge case — fall back to the old
            # approximate count and report boundary-edge midpoints instead
            # of true per-hole centroids, rather than losing location data.
            hole_count = max(len(boundary_edges) // 3, 0)
            hole_locations = [
                [round(float(c), 2) for c in mesh.vertices[list(e)].mean(axis=0)]
                for e in boundary_edges[:max_reported_regions]
            ]
    except Exception:
        hole_count = 0 if is_watertight else 1

    if hole_count > 0 and is_watertight:
        hole_count = 0  # trust trimesh's watertight check over the edge-counting approximation
        hole_locations = []

    if hole_count > 0:
        qualifier = "" if hole_count_is_exact else "approximately "
        issues.append(
            f"Detected {qualifier}{hole_count} hole(s) in the mesh. "
            "Repair with Netfabb, MeshMixer, or your CAD software."
        )

    # M2 — a mesh is manifold if it's watertight, has consistent winding, and no degenerate faces
    is_manifold = is_watertight and is_winding_consistent and degenerate_count == 0

    if unit_scale_warning:
        issues.append(unit_scale_warning)

    if not issues:
        issues.append("No issues detected — mesh is valid for 3D printing.")

    return MeshIntegrityResult(
        is_valid_format=True,
        is_watertight=is_watertight,
        is_manifold=is_manifold,
        has_inverted_normals=has_inverted_normals,
        has_volume=has_volume,
        hole_count=hole_count,
        degenerate_face_count=degenerate_count,
        volume_mm3=round(volume, 2),
        triangle_count=len(mesh.faces),
        issues=issues,
        hole_locations=hole_locations,
        degenerate_face_locations=degenerate_face_locations,
        unit_scale_warning=unit_scale_warning,
    ), mesh
