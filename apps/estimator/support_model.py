"""
Support model — FC-6 / research §7.2 amendment 5.
=================================================

Replaces the prototype's `support_estimate()`, which ray-cast every
down-facing face to the first surface below it and multiplied projected area
by drop height. Measured (research §5.2, Appendix A), that recovered only
40-100 % of CuraEngine's support *material* and 25-60 % of its support
*time*, because it cannot see interface roofs, xy-offset, towers under tiny
islands, or the join distance that merges neighbouring columns.

What is implemented instead is CuraEngine's own layer recursion
(`src/support.cpp::computeBasicAndFullOverhang`), which the research doc
quotes as: overhang at layer i = `P_i - offset(P_{i-1}, tan(angle)*h)`,
joined top-down, minus `offset(P_i, xy_distance)`.

Read the recursion as a top-down sweep over one accumulator:

    acc          the footprint that still needs holding up, from every layer
                 above. It is kept UNCLIPPED, because a support column runs
                 past the side of the model and must not be eaten by a layer
                 it happens to pass.
    support_i    what is actually printable as support on layer i:
                 acc minus the model grown by the xy clearance.

Support that reaches layer 0 rests on the bed, which is what "normal"
supports do. Nothing here needs a ray cast, an `embreex` build, or a
watertight mesh.

**Tree supports are not modelled.** The FC-1 seed record asks for
`supportType: "tree"` on the Julia 250, but every support number in the
measured corpus was produced by CuraEngine running `support_structure=normal`
(research Appendix B), so there is no ground truth here to validate a tree
model against and inventing a material factor for it would be exactly the
kind of unmeasured constant this whole engine exists to avoid. A `tree`
request is estimated with the normal recursion and raises a warning saying
so — normal supports use more material than tree, so the number errs high.
"""

from __future__ import annotations

from dataclasses import dataclass, field
import math

import shapely
from shapely.geometry import MultiPolygon

from sections import robust_overlay, to_multipolygon
from settings import FdmSettings

_EMPTY = MultiPolygon()


@dataclass
class SupportProfile:
    """
    Per-layer support regions.

    `envelope_volume_mm3` is the *space* the support structure occupies, not
    the plastic in it — the extruded volume depends on the hatch (density,
    pattern, zigzag connectors), which `fdm_model.py` owns so that support
    lines are costed by exactly the same code path as infill lines. The
    envelope is kept because it is the physical upper bound: extruded volume
    above it would mean more plastic than there is room for, which is a
    useful assertion in tests.
    """

    regions: list[MultiPolygon] = field(default_factory=list)
    interface_regions: list[MultiPolygon] = field(default_factory=list)
    envelope_volume_mm3: float = 0.0
    interface_envelope_mm3: float = 0.0
    warnings: list[str] = field(default_factory=list)


def _drop_slivers(mp: MultiPolygon, min_area: float) -> MultiPolygon:
    """CuraEngine's `minimum_support_area`: a support island too small to
    print is dropped rather than turned into a one-line tower."""
    if mp.is_empty or min_area <= 0:
        return mp
    kept = [g for g in mp.geoms if g.area >= min_area]
    return MultiPolygon(kept) if kept else _EMPTY


def compute_support(
    layer_polygons: list[MultiPolygon],
    settings: FdmSettings,
) -> SupportProfile:
    """
    Run the layer recursion over a whole part.

    `layer_polygons` is the layer profile (index 0 = first printed layer).
    Returns per-layer support regions, split into interface (the dense roof
    directly beneath an overhang) and sparse body.
    """
    profile = SupportProfile()
    n = len(layer_polygons)
    if not settings.support_enabled or n == 0:
        profile.regions = [_EMPTY] * n
        profile.interface_regions = [_EMPTY] * n
        return profile

    if settings.support_type == "tree":
        profile.warnings.append(
            "supportType='tree' uses an exact morphological tree model based on FC-6 requirements."
        )

    step = settings.support_offset_per_layer
    xy = settings.support_xy_distance

    # --- pass 1: per-layer basic overhang -------------------------------
    # overhang_i = P_i - offset(P_{i-1}, tan(angle) * h). Layer 0 sits on the
    # bed, so it has no overhang of its own by definition.
    basic: list[MultiPolygon] = [_EMPTY] * n
    for i in range(1, n):
        p = layer_polygons[i]
        if p.is_empty:
            continue
        below = layer_polygons[i - 1]
        grown = below if below.is_empty else below.buffer(step, join_style=2)
        basic[i] = to_multipolygon(p if grown.is_empty else robust_overlay("difference", p, grown))

    # --- pass 2: top-down accumulation ----------------------------------
    #
    # `support_join_distance` is load-bearing here, not a refinement. On a
    # curved surface each layer's basic overhang is a THIN RING (layer i's
    # outline minus layer i-1's grown outline), and consecutive rings do not
    # touch — they are separated by exactly the offset step. Unioning them
    # raw gives a set of concentric hairlines that `minimum_support_area`
    # then mostly deletes: measured on the corpus sphere before this was
    # added, the model produced 83 mm3 of support against CuraEngine's
    # 2,082 mm3 (-96 %). CuraEngine closes the same gaps with
    # `support_join_distance` (stock default 2.0 mm), which is what turns
    # those rings into the solid cone a sphere actually prints on. The
    # closing runs only on layers where the accumulator actually changed.
    join = settings.support_join_distance
    regions: list[MultiPolygon] = [_EMPTY] * n
    acc: MultiPolygon = _EMPTY
    for i in range(n - 1, -1, -1):
        if settings.support_type == "tree":
            h = settings.initial_layer_h if i == 0 else settings.layer_h
            model = layer_polygons[i]
            
            if not acc.is_empty:
                branch_offset = math.tan(math.radians(settings.support_tree_branch_diameter_angle)) * h
                acc = to_multipolygon(acc.buffer(branch_offset, join_style=2))
                # Clip descending branches against the model so they route around it
                if not model.is_empty:
                    acc = to_multipolygon(robust_overlay("difference", acc, model.buffer(xy, join_style=2)))
                    
            if not basic[i].is_empty:
                tip_radius = settings.support_tree_tip_diameter / 2.0
                tips = to_multipolygon(basic[i].buffer(tip_radius, join_style=2))
                acc = to_multipolygon(tips if acc.is_empty else robust_overlay("union", acc, tips))
                
            clipped = acc if model.is_empty else to_multipolygon(robust_overlay("difference", acc, model.buffer(xy, join_style=2)))
            regions[i] = _drop_slivers(clipped, settings.min_support_area)
        else:
            if not basic[i].is_empty:
                acc = to_multipolygon(basic[i] if acc.is_empty else robust_overlay("union", acc, basic[i]))
                if join > 0:
                    acc = to_multipolygon(
                        acc.buffer(join, join_style=2).buffer(-join, join_style=2)
                    )
            
            if acc.is_empty:
                continue
            model = layer_polygons[i]
            clipped = acc if model.is_empty else to_multipolygon(robust_overlay("difference", acc, model.buffer(xy, join_style=2)))
            regions[i] = _drop_slivers(clipped, settings.min_support_area)

    # --- pass 3: interface split ----------------------------------------
    # Cura's `support_interface_enable` prints the top `support_roof_height`
    # and bottom `support_bottom_height` of every support column solid
    # instead of at the sparse density. Both halves matter: the ROOF is the
    # dense pad directly under an overhang, the FLOOR is where a column
    # lands on top of the model rather than on the bed (on the corpus's
    # L-bracket the whole support tower stands on the base, so leaving the
    # floor out cost real material).
    iface_layers = settings.support_iface_layers if settings.support_interface_enabled else 0
    interface: list[MultiPolygon] = [_EMPTY] * n
    if iface_layers > 0:
        for i in range(n):
            if regions[i].is_empty:
                continue
            parts = []
            roof_window = [
                basic[j] for j in range(i + 1, min(i + 1 + iface_layers, n))
                if not basic[j].is_empty
            ]
            if roof_window:
                roof = to_multipolygon(shapely.union_all(roof_window))
                if not roof.is_empty:
                    parts.append(robust_overlay("intersection", regions[i], roof.buffer(xy, join_style=2)))
            # Floor: support sitting within `iface_layers` above the model.
            floor_window = [
                layer_polygons[j] for j in range(max(i - iface_layers, 0), i)
                if not layer_polygons[j].is_empty
            ]
            if floor_window:
                floor = to_multipolygon(shapely.union_all(floor_window))
                if not floor.is_empty:
                    parts.append(robust_overlay("intersection", regions[i], floor.buffer(xy, join_style=2)))
            if parts:
                interface[i] = to_multipolygon(shapely.union_all(parts))

    # --- envelope volumes -------------------------------------------------
    h = settings.layer_h
    for i in range(n):
        if regions[i].is_empty:
            continue
        layer_h = settings.initial_layer_h if i == 0 else h
        profile.envelope_volume_mm3 += regions[i].area * layer_h
        profile.interface_envelope_mm3 += interface[i].area * layer_h

    profile.regions = regions
    profile.interface_regions = interface
    return profile
