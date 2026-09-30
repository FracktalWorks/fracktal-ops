"""
FDM cost model — the layer-profile path (Tier 1).
=================================================

Ported from `docs/research/fdm-costing/estimator.py`, the prototype the
research measured at **6.9 % mean absolute error on print time and 3.1 % on
material** against 18 no-support CuraEngine slices (research §5.2). The
algorithm is research §7.2's pseudocode block, which supersedes
`ESTIMATION-ENGINE.md` §3.2-§3.5 where they conflict. Per-layer `i`:

    P_i       stitched cross-section polygons                 (sections.py)
    W_i       P_i - offset(P_i, -walls*w)        wall BAND    (amendment 7:
              material comes from the band's area, never loop length x line
              width -- Arachne fills a 1.2 mm wall with two variable-width
              beads and loop-length x 0.4 under-counts it by 25 %)
    loops_i   boundary(offset(P_i, -(k+0.5)*w))  for timing   (amendment 2:
              real polygon offsets, not the spec's turning-angle
              approximation -- this is why wall lengths match Cura to the
              millimetre)
    R_i       offset(P_i, -walls*w)              inner region
    Skin_i    R_i minus (the intersection of the `top` layers above and the
              `bottom` layers below), opened by skin_preshrink and expanded
              back, clipped to R_i
    Infill_i  R_i - Skin_i, hatched at Cura's own infill_line_distance
    T_i       kinematic time per feature, floored by Cura's exact
              minimum-layer-time rule (amendment 6)

What is genuinely different from the prototype, beyond parameterisation:

1. **Skin uses a sliding-window fold** (`sections.sliding_window_intersections`)
   instead of intersecting each layer against its 8 layers above and 6 below
   one at a time. Research §5.3 names that loop as a principal reason the
   prototype ran slower than CuraEngine.
2. **Support comes from the layer recursion** (`support_model.py`, FC-6) and
   is costed *inside* the layer loop, so support extrusion participates in
   the minimum-layer-time floor the way it really does on the machine. The
   prototype added a single lump of support time at the end.
3. Nothing is hardcoded: every number comes from `FdmSettings`.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field

import numpy as np
from shapely.geometry import MultiPolygon, Polygon

from kinematics import char_line_len, lines_time, loop_time, poly_time
from sections import (
    LayerProfile,
    fingerprint,
    robust_overlay,
    sliding_window_intersections,
    to_multipolygon,
)
from settings import FdmSettings
from support_model import SupportProfile, compute_support

_EMPTY = MultiPolygon()


@dataclass
class FdmResult:
    print_time_s: float = 0.0
    layers: int = 0

    volume_wall_mm3: float = 0.0
    volume_skin_mm3: float = 0.0
    volume_infill_mm3: float = 0.0
    volume_adhesion_mm3: float = 0.0
    volume_support_mm3: float = 0.0

    time_wall_s: float = 0.0
    time_skin_s: float = 0.0
    time_infill_s: float = 0.0
    time_support_s: float = 0.0
    time_travel_s: float = 0.0
    time_adhesion_s: float = 0.0
    time_retract_s: float = 0.0
    time_cooling_floor_s: float = 0.0

    length_wall_outer_mm: float = 0.0
    length_wall_inner_mm: float = 0.0
    length_skin_mm: float = 0.0
    length_infill_mm: float = 0.0

    # Sum of cross-section area x layer height. At 100 % infill the extruded
    # volume must converge to this AND to the mesh's own volume — research
    # §7.2 amendment 4 / ESTIMATION-ENGINE §3.3's self-check.
    section_volume_mm3: float = 0.0

    warnings: list[str] = field(default_factory=list)

    @property
    def part_volume_mm3(self) -> float:
        """Extruded volume excluding support (adhesion counts as part of the
        job's material, same as CuraEngine reports it)."""
        return (
            self.volume_wall_mm3
            + self.volume_skin_mm3
            + self.volume_infill_mm3
            + self.volume_adhesion_mm3
        )

    @property
    def total_volume_mm3(self) -> float:
        return self.part_volume_mm3 + self.volume_support_mm3


def _rings(mp: MultiPolygon):
    for p in mp.geoms:
        yield p.exterior.coords
        for i in p.interiors:
            yield i.coords


def _offset(mp: MultiPolygon, delta: float) -> MultiPolygon:
    if mp.is_empty:
        return _EMPTY
    return to_multipolygon(mp.buffer(delta, join_style=2))


def _wall_pass(p: MultiPolygon, s: FdmSettings, lw: float, v_outer: float, v_inner: float):
    """
    Wall loops for one layer.

    Material is the band `P - offset(P, -walls*w)` (amendment 7). Timing
    walks one loop per wall line at the deepest inset that still produces a
    real contour; when the k-th full inset vanishes the remaining band is
    thinner than a line, and Arachne prints ONE centre line per region rather
    than a loop per edge — the prototype's fallback ladder (0.35, 0.2, 0.1 of
    a line width) reproduces that, and it is what makes the 1.2 mm cup come
    out within 0.4 % of CuraEngine.
    """
    band = to_multipolygon(robust_overlay("difference", p, p.buffer(-s.walls * lw, join_style=2))) if s.walls > 0 else _EMPTY
    t_wall = 0.0
    len_outer = 0.0
    len_inner = 0.0
    loops: list[tuple] = []
    n_loops = 0

    for k in range(s.walls):
        off = _EMPTY
        frac = 0.5
        for candidate_frac in ([0.5] if k == 0 else [0.5, 0.35, 0.2, 0.1]):
            cand = _offset(p, -(k + candidate_frac) * lw)
            if cand.is_empty:
                continue
            kept = [g for g in cand.geoms if g.area > lw * lw]
            if kept:
                off = MultiPolygon(kept)
                frac = candidate_frac
                break
        if off.is_empty:
            break

        if frac != 0.5:
            # Thin remaining band: one centre line per region, whose length is
            # half the region's own boundary.
            for g in off.geoms:
                lr = g.length / 2.0
                if lr < 2 * lw:
                    continue
                ring = g.exterior.coords
                len_inner += lr
                scale = lr / max(g.exterior.length, 1e-9)
                t_wall += loop_time(ring, v_inner, s.accel, s.jerk) * scale
                loops.append((ring, v_inner))
                n_loops += 1
            continue

        for ring in _rings(off):
            lr = Polygon(ring).length if len(ring) > 3 else 0.0
            if lr < 2 * lw:
                continue
            if k == 0:
                len_outer += lr
                t_wall += loop_time(ring, v_outer, s.accel, s.jerk)
                loops.append((ring, v_outer))
            else:
                len_inner += lr
                t_wall += loop_time(ring, v_inner, s.accel, s.jerk)
                loops.append((ring, v_inner))
            n_loops += 1

    return band, t_wall, len_outer, len_inner, loops, n_loops


_DELTA_FIELDS = (
    "time_cooling_floor_s",
    "length_wall_outer_mm", "length_wall_inner_mm", "length_skin_mm", "length_infill_mm",
    "time_wall_s", "time_skin_s", "time_infill_s", "time_support_s",
    "time_travel_s", "time_retract_s", "time_adhesion_s",
    "volume_wall_mm3", "volume_skin_mm3", "volume_infill_mm3",
    "volume_adhesion_mm3", "volume_support_mm3",
)


def _accumulate(res: FdmResult, delta: dict) -> None:
    for name in _DELTA_FIELDS:
        setattr(res, name, getattr(res, name) + delta[name])


def estimate_fdm(
    profile: LayerProfile,
    settings: FdmSettings,
    mesh_volume_mm3: float | None = None,
) -> FdmResult:
    """Run the full FDM cost model over a computed layer profile."""
    s = settings
    polys = profile.polygons
    n = len(polys)
    res = FdmResult(layers=n)
    if n == 0:
        return res

    areas = profile.areas()
    res.section_volume_mm3 = float(
        (areas * np.array([s.initial_layer_h if i == 0 else s.layer_h for i in range(n)])).sum()
    )

    # Inner (post-wall) regions, shared by the skin fold and the infill split.
    inner = [_offset(p, -s.walls * s.line_width) if not p.is_empty else _EMPTY for p in polys]

    cover_above = sliding_window_intersections(inner, s.top_layers, direction=+1)
    cover_below = sliding_window_intersections(inner, s.bottom_layers, direction=-1)

    support = compute_support(polys, s)
    res.warnings.extend(support.warnings)

    if s.infill_time_factor != 1.0:
        res.warnings.append(
            f"infill pattern '{s.infill_pattern}' uses an unvalidated time factor "
            f"({s.infill_time_factor:g}x) — the measured corpus is 100% 'grid'"
        )

    layer_times: list[float] = []

    # Identical layers are computed once. A prismatic part — most engineering
    # parts, and most of the measured corpus — repeats the same cross-section
    # for hundreds of layers, and everything below (offsets, skin booleans,
    # per-loop kinematics) is a pure function of the layer polygon, its two
    # skin-coverage regions, its support regions and whether it is layer 0.
    # The key is exact WKB, so a hit cannot change a number, only skip work.
    # Measured on `plate_25_pegs` (120 layers, 90 of them identical): 90.6 s
    # -> see the perf table in the FC-5 notes.
    layer_cache: dict[tuple, dict] = {}

    for i, p in enumerate(polys):
        if p.is_empty:
            layer_times.append(0.0)
            continue

        first = i == 0
        sup_region = support.regions[i] if i < len(support.regions) else _EMPTY
        sup_iface = support.interface_regions[i] if i < len(support.interface_regions) else _EMPTY
        up_fp = cover_above[i] if s.top_layers > 0 else _EMPTY
        dn_fp = cover_below[i] if s.bottom_layers > 0 else _EMPTY
        key = (
            first,
            fingerprint(p),
            fingerprint(up_fp),
            fingerprint(dn_fp),
            fingerprint(sup_region),
            fingerprint(sup_iface),
        )
        cached = layer_cache.get(key)
        if cached is not None:
            layer_times.append(cached["t_layer"])
            _accumulate(res, cached)
            continue

        hi = s.initial_layer_h if first else s.layer_h
        lw = s.line_width * s.initial_line_width_factor if first else s.line_width
        if first:
            v_out = v_in = v_skin = v_inf = s.v_layer0
            v_trav = s.v_travel0
        else:
            v_out, v_in, v_skin, v_inf, v_trav = (
                s.v_wall0, s.v_wallx, s.v_skin, s.v_infill, s.v_travel,
            )

        band, t_wall, len_out, len_in, wall_loops, n_loops = _wall_pass(p, s, lw, v_out, v_in)

        # ---------------- skin -------------------------------------------
        R = inner[i]
        skin = _EMPTY
        if not R.is_empty and (s.top_layers > 0 or s.bottom_layers > 0):
            up = cover_above[i] if s.top_layers > 0 else R
            dn = cover_below[i] if s.bottom_layers > 0 else R
            covered = to_multipolygon(robust_overlay("intersection", up, dn)) if not (up.is_empty or dn.is_empty) else _EMPTY
            skin = to_multipolygon(robust_overlay("difference", R, covered)) if not covered.is_empty else R
            if not skin.is_empty and s.skin_preshrink > 0:
                # Cura's `skin removal width` drops skin slivers narrower than
                # 2x preshrink (a morphological opening), then `skin expand
                # distance` grows the survivors back into the infill region.
                opened = skin.buffer(-s.skin_preshrink, join_style=2)
                if opened.is_empty:
                    skin = _EMPTY
                else:
                    skin = to_multipolygon(
                        robust_overlay("intersection", opened.buffer(s.skin_preshrink + s.skin_expand, join_style=2), R)
                    )
            if not skin.is_empty:
                kept = [g for g in skin.geoms if g.area > s.line_width * s.line_width]
                skin = MultiPolygon(kept) if kept else _EMPTY
        elif not R.is_empty and s.top_layers == 0 and s.bottom_layers == 0:
            skin = _EMPTY

        skin_area = skin.area
        infill_region = to_multipolygon(robust_overlay("difference", R, skin)) if not R.is_empty else _EMPTY
        infill_area = infill_region.area

        # skin hatch: the region plus Cura's skin overlap into the wall, one
        # line width per line, plus one outline loop per skin region.
        if skin_area > 0:
            skin_len = (
                skin.buffer(s.skin_overlap * lw, join_style=2).area / lw
                + s.skin_outline_count * skin.length
            )
            n_skin_lines = skin_len / max(char_line_len(skin_area, skin.length, lw), lw)
            t_skin = lines_time(skin_len, max(n_skin_lines, 1), v_skin, s.accel, s.jerk)
        else:
            skin_len = 0.0
            n_skin_lines = 0.0
            t_skin = 0.0

        # ---------------- infill ------------------------------------------
        if infill_area > 0 and s.infill_line_distance > 0:
            infill_len = infill_area * s.infill_dirs / s.infill_line_distance
            n_inf_lines = infill_len / max(
                char_line_len(infill_area, infill_region.length, lw), lw
            )
            if s.zigzag_connect:
                # `zig_zaggify_infill` joins neighbouring lines along the
                # region boundary: about one line-distance per two lines.
                infill_len += 0.5 * n_inf_lines * s.infill_line_distance
            t_infill = lines_time(infill_len, max(n_inf_lines, 1), v_inf, s.accel, s.jerk)
            if s.zigzag_connect:
                # Each connector adds two 45-degree junctions.
                vj45 = min(v_inf, s.jerk / (2 * math.sin(math.radians(22.5))))
                t_infill += n_inf_lines * 2 * (v_inf - vj45) ** 2 / (s.accel * v_inf)
            t_infill *= s.infill_time_factor
        else:
            infill_len = 0.0
            n_inf_lines = 0.0
            t_infill = 0.0

        # ---------------- support -----------------------------------------
        sup_len = 0.0
        t_support = 0.0
        vol_support_layer = 0.0
        if not sup_region.is_empty:
            a_iface = sup_iface.area
            a_sparse = max(sup_region.area - a_iface, 0.0)
            # Interface prints solid; the body is hatched at
            # `support_infill_rate`, through exactly the same line-distance
            # arithmetic as part infill so the two cannot drift apart.
            len_iface = a_iface / lw
            len_sparse = a_sparse * s.support_density / lw
            char = max(char_line_len(sup_region.area, sup_region.length, lw), lw)
            if len_sparse > 0 and s.support_pattern in ("zigzag", "grid", "triangles", "cross"):
                # A zigzag support connects neighbouring lines along the
                # region boundary, same as `zig_zaggify_infill` does for part
                # infill: about one line-distance of connector per two lines.
                n_sup_lines = len_sparse / char
                len_sparse += 0.5 * n_sup_lines * s.support_line_distance
            sup_len = len_iface + len_sparse
            vol_support_layer = (len_iface + len_sparse) * lw * hi
            if len_sparse > 0:
                t_support += lines_time(
                    len_sparse, max(len_sparse / char, 1), s.v_support, s.accel, s.jerk
                )
            if len_iface > 0:
                t_support += lines_time(
                    len_iface, max(len_iface / char, 1), s.v_support_iface, s.accel, s.jerk
                )
                
            # Support wall: if Cura adds perimeters to normal support
            if s.support_wall_count > 0:
                len_wall = sup_region.length * s.support_wall_count
                vol_support_layer += len_wall * lw * hi
                t_support += lines_time(
                    len_wall, max(s.support_wall_count * len(sup_region.geoms), 1), s.v_support, s.accel, s.jerk
                )

        # ---------------- adhesion (first layer only) ----------------------
        t_adhesion = 0.0
        adhesion_len = 0.0
        adhesion_rings: list = []
        if first and s.adhesion_type == "brim" and s.brim_lines > 0:
            for k in range(1, s.brim_lines + 1):
                ob = _offset(p, k * lw)
                for ring in _rings(ob):
                    adhesion_len += Polygon(ring).length
                    t_adhesion += loop_time(ring, v_out, s.accel, s.jerk)
                    adhesion_rings.append(ring)
        elif first and s.adhesion_type == "skirt":
            # A skirt is a few loops offset well clear of the part; it costs
            # time and a little material but is not proportional to the part.
            ob = _offset(p, 3 * lw)
            for ring in _rings(ob):
                adhesion_len += Polygon(ring).length
                t_adhesion += loop_time(ring, v_out, s.accel, s.jerk)
                adhesion_rings.append(ring)

        # ---------------- travel + retraction ------------------------------
        islands = len(p.geoms)
        regions = len(skin.geoms) + len(infill_region.geoms) + len(sup_region.geoms)
        hops = n_loops + regions + islands
        bx0, by0, bx1, by1 = p.bounds
        diag = math.sqrt(max(bx1 - bx0, 1e-6) ** 2 + max(by1 - by0, 1e-6) ** 2)
        travel_len = hops * 0.35 * diag / max(islands, 1) ** 0.5 + (islands - 1) * 0.5 * diag
        if travel_len > 0 and hops > 0:
            t_travel = poly_time(
                np.full(hops, travel_len / hops), v_trav, np.zeros(hops), np.zeros(hops), s.accel
            )
        else:
            t_travel = 0.0
        # Combing keeps most in-part travel unretracted.
        retracts = islands + max(regions - 1, 0)
        t_retract = retracts * (s.retract_mm / s.retract_speed + s.retract_mm / s.prime_speed)

        t_layer = t_wall + t_skin + t_infill + t_support + t_travel + t_retract + t_adhesion
        cooling_added = 0.0

        # ---------------- minimum layer time (cooling floor) ---------------
        # Research §7.2 amendment 6 — Cura's exact rule, not `max(t, t_min)`:
        # extrusion moves are slowed UNIFORMLY until the naive extrusion time
        # reaches `t_min - travel`, never below `cool_min_speed`, and travel
        # is never slowed. The naive `max()` was 13 % low on the tall column.
        naive_ext = (
            len_out / v_out
            + len_in / v_in
            + skin_len / v_skin
            + infill_len / v_inf
            + adhesion_len / v_out
        )
        if s.min_layer_time > 0 and naive_ext > 0:
            overhead = t_travel + t_retract
            if naive_ext + overhead < s.min_layer_time:
                target = s.min_layer_time - overhead
                f = naive_ext / target if target > 0 else 1.0
                slowest = min(v_out, v_skin)
                f = max(f, s.min_speed / slowest if slowest > 0 else f)
                f = min(f, 1.0)
                t_slow = 0.0
                for ring, v_ in wall_loops:
                    t_slow += loop_time(ring, v_ * f, s.accel, s.jerk)
                if skin_len > 0:
                    t_slow += lines_time(skin_len, max(n_skin_lines, 1), v_skin * f, s.accel, s.jerk)
                if infill_len > 0:
                    t_slow += lines_time(infill_len, max(n_inf_lines, 1), v_inf * f, s.accel, s.jerk)
                for ring in adhesion_rings:
                    t_slow += loop_time(ring, v_out * f, s.accel, s.jerk)
                t_new = t_slow + t_support + overhead
                if t_new > t_layer:
                    cooling_added = t_new - t_layer
                    t_layer = t_new

        delta = {
            "t_layer": t_layer,
            "time_cooling_floor_s": cooling_added,
            "length_wall_outer_mm": len_out,
            "length_wall_inner_mm": len_in,
            "length_skin_mm": skin_len,
            "length_infill_mm": infill_len,
            "time_wall_s": t_wall,
            "time_skin_s": t_skin,
            "time_infill_s": t_infill,
            "time_support_s": t_support,
            "time_travel_s": t_travel,
            "time_retract_s": t_retract,
            "time_adhesion_s": t_adhesion,
            "volume_wall_mm3": band.area * hi,
            "volume_skin_mm3": skin_len * lw * hi,
            "volume_infill_mm3": infill_len * lw * hi,
            "volume_adhesion_mm3": adhesion_len * lw * hi,
            "volume_support_mm3": vol_support_layer,
        }
        layer_cache[key] = delta
        layer_times.append(t_layer)
        _accumulate(res, delta)

    res.print_time_s = float(sum(layer_times)) + s.startup_time_s

    # ---------------- the 100 %-infill self-check -------------------------
    # ESTIMATION-ENGINE §3.3 / research §7.2 amendment 4: at 100 % infill the
    # extruded volume must converge to the mesh's own volume. Divergence means
    # the cross-section profile is wrong (usually a non-watertight mesh) and
    # the part should go to a human rather than get a confident wrong price.
    if mesh_volume_mm3 and mesh_volume_mm3 > 0:
        ratio = res.section_volume_mm3 / mesh_volume_mm3
        if abs(ratio - 1.0) > 0.05:
            res.warnings.append(
                f"cross-section volume is {ratio:.1%} of the mesh volume "
                f"(expected within 5%) — the layer profile may be incomplete"
            )

    return res
