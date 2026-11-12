import io
import logging
import math
import os
import re
import struct
from collections import defaultdict
from dataclasses import dataclass
from pathlib import Path
from typing import BinaryIO, Dict, Optional, Union, Any

import numpy as np
import trimesh

from transforms import rotation_matrix_3x3

# "uvicorn": the logger uvicorn configures, so INFO lines reach Cloud Run.
# A logger of our own ("slicer_service.geometry") was never configured, so
# Python dropped everything below WARNING: the mesh-repair diagnostics and
# #232's support-complexity telemetry never reached production (found
# 2026-10-23: 0 shadow-metric lines in 24 days, 204 slices). Same logger as
# main.py and slicer.py.
logger = logging.getLogger("uvicorn")

# M83 = relative extrusion mode. Matched as its own G-code word (not a
# substring of some other Mxxx code) with an optional trailing comment.
_RELATIVE_EXTRUSION_RE = re.compile(r'^M83(\s|;|$)', re.IGNORECASE)


# --- Pre-slice mesh-complexity gate (FC-2 / issue #219, and issue #203) -------
#
# docs/FDM-COSTING-RESEARCH.md §3.1 (measured): CuraEngine's stitch() phase
# (closes gaps up to 10mm, O(n^3) in open-polyline count — src/slicer.cpp)
# only runs meaningfully on a NON-watertight mesh, and burns real time doing
# it — a 43,368-triangle dirty mesh measured 49.6s without supports / 82.7s
# with, vs. a median of 1.5s across the whole research corpus. A watertight
# mesh doesn't hit this path at all regardless of size (a watertight 327k-
# triangle sphere sliced in 5.9s). So triangle count alone doesn't predict
# the pathological case — non-watertightness does, and only above a
# nontrivial size (a small non-watertight mesh stitches in the same
# split-second as anything else).
#
# Production incident #232 also proved that watertight meshes with heavy
# support structures (e.g. an ~81,920-triangle noisy sphere with tree supports)
# can stall CuraEngine (>180s timeout on Cloud Run) during support generation.
#
# FC-2 Mesh Gate Configuration & Typed Defaults:
# - max_triangles: 3,000,000 (env: SLICER_MAX_TRIANGLES / MAX_TRIANGLES)
# - max_file_size_bytes: 50,000,000 (50MB, env: SLICER_MAX_FILE_SIZE_BYTES / MAX_UPLOAD_BYTES)
# - max_vertices: 1,500,000 (env: SLICER_MAX_VERTICES / MAX_VERTICES)
# - non_watertight_triangle_limit: 20,000 (env: SLICER_NON_WATERTIGHT_TRIANGLES / NON_WATERTIGHT_TRIANGLE_LIMIT)
# - slice_timeout_s: 60 (env: SLICER_TIMEOUT_S / SLICE_TIMEOUT_S)
# - slice_timeout_support_s: 180 (env: SLICE_TIMEOUT_SUPPORT_S)

COMPLEXITY_NORMAL = "normal"
COMPLEXITY_HIGH = "high"
COMPLEXITY_REJECTED = "rejected"
COMPLEXITY_CRITICAL = "rejected"  # Alias for critical rejections

# Support complexity defaults (Issue #232 / PR #460)
SUPPORT_COMPLEXITY_DEFAULT_MODE = "shadow"
SUPPORT_COMPLEXITY_DEFAULT_SCORE_THRESHOLD = 5000.0
SUPPORT_COMPLEXITY_DEFAULT_MIN_TRIANGLES = 40000
SUPPORT_COMPLEXITY_DEFAULT_MIN_OVERHANG_FACES = 10000
SUPPORT_COMPLEXITY_DEFAULT_MIN_BOUNDARY_EDGES = 15000
SUPPORT_COMPLEXITY_DEFAULT_MIN_ROUGHNESS = 0.8
SUPPORT_COMPLEXITY_DEFAULT_HARD_REJECT_THRESHOLD = 0.0


def parse_support_complexity_mode(value: Optional[str] = None) -> str:
    """Safely parses rollout mode: 'shadow', 'provisional', or 'enforce'."""
    raw = value if value is not None else os.environ.get("SUPPORT_COMPLEXITY_MODE", SUPPORT_COMPLEXITY_DEFAULT_MODE)
    raw = str(raw).lower().strip()
    if raw in ("shadow", "provisional", "enforce"):
        return raw
    return SUPPORT_COMPLEXITY_DEFAULT_MODE


def parse_support_complexity_config() -> dict:
    """
    Parses environment variables for support complexity thresholds with safe fallbacks.
    Guarantees invalid or negative values do not disable safety.
    """
    def _float(name: str, default: float, min_val: Optional[float] = None) -> float:
        raw = os.environ.get(name)
        if raw is None:
            return default
        try:
            v = float(raw)
            if min_val is not None and v < min_val:
                return default
            return v
        except (ValueError, TypeError):
            return default

    def _int(name: str, default: int, min_val: Optional[int] = None) -> int:
        raw = os.environ.get(name)
        if raw is None:
            return default
        try:
            v = int(raw)
            if min_val is not None and v < min_val:
                return default
            return v
        except (ValueError, TypeError):
            return default

    return {
        "mode": parse_support_complexity_mode(),
        "score_threshold": _float("SUPPORT_COMPLEXITY_SCORE_THRESHOLD", SUPPORT_COMPLEXITY_DEFAULT_SCORE_THRESHOLD, min_val=0.0),
        "min_triangles": _int("SUPPORT_COMPLEXITY_MIN_TRIANGLES", SUPPORT_COMPLEXITY_DEFAULT_MIN_TRIANGLES, min_val=0),
        "min_overhang_faces": _int("SUPPORT_COMPLEXITY_MIN_OVERHANG_FACES", SUPPORT_COMPLEXITY_DEFAULT_MIN_OVERHANG_FACES, min_val=0),
        "min_boundary_edges": _int("SUPPORT_COMPLEXITY_MIN_BOUNDARY_EDGES", SUPPORT_COMPLEXITY_DEFAULT_MIN_BOUNDARY_EDGES, min_val=0),
        "min_roughness": _float("SUPPORT_COMPLEXITY_MIN_ROUGHNESS", SUPPORT_COMPLEXITY_DEFAULT_MIN_ROUGHNESS, min_val=0.0),
        "hard_reject_threshold": _float("SUPPORT_COMPLEXITY_HARD_REJECT_THRESHOLD", SUPPORT_COMPLEXITY_DEFAULT_HARD_REJECT_THRESHOLD, min_val=0.0),
    }


@dataclass(frozen=True)
class MeshGateConfig:
    """
    Typed pre-gate configuration governing mesh limits and CuraEngine execution safety.
    All defaults are backed by empirical corpus research and production incident data.
    """
    max_triangles: int = 3_000_000
    max_file_size_bytes: int = 50 * 1000 * 1000
    max_vertices: int = 1_500_000
    non_watertight_triangle_limit: int = 20_000
    slice_timeout_s: int = 60
    slice_timeout_support_s: int = 180
    support_complexity_mode: str = "shadow"
    support_complexity_score_threshold: float = 5000.0
    support_complexity_min_triangles: int = 40_000
    support_complexity_min_overhang_faces: int = 10_000
    support_complexity_min_boundary_edges: int = 15_000
    support_complexity_min_roughness: float = 0.8
    support_complexity_hard_reject_threshold: float = 0.0


def get_mesh_gate_config() -> MeshGateConfig:
    """
    Resolves the active MeshGateConfig from environment variables with conservative defaults.
    """
    def _env_int(keys: list[str], default: int, min_val: Optional[int] = None) -> int:
        for k in keys:
            raw = os.environ.get(k)
            if raw is not None:
                try:
                    v = int(raw)
                    if min_val is None or v >= min_val:
                        return v
                except (ValueError, TypeError):
                    pass
        return default

    support_cfg = parse_support_complexity_config()

    return MeshGateConfig(
        max_triangles=_env_int(["SLICER_MAX_TRIANGLES", "MAX_TRIANGLES"], 3_000_000, min_val=1),
        max_file_size_bytes=_env_int(["SLICER_MAX_FILE_SIZE_BYTES", "MAX_FILE_SIZE_BYTES", "MAX_UPLOAD_BYTES"], 50 * 1000 * 1000, min_val=1),
        max_vertices=_env_int(["SLICER_MAX_VERTICES", "MAX_VERTICES"], 1_500_000, min_val=1),
        non_watertight_triangle_limit=_env_int(["SLICER_NON_WATERTIGHT_TRIANGLES", "NON_WATERTIGHT_TRIANGLE_LIMIT"], 20_000, min_val=1),
        slice_timeout_s=_env_int(["SLICER_TIMEOUT_S", "SLICE_TIMEOUT_S"], 60, min_val=1),
        slice_timeout_support_s=_env_int(["SLICE_TIMEOUT_SUPPORT_S"], 180, min_val=1),
        support_complexity_mode=support_cfg["mode"],
        support_complexity_score_threshold=support_cfg["score_threshold"],
        support_complexity_min_triangles=support_cfg["min_triangles"],
        support_complexity_min_overhang_faces=support_cfg["min_overhang_faces"],
        support_complexity_min_boundary_edges=support_cfg["min_boundary_edges"],
        support_complexity_min_roughness=support_cfg["min_roughness"],
        support_complexity_hard_reject_threshold=support_cfg["hard_reject_threshold"],
    )


# Module-level aliases for backward compatibility with existing tests and scripts
NON_WATERTIGHT_TRIANGLE_LIMIT = 20_000
MAX_TRIANGLE_COUNT = 3_000_000
MAX_FILE_SIZE_BYTES = 50 * 1000 * 1000
MAX_VERTEX_COUNT = 1_500_000

# Mesh bounded repair configuration (Issue #350)
ENABLE_MESH_BOUNDED_REPAIR = os.environ.get("ENABLE_MESH_BOUNDED_REPAIR", "true").lower() == "true"
MAX_REPAIRABLE_OPEN_EDGE_RATIO = float(os.environ.get("MESH_REPAIR_MAX_OPEN_EDGE_RATIO", "0.001"))
MAX_REPAIRABLE_COMPONENTS = int(os.environ.get("MESH_REPAIR_MAX_COMPONENTS", "1"))
MAX_BBOX_DELTA_RATIO = float(os.environ.get("MESH_REPAIR_MAX_BBOX_DELTA_RATIO", "0.001"))
MAX_VOLUME_DELTA_RATIO = float(os.environ.get("MESH_REPAIR_MAX_VOLUME_DELTA_RATIO", "0.005"))


class MeshTooComplexError(ValueError):
    """
    Raised when a mesh is rejected by the pre-gate due to excessive complexity —
    either at the pre-load stage (to prevent parent-process OOM), or before CuraEngine
    invocation because it is non-watertight and large, or exceeds vertex/triangle limits.
    Subclasses ValueError so callers treating ValueError as a 4xx client error
    remain compatible, while carrying structured payload details.
    """
    def __init__(
        self,
        message: str,
        payload: Optional[dict] = None,
        error_code: str = "MESH_COMPLEXITY_LIMIT_EXCEEDED",
    ):
        super().__init__(message)
        self.message = message
        self.payload = payload or {}
        self.error_code = error_code


TOO_COMPLEX_MESSAGE = (
    "This part takes too long to slice automatically with these settings, "
    "so it needs a manual review."
)


class SupportComplexityError(MeshTooComplexError):
    """
    Raised when support-generation complexity exceeds the safe slicing budget,
    routing the part to manual review or provisional pricing rather than
    burning the full CuraEngine timeout.
    """

    def __init__(
        self,
        message: Optional[str] = None,
        analysis: Optional[dict] = None,
        payload: Optional[dict] = None,
        error_code: str = "SUPPORT_COMPLEXITY_EXCEEDED",
    ):
        self.analysis = analysis or {}
        decision = self.analysis.get("decision", "provisional")
        if not message:
            message = TOO_COMPLEX_MESSAGE if decision != "reject" else "Mesh exceeds support complexity limits."
        elif decision != "reject" and "too long to slice" not in message:
            self.technical_reason = message
            message = TOO_COMPLEX_MESSAGE
        super().__init__(message, payload=payload, error_code=error_code)
        self.decision = decision


def classify_mesh_complexity(
    geometry: dict,
    support_analysis: Optional[dict] = None,
    file_size_bytes: Optional[int] = None,
    config: Optional[MeshGateConfig] = None,
) -> str:
    """
    Deterministic classification of mesh complexity into:
    - 'normal': well within safe slicing performance envelope
    - 'high': elevated risk, complex overhangs or elevated triangle count
    - 'rejected': exceeds hard FC-2 ceiling or non-watertight/support limits
    """
    cfg = config or get_mesh_gate_config()
    triangle_count = geometry.get("triangleCount", 0)
    vertex_count = geometry.get("vertexCount")
    is_watertight = geometry.get("isManifold", False)
    fsize = file_size_bytes if file_size_bytes is not None else geometry.get("fileSizeBytes")

    # Hard rejection criteria
    if triangle_count > cfg.max_triangles:
        return COMPLEXITY_REJECTED
    if vertex_count is not None and vertex_count > cfg.max_vertices:
        return COMPLEXITY_REJECTED
    if fsize is not None and fsize > cfg.max_file_size_bytes:
        return COMPLEXITY_REJECTED
    if not is_watertight and triangle_count > cfg.non_watertight_triangle_limit:
        return COMPLEXITY_REJECTED

    if support_analysis:
        mode = support_analysis.get("mode") or cfg.support_complexity_mode
        decision = support_analysis.get("decision", "allow")
        if mode in ("provisional", "enforce") and decision in ("provisional", "manual_review", "reject"):
            return COMPLEXITY_REJECTED

    # High complexity criteria (warning / elevated risk)
    if triangle_count > cfg.support_complexity_min_triangles:
        return COMPLEXITY_HIGH
    if not is_watertight:
        return COMPLEXITY_HIGH
    if support_analysis:
        score = support_analysis.get("complexity_score", 0.0)
        if score > cfg.support_complexity_score_threshold:
            return COMPLEXITY_HIGH
        if support_analysis.get("roughness_or_boundary_density", 0.0) > cfg.support_complexity_min_roughness:
            return COMPLEXITY_HIGH
    if fsize is not None and fsize > (cfg.max_file_size_bytes // 2):
        return COMPLEXITY_HIGH

    return COMPLEXITY_NORMAL
    """
    Parses environment variables for support complexity thresholds with safe fallbacks.
    Guarantees invalid or negative values do not disable safety.
    """
    def _float(name: str, default: float, min_val: Optional[float] = None) -> float:
        raw = os.environ.get(name)
        if raw is None:
            return default
        try:
            v = float(raw)
            if min_val is not None and v < min_val:
                return default
            return v
        except (ValueError, TypeError):
            return default

    def _int(name: str, default: int, min_val: Optional[int] = None) -> int:
        raw = os.environ.get(name)
        if raw is None:
            return default
        try:
            v = int(raw)
            if min_val is not None and v < min_val:
                return default
            return v
        except (ValueError, TypeError):
            return default

    return {
        "mode": parse_support_complexity_mode(),
        "score_threshold": _float("SUPPORT_COMPLEXITY_SCORE_THRESHOLD", SUPPORT_COMPLEXITY_DEFAULT_SCORE_THRESHOLD, min_val=0.0),
        "min_triangles": _int("SUPPORT_COMPLEXITY_MIN_TRIANGLES", SUPPORT_COMPLEXITY_DEFAULT_MIN_TRIANGLES, min_val=0),
        "min_overhang_faces": _int("SUPPORT_COMPLEXITY_MIN_OVERHANG_FACES", SUPPORT_COMPLEXITY_DEFAULT_MIN_OVERHANG_FACES, min_val=0),
        "min_boundary_edges": _int("SUPPORT_COMPLEXITY_MIN_BOUNDARY_EDGES", SUPPORT_COMPLEXITY_DEFAULT_MIN_BOUNDARY_EDGES, min_val=0),
        "min_roughness": _float("SUPPORT_COMPLEXITY_MIN_ROUGHNESS", SUPPORT_COMPLEXITY_DEFAULT_MIN_ROUGHNESS, min_val=0.0),
        "hard_reject_threshold": _float("SUPPORT_COMPLEXITY_HARD_REJECT_THRESHOLD", SUPPORT_COMPLEXITY_DEFAULT_HARD_REJECT_THRESHOLD, min_val=0.0),
    }


def _scan_ascii_stream(stream: BinaryIO, max_triangles: int) -> int:
    """
    Stream line-by-line through an ASCII STL without reading the entire file
    into memory. Counts lines starting with 'facet'.
    Raises MeshTooComplexError immediately if count exceeds max_triangles.
    """
    count = 0
    # Stream line by line with a bounded line length (65536) to prevent
    # memory spikes on malformed files without newlines.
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
                    f"{max_triangles:,}-triangle limit this service can slice — "
                    "please simplify/decimate the mesh, or contact support if this "
                    "is a legitimate part that needs to be quoted."
                )
    return count


def _check_stream_complexity_preload(
    stream: BinaryIO,
    file_size: int,
    max_triangles: int,
) -> Optional[int]:
    """
    Inspects a binary or ASCII STL stream to check triangle count before trimesh.load().
    """
    if file_size < 84:
        # Too short to be a binary STL with triangles.
        # Check if it could be an ASCII STL (e.g. empty 'solid ... endsolid').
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

    # 1. Exact size match for binary STL: definitive binary format
    if file_size == expected_binary_size:
        if raw_count > max_triangles:
            raise MeshTooComplexError(
                f"This mesh specifies {raw_count:,} triangles, above the "
                f"{max_triangles:,}-triangle limit this service can slice — "
                "please simplify/decimate the mesh, or contact support if this "
                "is a legitimate part that needs to be quoted."
            )
        return raw_count

    # 2. Check if file starts with 'solid'
    starts_with_solid = header[:6].lstrip().lower().startswith(b"solid")

    if not starts_with_solid:
        # Not ASCII, so it must be binary (or malformed binary).
        # Any binary STL declaring > max_triangles at offset 80 is rejected immediately.
        if raw_count > max_triangles:
            raise MeshTooComplexError(
                f"This mesh specifies {raw_count:,} triangles, above the "
                f"{max_triangles:,}-triangle limit this service can slice — "
                "please simplify/decimate the mesh, or contact support if this "
                "is a legitimate part that needs to be quoted."
            )
        return raw_count

    # 3. Starts with 'solid'. Disambiguate ASCII STL vs binary STL starting with "solid".
    stream.seek(0)
    sample = stream.read(4096)
    has_null_bytes = b"\x00" in sample
    has_facet_keyword = bool(re.search(rb"\bfacet\b", sample, re.IGNORECASE))

    if has_null_bytes or not has_facet_keyword:
        # Binary STL whose 80-byte header starts with "solid"
        if raw_count > max_triangles:
            raise MeshTooComplexError(
                f"This mesh specifies {raw_count:,} triangles, above the "
                f"{max_triangles:,}-triangle limit this service can slice — "
                "please simplify/decimate the mesh, or contact support if this "
                "is a legitimate part that needs to be quoted."
            )
        return raw_count

    # True ASCII STL: stream in bounded memory to count facets
    stream.seek(0)
    return _scan_ascii_stream(stream, max_triangles)


def check_mesh_complexity_preload(
    source: Union[str, Path, bytes, BinaryIO],
    max_triangles: int = MAX_TRIANGLE_COUNT,
) -> Optional[int]:
    """
    Inspects an STL file, bytes, or buffer to reject oversized meshes BEFORE
    calling trimesh.load().

    Guards the parent process against out-of-memory (OOM) crashes by reading only
    the binary STL header (84 bytes) or streaming ASCII records line-by-line.
    """
    if isinstance(source, (str, Path)):
        file_path = Path(source)
        if not file_path.exists():
            return None
        file_size = file_path.stat().st_size
        if file_size == 0:
            raise ValueError(
                "The STL file has no valid geometry (empty or corrupted mesh) — "
                "re-export the STL and try again."
            )
        with open(file_path, "rb") as f:
            return _check_stream_complexity_preload(f, file_size, max_triangles)
    elif isinstance(source, (bytes, bytearray)):
        file_size = len(source)
        if file_size == 0:
            raise ValueError(
                "The STL file has no valid geometry (empty or corrupted mesh) — "
                "re-export the STL and try again."
            )
        bio = io.BytesIO(source)
        return _check_stream_complexity_preload(bio, file_size, max_triangles)
    elif hasattr(source, "read") and hasattr(source, "seek"):
        pos = source.tell()
        source.seek(0, 2)
        file_size = source.tell() - pos
        source.seek(pos)
        if file_size == 0:
            raise ValueError(
                "The STL file has no valid geometry (empty or corrupted mesh) — "
                "re-export the STL and try again."
            )
        result = _check_stream_complexity_preload(source, file_size, max_triangles)
        source.seek(pos)
        return result
    return None


def load_mesh(stl_path: str) -> "trimesh.Trimesh":
    """
    Loads and validates an STL mesh with pre-load complexity protection.
    Rejects oversized meshes (exceeding MAX_TRIANGLE_COUNT) BEFORE calling
    trimesh.load() to protect the parent process from memory exhaustion.
    """
    # 1. Pre-load check: reject oversized binary or ASCII STLs before full parsing
    check_mesh_complexity_preload(stl_path, max_triangles=MAX_TRIANGLE_COUNT)

    # 2. Parse mesh with trimesh
    mesh = trimesh.load(stl_path, force='mesh')

    # 3. Post-load defense-in-depth: empty or corrupted geometry
    if (
        mesh is None
        or getattr(mesh, "extents", None) is None
        or len(getattr(mesh, "vertices", [])) == 0
        or len(getattr(mesh, "faces", [])) == 0
    ):
        raise ValueError(
            "The STL file has no valid geometry (empty or corrupted mesh) — "
            "re-export the STL and try again."
        )

    # 4. Post-load defense-in-depth: verify face count under limit
    if len(mesh.faces) > MAX_TRIANGLE_COUNT:
        raise MeshTooComplexError(
            f"This mesh has {len(mesh.faces):,} triangles, above the "
            f"{MAX_TRIANGLE_COUNT:,}-triangle limit this service can slice — "
            "please simplify/decimate the mesh, or contact support if this "
            "is a legitimate part that needs to be quoted."
        )

    return mesh



def analyze_geometry_from_mesh(mesh: "trimesh.Trimesh", file_size_bytes: Optional[int] = None) -> dict:
    """
    Same output as analyze_geometry(), but for a mesh that's already been
    loaded (and validated) via load_mesh() — avoids a second trimesh.load()
    of the same file.
    Includes face/triangle count, vertex count, bounding box, surface area,
    watertight/manifold status, and volume when available.
    """
    try:
        volume = abs(float(mesh.volume)) if mesh.is_watertight else 0.0
    except Exception:
        volume = 0.0

    return {
        "volumeMm3": volume,
        "surfaceAreaMm2": float(mesh.area),
        "boundingBox": mesh.extents.tolist(),
        "triangleCount": int(len(mesh.faces)),
        "vertexCount": int(len(mesh.vertices)),
        "isManifold": bool(mesh.is_watertight),
        "fileSizeBytes": file_size_bytes,
    }


def analyze_geometry(stl_path: str) -> dict:
    """
    Analyzes an STL mesh and returns geometric properties.
    """
    mesh = load_mesh(stl_path)
    file_size = os.path.getsize(stl_path) if os.path.exists(stl_path) else None
    return analyze_geometry_from_mesh(mesh, file_size_bytes=file_size)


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


def analyze_support_complexity(
    mesh: Optional["trimesh.Trimesh"],
    support_enabled: bool = False,
    rotation_x_deg: float = 0.0,
    rotation_y_deg: float = 0.0,
    rotation_z_deg: float = 0.0,
    mode: Optional[str] = None,
    config_overrides: Optional[dict] = None,
) -> dict:
    """
    Analyzes support-generation complexity for an already-loaded trimesh.Trimesh.
    Uses a composite geometric heuristic combining triangle count, overhang face count,
    overhang surface area, boundary-edge count, and roughness/boundary density to predict
    whether CuraEngine support generation will exceed the safe execution budget.

    Returns a stable, deterministic, explainable dictionary:
    {
        "support_enabled": bool,
        "triangle_count": int,
        "overhang_face_count": int,
        "overhang_face_ratio": float,
        "overhang_area_mm2": float,
        "overhang_area_ratio": float,
        "overhang_boundary_edge_count": int,
        "overhang_boundary_edge_ratio": float,
        "roughness_or_boundary_density": float,
        "rotation": [rx, ry, rz],
        "complexity_score": float,
        "decision": "allow" | "provisional" | "manual_review" | "reject",
        "reason": str,
        "mode": "shadow" | "provisional" | "enforce",
    }
    """
    config = parse_support_complexity_config()
    if config_overrides:
        config.update(config_overrides)

    effective_mode = parse_support_complexity_mode(mode) if mode is not None else config["mode"]
    score_threshold = float(config["score_threshold"])
    min_triangles = int(config["min_triangles"])
    min_overhang_faces = int(config["min_overhang_faces"])
    min_boundary_edges = int(config["min_boundary_edges"])
    min_roughness = float(config["min_roughness"])
    hard_reject_threshold = float(config["hard_reject_threshold"])

    rot = [float(rotation_x_deg), float(rotation_y_deg), float(rotation_z_deg)]

    if not support_enabled or mesh is None:
        triangle_count = len(getattr(mesh, "faces", [])) if mesh is not None else 0
        return {
            "support_enabled": bool(support_enabled),
            "triangle_count": triangle_count,
            "overhang_face_count": 0,
            "overhang_face_ratio": 0.0,
            "overhang_area_mm2": 0.0,
            "overhang_area_ratio": 0.0,
            "overhang_boundary_edge_count": 0,
            "overhang_boundary_edge_ratio": 0.0,
            "roughness_or_boundary_density": 0.0,
            "rotation": rot,
            "complexity_score": 0.0,
            "decision": "allow",
            "reason": "Supports disabled; support complexity check bypassed." if not support_enabled else "Mesh has no geometry.",
            "mode": effective_mode,
        }

    faces = getattr(mesh, "faces", None)
    triangle_count = len(faces) if faces is not None else 0
    if triangle_count == 0:
        return {
            "support_enabled": True,
            "triangle_count": 0,
            "overhang_face_count": 0,
            "overhang_face_ratio": 0.0,
            "overhang_area_mm2": 0.0,
            "overhang_area_ratio": 0.0,
            "overhang_boundary_edge_count": 0,
            "overhang_boundary_edge_ratio": 0.0,
            "roughness_or_boundary_density": 0.0,
            "rotation": rot,
            "complexity_score": 0.0,
            "decision": "allow",
            "reason": "Empty mesh has no overhangs.",
            "mode": effective_mode,
        }

    normals = getattr(mesh, "face_normals", None)
    if normals is None or len(normals) != triangle_count:
        mesh.fix_normals()
        normals = mesh.face_normals

    # Orient normals to effective slice orientation
    if rotation_x_deg or rotation_y_deg or rotation_z_deg:
        matrix = rotation_matrix_3x3(rotation_x_deg, rotation_y_deg, rotation_z_deg)
        normals = normals.dot(np.array(matrix).T)

    # Z < -0.5 corresponds to >60 degrees from horizontal (30 deg from vertical downward)
    overhang_mask = normals[:, 2] < -0.5
    overhang_face_count = int(np.count_nonzero(overhang_mask))
    overhang_face_ratio = float(overhang_face_count / triangle_count) if triangle_count > 0 else 0.0

    # Overhang surface area calculation
    try:
        face_areas = mesh.area_faces
        total_area = float(mesh.area)
        overhang_area_mm2 = float(np.sum(face_areas[overhang_mask])) if overhang_face_count > 0 else 0.0
        overhang_area_ratio = float(overhang_area_mm2 / total_area) if total_area > 0 else 0.0
    except Exception:
        overhang_area_mm2 = 0.0
        overhang_area_ratio = 0.0

    # Overhang boundary edges between overhang and non-overhang faces
    boundary_edges = 0
    boundary_edge_ratio = 0.0
    # face_adjacency costs seconds and a lot of memory on a large mesh, and it
    # ran for every support-enabled slice. Below this many overhang faces a
    # part can't be flagged (min_overhang_faces), so skip it; 1000 keeps the
    # shadow telemetry the old check collected.
    adj = None
    if overhang_face_count >= min(1000, min_overhang_faces):
        adj = getattr(mesh, "face_adjacency", None)
    total_adj_edges = len(adj) if adj is not None else 0
    if overhang_face_count > 0 and adj is not None and total_adj_edges > 0:
        boundary_mask = overhang_mask[adj[:, 0]] != overhang_mask[adj[:, 1]]
        boundary_edges = int(np.count_nonzero(boundary_mask))
        boundary_edge_ratio = float(boundary_edges / total_adj_edges)

    # Roughness / boundary density (boundary edges per overhang face)
    roughness = float(boundary_edges / overhang_face_count) if overhang_face_count > 0 else 0.0

    # Composite complexity score:
    # High overhang face count combined with fragmented boundary edges scales the tree support tree search
    complexity_score = float((boundary_edges * overhang_face_count) / 100000.0)

    # Multi-signal composite evaluation:
    # Requires high triangle count, high overhang count, fragmented boundary edges, high roughness, and score above threshold.
    is_high_risk = (
        triangle_count >= min_triangles
        and overhang_face_count >= min_overhang_faces
        and boundary_edges >= min_boundary_edges
        and roughness >= min_roughness
        and complexity_score >= score_threshold
    )

    hard_reject = (
        hard_reject_threshold > 0.0
        and complexity_score >= hard_reject_threshold
    )

    if hard_reject:
        decision = "reject"
        reason = (
            f"Support complexity score {complexity_score:.1f} exceeds hard rejection threshold "
            f"{hard_reject_threshold:.1f} (triangles={triangle_count}, boundary_edges={boundary_edges})."
        )
    elif is_high_risk:
        decision = "provisional"
        reason = (
            f"High support complexity (score={complexity_score:.1f}, boundary_edges={boundary_edges}, "
            f"overhang_faces={overhang_face_count}, roughness={roughness:.3f}) exceeds safe slicing budget."
        )
    else:
        decision = "allow"
        reason = "Mesh is within safe support complexity limits."

    return {
        "support_enabled": True,
        "triangle_count": triangle_count,
        "overhang_face_count": overhang_face_count,
        "overhang_face_ratio": overhang_face_ratio,
        "overhang_area_mm2": overhang_area_mm2,
        "overhang_area_ratio": overhang_area_ratio,
        "overhang_boundary_edge_count": boundary_edges,
        "overhang_boundary_edge_ratio": boundary_edge_ratio,
        "roughness_or_boundary_density": roughness,
        "rotation": rot,
        "complexity_score": complexity_score,
        "decision": decision,
        "reason": reason,
        "mode": effective_mode,
    }


def check_slicing_feasibility(
    geometry: dict,
    support_enabled: bool = False,
    mesh: Optional["trimesh.Trimesh"] = None,
    rotation_x_deg: float = 0.0,
    rotation_y_deg: float = 0.0,
    rotation_z_deg: float = 0.0,
    mode: Optional[str] = None,
    request_id: Optional[str] = None,
    config: Optional[MeshGateConfig] = None,
) -> Optional[dict]:
    """
    Pre-gate checked BEFORE the CuraEngine subprocess is ever invoked.
    Takes the same dict analyze_geometry()/analyze_geometry_from_mesh()
    already return (`triangleCount`, `isManifold` — see that function's
    docstring: `isManifold` here is watertight-only) — no second mesh load,
    no extra trimesh work.

    Raises MeshTooComplexError or SupportComplexityError with a clear, actionable
    message and structured machine-readable payload when the mesh is expected to
    hit CuraEngine's pathological non-watertight contour-stitching path, exceeds the
    hard triangle or vertex ceiling, or contains support complexity that would burn
    the full CuraEngine timeout.
    """
    cfg = config or get_mesh_gate_config()
    triangle_count = geometry.get("triangleCount", 0)
    vertex_count = geometry.get("vertexCount")
    if vertex_count is None and mesh is not None:
        try:
            vertex_count = len(mesh.vertices)
        except Exception:
            vertex_count = None
    is_watertight = geometry.get("isManifold", False)
    file_size_bytes = geometry.get("fileSizeBytes")

    # 1. Hard triangle ceiling check
    if triangle_count > cfg.max_triangles:
        msg = (
            f"This mesh has {triangle_count:,} triangles, above the "
            f"{cfg.max_triangles:,}-triangle limit this service can slice — "
            "please simplify/decimate the mesh, or contact support if this "
            "is a legitimate part that needs to be quoted."
        )
        payload = {
            "error_code": "MESH_COMPLEXITY_LIMIT_EXCEEDED",
            "message": msg,
            "detail": msg,
            "measured_values": {
                "triangle_count": triangle_count,
                "vertex_count": vertex_count,
                "file_size_bytes": file_size_bytes,
                "is_watertight": is_watertight,
            },
            "configured_limits": {
                "max_triangles": cfg.max_triangles,
                "max_vertices": cfg.max_vertices,
                "max_file_size_bytes": cfg.max_file_size_bytes,
                "non_watertight_triangle_limit": cfg.non_watertight_triangle_limit,
            },
            "complexity_classification": COMPLEXITY_REJECTED,
            "remediation": "Please decimate or simplify the mesh in your CAD or 3D modeling tool.",
            "triangles": triangle_count,
            "not watertight": not is_watertight,
        }
        raise MeshTooComplexError(msg, payload=payload, error_code="MESH_COMPLEXITY_LIMIT_EXCEEDED")

    # 2. Hard vertex limit check
    if vertex_count is not None and vertex_count > cfg.max_vertices:
        msg = (
            f"This mesh has {vertex_count:,} vertices, above the "
            f"{cfg.max_vertices:,}-vertex limit this service can slice — "
            "please simplify/decimate the mesh, or contact support if this "
            "is a legitimate part that needs to be quoted."
        )
        payload = {
            "error_code": "MESH_VERTEX_LIMIT_EXCEEDED",
            "message": msg,
            "detail": msg,
            "measured_values": {
                "triangle_count": triangle_count,
                "vertex_count": vertex_count,
                "file_size_bytes": file_size_bytes,
                "is_watertight": is_watertight,
            },
            "configured_limits": {
                "max_triangles": cfg.max_triangles,
                "max_vertices": cfg.max_vertices,
                "max_file_size_bytes": cfg.max_file_size_bytes,
                "non_watertight_triangle_limit": cfg.non_watertight_triangle_limit,
            },
            "complexity_classification": COMPLEXITY_REJECTED,
            "remediation": "Please decimate or simplify the mesh vertices in your CAD or 3D tool.",
            "triangles": triangle_count,
            "not watertight": not is_watertight,
        }
        raise MeshTooComplexError(msg, payload=payload, error_code="MESH_VERTEX_LIMIT_EXCEEDED")

    # 3. Non-watertight diagnostics and limit check
    if mesh is not None and not is_watertight:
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

    if not is_watertight and triangle_count > cfg.non_watertight_triangle_limit:
        msg = (
            f"This mesh is not watertight (has holes or gaps in its surface) "
            f"and has {triangle_count:,} triangles, above the "
            f"{cfg.non_watertight_triangle_limit:,}-triangle limit for non-watertight "
            "meshes — a mesh this size with gaps in it can take 50+ seconds "
            "to slice or fail outright. Please repair the mesh (close the "
            "holes/gaps in your CAD tool or a mesh-repair tool) and "
            "re-upload, or contact support."
        )
        payload = {
            "error_code": "MESH_NON_WATERTIGHT_LIMIT_EXCEEDED",
            "message": msg,
            "detail": msg,
            "measured_values": {
                "triangle_count": triangle_count,
                "vertex_count": vertex_count,
                "file_size_bytes": file_size_bytes,
                "is_watertight": is_watertight,
            },
            "configured_limits": {
                "max_triangles": cfg.max_triangles,
                "max_vertices": cfg.max_vertices,
                "max_file_size_bytes": cfg.max_file_size_bytes,
                "non_watertight_triangle_limit": cfg.non_watertight_triangle_limit,
            },
            "complexity_classification": COMPLEXITY_REJECTED,
            "remediation": "Please repair the mesh (close holes/gaps to make it watertight) in your CAD tool or mesh-repair software.",
            "triangles": triangle_count,
            "not watertight": True,
        }
        raise MeshTooComplexError(msg, payload=payload, error_code="MESH_NON_WATERTIGHT_LIMIT_EXCEEDED")

    # 4. Overhang/support complexity check (Issue #232)
    if support_enabled and mesh is not None:
        analysis = analyze_support_complexity(
            mesh,
            support_enabled=True,
            rotation_x_deg=rotation_x_deg,
            rotation_y_deg=rotation_y_deg,
            rotation_z_deg=rotation_z_deg,
            mode=mode,
        )

        # 1. Existing production telemetry line (must be preserved for Cloud Run log parsers)
        logger.info(
            "support_complexity_shadow_metric triangles=%d overhang_faces=%d "
            "boundary_edges=%d rotation=(%g,%g,%g)",
            analysis["triangle_count"],
            analysis["overhang_face_count"],
            analysis["overhang_boundary_edge_count"],
            rotation_x_deg,
            rotation_y_deg,
            rotation_z_deg,
        )

        # 2. Structured evaluation log line with full signals and decision
        logger.info(
            "support_complexity_evaluation request_id=%s triangles=%d overhang_faces=%d "
            "overhang_face_ratio=%.4f overhang_area_mm2=%.2f overhang_area_ratio=%.4f "
            "boundary_edges=%d roughness=%.4f score=%.2f decision=%s mode=%s "
            "reason=\"%s\" rotation=(%g,%g,%g)",
            request_id or "-",
            analysis["triangle_count"],
            analysis["overhang_face_count"],
            analysis["overhang_face_ratio"],
            analysis["overhang_area_mm2"],
            analysis["overhang_area_ratio"],
            analysis["overhang_boundary_edge_count"],
            analysis["roughness_or_boundary_density"],
            analysis["complexity_score"],
            analysis["decision"],
            analysis["mode"],
            analysis["reason"],
            rotation_x_deg,
            rotation_y_deg,
            rotation_z_deg,
        )

        # Enforce or provisional routing if enabled
        if analysis["mode"] in ("provisional", "enforce"):
            if analysis["decision"] in ("provisional", "manual_review", "reject"):
                final_msg = TOO_COMPLEX_MESSAGE if analysis["decision"] != "reject" else analysis["reason"]
                payload = {
                    "error_code": "SUPPORT_COMPLEXITY_EXCEEDED",
                    "message": final_msg,
                    "detail": final_msg,
                    "measured_values": {
                        "triangle_count": analysis["triangle_count"],
                        "overhang_face_count": analysis["overhang_face_count"],
                        "overhang_boundary_edge_count": analysis["overhang_boundary_edge_count"],
                        "roughness": analysis["roughness_or_boundary_density"],
                        "complexity_score": analysis["complexity_score"],
                        "file_size_bytes": file_size_bytes,
                        "is_watertight": is_watertight,
                    },
                    "configured_limits": {
                        "max_triangles": cfg.max_triangles,
                        "support_complexity_score_threshold": cfg.support_complexity_score_threshold,
                        "support_complexity_min_triangles": cfg.support_complexity_min_triangles,
                        "support_complexity_min_overhang_faces": cfg.support_complexity_min_overhang_faces,
                        "support_complexity_min_boundary_edges": cfg.support_complexity_min_boundary_edges,
                        "support_complexity_min_roughness": cfg.support_complexity_min_roughness,
                    },
                    "complexity_classification": COMPLEXITY_REJECTED,
                    "remediation": "This part has complex overhang regions that take too long to slice automatically. Consider re-orienting the model or contacting support for manual review.",
                    "triangles": triangle_count,
                    "not watertight": not is_watertight,
                }
                raise SupportComplexityError(analysis["reason"], analysis=analysis, payload=payload)

        return analysis

    return None


def parse_print_statistics(
    log_output: str,
    gcode_path: str,
    material_density_g_cm3: float = 1.24,
    filament_diameter_mm: float = 1.75,
) -> dict:
    """
    Parses CuraEngine log output and the generated G-code file to extract
    print statistics such as time, filament usage, layers, and extrusion
    breakdowns by type (support, infill, shell).

    Mass calculation:
      CuraEngine reports total extruded filament volume in mm³ (stdout log).
      massGrams = filament_volume_mm³ × material density (g/mm³)
      This is the definitive mass of material consumed to print the object.
      A G-code header fallback is used if stdout does not contain the volume.

    Args:
      material_density_g_cm3: density of the actual material being quoted
        (PLA 1.24, ABS 1.04, CF-Nylon 1.14, ...). Defaults to PLA for
        backward compatibility with callers that don't pass a material.
      filament_diameter_mm: filament stock diameter — drives both the
        volume↔length conversion and the per-type extrusion volumes.
    """
    # --- Parse from CuraEngine stdout logs ---
    print_time_seconds = 0
    filament_volume_mm3 = 0.0

    time_match = re.search(r'Print time \(s\):\s*(\d+)', log_output)
    if time_match:
        print_time_seconds = int(time_match.group(1))

    # Multi-extruder machines (e.g. Twin Dragon 600's IDEX setup) report
    # filament volume PER EXTRUDER, not as one aggregate line: the first
    # extruder logs "Filament (mm^3): X", every extruder after that logs
    # "Filament N: Y" (N = 1-indexed extruder count starting at 2). A part
    # printed entirely on the second extruder — the common case, since
    # nothing here pins wall/infill to extruder 0 — logged "Filament
    # (mm^3): 0" and "Filament 2: <real volume>"; reading only the first
    # match silently priced the part as zero material. Sum every extruder's
    # contribution instead of assuming a single line.
    filament_volume_mm3 = sum(
        float(v) for v in re.findall(r'Filament \(mm\^3\):\s*([\d\.]+)', log_output)
    ) + sum(
        float(v) for v in re.findall(r'Filament \d+:\s*([\d\.]+)', log_output)
    )

    # --- Material physics (parameterized, not assumed) ---
    density_g_per_mm3 = material_density_g_cm3 / 1000.0   # g/cm³ → g/mm³
    filament_radius_mm = filament_diameter_mm / 2.0
    cross_section_area = math.pi * (filament_radius_mm ** 2)

    # --- Filament length ---
    if cross_section_area > 0:
        filament_meters = (filament_volume_mm3 / cross_section_area) / 1000.0
    else:
        filament_meters = 0.0

    # --- Mass of material: primary source is CuraEngine stdout volume ---
    #     Fallback: parse the G-code header  ";Filament used: X.XXm"
    #     so we always return a reliable value.
    if filament_volume_mm3 == 0.0:
        gcode_filament_total_m = None
        if Path(gcode_path).exists():
            with open(gcode_path, 'r', encoding='utf-8') as _f:
                for _line in _f:
                    _line = _line.strip()
                    if not _line.startswith(';'):
                        break  # Stop at first non-comment (header is at the top)
                    if _line.startswith(';Filament used:'):
                        # Multi-extruder header is comma-separated, one value
                        # per extruder (e.g. "0m, 0.176511m") — same per-
                        # extruder shape as the stdout stats above. Summing
                        # every value on the line, not just the first,
                        # matters here for the identical reason.
                        per_extruder = re.findall(r'([\d\.]+)m', _line)
                        if per_extruder:
                            gcode_filament_total_m = sum(float(v) for v in per_extruder)
                        break
        if gcode_filament_total_m is not None:
            # Convert meters → mm³ using filament cross-section
            filament_volume_mm3 = (gcode_filament_total_m * 1000.0) * cross_section_area

    # massGrams = volume of extruded filament (mm³) × material density (g/mm³)
    mass_grams = filament_volume_mm3 * density_g_per_mm3
    filament_grams = mass_grams  # kept for backward compatibility

    # --- Parse G-code for layer count, extrusion breakdown, and per-TYPE time ---
    #
    # ;TYPE: → bucket mapping (CuraEngine feature-type labels seen in the wild):
    #   WALL-OUTER, WALL-INNER, SKIN                -> "SHELL" (wall bucket)
    #   FILL                                        -> "INFILL"
    #   SUPPORT, SUPPORT-INTERFACE                  -> "SUPPORT"
    #   SKIRT, BRIM                                 -> "SKIRT" (its own bucket —
    #       previously had NO explicit handling at all, so a ;TYPE:SKIRT line
    #       matched none of the if/elif branches below and left `current_state`
    #       unchanged, silently misattributing skirt/brim extrusion+time into
    #       whatever type happened to be active before it (reported failure
    #       mode: high brim_line_count materials inflating SUPPORT numbers).
    #   anything else (PRIME-TOWER, unrecognized labels, or moves before the
    #       first ;TYPE: comment at all) -> folded into the wall/"SHELL"
    #       bucket, since it's typically prime/travel overhead, not a distinct
    #       cost center worth its own bucket.
    #
    # Time-per-type is derived from the G-code itself (CuraEngine's stdout log
    # only reports one aggregate print time): the modal feedrate F persists
    # across G0/G1 moves until explicitly changed, so for every move we know
    # the commanded speed even on lines that omit F. time_s = distance / F
    # (F is mm/min) accumulated into whichever bucket is active when the move
    # executes. This is an approximation (no acceleration/jerk modeling, same
    # as any G-code-only time estimate) but is internally consistent and lets
    # pricing reason about "how much of this print is support vs. shell" —
    # something the single aggregate printTimeSeconds cannot answer.
    layers = 0
    support_extrusion_mm = 0.0
    infill_extrusion_mm = 0.0
    shell_extrusion_mm = 0.0

    wall_time_s = 0.0
    infill_time_s = 0.0
    support_time_s = 0.0
    skirt_time_s = 0.0

    current_state = None
    max_e = 0.0

    # Modal machine state for the time split: F (feedrate, mm/min) and the
    # last-commanded X/Y/Z persist across lines until explicitly overwritten.
    current_feedrate = 0.0
    pos_x = 0.0
    pos_y = 0.0
    pos_z = 0.0

    if Path(gcode_path).exists():
        with open(gcode_path, 'r', encoding='utf-8') as f:
            for line in f:
                line = line.strip()
                if line.startswith(';LAYER:'):
                    layers += 1
                elif line.startswith(';TYPE:'):
                    type_str = line[6:].strip().upper()
                    if "SKIRT" in type_str or "BRIM" in type_str:
                        current_state = "SKIRT"
                    elif "SUPPORT" in type_str:
                        current_state = "SUPPORT"
                    elif "FILL" in type_str:
                        current_state = "INFILL"
                    elif "WALL" in type_str or "SKIN" in type_str:
                        current_state = "SHELL"
                    else:
                        current_state = "SHELL"  # unrecognized type -> fold into wall bucket
                elif _RELATIVE_EXTRUSION_RE.match(line):
                    # All the E-axis math below (max_e tracking, "current_e >
                    # max_e -> delta_e" deltas, G92 E resets) assumes absolute
                    # extrusion mode (M82, CuraEngine's default) -- every E
                    # value is a cumulative position, not a per-move amount.
                    # In relative mode (M83) each E value already IS the
                    # delta, so this parser would silently read most moves as
                    # near-zero or negative extrusion (current_e > max_e
                    # rarely holds once E keeps resetting toward 0 each line)
                    # and undercount mass/time. No vendored Fracktal profile
                    # sets M83 today, so this hasn't fired in production --
                    # raising here instead of quietly computing wrong numbers
                    # if that ever changes (e.g. a future profile or material
                    # override introduces it).
                    raise ValueError(
                        "G-code uses M83 (relative extrusion mode), which this parser's "
                        "absolute-E (M82) assumption does not support -- extrusion volume/mass "
                        "would be computed incorrectly if this proceeded silently."
                    )
                elif line.startswith('G1 ') or line.startswith('G0 '):
                    parts = line.split()
                    new_x, new_y, new_z = pos_x, pos_y, pos_z
                    moved_x = moved_y = moved_z = False
                    for part in parts[1:]:
                        axis = part[0]
                        if axis == 'X':
                            try:
                                new_x = float(part[1:])
                                moved_x = True
                            except ValueError:
                                pass
                        elif axis == 'Y':
                            try:
                                new_y = float(part[1:])
                                moved_y = True
                            except ValueError:
                                pass
                        elif axis == 'Z':
                            try:
                                new_z = float(part[1:])
                                moved_z = True
                            except ValueError:
                                pass
                        elif axis == 'F':
                            try:
                                current_feedrate = float(part[1:])
                            except ValueError:
                                pass
                        elif axis == 'E' and line.startswith('G1 '):
                            # Extrusion tracking (G0 travel moves never extrude).
                            try:
                                current_e = float(part[1:])
                                if current_e > max_e:
                                    delta_e = current_e - max_e
                                    max_e = current_e
                                    if current_state == "SUPPORT":
                                        support_extrusion_mm += delta_e
                                    elif current_state == "INFILL":
                                        infill_extrusion_mm += delta_e
                                    else:
                                        # SHELL and SKIRT both feed the shell/wall
                                        # volume bucket — no separate skirt volume
                                        # field is exposed today, but this at
                                        # least stops skirt volume from leaking
                                        # into SUPPORT/INFILL as it silently did
                                        # before this fix.
                                        shell_extrusion_mm += delta_e
                            except ValueError:
                                pass

                    # Time = distance / modal feedrate, attributed to whichever
                    # ;TYPE: section is active for this move (this deliberately
                    # includes G0 travel moves — CuraEngine's own per-feature
                    # time reporting counts the travel-to-start-point move as
                    # part of that feature's section too).
                    if current_feedrate > 0:
                        dx = new_x - pos_x if moved_x else 0.0
                        dy = new_y - pos_y if moved_y else 0.0
                        dz = new_z - pos_z if moved_z else 0.0
                        distance_mm = math.sqrt(dx * dx + dy * dy + dz * dz)
                        if distance_mm > 0:
                            segment_time_s = (distance_mm / current_feedrate) * 60.0
                            if current_state == "SUPPORT":
                                support_time_s += segment_time_s
                            elif current_state == "INFILL":
                                infill_time_s += segment_time_s
                            elif current_state == "SKIRT":
                                skirt_time_s += segment_time_s
                            else:
                                wall_time_s += segment_time_s

                    pos_x, pos_y, pos_z = new_x, new_y, new_z
                elif line.startswith('G92 '):
                    parts = line.split()
                    for part in parts[1:]:
                        if part.startswith('E'):
                            try:
                                max_e = float(part[1:])
                            except ValueError:
                                pass
                            break

    support_volume_mm3 = support_extrusion_mm * cross_section_area
    infill_volume_mm3 = infill_extrusion_mm * cross_section_area
    shell_volume_mm3 = shell_extrusion_mm * cross_section_area

    return {
        "printTimeSeconds": print_time_seconds,
        "filamentGrams": float(filament_grams),
        "filamentMeters": float(filament_meters),
        "filamentVolumeMm3": float(filament_volume_mm3),  # density-independent — lets the pricing engine re-mass for any material
        "massGrams": float(mass_grams),   # mass of material used to print, in grams
        "layers": int(layers),
        "supportVolumeMm3": float(support_volume_mm3),
        "infillVolumeMm3": float(infill_volume_mm3),
        "shellVolumeMm3": float(shell_volume_mm3),
        # Per-TYPE time breakdown, derived from G-code distance/modal-feedrate
        # (see mapping comment above) — additive plumbing for future pricing
        # refinement, not yet consumed by pricing_engine.py's cost formula.
        "wallTimeS": float(wall_time_s),
        "infillTimeS": float(infill_time_s),
        "supportTimeS": float(support_time_s),
        "skirtTimeS": float(skirt_time_s),
    }
