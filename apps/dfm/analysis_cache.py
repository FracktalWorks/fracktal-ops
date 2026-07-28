"""
Analysis Cache — skip re-work when only materialKey changes
================================================================================
A common UX flow (both the public /dfm-check tool and, indirectly, the
customer portal) is: upload a file once, then toggle through several
materials to see how the score changes. Every one of those toggles was
re-running the ENTIRE analysis -- re-parsing the STL and, worst of all,
re-running auto-orient's slicer-service calls (real CuraEngine slices over
the network) -- even though only the material-dependent THRESHOLDS changed,
not the mesh itself.

This is an in-memory, TTL + size-bounded cache keyed by the uploaded file's
SHA-256 hash. On a cache hit, /analyze in main.py reuses the parsed mesh and
the material-INDEPENDENT check results (mesh integrity, cavity, sharp
corners, auto-orient) and only recomputes the threshold-dependent checks
(overhang, wall thickness, support risk, warping) fresh -- cheap in-process
vector ops with zero network calls, unlike auto-orient.

Deliberately in-process (not Redis/a DB) -- apps/dfm is intentionally
stateless/DB-less (see HOW_IT_WORKS.md — it serves anonymous public
traffic). This is a soft, best-effort cache, not a durable store: a service
restart or hitting MAX_CACHE_ENTRIES just means the next request re-does the
full analysis, same as before this existed. Bounded size + TTL + the
existing per-IP rate limit (rate_limit.py, 10 req/min) together keep memory
use and cache-poisoning-by-upload-spam in check.
"""

import hashlib
import time
from dataclasses import dataclass
from threading import Lock
from typing import Optional

import trimesh

from models import AutoOrientResult, CavityResult, MeshIntegrityResult, SharpCornerResult

CACHE_TTL_SECONDS = 15 * 60  # long enough to try several materials in one sitting
MAX_CACHE_ENTRIES = 50  # bound memory on this public, anonymous-upload service


@dataclass
class CachedAnalysis:
    mesh: trimesh.Trimesh
    mesh_integrity: MeshIntegrityResult
    cavity: CavityResult
    sharp_corners: SharpCornerResult
    # None until some request actually asks for autoOrient=True -- computed
    # lazily so a caller who never wants it never pays for it, and a later
    # caller who does want it doesn't miss out just because an earlier
    # request for the same file didn't ask.
    auto_orient: Optional[AutoOrientResult]
    inserted_at: float


_cache: dict[str, CachedAnalysis] = {}
_lock = Lock()


def hash_file(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def get(key: str) -> Optional[CachedAnalysis]:
    with _lock:
        entry = _cache.get(key)
        if entry is None:
            return None
        if time.time() - entry.inserted_at > CACHE_TTL_SECONDS:
            del _cache[key]
            return None
        return entry


def put(
    key: str,
    mesh: trimesh.Trimesh,
    mesh_integrity: MeshIntegrityResult,
    cavity: CavityResult,
    sharp_corners: SharpCornerResult,
    auto_orient: Optional[AutoOrientResult] = None,
) -> None:
    entry = CachedAnalysis(
        mesh=mesh, mesh_integrity=mesh_integrity, cavity=cavity, sharp_corners=sharp_corners,
        auto_orient=auto_orient, inserted_at=time.time(),
    )
    with _lock:
        if key not in _cache and len(_cache) >= MAX_CACHE_ENTRIES:
            oldest_key = min(_cache, key=lambda k: _cache[k].inserted_at)
            del _cache[oldest_key]
        _cache[key] = entry


def set_auto_orient(key: str, result: AutoOrientResult) -> None:
    with _lock:
        entry = _cache.get(key)
        if entry is not None:
            entry.auto_orient = result
