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
        ), None

    issues: list[str] = []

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
    face_areas = mesh.area_faces
    degenerate_threshold = 1e-10  # mm²
    degenerate_count = int(np.sum(face_areas < degenerate_threshold))
    if degenerate_count > 0:
        issues.append(
            f"Found {degenerate_count} degenerate (zero-area) triangle(s). "
            "These can cause slicing artifacts."
        )

    # ── Boundary edges (holes) ──
    try:
        edges = mesh.edges_sorted
        edge_tuples = [tuple(e) for e in edges]
        edge_counts = Counter(edge_tuples)
        boundary_edges = [e for e, count in edge_counts.items() if count == 1]
        hole_count = max(len(boundary_edges) // 3, 0)  # approximate: 3 boundary edges ≈ 1 hole
    except Exception:
        hole_count = 0 if is_watertight else 1

    if hole_count > 0 and is_watertight:
        hole_count = 0  # trust trimesh's watertight check over the edge-counting approximation

    if hole_count > 0:
        issues.append(
            f"Detected approximately {hole_count} hole(s) in the mesh. "
            "Repair with Netfabb, MeshMixer, or your CAD software."
        )

    # M2 — a mesh is manifold if it's watertight, has consistent winding, and no degenerate faces
    is_manifold = is_watertight and is_winding_consistent and degenerate_count == 0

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
    ), mesh
