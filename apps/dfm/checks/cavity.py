"""
Cavity / Trapped Volume — C1 (cavity accessibility), C2 (trapped volumes)
================================================================================
A hollowed part with no drain/escape hole is topologically two (or more)
disconnected watertight shells — an outer shell and one or more inner shells —
that share no geometry. A shelled part *with* a drain hole is a single
connected shell. trimesh.split() already does the face-adjacency connected-
component decomposition (no NetworkX dependency needed for this).

Algorithm: split into components; for every pair, use bounding-box containment
as a cheap first filter, then trimesh's ray-cast-based Trimesh.contains() to
confirm one component's vertices genuinely sit inside another's volume.
"""

from typing import List

import numpy as np
import trimesh

from models import CavityResult, TrappedCavity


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
        return CavityResult(has_trapped_cavity=False, cavity_count=0, total_trapped_volume_mm3=0.0, cavities=[])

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
            try:
                # Sample a handful of the inner component's vertices — if the
                # majority sit inside the outer shell's volume, it's trapped.
                sample = inner.vertices[:: max(1, len(inner.vertices) // 50)]
                inside = outer.contains(sample)
                if inside.mean() > 0.9:
                    trapped_indices.add(j)
                    cavities.append(TrappedCavity(
                        volume_mm3=round(abs(float(inner.volume)), 2),
                        centroid=[round(float(c), 2) for c in inner.centroid],
                    ))
            except Exception:
                continue  # a malformed component shouldn't crash the whole check

    total_volume = sum(c.volume_mm3 for c in cavities)
    return CavityResult(
        has_trapped_cavity=len(cavities) > 0,
        cavity_count=len(cavities),
        total_trapped_volume_mm3=round(total_volume, 2),
        cavities=cavities,
    )
