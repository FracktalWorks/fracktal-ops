"""Robust per-layer polygons from raw plane/triangle segments: chain by shared endpoints, stitch open
chains with a tolerance ladder (0.02 -> 0.1 -> 1 -> 2 mm, PrusaSlicer/CuraEngine style), close, then build
even-odd nested polygons. Replaces trimesh's polygons_full, which silently drops every open contour."""
import numpy as np
from collections import defaultdict
from scipy.spatial import cKDTree
from shapely.geometry import Polygon, MultiPolygon
from shapely.ops import unary_union
from shapely import prepared

GAP_LADDER = (0.02, 0.1, 1.0, 2.0, 10.0)   # PrusaSlicer ladder + CuraEngine's 10 mm max_stitch

def _chain(segs, tol=1e-4):
    """segs: (n,2,2) -> list of point-lists (chains). Endpoints within tol are the same vertex."""
    pts = segs.reshape(-1, 2)
    key = np.round(pts / tol).astype(np.int64)
    uniq, inv = np.unique(key, axis=0, return_inverse=True)
    inv = inv.reshape(-1, 2)
    adj = defaultdict(list)
    for i, (a, b) in enumerate(inv):
        if a == b: continue
        adj[a].append(b); adj[b].append(a)
    coords = uniq * tol
    seen = set(); chains = []
    # start at degree-1 vertices (open chain ends) first, then whatever is left (closed loops)
    order = sorted(adj.keys(), key=lambda v: (len(adj[v]) != 1, v))
    used_edges = set()
    for start in order:
        if start in seen: continue
        chain = [start]; seen.add(start); cur = start; prev = None
        while True:
            nxt = None
            for nb in adj[cur]:
                e = (min(cur, nb), max(cur, nb))
                if e not in used_edges:
                    nxt = nb; used_edges.add(e); break
            if nxt is None: break
            chain.append(nxt); prev, cur = cur, nxt
            if nxt == start: break
            if nxt in seen and len(adj[nxt]) <= 2: seen.add(nxt); break
            seen.add(nxt)
        if len(chain) >= 2: chains.append(coords[chain])
    return chains

def _stitch(chains, max_gap):
    """Greedily join open chains whose free ends are within max_gap (either orientation)."""
    closed, opens = [], []
    for c in chains:
        if len(c) >= 4 and np.linalg.norm(c[0] - c[-1]) < 1e-6: closed.append(c[:-1])
        else: opens.append(c)
    for gap in GAP_LADDER:
        if gap > max_gap or not opens: break
        changed = True
        while changed and len(opens) > 0:
            changed = False
            ends = np.array([c[0] for c in opens] + [c[-1] for c in opens]); n = len(opens)
            tree = cKDTree(ends)
            pairs = sorted(((np.linalg.norm(ends[i] - ends[j]), i, j) for i, j in tree.query_pairs(gap)), key=lambda t: t[0])
            merged = set()
            for d, i, j in pairs:
                ci, cj = i % n, j % n
                if ci in merged or cj in merged: continue
                if ci == cj:   # own head meets own tail -> close it
                    opens[ci] = np.vstack([opens[ci], opens[ci][:1]]); merged.add(ci); changed = True; continue
                a, b = opens[ci], opens[cj]
                a = a if i >= n else a[::-1]        # make chain a end at the junction
                b = b if j < n else b[::-1]         # make chain b start at the junction
                opens[ci] = np.vstack([a, b]); opens[cj] = None; merged.update([ci, cj]); changed = True
            opens = [c for c in opens if c is not None]
            still = []
            for c in opens:
                if len(c) >= 4 and np.linalg.norm(c[0] - c[-1]) <= gap: closed.append(c if np.linalg.norm(c[0]-c[-1]) < 1e-9 else c)
                else: still.append(c)
            opens = still
    return closed, opens

def polygons_from_rings(rings, min_area=1e-3):
    polys = []
    for r in rings:
        if len(r) < 3: continue
        p = Polygon(r)
        if not p.is_valid: p = p.buffer(0)
        if p.is_empty or p.area < min_area: continue
        polys.append(p)
    if not polys: return MultiPolygon()
    polys.sort(key=lambda p: p.area, reverse=True)
    dedup = []
    for p in polys:
        if any(abs(p.area - q.area) < 1e-3 * max(q.area, 1) and p.symmetric_difference(q).area < 0.01 * max(q.area, 1e-9) for q in dedup): continue
        dedup.append(p)
    polys = dedup
    depth = []
    preps = [prepared.prep(p) for p in polys]
    for i, p in enumerate(polys):
        pt = p.representative_point(); d = 0
        for j in range(i):
            if preps[j].contains(pt): d += 1
        depth.append(d)
    res = None
    for d in range(max(depth) + 1):
        layer = unary_union([p for p, dd in zip(polys, depth) if dd == d])
        if d % 2 == 0: res = layer if res is None else res.union(layer)
        else: res = res.difference(layer)
    if res is None or res.is_empty: return MultiPolygon()
    if isinstance(res, Polygon): res = MultiPolygon([res])
    if not isinstance(res, MultiPolygon):
        res = MultiPolygon([g for g in getattr(res, "geoms", []) if isinstance(g, Polygon)])
    return res

def robust_layer_polygons(mesh, zs, max_gap=10.0):
    import trimesh
    segs3, to_2d, _ = trimesh.intersections.mesh_multiplane(mesh, plane_origin=[0, 0, 0], plane_normal=[0, 0, 1], heights=zs)
    out = []; stats = {"open_dropped": 0, "forced_closed": 0}
    for s in segs3:
        if s is None or len(s) == 0: out.append(MultiPolygon()); continue
        chains = _chain(np.asarray(s, float)[:, :, :2])
        closed, opens = _stitch(chains, max_gap)
        forced = [c for c in opens if len(c) >= 3 and np.linalg.norm(np.diff(c, axis=0), axis=1).sum() > 2.0]
        stats["open_dropped"] += len(opens) - len(forced); stats["forced_closed"] += len(forced)
        out.append(polygons_from_rings(closed + forced))
    return out, stats
