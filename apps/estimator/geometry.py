"""
Shared geometry summary — the four numbers every process needs.

`ESTIMATION-ENGINE.md` §6's asset-disposition table says `apps/slicer-service`'s
`geometry.py` should "move into the estimator; both tiers share one geometry
summary".

**Decision taken here: duplicate the trimesh volume/bbox/area logic rather
than move or share it, and say so.** The reasons, in order:

  - `apps/slicer-service` and `apps/estimator` are independently deployed
    services with separate Dockerfiles and separate `uv` projects. This repo
    has no root `package.json`/workspace and no shared Python package (see
    CLAUDE.md: "each app is its own project with its own package manager"),
    so there is no import path one could share across them without inventing
    a packaging layer that is out of scope for FC-5.
  - Moving it would break `apps/slicer-service`, which the task forbids: its
    `analyze_geometry()` and `check_slicing_feasibility()` are called by
    `main.py` and covered by `test_geometry.py` there.
  - The two copies are not actually the same function. The slicer's returns
    `boundingBox`/`isManifold` shaped for its own `/analyze` response; this
    one returns the estimate contract's `geometry` block (§3), which the
    slicer's has no concept of — oriented bounding box, packing ratio,
    geometry hash, unit warning.

What genuinely IS shared is the *mesh-complexity pre-gate* thresholds, which
are duplicated verbatim below with the constant names kept identical so a
`grep NON_WATERTIGHT_TRIANGLE_LIMIT` finds both. If a third consumer ever
appears, that is the moment to extract a real shared package.
"""

from __future__ import annotations

import hashlib
import io
import logging
import math
import os
import re
import struct
from collections import defaultdict
from pathlib import Path
from typing import BinaryIO, Optional, Union

import numpy as np
import trimesh

logger = logging.getLogger("estimator.geometry")

# Conversions to millimetres for the contract's `scale.unit`.
UNIT_TO_MM: dict[str, float] = {
    "mm": 1.0,
    "cm": 10.0,
    "m": 1000.0,
    "in": 25.4,
}

# Mirrors apps/slicer-service/geometry.py — see the module docstring for why
# these are duplicated rather than imported.
NON_WATERTIGHT_TRIANGLE_LIMIT = 20_000
MAX_TRIANGLE_COUNT = 3_000_000

# Mesh bounded repair configuration (Issue #350)
ENABLE_MESH_BOUNDED_REPAIR = os.environ.get("ENABLE_MESH_BOUNDED_REPAIR", "true").lower() == "true"
MAX_REPAIRABLE_OPEN_EDGE_RATIO = float(os.environ.get("MESH_REPAIR_MAX_OPEN_EDGE_RATIO", "0.001"))
MAX_REPAIRABLE_COMPONENTS = int(os.environ.get("MESH_REPAIR_MAX_COMPONENTS", "1"))
MAX_BBOX_DELTA_RATIO = float(os.environ.get("MESH_REPAIR_MAX_BBOX_DELTA_RATIO", "0.001"))
MAX_VOLUME_DELTA_RATIO = float(os.environ.get("MESH_REPAIR_MAX_VOLUME_DELTA_RATIO", "0.005"))

# A part whose largest dimension is below this is almost certainly a unit
# mistake (a metre-unit or inch-unit STL read as millimetres), and a part
# above the second is larger than any build volume Fracktal runs. Both only
# raise `unitWarning`; neither rejects — the contract's §2.1 rule is that the
# caller must resolve units, and a warning is how the estimate says the
# resolution looks wrong.
IMPLAUSIBLE_MIN_EXTENT_MM = 1.0
IMPLAUSIBLE_MAX_EXTENT_MM = 2000.0


class MeshTooComplexError(ValueError):
    """Mesh should be rejected (413) before any sectioning work starts."""


class MeshUnusableError(ValueError):
    """Mesh cannot be sectioned at all (422)."""


def _scan_ascii_stream(stream: BinaryIO, max_triangles: int) -> int:
    count = 0
    while True:
        line = stream.readline(65536)
        if not line:
            break
        stripped = line.lstrip().lower()
        if stripped.startswith(b"facet"):
            count += 1
            if count > max_triangles:
                raise MeshTooComplexError(
                    f"This mesh has at least {count:,} triangles, above the "
                    f"{max_triangles:,}-triangle limit this service can estimate — "
                    "simplify/decimate the mesh, or route the part to a human."
                )
    return count

def _check_stream_complexity_preload(
    stream: BinaryIO,
    file_size: int,
    max_triangles: int,
) -> Optional[int]:
    if file_size < 84:
        stream.seek(0)
        sample = stream.read(84)
        if sample.lstrip().lower().startswith(b"solid"):
            stream.seek(0)
            return _scan_ascii_stream(stream, max_triangles)
        return 0

    header = stream.read(84)
    if len(header) < 84:
        return 0

    raw_count = struct.unpack("<I", header[80:84])[0]
    expected_binary_size = 84 + raw_count * 50

    if file_size == expected_binary_size:
        if raw_count > max_triangles:
            raise MeshTooComplexError(
                f"This mesh specifies {raw_count:,} triangles, above the "
                f"{max_triangles:,}-triangle limit this service can estimate — "
                "simplify/decimate the mesh, or route the part to a human."
            )
        return raw_count

    starts_with_solid = header[:6].lstrip().lower().startswith(b"solid")

    if not starts_with_solid:
        if raw_count > max_triangles:
            raise MeshTooComplexError(
                f"This mesh specifies {raw_count:,} triangles, above the "
                f"{max_triangles:,}-triangle limit this service can estimate — "
                "simplify/decimate the mesh, or route the part to a human."
            )
        return raw_count

    stream.seek(0)
    sample = stream.read(4096)
    has_null_bytes = b"\x00" in sample
    has_facet_keyword = bool(re.search(rb"\bfacet\b", sample, re.IGNORECASE))

    if has_null_bytes or not has_facet_keyword:
        if raw_count > max_triangles:
            raise MeshTooComplexError(
                f"This mesh specifies {raw_count:,} triangles, above the "
                f"{max_triangles:,}-triangle limit this service can estimate — "
                "simplify/decimate the mesh, or route the part to a human."
            )
        return raw_count

    stream.seek(0)
    return _scan_ascii_stream(stream, max_triangles)

def check_mesh_complexity_preload(
    source: Union[str, Path, bytes, BinaryIO],
    max_triangles: int = MAX_TRIANGLE_COUNT,
) -> Optional[int]:
    """
    Perform mesh complexity validation before invoking trimesh.load().

    This implementation is intentionally duplicated because apps/estimator and
    apps/slicer-service cannot currently share this code. It mirrors the
    corresponding reference implementation in apps/slicer-service/geometry.py.
    Behavioral fixes or security fixes must be applied consistently to both
    implementations.
    """
    if isinstance(source, (str, Path)):
        file_path = Path(source)
        if not file_path.exists():
            return None
        file_size = file_path.stat().st_size
        if file_size == 0:
            raise MeshUnusableError("Empty or corrupted mesh")
        with open(file_path, "rb") as f:
            return _check_stream_complexity_preload(f, file_size, max_triangles)
    elif isinstance(source, (bytes, bytearray)):
        file_size = len(source)
        if file_size == 0:
            raise MeshUnusableError("Empty or corrupted mesh")
        bio = io.BytesIO(source)
        return _check_stream_complexity_preload(bio, file_size, max_triangles)
    elif hasattr(source, "read") and hasattr(source, "seek"):
        pos = source.tell()
        source.seek(0, 2)
        file_size = source.tell() - pos
        source.seek(pos)
        if file_size == 0:
            raise MeshUnusableError("Empty or corrupted mesh")
        result = _check_stream_complexity_preload(source, file_size, max_triangles)
        source.seek(pos)
        return result
    return None

def load_mesh(path: str) -> "trimesh.Trimesh":
    check_mesh_complexity_preload(path, MAX_TRIANGLE_COUNT)
    mesh = trimesh.load(path, force="mesh")
    if mesh is None or getattr(mesh, "extents", None) is None or len(mesh.vertices) == 0:
        raise MeshUnusableError(
            "The uploaded file has no valid geometry (empty or corrupted mesh) — "
            "re-export it and try again."
        )
    return mesh


def scale_factor(scale: dict) -> float:
    """Resolve the contract's `scale` block to one multiplier into mm."""
    unit = str(scale.get("unit", "mm")).strip().lower()
    if unit not in UNIT_TO_MM:
        raise ValueError(f"unknown scale.unit {unit!r}; expected one of {sorted(UNIT_TO_MM)}")
    return UNIT_TO_MM[unit] * float(scale.get("factor", 1.0) or 1.0)


def apply_scale(mesh: "trimesh.Trimesh", factor: float) -> "trimesh.Trimesh":
    """
    Scale the mesh into millimetres and drop it onto z = 0.

    The rotation in the contract's `orientation` block is deliberately NOT
    applied: §2.1 says "the caller applies the rotation to the mesh before
    sending; the orientation block is recorded, not executed". Scale has no
    such rule, and `geometryHash` is specified as being "of the ORIENTED,
    SCALED mesh" — so scale is executed here and orientation is echoed.
    """
    m = mesh.copy()
    if factor != 1.0:
        m.apply_scale(factor)
    m.apply_translation([0.0, 0.0, -float(m.bounds[0][2])])
    return m


def geometry_hash(mesh: "trimesh.Trimesh") -> str:
    """
    sha256 over the scaled mesh's vertices and faces.

    Deliberately not trimesh's own `identifier_hash` (which is
    rotation/translation invariant by design) — the estimate is
    orientation-specific, so two poses of the same part must hash
    differently.
    """
    h = hashlib.sha256()
    h.update(np.ascontiguousarray(mesh.vertices, dtype=np.float64).round(6).tobytes())
    h.update(np.ascontiguousarray(mesh.faces, dtype=np.int64).tobytes())
    return "sha256:" + h.hexdigest()


# Above this many convex-hull vertices the minimal-OBB orientation is solved on
# a deterministic subsample. Measured: trimesh's exact solve took 32.9 s on
# the corpus's 327,680-triangle sphere, whose 163,842 vertices are ALL on the
# hull — longer than the whole FDM estimate, for a number §4.2.2 labels
# "reference only". The box stays valid either way: only the ORIENTATION comes
# from the subsample; the extents are then measured over every vertex in that
# frame, so the box always encloses the part and can only be marginally
# larger than the true minimum, never smaller.
OBB_MAX_HULL_POINTS = 4000


def _oriented_bbox_extents(mesh: "trimesh.Trimesh") -> list[float]:
    try:
        hull_pts = np.asarray(mesh.convex_hull.vertices, dtype=float)
        if len(hull_pts) <= OBB_MAX_HULL_POINTS:
            _T, ext = trimesh.bounds.oriented_bounds(hull_pts)
            return [float(x) for x in ext]
        step = int(np.ceil(len(hull_pts) / OBB_MAX_HULL_POINTS))
        T, _ext = trimesh.bounds.oriented_bounds(hull_pts[::step])
        local = trimesh.transform_points(hull_pts, T)
        return [float(x) for x in (local.max(axis=0) - local.min(axis=0))]
    except Exception:
        # The minimal-OBB solve can fail on degenerate/self-intersecting
        # input. It is reference-only per §4.2.2, so fall back to the AABB
        # rather than failing the estimate.
        return [float(x) for x in mesh.extents]


def geometry_summary(mesh: "trimesh.Trimesh") -> dict:
    """The contract's §3 `geometry` block for an already-scaled mesh."""
    extents = [float(x) for x in mesh.extents]
    bbox_volume = float(extents[0] * extents[1] * extents[2])

    watertight = bool(mesh.is_watertight)
    try:
        volume = abs(float(mesh.volume))
    except Exception:
        volume = 0.0
    warnings: list[str] = []
    if not watertight or volume <= 0:
        # §4.2.1: "watertight; else convex-hull fallback + warning".
        try:
            hull_volume = abs(float(mesh.convex_hull.volume))
        except Exception:
            hull_volume = 0.0
        if volume <= 0 and hull_volume > 0:
            volume = hull_volume
            warnings.append("mesh is not watertight — part volume taken from the convex hull")

    obb = _oriented_bbox_extents(mesh)
    unit_warning = None
    largest = max(extents) if extents else 0.0
    if largest and largest < IMPLAUSIBLE_MIN_EXTENT_MM:
        unit_warning = (
            f"largest dimension is {largest:.3f} mm — this looks like a unit "
            "mistake (a metre- or inch-unit file read as millimetres)"
        )
    elif largest > IMPLAUSIBLE_MAX_EXTENT_MM:
        unit_warning = (
            f"largest dimension is {largest:.0f} mm, larger than any build "
            "volume — check the file's units"
        )

    return {
        "volumeMm3": volume,
        "surfaceAreaMm2": float(mesh.area),
        "boundingBoxMm": extents,
        "boundingBoxVolumeMm3": bbox_volume,
        "orientedBoundingBoxMm": obb,
        "orientedBoundingBoxVolumeMm3": float(obb[0] * obb[1] * obb[2]),
        "heightMm": extents[2] if extents else 0.0,
        "packingRatio": (volume / bbox_volume) if bbox_volume > 0 else 0.0,
        "triangleCount": int(len(mesh.faces)),
        "isWatertight": watertight,
        "geometryHash": geometry_hash(mesh),
        "unitWarning": unit_warning,
        "_warnings": warnings,
    }


def _count_mesh_bodies(mesh: "trimesh.Trimesh") -> int:
    """
    Computes connected component count. Uses trimesh.body_count (scipy)
    if available, otherwise falls back to union-find over face_adjacency.
    """
    try:
        return int(mesh.body_count)
    except Exception:
        pass
    num_faces = len(mesh.faces)
    if num_faces == 0:
        return 0
    adj = mesh.face_adjacency
    if len(adj) == 0:
        return num_faces
    parent = list(range(num_faces))

    def find(i: int) -> int:
        path = []
        while parent[i] != i:
            path.append(i)
            i = parent[i]
        for node in path:
            parent[node] = i
        return i

    for u, v in adj:
        root_u = find(int(u))
        root_v = find(int(v))
        if root_u != root_v:
            parent[root_u] = root_v

    return len({find(i) for i in range(num_faces)})


def inspect_mesh_diagnostics(mesh: "trimesh.Trimesh") -> dict:
    """
    Computes precise topological diagnostics without heavy O(n^2) self-intersection passes.
    Separates boundary (open) edges from true non-manifold edges.
    """
    unique_edges = mesh.edges_unique
    unique_edge_count = len(unique_edges)

    if unique_edge_count == 0 or len(mesh.faces) == 0:
        return {
            "triangleCount": int(len(mesh.faces)),
            "uniqueEdgeCount": 0,
            "openEdgeCount": 0,
            "openEdgeRatio": 0.0,
            "nonManifoldEdgeCount": 0,
            "bodyCount": 0,
            "isWatertight": False,
        }

    edge_counts = np.bincount(mesh.edges_unique_inverse)
    open_edge_count = int(np.count_nonzero(edge_counts == 1))
    open_edge_ratio = float(open_edge_count / unique_edge_count) if unique_edge_count > 0 else 0.0
    non_manifold_edge_count = int(np.count_nonzero(edge_counts >= 3))
    body_count = _count_mesh_bodies(mesh)

    return {
        "triangleCount": int(len(mesh.faces)),
        "uniqueEdgeCount": unique_edge_count,
        "openEdgeCount": open_edge_count,
        "openEdgeRatio": open_edge_ratio,
        "nonManifoldEdgeCount": non_manifold_edge_count,
        "bodyCount": body_count,
        "isWatertight": bool(mesh.is_watertight),
    }


def relative_delta(new: float, old: float, absolute_floor: float = 1e-9) -> float:
    """Safe relative delta with floor to prevent zero-division."""
    denominator = max(abs(old), absolute_floor)
    return abs(new - old) / denominator


def fill_mesh_holes(mesh: "trimesh.Trimesh") -> bool:
    """
    Attempts to fill boundary holes in-place.
    Uses trimesh.repair.fill_holes if networkx is available,
    otherwise uses topological boundary cycle traversal.
    """
    if len(mesh.faces) < 3:
        return False
    if mesh.is_watertight:
        return True

    # 1. Try trimesh's built-in fill_holes
    try:
        import trimesh.repair
        if trimesh.repair.fill_holes(mesh):
            return True
    except Exception:
        pass

    # 2. Cycle-based hole filling fallback
    edge_counts = np.bincount(mesh.edges_unique_inverse)
    boundary_edges = mesh.edges_unique[edge_counts == 1]
    if len(boundary_edges) < 3:
        return False

    adj = defaultdict(list)
    for u, v in boundary_edges:
        adj[int(u)].append(int(v))
        adj[int(v)].append(int(u))

    visited = set()
    cycles = []
    for start in list(adj.keys()):
        if start in visited:
            continue
        curr = start
        prev = None
        cycle = [curr]
        visited.add(curr)
        while True:
            neighbors = [n for n in adj[curr] if n != prev]
            if not neighbors:
                break
            nxt = neighbors[0]
            if nxt == start:
                if len(cycle) >= 3:
                    cycles.append(cycle)
                break
            if nxt in visited:
                break
            visited.add(nxt)
            cycle.append(nxt)
            prev = curr
            curr = nxt

    if not cycles:
        return False

    new_faces = []
    for c in cycles:
        if len(c) == 3:
            new_faces.append(c)
        elif len(c) > 3:
            for i in range(1, len(c) - 1):
                new_faces.append([c[0], c[i], c[i + 1]])

    if not new_faces:
        return False

    new_faces_arr = np.array(new_faces, dtype=np.int64)

    test_mesh = mesh.copy()
    test_mesh.extend_faces(new_faces_arr)
    if test_mesh.is_watertight:
        mesh.extend_faces(new_faces_arr)
        return True

    test_mesh_rev = mesh.copy()
    test_mesh_rev.extend_faces(np.fliplr(new_faces_arr))
    if test_mesh_rev.is_watertight:
        mesh.extend_faces(np.fliplr(new_faces_arr))
        return True

    test_mesh.fix_normals()
    if test_mesh.is_watertight:
        mesh.extend_faces(new_faces_arr)
        mesh.fix_normals()
        return True

    return bool(mesh.is_watertight)


def attempt_bounded_repair(
    mesh: "trimesh.Trimesh",
    *,
    force: bool = False,
) -> Optional["trimesh.Trimesh"]:
    """
    Attempts bounded in-memory repair of small topological boundary defects.
    Validates strict invariants before and after repair. Returns the repaired
    mesh if all criteria and invariants pass, or None otherwise.
    """
    if not (ENABLE_MESH_BOUNDED_REPAIR or force):
        return None

    if mesh.is_watertight:
        return mesh

    diag = inspect_mesh_diagnostics(mesh)

    # 1. Non-manifold edges must never be repaired automatically
    if diag["nonManifoldEdgeCount"] > 0:
        logger.info(
            "Bounded repair skipped: non-manifold edges present (%d)",
            diag["nonManifoldEdgeCount"],
        )
        return None

    # 2. Multiple components must not be merged
    if diag["bodyCount"] > MAX_REPAIRABLE_COMPONENTS:
        logger.info(
            "Bounded repair skipped: component count %d exceeds max %d",
            diag["bodyCount"],
            MAX_REPAIRABLE_COMPONENTS,
        )
        return None

    # 3. Defect boundary ratio must be bounded
    if diag["openEdgeRatio"] > MAX_REPAIRABLE_OPEN_EDGE_RATIO:
        logger.info(
            "Bounded repair skipped: open edge ratio %.5f exceeds limit %.5f",
            diag["openEdgeRatio"],
            MAX_REPAIRABLE_OPEN_EDGE_RATIO,
        )
        return None

    # 4. Must actually have boundary open edges to repair
    if diag["openEdgeCount"] == 0:
        return None

    # Perform repair on in-memory clone
    repaired = mesh.copy()
    if not fill_mesh_holes(repaired):
        logger.info("Bounded repair hole-filling failed to achieve watertightness")
        return None

    if not repaired.is_watertight:
        return None

    if len(repaired.faces) > MAX_TRIANGLE_COUNT:
        return None

    # Post-condition validations
    try:
        rep_vol = abs(float(repaired.volume))
    except Exception:
        rep_vol = 0.0

    if not math.isfinite(rep_vol) or rep_vol <= 0 or not math.isfinite(repaired.area):
        return None

    try:
        orig_vol = abs(float(mesh.volume))
    except Exception:
        orig_vol = 0.0

    if orig_vol > 0:
        vol_delta = relative_delta(rep_vol, orig_vol)
        if vol_delta > MAX_VOLUME_DELTA_RATIO:
            logger.info(
                "Bounded repair rejected by volume delta invariant: %.5f > max %.5f",
                vol_delta,
                MAX_VOLUME_DELTA_RATIO,
            )
            return None

    orig_extents = mesh.extents
    rep_extents = repaired.extents
    bbox_deltas = [
        relative_delta(float(rep_extents[i]), float(orig_extents[i]))
        for i in range(3)
    ]
    max_bbox_delta = max(bbox_deltas)
    if max_bbox_delta > MAX_BBOX_DELTA_RATIO:
        logger.info(
            "Bounded repair rejected by bbox delta invariant: %.5f > max %.5f",
            max_bbox_delta,
            MAX_BBOX_DELTA_RATIO,
        )
        return None

    repaired._is_repaired = True
    logger.info(
        "Bounded repair successful: repaired %d open boundary edges (ratio %.5f). Watertight=True",
        diag["openEdgeCount"],
        diag["openEdgeRatio"],
    )
    return repaired


def check_feasibility(summary: dict, mesh: Optional["trimesh.Trimesh"] = None) -> None:
    """
    Pre-gate before any sectioning work. Same thresholds and rationale as
    `apps/slicer-service/geometry.py::check_slicing_feasibility` — research
    §3.1 measured a 43k-triangle *non-watertight* mesh at 50-83 s because
    contour stitching is cubic in open polylines, while a watertight 327k
    sphere sliced in 5.9 s. Size alone does not predict the pathological
    case; non-watertightness above a nontrivial size does.
    """
    triangles = summary.get("triangleCount", 0)
    watertight = summary.get("isWatertight", False)

    if triangles > MAX_TRIANGLE_COUNT:
        raise MeshTooComplexError(
            f"This mesh has {triangles:,} triangles, above the "
            f"{MAX_TRIANGLE_COUNT:,}-triangle limit this service can estimate — "
            "simplify/decimate the mesh, or route the part to a human."
        )

    if mesh is not None and not watertight:
        diag = inspect_mesh_diagnostics(mesh)
        logger.info(
            "Mesh non-watertight diagnostics: triangles=%d, open_edges=%d (ratio=%.4f), "
            "non_manifold_edges=%d, body_count=%d",
            diag["triangleCount"],
            diag["openEdgeCount"],
            diag["openEdgeRatio"],
            diag["nonManifoldEdgeCount"],
            diag["bodyCount"],
        )

    if not watertight and triangles > NON_WATERTIGHT_TRIANGLE_LIMIT:
        raise MeshTooComplexError(
            f"This mesh is not watertight and has {triangles:,} triangles, above "
            f"the {NON_WATERTIGHT_TRIANGLE_LIMIT:,}-triangle limit for "
            "non-watertight meshes — contour stitching on a mesh this size is "
            "unbounded. Repair the mesh and re-upload."
        )
