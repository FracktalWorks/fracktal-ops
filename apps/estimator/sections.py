"""
Layer cross-sections — the one primitive every FDM estimate is built on.
========================================================================

Ported from `docs/research/fdm-costing/robust_sections.py` (the measured
prototype) with the performance work `FDM-COSTING-RESEARCH.md` §5.3 calls
for. The *semantics* are deliberately unchanged from the prototype, because
the prototype is what the 6.9 % / 3.1 % accuracy numbers were measured on:

  - every layer is sectioned, never sampled (research §7.2 amendment 1);
  - open contours are **stitched, never dropped** (amendment 8) — trimesh's
    own `polygons_full` silently discards them, which read the Stanford
    bunny as 32 % of its real volume;
  - stitching statistics are reported so they can reach
    `confidence.warnings` (amendment 4).

What changed, and why (all of it is §5.3's "this is fixable to ~1-3 s"):

1. **Chaining runs in C, not Python.** The prototype walked a per-layer
   adjacency dict in pure Python to turn plane/triangle segments into
   contours. `shapely.line_merge` does exactly that walk in C. Segment
   endpoints are snapped to a grid first (the prototype's `tol=1e-4` round,
   same value) so shared endpoints coincide exactly and merge deterministically.
   The Python tolerance-ladder stitcher is kept verbatim for whatever comes
   back still open — i.e. it now runs only on genuinely dirty layers instead
   of on every layer of every mesh.

2. **Even-odd nesting is O(k log k), not O(k^2) boolean ops.** The prototype
   ran `symmetric_difference` between every pair of rings to dedup and then a
   `union`/`difference` per nesting depth. Both are replaced by vectorised
   point-in-polygon containment (`shapely.contains_xy`) plus direct
   `Polygon(shell, holes=...)` construction — no boolean operation at all in
   the common case. This is the single biggest win on parts with many rings
   per layer (`plate_25_pegs`, `perforated_block`).

Nesting caveat carried over from the prototype on purpose: an even-odd
interpretation subtracts a ring that is *inside* another one, so two
overlapping solids in a concatenated mesh (the pegs sunk into the plate in
`plate_25_pegs`) read as a hole rather than a union for the few layers where
they overlap. CuraEngine unions them. It is a known, measured, ~1 % effect on
that part and matching the prototype was judged more important than changing
a behaviour the corpus numbers were measured against.
"""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass, field

import numpy as np
import shapely
import trimesh
from scipy.spatial import cKDTree
from shapely import line_merge
from shapely.geometry import MultiLineString, MultiPolygon, Polygon

# PrusaSlicer's stitching ladder plus CuraEngine's 10 mm `max_stitch` cap
# (research §5.2). Unchanged from the prototype.
GAP_LADDER = (0.02, 0.1, 1.0, 2.0, 10.0)

# Coordinate snap for contour chaining. The prototype rounded to this before
# building its adjacency; here it is what makes `line_merge` treat two
# segments that share a triangle edge as sharing a vertex.
CHAIN_SNAP_MM = 1e-4

# Fixed-precision grid for the polygon overlays downstream (offsets,
# intersections, differences). The prototype measured ~7x on the cylinder
# from this alone.
OVERLAY_PRECISION_MM = 1e-3

# A ring shorter than this after forced closure is mesh debris, not a contour.
FORCED_CLOSE_MIN_PERIMETER_MM = 2.0

# Douglas-Peucker tolerance applied to every layer contour. Its job is NOT
# decimation, it is removing vertices that carry no shape:
#
#   A cylinder's lateral surface is quads split into triangles, so every
#   horizontal cut crosses each quad's DIAGONAL as well as its two vertical
#   edges. The diagonal crossing is exactly collinear with its neighbours —
#   it adds no shape at all — but it slides along the quad as z changes. That
#   single sliding vertex per facet is enough to make two otherwise identical
#   cross-sections differ, which defeats every identity short-circuit here.
#   Measured on `plate_25_pegs` (25 cylinders, 120 layers): 119 of 120 layers
#   were "distinct" before this, 20 after.
#
# 0.002 mm is 200x finer than a 0.4 mm extrusion line and twice the overlay
# precision grid, so it can only remove vertices that snapping already made
# indistinguishable from collinear. Wall path lengths — the quantity the
# research measured as matching CuraEngine to the millimetre — are unaffected;
# the corpus regression test is the guard on that claim.
SIMPLIFY_TOLERANCE_MM = 0.002


@dataclass
class SectionStats:
    """Stitching telemetry. `open_dropped` > 0 means real contour was thrown
    away and the estimate is built on an incomplete section — it must reach
    `confidence.warnings` (research §7.2 amendment 4)."""

    open_dropped: int = 0
    forced_closed: int = 0
    stitched_layers: int = 0
    empty_layers: int = 0

    def as_dict(self) -> dict:
        return {
            "openDropped": self.open_dropped,
            "forcedClosed": self.forced_closed,
            "stitchedLayers": self.stitched_layers,
            "emptyLayers": self.empty_layers,
        }


@dataclass
class LayerProfile:
    """Per-layer polygons plus the telemetry from producing them."""

    heights: list[float]
    polygons: list[MultiPolygon]
    stats: SectionStats = field(default_factory=SectionStats)

    @property
    def layer_count(self) -> int:
        return len(self.polygons)

    def areas(self) -> np.ndarray:
        return np.array([p.area for p in self.polygons], dtype=float)


def layer_heights(height_mm: float, layer_h: float, initial_layer_h: float) -> list[float]:
    """
    CuraEngine's mid-layer sampling planes.

    Layer 0 is `initial_layer_h` tall and is sampled at its own mid-height;
    every layer after it is `layer_h` tall. A trailing partial layer is
    dropped, exactly as CuraEngine does — this is the prototype's formula and
    it reproduces CuraEngine's reported layer count on the corpus.
    """
    if height_mm <= 0 or layer_h <= 0 or initial_layer_h <= 0:
        return []
    if height_mm <= initial_layer_h:
        return [height_mm / 2.0]
    n_layers = 1 + int(round((height_mm - initial_layer_h) / layer_h + 1e-9))
    return [initial_layer_h / 2.0] + [
        initial_layer_h + (i - 0.5) * layer_h for i in range(1, n_layers)
    ]


# --------------------------------------------------------------------- chaining


def _chain_python(segs: np.ndarray, tol: float = CHAIN_SNAP_MM) -> list[np.ndarray]:
    """
    The prototype's pure-Python adjacency walk, kept as the fallback for
    layers `line_merge` could not fully close. `segs` is (n, 2, 2).
    """
    pts = segs.reshape(-1, 2)
    key = np.round(pts / tol).astype(np.int64)
    uniq, inv = np.unique(key, axis=0, return_inverse=True)
    inv = inv.reshape(-1, 2)
    adj = defaultdict(list)
    for a, b in inv:
        if a == b:
            continue
        adj[a].append(b)
        adj[b].append(a)
    coords = uniq * tol
    seen: set[int] = set()
    chains: list[np.ndarray] = []
    # Degree-1 vertices are the ends of open chains — start there so an open
    # contour comes out as one chain rather than being entered mid-way.
    order = sorted(adj.keys(), key=lambda v: (len(adj[v]) != 1, v))
    used_edges: set[tuple[int, int]] = set()
    for start in order:
        if start in seen:
            continue
        chain = [start]
        seen.add(start)
        cur = start
        while True:
            nxt = None
            for nb in adj[cur]:
                e = (min(cur, nb), max(cur, nb))
                if e not in used_edges:
                    nxt = nb
                    used_edges.add(e)
                    break
            if nxt is None:
                break
            chain.append(nxt)
            cur = nxt
            if nxt == start:
                break
            if nxt in seen and len(adj[nxt]) <= 2:
                seen.add(nxt)
                break
            seen.add(nxt)
        if len(chain) >= 2:
            chains.append(coords[chain])
    return chains


def _stitch(chains: list[np.ndarray], max_gap: float = 10.0):
    """
    Greedily join open chains whose free ends are within `max_gap`, walking
    the tolerance ladder. Verbatim from the prototype.
    """
    closed: list[np.ndarray] = []
    opens: list[np.ndarray] = []
    for c in chains:
        if len(c) >= 4 and np.linalg.norm(c[0] - c[-1]) < 1e-6:
            closed.append(c[:-1])
        else:
            opens.append(c)
    for gap in GAP_LADDER:
        if gap > max_gap or not opens:
            break
        changed = True
        while changed and len(opens) > 0:
            changed = False
            ends = np.array([c[0] for c in opens] + [c[-1] for c in opens])
            n = len(opens)
            tree = cKDTree(ends)
            pairs = sorted(
                (
                    (float(np.linalg.norm(ends[i] - ends[j])), i, j)
                    for i, j in tree.query_pairs(gap)
                ),
                key=lambda t: t[0],
            )
            merged: set[int] = set()
            for _d, i, j in pairs:
                ci, cj = i % n, j % n
                if ci in merged or cj in merged:
                    continue
                if ci == cj:  # own head meets own tail -> close it
                    opens[ci] = np.vstack([opens[ci], opens[ci][:1]])
                    merged.add(ci)
                    changed = True
                    continue
                a, b = opens[ci], opens[cj]
                a = a if i >= n else a[::-1]  # chain a must END at the junction
                b = b if j < n else b[::-1]  # chain b must START at the junction
                opens[ci] = np.vstack([a, b])
                opens[cj] = None  # type: ignore[call-overload]
                merged.update([ci, cj])
                changed = True
            opens = [c for c in opens if c is not None]
            still = []
            for c in opens:
                if len(c) >= 4 and np.linalg.norm(c[0] - c[-1]) <= gap:
                    closed.append(c)
                else:
                    still.append(c)
            opens = still
    return closed, opens


# ---------------------------------------------------------------- even-odd nest


def _rings_to_multipolygon(rings: list[np.ndarray], min_area: float = 1e-3) -> MultiPolygon:
    """
    Even-odd nesting without pairwise boolean ops.

    Rings are sorted large-to-small; each ring's representative point is
    tested against every larger ring in one vectorised `contains_xy` call.
    Nesting depth is the number of containing rings; even depth is solid, odd
    depth is a hole in its immediate (smallest containing) parent.
    """
    polys: list[Polygon] = []
    for r in rings:
        if len(r) < 3:
            continue
        p = Polygon(r)
        if not p.is_valid:
            p = p.buffer(0)
            if p.geom_type == "MultiPolygon":
                # A self-touching ring can repair into several pieces; keep
                # each as its own candidate ring.
                for g in p.geoms:
                    if g.area >= min_area:
                        polys.append(g)
                continue
        if p.is_empty or p.area < min_area or p.geom_type != "Polygon":
            continue
        polys.append(p)
    if not polys:
        return MultiPolygon()

    polys.sort(key=lambda p: p.area, reverse=True)

    # Cheap dedup: coincident rings (a concatenated mesh can emit the same
    # contour twice) collapse to one. The prototype used a pairwise
    # symmetric_difference for this, which is O(k^2) boolean ops.
    seen: set[tuple] = set()
    deduped: list[Polygon] = []
    for p in polys:
        key = (round(p.area, 6),) + tuple(round(b, 4) for b in p.bounds)
        if key in seen:
            continue
        seen.add(key)
        deduped.append(p)
    polys = deduped

    n = len(polys)
    if n == 1:
        return MultiPolygon([polys[0]])

    arr = np.array(polys, dtype=object)
    pts = np.array([p.representative_point().coords[0] for p in polys], dtype=float)

    depth = np.zeros(n, dtype=int)
    parent = np.full(n, -1, dtype=int)
    for i in range(1, n):
        # Only strictly larger-area rings (indices < i) can contain ring i.
        contains = shapely.contains_xy(arr[:i], pts[i, 0], pts[i, 1])
        idx = np.flatnonzero(contains)
        depth[i] = len(idx)
        if len(idx):
            parent[i] = int(idx[-1])  # smallest containing ring = immediate parent

    holes_of: dict[int, list] = defaultdict(list)
    for i in range(n):
        if depth[i] % 2 == 1 and parent[i] >= 0:
            holes_of[parent[i]].append(polys[i].exterior.coords)

    out: list[Polygon] = []
    for i in range(n):
        if depth[i] % 2 != 0:
            continue
        shell = polys[i].exterior.coords
        p = Polygon(shell, holes_of.get(i, []))
        if not p.is_valid:
            p = p.buffer(0)
        for g in _iter_polygons(p):
            if g.area >= min_area:
                out.append(g)
    if not out:
        return MultiPolygon()
    return MultiPolygon(out)


def _iter_polygons(geom):
    if geom is None or geom.is_empty:
        return
    if geom.geom_type == "Polygon":
        yield geom
    elif geom.geom_type in ("MultiPolygon", "GeometryCollection"):
        for g in geom.geoms:
            yield from _iter_polygons(g)


def fingerprint(geom) -> bytes:
    """
    Exact identity key for a layer polygon.

    Prismatic parts — which is most engineering parts, and most of this
    corpus — produce long runs of byte-identical cross-sections once the
    stack has been snapped to the overlay precision grid. WKB is the cheapest
    exact comparison available (one C call, no tolerance to get wrong), and
    being exact means a short-circuit keyed on it can never change a result,
    only skip recomputing one.
    """
    return shapely.to_wkb(geom)


def intersect_cached(a, b, fp_a: bytes | None = None, fp_b: bytes | None = None):
    """`a ∩ b`, skipping the GEOS call when the two are the same geometry."""
    if a.is_empty or b.is_empty:
        return MultiPolygon()
    if (fp_a if fp_a is not None else fingerprint(a)) == (
        fp_b if fp_b is not None else fingerprint(b)
    ):
        return a
    return to_multipolygon(robust_overlay("intersection", a, b))


def robust_overlay(op: str, a, b):
    """`a.<op>(b)` (difference / intersection / union) that survives GEOS
    TopologyExceptions (#286). Stitched sections and their inward offsets can
    be invalid (a hole touching its shell after a buffer), and GEOS refuses
    the overlay. Retry once on make_valid inputs, then once on a 1 um grid,
    which clears the near-coincident vertices behind "unable to assign free
    hole to a shell". A third failure propagates to the caller."""
    try:
        return getattr(a, op)(b)
    except shapely.errors.GEOSException:
        a, b = shapely.make_valid(a), shapely.make_valid(b)
    try:
        return getattr(a, op)(b)
    except shapely.errors.GEOSException:
        grid = 1e-3
        return getattr(shapely.set_precision(a, grid), op)(shapely.set_precision(b, grid))


def to_multipolygon(geom) -> MultiPolygon:
    """Coerce any shapely result to a MultiPolygon (dropping lines/points a
    boolean op can leave behind)."""
    if geom is None or geom.is_empty:
        return MultiPolygon()
    if geom.geom_type == "MultiPolygon":
        return geom
    polys = list(_iter_polygons(geom))
    return MultiPolygon(polys) if polys else MultiPolygon()


# -------------------------------------------------------- z-bucketed slicing


def cross_section_segments(mesh: "trimesh.Trimesh", heights) -> list[np.ndarray]:
    """
    Every layer's plane/triangle intersection segments, in one vectorised
    pass over (face, plane) pairs. Returns one `(n, 2, 2)` float array of 2D
    segments per height, in the same order as `heights`.

    Replaces `trimesh.intersections.mesh_multiplane`, which loops the planes
    and tests **every** face against each one — measured with cProfile at
    5.8 s of the 7.2 s it took to section the corpus's 327k-triangle sphere
    at 300 layers, all of it inside `triangle_cases`. That O(planes x faces)
    behaviour is exactly what research §5.3 names ("a z-bucketed numpy
    implementation is published at 0.73 s for 1.3M triangles x 500 planes").

    The bucketing: a face can only be cut by a plane strictly inside its own
    z-range, so two `searchsorted` calls per face give the contiguous slice
    of plane indices it touches, and the (face, plane) pair list is built
    directly from those counts. Work becomes proportional to the number of
    real intersections rather than to faces x planes.

    Interpolation is the standard two-case form: sort each triangle's
    vertices by z into (a, b, c); a plane below b cuts edges a-b and a-c,
    a plane at or above b cuts edges a-c and b-c.
    """
    heights = np.asarray(heights, dtype=float)
    tris = np.asarray(mesh.triangles, dtype=float)  # (F, 3, 3)
    if len(tris) == 0 or len(heights) == 0:
        return [np.zeros((0, 2, 2), dtype=float) for _ in heights]

    # Sort each triangle's three vertices by z -> a (lowest), b, c (highest).
    order = np.argsort(tris[:, :, 2], axis=1)
    sorted_tris = np.take_along_axis(tris, order[:, :, None], axis=1)
    a, b, c = sorted_tris[:, 0], sorted_tris[:, 1], sorted_tris[:, 2]
    za, zb, zc = a[:, 2], b[:, 2], c[:, 2]

    # Plane index range each face actually spans: heights[lo:hi] are strictly
    # inside (za, zc).
    lo = np.searchsorted(heights, za, side="right")
    hi = np.searchsorted(heights, zc, side="left")
    counts = np.maximum(hi - lo, 0)
    total = int(counts.sum())
    if total == 0:
        return [np.zeros((0, 2, 2), dtype=float) for _ in heights]

    face_of_pair = np.repeat(np.arange(len(tris)), counts)
    # Ragged arange: for each face, lo_f, lo_f+1, ... lo_f+count_f-1.
    offsets = np.cumsum(counts) - counts
    plane_of_pair = (
        np.arange(total) - np.repeat(offsets, counts) + np.repeat(lo, counts)
    )

    z = heights[plane_of_pair]
    fa, fb, fc = a[face_of_pair], b[face_of_pair], c[face_of_pair]
    fza, fzb, fzc = za[face_of_pair], zb[face_of_pair], zc[face_of_pair]

    def _interp(p0, p1, z0, z1):
        denom = z1 - z0
        # A horizontal edge cannot be crossed by a plane strictly between the
        # triangle's own min and max z; guard anyway so no NaN can escape.
        t = np.where(np.abs(denom) > 1e-12, (z - z0) / np.where(np.abs(denom) > 1e-12, denom, 1.0), 0.0)
        return p0[:, :2] + t[:, None] * (p1[:, :2] - p0[:, :2])

    below = z < fzb
    p_ac = _interp(fa, fc, fza, fzc)
    p_ab = _interp(fa, fb, fza, fzb)
    p_bc = _interp(fb, fc, fzb, fzc)
    other = np.where(below[:, None], p_ab, p_bc)
    segs = np.stack([p_ac, other], axis=1)  # (total, 2, 2)

    # Group by plane. One sort of the pair list, then contiguous slices.
    sort_idx = np.argsort(plane_of_pair, kind="stable")
    segs = segs[sort_idx]
    planes_sorted = plane_of_pair[sort_idx]
    bounds = np.searchsorted(planes_sorted, np.arange(len(heights) + 1))
    return [segs[bounds[i] : bounds[i + 1]] for i in range(len(heights))]


# ------------------------------------------------------------------- the driver


def _layer_rings(segs: np.ndarray, stats: SectionStats, max_gap: float):
    """One layer: raw (n,2,2) segments -> list of closed ring coordinate arrays."""
    if segs is None or len(segs) == 0:
        return []

    snapped = np.round(np.asarray(segs, dtype=float)[:, :, :2] / CHAIN_SNAP_MM) * CHAIN_SNAP_MM
    # Drop zero-length segments — they carry no connectivity and make
    # line_merge's noding work harder.
    keep = np.linalg.norm(snapped[:, 1] - snapped[:, 0], axis=1) > 0
    snapped = snapped[keep]
    if len(snapped) == 0:
        return []

    # Build every segment of the layer in ONE vectorised call. Constructing
    # them one shapely LineString at a time was, measured with cProfile, 73 %
    # of this function's runtime (176,768 individual `LineString.__new__`
    # calls on a single 350-layer part).
    n_segs = len(snapped)
    coords = snapped.reshape(-1, 2)
    indices = np.repeat(np.arange(n_segs, dtype=np.intp), 2)
    lines = shapely.linestrings(coords, indices=indices)
    merged = line_merge(shapely.multilinestrings(lines))
    parts = list(merged.geoms) if merged.geom_type == "MultiLineString" else [merged]

    closed: list[np.ndarray] = []
    open_coords: list[np.ndarray] = []
    for ls in parts:
        if ls.is_empty:
            continue
        c = np.asarray(ls.coords, dtype=float)
        if len(c) >= 4 and ls.is_closed:
            closed.append(c[:-1])
        else:
            open_coords.append(c)

    if not open_coords:
        return closed

    # Dirty layer: fall back to the tolerance-ladder stitcher on what is left
    # open. Re-chaining from the raw segments (rather than from line_merge's
    # partial chains) keeps this byte-identical to the prototype's behaviour.
    stats.stitched_layers += 1
    chains = _chain_python(snapped)
    st_closed, st_open = _stitch(chains, max_gap)
    forced = [
        c
        for c in st_open
        if len(c) >= 3 and float(np.linalg.norm(np.diff(c, axis=0), axis=1).sum()) > FORCED_CLOSE_MIN_PERIMETER_MM
    ]
    stats.open_dropped += len(st_open) - len(forced)
    stats.forced_closed += len(forced)
    return st_closed + forced


def _snap_precision(polygons: list[MultiPolygon], precision: float) -> list[MultiPolygon]:
    """
    Snap the whole layer stack to the overlay precision grid.

    One vectorised call into GEOS for the common case; GEOS raises
    `TopologyException` on a layer whose rings touch at a point (seen on
    `l_bracket_overhang`, where three concatenated boxes meet edge to edge),
    so that case retries layer by layer and repairs the offender with
    `buffer(0)` rather than failing the whole estimate.
    """
    try:
        snapped = shapely.set_precision(np.array(polygons, dtype=object), precision)
        return [to_multipolygon(g) for g in np.atleast_1d(snapped)]
    except shapely.errors.GEOSException:
        pass

    out: list[MultiPolygon] = []
    for p in polygons:
        try:
            out.append(to_multipolygon(shapely.set_precision(p, precision)))
        except shapely.errors.GEOSException:
            try:
                out.append(to_multipolygon(shapely.set_precision(p.buffer(0), precision)))
            except shapely.errors.GEOSException:
                out.append(to_multipolygon(p.buffer(0)))
    return out


def compute_layer_profile(
    mesh: "trimesh.Trimesh",
    heights: list[float],
    max_gap: float = 10.0,
    precision: float = OVERLAY_PRECISION_MM,
    simplify_tolerance: float = SIMPLIFY_TOLERANCE_MM,
) -> LayerProfile:
    """
    Cross-section `mesh` at every height in `heights`.

    Returns one `MultiPolygon` per height, already snapped to the overlay
    precision grid so the offsets/intersections downstream run on
    fixed-precision geometry.
    """
    if not heights:
        return LayerProfile(heights=[], polygons=[], stats=SectionStats())

    segs3 = cross_section_segments(mesh, heights)

    stats = SectionStats()
    polygons: list[MultiPolygon] = []
    for segs in segs3:
        rings = _layer_rings(segs, stats, max_gap)
        polygons.append(_rings_to_multipolygon(rings) if rings else MultiPolygon())

    # Simplify BEFORE snapping: it is the step that removes vertices, so
    # running it first leaves `set_precision` a third of the geometry to
    # snap. Measured on the 327k sphere, the pair costs 1.3 s in this order
    # against 2.0 s in the other.
    if simplify_tolerance and simplify_tolerance > 0:
        polygons = [
            to_multipolygon(g)
            for g in np.atleast_1d(
                shapely.simplify(
                    np.array(polygons, dtype=object),
                    simplify_tolerance,
                    preserve_topology=True,
                )
            )
        ]

    if precision:
        polygons = _snap_precision(polygons, precision)

    # Canonical form: consistent ring orientation, consistent ring start
    # vertex, consistent component order. Two geometrically identical layers
    # of a prismatic part come out of the contour chainer with their rings in
    # whatever order the merge happened to produce, which makes their WKB
    # differ and defeats every identity short-circuit downstream
    # (`fingerprint`, `intersect_cached`, the cost model's layer cache).
    # Normalising once here is what makes those hit: measured on
    # `plate_25_pegs`, the cost model went from 98.6 s to the figure in the
    # FC-5 perf table purely from this line.
    polygons = [
        to_multipolygon(g)
        for g in np.atleast_1d(shapely.normalize(np.array(polygons, dtype=object)))
    ]

    stats.empty_layers = sum(1 for p in polygons if p.is_empty)
    return LayerProfile(heights=list(heights), polygons=polygons, stats=stats)


# ------------------------------------------------- sliding-window intersections


def sliding_window_intersections(
    regions: list[MultiPolygon], window: int, direction: int
) -> list[MultiPolygon]:
    """
    For every index `i`, the intersection of `regions[i+1 .. i+window]`
    (`direction=+1`) or `regions[i-window .. i-1]` (`direction=-1`), treating
    out-of-range as empty.

    The prototype did this by intersecting each layer against its 8 layers
    above and 6 below one at a time — O(n·k) shapely intersections, and
    research §5.3 names it as a principal reason the prototype is slower than
    CuraEngine. This is the standard block decomposition for a sliding-window
    associative fold: partition into blocks of `window`, precompute a prefix
    fold forward and a suffix fold backward inside each block, then any
    window of exactly `window` elements is one further intersection of a
    suffix and a prefix. O(n) folds regardless of `window`, and it early-exits
    a block the moment a fold goes empty (which is the common case on any
    part whose cross-section changes).
    """
    n = len(regions)
    if window <= 0 or n == 0:
        return [MultiPolygon() for _ in range(n)]

    empty = MultiPolygon()
    fps = [fingerprint(r) for r in regions]

    # prefix[i] = regions[block_start(i)] ∩ ... ∩ regions[i]
    prefix: list[MultiPolygon] = [empty] * n
    # suffix[i] = regions[i] ∩ ... ∩ regions[block_end(i)]
    suffix: list[MultiPolygon] = [empty] * n
    for start in range(0, n, window):
        end = min(start + window, n)
        acc, acc_fp = regions[start], fps[start]
        prefix[start] = acc
        for i in range(start + 1, end):
            if not acc.is_empty:
                acc = intersect_cached(acc, regions[i], acc_fp, fps[i])
                acc_fp = fingerprint(acc)
            prefix[i] = acc
        acc, acc_fp = regions[end - 1], fps[end - 1]
        suffix[end - 1] = acc
        for i in range(end - 2, start - 1, -1):
            if not acc.is_empty:
                acc = intersect_cached(acc, regions[i], acc_fp, fps[i])
                acc_fp = fingerprint(acc)
            suffix[i] = acc

    def window_at(lo: int, hi: int) -> MultiPolygon:
        """Intersection of regions[lo..hi] inclusive, where hi - lo + 1 == window."""
        if lo < 0 or hi >= n:
            return empty
        if suffix[lo].is_empty:
            return empty
        if lo // window == hi // window:
            # A run of exactly `window` elements that stays inside one block
            # can only be the whole block, so `lo` is the block start and
            # `hi` the block end — suffix[lo] already is that fold.
            return suffix[lo]
        return intersect_cached(suffix[lo], prefix[hi])

    out: list[MultiPolygon] = []
    for i in range(n):
        if direction > 0:
            out.append(window_at(i + 1, i + window))
        else:
            out.append(window_at(i - window, i - 1))
    return out
