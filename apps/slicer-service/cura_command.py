"""
CuraEngine CLI Final Command Generator
=======================================
Generates deterministic, verified CuraEngine CLI commands for single-extruder (Base),
IDEX (Independent Dual), and Dual (Shared Gantry) 3D printer architectures.
Integrates:
- Machine Definition Resolution (Task 1)
- Extruder Setup & Super Config Mapping (Task 2)
- Nozzle Variant Auto-Selection & FDM Mechanics (Task 4 Part 1)
- Fracktal Material & Quality Config Resolution (Task 3)
- High-Precision Infill Line Distance Calculation (H1 Bug Fix)
- Strict Global vs Extruder CLI Scoping Order (Skill Rules)
"""

import logging
import os
import shlex
from dataclasses import dataclass, field
from typing import Optional, Dict, Any, List

from extruders import (
    ExtruderType,
    ResolvedExtruderSetup,
    resolve_extruder_setup,
    normalize_printer_model,
    MODEL_REGISTRY,
)
from nozzle_selector import (
    select_nozzle,
    layer_height_for_quality,
    QUALITY_TO_LAYER_HEIGHT,
)
from material_quality import (
    ResolvedMaterialQuality,
    resolve_fracktal_material_quality,
    is_literal_setting_value,
    normalize_literal_setting_value,
    is_setting_per_extruder,
)
from def_json_resolver import generate_flattened_file
from machine_classes import load_machine_class, MachineClassSettings

logger = logging.getLogger("uvicorn")

# Mirrors fdmprinter.def.json's own infill_line_distance formula:
#   (infill_line_width * 100) / infill_sparse_density * PATTERN_MULTIPLIER
# Values per Cura's own definition (search infill_line_distance's "value").
# Moved here from slicer.py (2026-08-24) — it was defined there but never
# referenced by anything, since the actual distance calculation has always
# lived in this module. calculate_infill_line_distance() below now branches
# on it.
_INFILL_PATTERN_MULTIPLIER = {
    "grid": 2,
    "triangles": 3,
    "trihexagon": 3,
    "cubic": 3,
    "cubicsubdiv": 3,
    "tetrahedral": 2,
    "quarter_cubic": 2,
    "cross": 1,
    "cross_3d": 1,
    "lightning": 1.6,
    # fdmprinter's formula ends in `... else 1`, so every pattern not named
    # above (lines, zigzag, concentric, gyroid) has multiplier 1. These were
    # missing and fell back to grid's 2, which made FC-1's auto-selected
    # zigzag (>80 % infill) print at HALF the requested density: 100 % infill
    # came out ~50 % (found by the 2026-09-21 real-binary check -- the
    # measured 100 % slice was only 1 % longer than the 50 % one).
    "lines": 1,
    "zigzag": 1,
    "concentric": 1,
    "gyroid": 1,
}
_DEFAULT_INFILL_PATTERN = "grid"

# Every Cura setting the FC-1 machine-class record (+ the pre-existing
# layer_height/roofing_layer_count/support_z_seam handling) already emits
# explicitly, at a deliberately chosen scope. The restored vendored-quality-
# profile overrides (PR #228 review, bug #2 -- see the "4.7." comment in
# build_cura_command) skip any key in this set so a literal .inst.cfg
# override can never silently collide with or second-guess a value this
# rewrite already sets on purpose.
#
# DRIFT WARNING: this is a hand-maintained list, not derived from the code
# that actually emits these keys -- if you add or rename a key in
# build_cura_command's `global_pairs`/`class_pairs` lists (the scope split is
# done by partition_by_scope) or its roofing_layer_count/
# support_z_seam_away_from_model/min_wall_line_width handling, update this
# set to match, or a future vendored-material literal override with the same
# key could silently go unfiltered.
_MACHINE_CLASS_GOVERNED_KEYS = frozenset({
    "layer_height", "layer_height_0", "material_bed_temperature",
    "roofing_layer_count",
    "line_width", "wall_line_width", "wall_line_width_0", "wall_line_width_x",
    "skin_line_width", "infill_line_width",
    "wall_line_count", "top_layers", "bottom_layers",
    "speed_wall_0", "speed_wall", "speed_wall_x", "speed_topbottom",
    "speed_infill", "speed_layer_0",
    "machine_acceleration", "machine_max_acceleration_x", "machine_max_acceleration_y",
    "machine_max_jerk_xy", "adhesion_type",
    "infill_sparse_density", "infill_pattern", "infill_line_distance",
    "support_enable", "support_structure", "support_angle", "support_interface_enable",
    "machine_nozzle_size", "material_print_temperature",
    "speed_travel", "speed_travel_layer_0",
    "cool_min_layer_time", "cool_min_speed",
    "brim_line_count", "skirt_brim_extruder_nr", "retraction_amount", "retraction_speed",
    "retraction_combing_max_distance",
    "speed_support", "speed_support_interface", "support_infill_rate",
    "support_z_seam_away_from_model",
    # Derived children (real-binary check, 2026-09-21): the engine reads
    # these, not their parents, and each keeps its stock default_value
    # headless because its "value" formula never evaluates.
    "initial_bottom_layers",
    "retraction_retract_speed", "retraction_prime_speed",
    "speed_print_layer_0", "skirt_brim_speed",
    "speed_roofing", "speed_wall_0_roofing", "speed_wall_x_roofing",
    "speed_support_infill", "speed_support_roof", "speed_support_bottom",
    "roofing_line_width", "skirt_brim_line_width",
    "support_line_width", "support_interface_line_width",
    "support_roof_line_width", "support_bottom_line_width",
    "min_wall_line_width", "support_roof_enable", "support_bottom_enable",
})

# The vendored profile's own cascade ratios (fdmprinter/base_fracktal_printer
# `value` formulas) for the child settings this module now emits explicitly:
#   retraction_prime_speed  = retraction_speed * 0.75
#   speed_support_bottom    = speed_support * 0.9
#   min_wall_line_width     = 0.8 * machine_nozzle_size
_RETRACTION_PRIME_SPEED_RATIO = 0.75
_SUPPORT_BOTTOM_SPEED_RATIO = 0.9
_MIN_WALL_LINE_WIDTH_RATIO = 0.8


# Settings the engine reads ONLY from the scene (global) scope. Verified on
# the real binary (2026-09-21 probe, fc1-real-binary-check.csv): setting one
# of these globally changes the slice; setting it in extruder scope does not.
# Everything else is read through the extruder train (which the flattened
# extruder definition pre-populates with stock defaults, shadowing a global
# value), so it must be emitted per extruder.
#
# layer_height is NOT here although that probe put it here: it only sliced
# unsupported parts. Support generation reads layer_height through the
# extruder train, where it stays fdmprinter's 0.1 mm unless emitted there
# too -- supported parts came out +14% time median vs Fracktory until it was
# (parity run, 2026-09-28). It's settable_per_extruder=false, so
# partition_by_scope now emits it in both scopes.
_GLOBAL_SCOPE_ONLY_KEYS = frozenset({
    "layer_height_0", "material_bed_temperature",
    "machine_acceleration", "machine_max_acceleration_x",
    "machine_max_acceleration_y", "machine_max_jerk_xy",
})


def partition_by_scope(pairs):
    """Splits (key, value) pairs into (global_pairs, per_extruder_pairs).

    See the CRITICAL SCOPING RULE comment in build_cura_command for the
    evidence. A key that is settable_per_extruder=false (but not proven
    scene-only) is emitted in BOTH scopes: cheap, and covers whichever read
    path the engine uses for it (adhesion_type works in both, support_enable
    only in the extruder scope)."""
    g, e = [], []
    for k, v in pairs:
        if k in _GLOBAL_SCOPE_ONLY_KEYS:
            g.append((k, v))
        elif is_setting_per_extruder(k) is False:
            g.append((k, v))
            e.append((k, v))
        else:
            e.append((k, v))
    return g, e


# Flow children the engine reads directly (each keeps its stock 100 headless;
# their "= material_flow" formulas never evaluate).
_FLOW_KEYS = (
    "material_flow", "wall_material_flow", "wall_0_material_flow", "wall_x_material_flow",
    "wall_0_material_flow_roofing", "wall_x_material_flow_roofing", "skin_material_flow",
    "roofing_material_flow", "infill_material_flow", "skirt_brim_material_flow",
    "support_material_flow", "prime_tower_flow",
)
_FIRST_LAYER_FLOW_KEYS = ("material_flow_layer_0", "wall_x_material_flow_layer_0", "wall_0_material_flow_layer_0")
_SUPPORT_INTERFACE_FLOW_KEYS = (
    "support_interface_material_flow", "support_roof_material_flow", "support_bottom_material_flow",
)

# The record extension's keys are record-governed too (see the DRIFT WARNING
# on _MACHINE_CLASS_GOVERNED_KEYS): a vendored quality literal must not
# override them.
_MACHINE_CLASS_GOVERNED_KEYS = _MACHINE_CLASS_GOVERNED_KEYS | frozenset(
    _FLOW_KEYS + _FIRST_LAYER_FLOW_KEYS + _SUPPORT_INTERFACE_FLOW_KEYS + (
        "skin_material_flow_layer_0",
        "retraction_combing", "retraction_hop_enabled", "retraction_hop",
        "retraction_hop_only_when_collides", "retraction_extra_prime_amount", "z_seam_type",
        "bridge_settings_enabled", "bridge_wall_speed", "bridge_skin_speed", "bridge_skin_speed_2",
        "bridge_skin_speed_3", "bridge_wall_material_flow", "bridge_skin_material_flow",
        "bridge_wall_min_length", "bridge_sparse_infill_max_density",
        "skin_preshrink", "top_skin_preshrink", "bottom_skin_preshrink",
        "expand_skins_expand_distance", "top_skin_expand_distance", "bottom_skin_expand_distance",
        "min_skin_width_for_expansion", "infill_overlap", "infill_overlap_mm", "infill_wipe_dist",
        "support_line_distance", "support_initial_layer_line_distance",
        "support_tree_angle", "support_tree_angle_slow", "support_tree_branch_diameter",
        "support_tree_branch_diameter_angle", "support_tree_max_diameter", "support_tree_tip_diameter",
        "support_tree_top_rate", "support_tree_branch_reach_limit", "support_tree_rest_preference",
        "support_interface_height", "support_roof_height", "support_bottom_height",
        "support_interface_density", "support_roof_density", "support_bottom_density",
        "support_interface_pattern", "support_roof_pattern", "support_bottom_pattern",
        "support_roof_line_distance", "support_bottom_line_distance",
        "support_interface_wall_count", "support_roof_wall_count", "support_bottom_wall_count",
        "support_interface_offset", "support_roof_offset", "support_bottom_offset",
        "minimum_interface_area", "minimum_roof_area", "minimum_bottom_area",
        "support_z_distance", "support_top_distance", "support_bottom_distance", "support_xy_distance",
        "support_bottom_stair_step_height", "minimum_support_area", "support_brim_line_count",
        "support_brim_width", "support_use_towers", "support_skip_some_zags", "support_skip_zag_per_mm",
        "support_zag_skip_count", "support_fan_enable", "support_z_seam_min_distance",
        "support_infill_sparse_thickness", "gradual_support_infill_step_height",
    )
)


def _record_extension_pairs(mc, print_speed) -> List[tuple]:
    """(key, value) pairs for the record's flow/travel/bridge/skin groups.
    Only fields the record sets are emitted, so a record without them keeps
    the previous behaviour. Values come from the Fracktory resolve (see the
    seed JSON's _comment); bridge speeds scale like every other print speed."""
    pairs: List[tuple] = []
    f = mc.flow
    if f.material_flow_percent is not None:
        pairs += [(k, f.material_flow_percent) for k in _FLOW_KEYS]
    if f.first_layer_flow_percent is not None:
        pairs += [(k, f.first_layer_flow_percent) for k in _FIRST_LAYER_FLOW_KEYS]
    if f.skin_first_layer_flow_percent is not None:
        pairs.append(("skin_material_flow_layer_0", f.skin_first_layer_flow_percent))
    if f.support_interface_flow_percent is not None:
        pairs += [(k, f.support_interface_flow_percent) for k in _SUPPORT_INTERFACE_FLOW_KEYS]

    t = mc.travel
    if t.combing is not None:
        pairs.append(("retraction_combing", t.combing))
    if t.hop_mm is not None:
        pairs += [("retraction_hop_enabled", "true"), ("retraction_hop", t.hop_mm),
                  ("retraction_hop_only_when_collides", "true" if t.hop_only_when_collides else "false")]
    if t.extra_prime_mm is not None:
        pairs.append(("retraction_extra_prime_amount", t.extra_prime_mm))
    if t.z_seam_type is not None:
        pairs.append(("z_seam_type", t.z_seam_type))
    if t.combing_max_distance_mm is not None:
        pairs.append(("retraction_combing_max_distance", t.combing_max_distance_mm))

    b = mc.bridge
    if b.enabled:
        pairs.append(("bridge_settings_enabled", "true"))
        for key, val, is_speed in (
            ("bridge_wall_speed", b.wall_speed_mm_s, True),
            ("bridge_skin_speed", b.skin_speed_mm_s, True),
            ("bridge_skin_speed_2", b.skin_speed_2_mm_s, True),
            ("bridge_skin_speed_3", b.skin_speed_3_mm_s, True),
            ("bridge_wall_material_flow", b.wall_flow_percent, False),
            ("bridge_skin_material_flow", b.skin_flow_percent, False),
            ("bridge_wall_min_length", b.wall_min_length_mm, False),
            ("bridge_sparse_infill_max_density", b.sparse_infill_max_density_percent, False),
        ):
            if val is not None:
                pairs.append((key, print_speed(val) if is_speed else val))

    s = mc.skin
    if s.preshrink_mm is not None:
        pairs += [(k, s.preshrink_mm) for k in ("skin_preshrink", "top_skin_preshrink", "bottom_skin_preshrink")]
    if s.expand_mm is not None:
        pairs += [(k, s.expand_mm) for k in (
            "expand_skins_expand_distance", "top_skin_expand_distance", "bottom_skin_expand_distance")]
    if s.min_width_for_expansion_mm is not None:
        pairs.append(("min_skin_width_for_expansion", s.min_width_for_expansion_mm))
    if s.infill_overlap_percent is not None:
        pairs += [("infill_overlap", s.infill_overlap_percent),
                  ("infill_overlap_mm", round(s.infill_overlap_percent / 100.0 * mc.line_width_mm, 4))]
    if s.infill_wipe_distance_mm is not None:
        pairs.append(("infill_wipe_dist", s.infill_wipe_distance_mm))
    return pairs


def _material_flow_cascade(material_overrides: dict, mc) -> List[tuple]:
    """A material that sets its own flow (TPU 85A/95A: material_flow 105 in
    the XML) only sets the PARENT key; the engine reads the per-feature
    children, which the record pins at PLA's 95 %. Fracktory's formulas
    cascade it: every child = material_flow, and interface/bridge flows keep
    their ratio to it. Measured 2026-09-29: TPU material was 11-15 % low vs
    Fracktory until this. Emitted after the material overrides, before any
    explicit caller override (which still wins)."""
    def _num(key):
        try:
            return float(str(material_overrides[key]).strip().strip('"'))
        except (KeyError, ValueError):
            return None

    pairs: List[tuple] = []
    f = mc.flow
    flow = _num("material_flow")
    if flow is not None:
        base = f.material_flow_percent or 100.0
        ratio = flow / base
        pairs += [(k, flow) for k in _FLOW_KEYS if k != "material_flow"]
        if f.support_interface_flow_percent is not None:
            pairs += [(k, round(f.support_interface_flow_percent * ratio, 4)) for k in _SUPPORT_INTERFACE_FLOW_KEYS]
        b = mc.bridge
        if b.enabled:
            for key, val in (("bridge_wall_material_flow", b.wall_flow_percent),
                             ("bridge_skin_material_flow", b.skin_flow_percent)):
                if val is not None:
                    pairs.append((key, round(val * ratio, 4)))
    flow0 = _num("material_flow_layer_0")
    if flow0 is not None:
        base0 = f.first_layer_flow_percent or 100.0
        pairs += [(k, flow0) for k in _FIRST_LAYER_FLOW_KEYS if k != "material_flow_layer_0"]
        if f.skin_first_layer_flow_percent is not None:
            pairs.append(("skin_material_flow_layer_0", round(f.skin_first_layer_flow_percent * flow0 / base0, 4)))
    return pairs


# Support interface patterns and their fdmprinter line-distance multipliers.
_SUPPORT_INTERFACE_PATTERN_MULTIPLIER = {"grid": 2, "triangles": 3}


def _support_detail_pairs(sd, lw: float) -> List[tuple]:
    """Interface/roof/bottom, clearances, support brim/towers/zags. Each
    child is emitted because its "= parent" formula never evaluates headless.
    Only fields the record sets are emitted."""
    pairs: List[tuple] = []

    def add(keys, val):
        if val is not None:
            v = ("true" if val else "false") if isinstance(val, bool) else val
            pairs.extend((k, v) for k in keys)

    add(("support_interface_height", "support_roof_height", "support_bottom_height"), sd.interface_height_mm)
    add(("support_interface_density", "support_roof_density", "support_bottom_density"), sd.interface_density_percent)
    add(("support_interface_pattern", "support_roof_pattern", "support_bottom_pattern"), sd.interface_pattern)
    if sd.interface_density_percent:
        mult = _SUPPORT_INTERFACE_PATTERN_MULTIPLIER.get(sd.interface_pattern or "", 1)
        dist = round(lw * 100.0 / sd.interface_density_percent * mult, 4)
        add(("support_roof_line_distance", "support_bottom_line_distance"), dist)
    add(("support_interface_wall_count", "support_roof_wall_count", "support_bottom_wall_count"), sd.interface_wall_count)
    add(("support_interface_offset", "support_roof_offset", "support_bottom_offset"), sd.interface_offset_mm)
    add(("minimum_interface_area", "minimum_roof_area", "minimum_bottom_area"), sd.minimum_interface_area_mm2)
    add(("support_z_distance", "support_top_distance", "support_bottom_distance"), sd.z_distance_mm)
    add(("support_xy_distance",), sd.xy_distance_mm)
    add(("support_bottom_stair_step_height",), sd.bottom_stair_step_height_mm)
    add(("minimum_support_area",), sd.minimum_support_area_mm2)
    add(("support_brim_line_count",), sd.brim_line_count)
    add(("support_brim_width",), sd.brim_width_mm)
    add(("support_use_towers",), sd.use_towers)
    add(("support_skip_some_zags",), sd.skip_some_zags)
    add(("support_skip_zag_per_mm",), sd.skip_zag_per_mm)
    add(("support_zag_skip_count",), sd.zag_skip_count)
    add(("support_fan_enable",), sd.fan_enable)
    add(("support_z_seam_min_distance",), sd.z_seam_min_distance_mm)
    add(("support_infill_sparse_thickness",), sd.infill_layer_thickness_mm)
    add(("gradual_support_infill_step_height",), sd.gradual_infill_step_height_mm)
    return pairs


def calculate_infill_line_distance(
    infill_percent: float,
    nozzle_size_mm: float,
    infill_pattern: str = _DEFAULT_INFILL_PATTERN,
) -> float:
    """
    Computes exact infill_line_distance for CuraEngine.
    Formula: round((nozzle_size * 100) / infill_percent * PATTERN_MULTIPLIER, 3).

    `infill_pattern` selects the multiplier from _INFILL_PATTERN_MULTIPLIER
    above; an unset or unrecognized pattern falls back to the grid
    multiplier (2). This function's own default parameter ("grid") is
    independent of SlicerJobConfig.infill_pattern's default (None, as of
    FC-1 2026-09-19) — build_cura_command always resolves a concrete
    pattern string (caller override, else the machine-class record) before
    calling this, so this default only matters for direct/test callers.
    """
    if infill_percent <= 0:
        return 0.0
    multiplier = _INFILL_PATTERN_MULTIPLIER.get(
        infill_pattern, _INFILL_PATTERN_MULTIPLIER[_DEFAULT_INFILL_PATTERN]
    )
    return round((nozzle_size_mm * 100.0) / infill_percent * multiplier, 3)


# The binary every slice runs (the Docker image sets it; it is not on PATH).
CURA_ENGINE_BIN = os.environ.get("CURA_ENGINE_BIN", "/app/bin/CuraEngine")


@dataclass
class SlicerJobConfig:
    """Input configuration for a single slicing job."""

    stl_path: str
    gcode_path: str
    printer_id: str
    material_key: str = "fracktal_pla_175"
    quality_tier: str = "normal"
    layer_height_mm: Optional[float] = None
    initial_layer_height_mm: Optional[float] = None
    nozzle_size_mm: Optional[float] = None
    infill_percent: float = 20.0
    # None = "no explicit caller request" -> resolved from the machine-class
    # record (FC-1, 2026-09-19): the Julia 250 seed's own infillPattern,
    # or "zigzag" above its infillZigzagAboveDensityPercent threshold,
    # mirroring the vendored profile's own (never-evaluated) formula
    # `'zigzag' if density>80 else 'triangles'`. Passing an explicit string
    # here still always wins -- see build_cura_command's effective-pattern
    # resolution.
    infill_pattern: Optional[str] = None
    support_enabled: bool = False
    support_angle: Optional[float] = None
    # No longer applied (FC-1, 2026-09-19) -- see the removed "Speed
    # Override" block in build_cura_command for why: speed_print never
    # cascaded to per-feature speeds anyway, since the formulas that would
    # translate it (speed_wall = speed_print * ratio, etc.) never evaluate
    # headless. The machine-class record's explicit per-feature speeds
    # replace it. Field kept (rather than removed) only so existing callers
    # that still pass `speedPrint` from a request payload (slicer.py) don't
    # need an unrelated signature change in this same pass.
    speed_print: Optional[float] = None
    bed_temperature: Optional[float] = None
    print_temperature: Optional[float] = None
    material_overrides: dict[str, Any] = field(default_factory=dict)
    explicit_overrides: dict[str, Any] = field(default_factory=dict)
    cura_engine_bin: str = CURA_ENGINE_BIN


@dataclass
class GeneratedCuraCommand:
    """Structured representation of the generated CuraEngine CLI command."""

    args: List[str]
    command_line: str
    printer_model: str
    machine_definition_path: str
    extruder_setup: ResolvedExtruderSetup
    material_quality: ResolvedMaterialQuality
    resolved_nozzle_mm: float
    resolved_layer_height_mm: float
    resolved_initial_layer_height_mm: float
    infill_line_distance: float
    temp_files: List[str] = field(default_factory=list)


def build_cura_command(config: SlicerJobConfig) -> GeneratedCuraCommand:
    """
    Builds the complete, deterministic CLI command for CuraEngine adhering to strict
    scoping and flag ordering rules.
    """
    # 1. Validate Input Paths
    if not config.stl_path:
        raise ValueError("stl_path must be provided")
    if not config.gcode_path:
        raise ValueError("gcode_path must be provided")

    # 2. Resolve Extruder Setup & Nozzle
    #    With no explicit nozzle, the machine-class record's nozzle is used:
    #    the records are generated from Fracktory for the nozzle the machine
    #    actually runs (0.4 mm on every catalog machine, every tier). The
    #    nozzle matrix alone picked 0.25 mm for High/Ultra, which Volterra
    #    300 ALF and Twin Dragon 600 don't even have a variant for, and which
    #    Fracktory's own High/Ultra don't use by default.
    machine_class: MachineClassSettings = load_machine_class(
        printer_id=config.printer_id,
        quality_tier=config.quality_tier,
        material_class="default",
    )
    nozzle_from_record = config.nozzle_size_mm is None
    setup = resolve_extruder_setup(
        printer_id=config.printer_id,
        quality_tier=config.quality_tier,
        layer_height_mm=config.layer_height_mm,
        nozzle_size_mm=(machine_class.nozzle_diameter_mm if nozzle_from_record else config.nozzle_size_mm),
    )

    primary_extruder = setup.extruders[0]
    resolved_nozzle = primary_extruder.nozzle_size_mm

    # 3. Resolve Layer Heights
    nozzle_sel = select_nozzle(
        quality_tier=config.quality_tier,
        layer_height_mm=config.layer_height_mm,
    )
    resolved_layer_h = (
        round(float(config.layer_height_mm), 3)
        if config.layer_height_mm is not None
        else nozzle_sel.layer_height_mm
    )
    if config.initial_layer_height_mm is not None:
        resolved_initial_layer_h = round(float(config.initial_layer_height_mm), 3)
    elif nozzle_from_record:
        resolved_initial_layer_h = round(float(machine_class.initial_layer_height_mm), 3)
    else:
        resolved_initial_layer_h = nozzle_sel.initial_layer_height_mm

    # 4. Resolve Fracktal Material & Quality Profile
    #    (c.f. FC-1, 2026-09-19: mat_quality.global_settings/
    #    material_quality_settings -- the vendored .inst.cfg quality-tier
    #    files -- are no longer consulted for any of the machine-class
    #    record's ~15 fields (those are governed by _MACHINE_CLASS_GOVERNED_
    #    KEYS below, unconditionally). Any OTHER literal, non-formula value
    #    still present in this vendored tree -- e.g. fracktal_breakaway_175's
    #    brim_width/cool_fan_enabled, fracktal_bvoh_175's speed_print -- is
    #    still emitted; see the "Vendored Quality-Profile LITERAL Overrides"
    #    block near the end of this function (PR #228 review, bug #2: a
    #    first pass at this rewrite dropped those two materials' real
    #    overrides entirely by removing the whole loop instead of just the
    #    formula-valued/machine-class-duplicated parts of it). print/bed
    #    temperature is unrelated to either of the above -- it still comes
    #    from the material's own .fdm_material XML profile exactly as
    #    before FC-1.)
    mat_quality = resolve_fracktal_material_quality(
        material_key=config.material_key,
        quality_tier=config.quality_tier,
        nozzle_size_mm=resolved_nozzle,
    )

    # 4.5. Resolve the FC-1 Machine-Class Settings Record
    #      One explicit, generic record per (machine class, quality tier)
    #      drives every one of the ~15 formerly-formula-only settings below,
    #      replacing dependence on the vendored profile inheritance chain.
    #      `material_class="default"` is a deliberate simplification: no
    #      materialKey -> material_class categorization exists yet (same
    #      open gap as the "materialKey never reaches the live slice"
    #      backlog item), so every seed file's single "default" entry
    #      (today: PLA's numbers, speedMultiplier=1.0) is always used.
    #      (loaded in step 2, before nozzle resolution)
    material_mult = machine_class.material_class("default")
    speed_mult = material_mult.speed_multiplier

    # (the speed_print -> print-speed multiplier and _scaled_speed/_print_speed
    #  helpers are defined below, after the vendored quality-profile literals
    #  are collected in 4.7 -- one of those carries bvoh's speed_print.)

    # 4.6. Effective Line Width (regression fix, PR #228 review)
    #      lineWidthMm is only a real, checked value for the tier it was
    #      actually derived for (Normal, where the record's 0.42mm is
    #      round(0.4mm nozzle * 1.05, 2) -- the vendored profile's own
    #      line_width formula, see FDM-COSTING-RESEARCH.md's Decision
    #      block). On High/Ultra, julia_250's own high.json/ultra.json seed
    #      files disclose "lineWidthMm" in their placeholderFields list --
    #      it's copied verbatim from Normal, NOT re-derived for whichever
    #      nozzle those tiers actually resolve to (0.25mm, via
    #      nozzle_selector.py -- a completely separate resolution path this
    #      record doesn't drive, see the "Machine-Class Settings Record"
    #      comment below). Emitting the placeholder 0.42mm unconditionally
    #      against a real 0.25mm nozzle is a 168%-of-nozzle-diameter line
    #      width -- physically implausible, and it feeds directly into
    #      filament volume/mass/time. When lineWidthMm is a disclosed
    #      placeholder for this tier, fall back to the SAME formula that
    #      produced Normal's own real value (nozzle * 1.05, rounded to
    #      2dp) rather than either the placeholder or a bare 1:1 nozzle
    #      match -- 0.26mm for the 0.25mm nozzle, not 0.25mm.
    #      The record's line width is also only valid for the record's own
    #      nozzle: an explicitly requested different nozzle gets the formula.
    line_width_is_placeholder = (
        "lineWidthMm" in machine_class.placeholder_fields
        or abs(resolved_nozzle - machine_class.nozzle_diameter_mm) > 1e-6
    )
    effective_line_width_mm = (
        round(resolved_nozzle * 1.05, 2)
        if line_width_is_placeholder
        else machine_class.line_width_mm
    )
    if line_width_is_placeholder:
        logger.info(
            "machine_class %s/%s: lineWidthMm=%.3f is a disclosed placeholder "
            "-- using nozzle*1.05=%.3f (nozzle diameter %.3f) instead",
            machine_class.machine_class, machine_class.quality_tier,
            machine_class.line_width_mm, effective_line_width_mm, resolved_nozzle,
        )

    # 4.7. Vendored Quality-Profile LITERAL Overrides (bug #2, PR #228 review
    #      -- and the follow-up review that found this loop was scoped
    #      wrong for a dual-extruder machine)
    #      FC-1 stopped consulting this vendored .inst.cfg tree for the ~15
    #      machine-class fields (near-empty for most materials, only ever
    #      carried layer_height). But two real, DB-seeded materials --
    #      fracktal_breakaway_175 (brim_width=4, cool_fan_enabled=False)
    #      and fracktal_bvoh_175 (speed_print=30) -- carry genuinely
    #      LITERAL (non-formula) overrides across every quality tier that
    #      WERE reaching CuraEngine on main; a first pass at restoring them
    #      emitted them as a single bare "-s" block positioned (like the
    #      original, pre-FC-1 code) AFTER the per-extruder loop. That's
    #      invisible on a single-extruder machine, but brim_width and
    #      cool_fan_enabled are BOTH settable_per_extruder=true in the real
    #      vendored fdmprinter.def.json -- confirmed live on a dual-
    #      extruder machine (Twin Dragon 600) that a bare post-loop "-s"
    #      only lands in the LAST extruder's scope, never reaching
    #      extruder 0. Breakaway is the canonical dual-extruder use case
    #      (a support material on one nozzle, a build material on the
    #      other) -- exactly where cool_fan_enabled's load-bearing-ness
    #      matters most, so this had to be fixed, not just noted.
    #
    #      Fix: split the filtered, literal-only overrides by their OWN
    #      real settable_per_extruder value (via is_setting_per_extruder,
    #      the same fdmprinter.def.json lookup the confidence-note comment
    #      above is built on) -- True goes into the per-extruder loop
    #      below (identical value on every extruder train, since there's
    #      no per-extruder-specific override data for a material any more
    #      than there is for a machine-class field); False or None
    #      (no explicit key at all -- speed_print's case; an "inferred,
    #      not proven" bucket, same caveat as the rest of that bucket in
    #      the CRITICAL SCOPING RULE comment below) goes into the global
    #      block below, before the first -e flag.
    _quality_profile_overrides_global: Dict[str, str] = {}
    _quality_profile_overrides_per_extruder: Dict[str, str] = {}
    for _source_dict in (mat_quality.global_settings, mat_quality.material_quality_settings):
        for k, v in _source_dict.items():
            if k in _MACHINE_CLASS_GOVERNED_KEYS:
                continue
            if not is_literal_setting_value(str(v)):
                logger.warning(
                    "Skipping non-literal (formula?) quality-profile "
                    "setting %s=%s -- headless CuraEngine can't evaluate "
                    "it and it's unsafe to emit as-is", k, v,
                )
                continue
            normalized = normalize_literal_setting_value(str(v))
            if is_setting_per_extruder(k) is True:
                _quality_profile_overrides_per_extruder[k] = normalized
            else:
                _quality_profile_overrides_global[k] = normalized

    # 4.55. speed_print override -> print-speed multiplier
    #      A literal `speed_print` (fracktal_bvoh_175's material XML carries
    #      speed_print=30; a caller may pass one too) is a no-op headless on
    #      its own: the engine reads the per-feature speeds, and speed_print
    #      only ever fed them through formulas that never evaluate (real-
    #      binary check 2026-09-21). The machine-class speeds ARE the
    #      profile's cascade evaluated at speed_print = infill speed (60 for
    #      Julia 250: wall 45 = 0.75x, outer 34 = 0.75x45, skin 48 = 0.8x,
    #      first layer 24 = 0.4x), so a speed_print request P is applied as
    #      the ratio P / (machine-class infill speed) on the PRINT speeds.
    #      Travel is deliberately not scaled by it. Precedence: config field,
    #      then explicit_overrides, then the material XML's value, then the
    #      vendored quality profile's (bvoh).
    _requested_speed_print = None
    for _cand in (config.speed_print,
                  config.explicit_overrides.get("speed_print"),
                  config.material_overrides.get("speed_print"),
                  _quality_profile_overrides_global.get("speed_print"),
                  _quality_profile_overrides_per_extruder.get("speed_print")):
        if _cand is not None:
            try:
                _requested_speed_print = float(_cand)
            except (TypeError, ValueError):
                _requested_speed_print = None
            if _requested_speed_print is not None:
                break
    speed_print_scale = 1.0
    if _requested_speed_print and _requested_speed_print > 0:
        speed_print_scale = _requested_speed_print / machine_class.speeds.infill_mm_s

    def _scaled_speed(value: float) -> float:
        """Applies the material class's speedMultiplier to a machine-class
        speed field. 1.0 (every seed today) is a no-op; this exists so a
        future non-PLA material_class entry takes effect the moment
        materialKey selection is wired to one, with no cura_command.py
        change needed then. Used for TRAVEL speeds; print speeds go
        through _print_speed below (which also applies speed_print)."""
        return round(value * speed_mult, 3)

    def _print_speed(value: float) -> float:
        return round(value * speed_mult * speed_print_scale, 3)

    # 5. Effective Temperatures
    #    Deliberately still sourced from the material's .fdm_material XML
    #    (via mat_quality) / explicit caller override, NOT from
    #    machine_class.material_class(...).print_temp_c/bed_temp_c -- the
    #    Decision block's material-class multiplier block mirrors those
    #    values for Tier 1's benefit (a self-contained record it can read
    #    without touching materials.py) but isn't meant to replace the
    #    live XML-sourced mechanism this service already uses correctly.
    effective_bed_temp = (
        float(config.bed_temperature)
        if config.bed_temperature is not None
        else mat_quality.bed_temperature
    )
    effective_print_temp = (
        float(config.print_temperature)
        if config.print_temperature is not None
        else mat_quality.print_temperature
    )

    # 5.5. Effective Infill Pattern
    #      An explicit caller value always wins; otherwise resolved from the
    #      machine-class record, mirroring the vendored profile's own
    #      never-evaluated formula ('zigzag' above the density threshold,
    #      else the record's base pattern -- "triangles" for Julia 250).
    if config.infill_pattern is not None:
        effective_infill_pattern = config.infill_pattern
    elif float(config.infill_percent) > machine_class.infill_zigzag_above_density_percent:
        effective_infill_pattern = "zigzag"
    else:
        effective_infill_pattern = machine_class.infill_pattern

    # 6. Calculate High-Precision Infill Distance
    #    fdmprinter's formula is infill_line_width * 100 / density * multiplier,
    #    and infill_line_width is the record's line width (0.42 on a 0.4
    #    nozzle), not the nozzle -- passing the nozzle made infill 5 % denser
    #    than Fracktory (6.0 vs 6.3 mm at 20 %): +3.3 % time / +3.1 % material
    #    on the 2026-09-28 reference part.
    infill_distance = calculate_infill_line_distance(
        infill_percent=float(config.infill_percent),
        nozzle_size_mm=effective_line_width_mm,
        infill_pattern=effective_infill_pattern,
    )

    # 6.5. Generate Flattened Definition Files
    #      Python resolves the full inheritance chain and writes self-contained
    #      temp .def.json files so CuraEngine's headless loader never needs to
    #      search for upstream definitions.
    temp_files: List[str] = []
    try:
        # Printer definition — independent chain
        flat_printer_path = generate_flattened_file(
            start_def_path=setup.machine_definition_path,
            label=f"printer_{setup.printer_model}",
            nozzle_size_mm=resolved_nozzle,
        )
        temp_files.append(flat_printer_path)
        logger.info("Flattened printer def: %s -> %s", setup.machine_definition_path, flat_printer_path)

        # Extruder definitions — independent chain per extruder train with printer fallback
        flat_extruder_paths: List[str] = []
        for extruder in setup.extruders:
            flat_ext_path = generate_flattened_file(
                start_def_path=extruder.definition_path,
                label=f"extruder_{extruder.position}",
                printer_def_path=setup.machine_definition_path,
                nozzle_size_mm=extruder.nozzle_size_mm,
            )
            temp_files.append(flat_ext_path)
            flat_extruder_paths.append(flat_ext_path)
            logger.info("Flattened extruder def [%d]: %s -> %s", extruder.position, extruder.definition_path, flat_ext_path)
    except Exception:
        # If flattening fails, clean up any temp files already created
        for tmp in temp_files:
            try:
                os.unlink(tmp)
            except OSError:
                pass
        raise

    # 7. Assemble Command Tokens with Strict Scoping
    #
    # No "-v" (verbose): the only stdout this service actually parses is
    # geometry.py's "Print time (s):"/"Filament (mm^3):"/"Filament N:"
    # summary lines, which CuraEngine's CLI frontend emits unconditionally
    # at the end of a slice, not gated behind -v. -v instead adds per-layer/
    # per-mesh debug tracing whose volume scales with model complexity --
    # combined with subprocess.run(capture_output=True), that's fully
    # materialized as a Python string in memory on top of CuraEngine's own
    # subprocess memory, inside the same 512MB container budget this
    # service has already OOM-crashed in (2026-08-19). Confirmed via
    # test_geometry.py/test_cura_command.py: nothing here asserts on or
    # depends on -v's output.
    cmd: List[str] = [
        config.cura_engine_bin,
        "slice",
        "-p",
        # CuraEngine 5's own thread pool sizes itself to
        # hardware_concurrency()-1 (src/Application.cpp) -- it has no
        # OpenMP env var to respect, so without an explicit cap it happily
        # spins up threads for however many cores the HOST reports, not
        # this container's actual CPU allocation. Bounding it to 2
        # (docs/FDM-COSTING-RESEARCH.md §3.3) keeps it from oversubscribing
        # the 2 vCPU Cloud Run container it shares with the uvicorn/Python
        # process. FC-2 / issue #219.
        #
        # NOTE: CuraEngine's own `--help` documents this as `-m<thread_count>`
        # (a single attached token, "supports only a single digit") --
        # NOT `-m` and the value as two separate argv entries. Passing them
        # split (["-m", "2"]) is a real, confirmed crash: CuraEngine's own
        # arg parser reads bare "-m" as the flag with an empty count, then
        # tries to std::stoi() the wrong token downstream, raising an
        # uncaught std::invalid_argument that terminates the whole process
        # (verified live 2026-09-19 building this Dockerfile change --
        # `/analyze` 500'd with "terminate called after throwing an
        # instance of 'std::invalid_argument' what(): stoi" until this was
        # fixed to a single "-m2" token).
        "-m2",
    ]

    # --- Machine Definition (flattened, self-contained) ---
    cmd += ["-j", flat_printer_path]

    # --- CRITICAL SCOPING RULE ---------------------------------------------
    # A bare "-s" attaches to whatever CLI scope was last opened (Global
    # Scene until the first -e<N>, that extruder's own scope after it) --
    # CuraEngine never resets back to Global on its own.
    #
    # VERIFIED AGAINST THE REAL BINARY (2026-09-21, docs/research/fdm-costing/
    # fc1-real-binary-check.csv), replacing the "inferred, not proven"
    # reasoning FC-1 shipped with: the flattened extruder definition passed
    # via "-eN -j" carries EVERY setting (~690) with its stock default_value,
    # and CuraEngine resolves a mesh/extruder-level setting through the
    # extruder train FIRST, then the global scope. So a global "-s" is
    # silently shadowed by the extruder definition's stock value for every
    # setting the engine reads that way -- FC-1's original global placement
    # left outer-wall/inner-wall/skin/first-layer speeds, top/bottom layers,
    # infill density/pattern/distance at stock values (infill % had NO effect
    # on print time or material, and support_enable=true produced no support
    # at all). The only settings that DO work globally are the few the engine
    # reads from the scene scope directly -- layer_height[_0],
    # material_bed_temperature, machine_acceleration/jerk: proven by probe
    # (global changes the slice, extruder scope doesn't). NOTE
    # `settable_per_extruder:false` in fdmprinter.def.json is NOT a reliable
    # predictor: support_enable and adhesion_type carry it, yet support_enable
    # is shadowed at global scope like everything else. Rule, applied by
    # partition_by_scope():
    #   _GLOBAL_SCOPE_ONLY_KEYS                  -> Global only
    #   explicit settable_per_extruder == false  -> Global AND every extruder
    #   everything else (true, or key absent)    -> EVERY extruder's scope
    # An absent key is NOT treated as global (that inference was the bug).
    # layer_height goes through class_pairs instead (global AND extruder, see
    # _GLOBAL_SCOPE_ONLY_KEYS): support generation reads it per extruder.
    global_pairs: List[tuple] = [
        ("layer_height_0", resolved_initial_layer_h),
        ("material_bed_temperature", effective_bed_temp),
    ]

    lw = effective_line_width_mm
    spd = machine_class.speeds
    class_pairs: List[tuple] = [
        ("layer_height", resolved_layer_h),
        # line_width and every child the engine reads (each child keeps its
        # own stock 0.4 default headless, its `= line_width` formula never runs)
        ("line_width", lw), ("wall_line_width", lw), ("wall_line_width_0", lw),
        ("wall_line_width_x", lw), ("skin_line_width", lw), ("infill_line_width", lw),
        ("roofing_line_width", lw), ("skirt_brim_line_width", lw),
        # wallCount / topLayers / bottomLayers (+ initial_bottom_layers, which
        # otherwise stays at stock 6 and keeps the first six layers solid)
        ("wall_line_count", machine_class.wall_count),
        ("top_layers", machine_class.top_layers),
        ("bottom_layers", machine_class.bottom_layers),
        ("initial_bottom_layers",
         machine_class.initial_bottom_layers if machine_class.initial_bottom_layers is not None
         else machine_class.bottom_layers),
        # speeds.wall (outer) / speeds.innerWall (speed_wall_x AND speed_wall) /
        # speeds.skin / speeds.infill / speeds.firstLayer, plus the roofing
        # variants the engine reads for the visible top surface
        ("speed_wall_0", _print_speed(spd.wall_outer_mm_s)),
        ("speed_wall", _print_speed(spd.wall_inner_mm_s)),
        ("speed_wall_x", _print_speed(spd.wall_inner_mm_s)),
        ("speed_topbottom", _print_speed(spd.skin_mm_s)),
        ("speed_infill", _print_speed(spd.infill_mm_s)),
        ("speed_layer_0", _print_speed(spd.first_layer_print_mm_s)),
        ("speed_print_layer_0", _print_speed(spd.first_layer_print_mm_s)),
        ("skirt_brim_speed", _print_speed(spd.first_layer_print_mm_s)),
        ("speed_roofing", _print_speed(spd.wall_inner_mm_s)),
        ("speed_wall_0_roofing", _print_speed(spd.wall_outer_mm_s)),
        ("speed_wall_x_roofing", _print_speed(spd.wall_inner_mm_s)),
        # speeds.travel / speeds.firstLayer (travel half)
        ("speed_travel", _scaled_speed(spd.travel_mm_s)),
        ("speed_travel_layer_0", _scaled_speed(spd.first_layer_travel_mm_s)),
        # accelerationMmS2 / jerkMmS (+ per-axis max, per the Decision block)
        ("machine_acceleration", machine_class.acceleration_mm_s2),
        ("machine_max_acceleration_x", machine_class.acceleration_mm_s2),
        ("machine_max_acceleration_y", machine_class.acceleration_mm_s2),
        ("machine_max_jerk_xy", machine_class.jerk_mm_s),
        # minLayerTimeS / minSpeedMmS
        ("cool_min_layer_time", machine_class.min_layer_time_s),
        ("cool_min_speed", machine_class.min_speed_mm_s),
        # adhesionType / brimLineCount
        ("adhesion_type", machine_class.adhesion_type),
        ("brim_line_count", machine_class.brim_line_count),
        # Brim/skirt on extruder 0, where the part prints. Stock is -1 ("=
        # adhesion_extruder_nr", a formula that never evaluates headless); on
        # the dual-extruder Twin Dragon 600 that printed no brim at all,
        # -8 % material / -5 % time vs Fracktory (parity run 2026-09-29).
        ("skirt_brim_extruder_nr", 0),
        # retractionMm / retractionSpeedMmS. The engine reads the retract/prime
        # CHILDREN (stock 25 mm/s); retraction_speed itself is never read.
        ("retraction_amount", machine_class.retraction_mm),
        ("retraction_speed", machine_class.retraction_speed_mm_s),
        ("retraction_retract_speed", machine_class.retraction_speed_mm_s),
        ("retraction_prime_speed",
         round(machine_class.retraction_speed_mm_s * _RETRACTION_PRIME_SPEED_RATIO, 3)),
        # Infill (H1 pass-through): density, pattern and the Python-computed
        # line distance -- were global after FC-1 and therefore ignored.
        ("infill_sparse_density", config.infill_percent),
        ("infill_pattern", effective_infill_pattern),
        ("infill_line_distance", infill_distance),
    ]
    class_pairs += _record_extension_pairs(machine_class, _print_speed)

    if config.support_enabled:
        effective_support_angle = (
            config.support_angle
            if config.support_angle is not None
            else machine_class.support_angle_deg
        )
        class_pairs += [
            # CuraEngine's boolean settings expect lowercase "true"/"false"
            # (a Python "True" reproduced a real CuraEngine crash live,
            # 2026-08-08: "malloc(): unsorted double linked list corrupted").
            ("support_enable", "true"),
            # supportType -> support_structure ("tree" for Julia 250)
            ("support_structure", machine_class.support_type),
            ("support_angle", effective_support_angle),
            ("support_interface_enable", "true" if machine_class.support_interface else "false"),
            # The engine reads the roof/bottom CHILDREN of support_interface_enable
            # (each stock False; their `= support_interface_enable` formula never
            # evaluates headless) -- the parent alone changed nothing in the
            # real-binary probe. Roof on adds ~5 % print time on a support-heavy part.
            ("support_roof_enable", "true" if machine_class.support_interface else "false"),
            ("support_bottom_enable", "true" if machine_class.support_interface else "false"),
            # speeds.support (+ interface x0.7) and the children the engine
            # actually reads (support infill / roof / bottom)
            ("speed_support", _print_speed(spd.support_mm_s)),
            ("speed_support_interface", _print_speed(spd.support_interface_mm_s)),
            ("speed_support_infill", _print_speed(spd.support_mm_s)),
            ("speed_support_roof", _print_speed(spd.support_interface_mm_s)),
            ("speed_support_bottom", _print_speed(spd.support_mm_s * _SUPPORT_BOTTOM_SPEED_RATIO)),
            ("support_line_width", lw), ("support_interface_line_width", lw),
            ("support_roof_line_width", lw), ("support_bottom_line_width", lw),
        ]
        # supportDensityPercent -> support_infill_rate, plus the line-distance
        # children the engine actually reads (their formulas never evaluate
        # headless). Fracktory's tree supports print NO infill (rate 0);
        # leaving the stock rate in cost +16 % time / +12 % material on the
        # 2026-09-28 reference part. Zigzag support multiplier is 1.
        if machine_class.support_density_percent is not None:
            rate = machine_class.support_density_percent
            dist = 0 if rate <= 0 else round(lw * 100.0 / rate, 3)
            class_pairs += [
                ("support_infill_rate", rate),
                ("support_line_distance", dist),
                ("support_initial_layer_line_distance", dist),
            ]
        t = machine_class.tree_support
        for key, val in (
            ("support_tree_angle", t.angle_deg),
            ("support_tree_angle_slow", t.angle_slow_deg),
            ("support_tree_branch_diameter", t.branch_diameter_mm),
            ("support_tree_branch_diameter_angle", t.branch_diameter_angle_deg),
            ("support_tree_max_diameter", t.max_diameter_mm),
            ("support_tree_tip_diameter", t.tip_diameter_mm),
            ("support_tree_top_rate", t.top_rate_percent),
            ("support_tree_branch_reach_limit", t.branch_reach_limit_mm),
            ("support_tree_rest_preference", t.rest_preference),
        ):
            if val is not None:
                class_pairs.append((key, val))
        class_pairs += _support_detail_pairs(machine_class.support_detail, lw)

    # Vendored Quality-Profile LITERAL overrides (see "4.7."), already split
    # by their own settable_per_extruder value above; re-partitioned here by
    # the same single rule so there is one source of truth for scope.
    quality_pairs: List[tuple] = (
        list(_quality_profile_overrides_global.items())
        + list(_quality_profile_overrides_per_extruder.items())
    )

    # Material `<cura:setting>` overrides + explicit caller overrides.
    # Previously emitted as bare "-s" AFTER the per-extruder loop, i.e. in the
    # LAST extruder's scope only (issue #227): on a dual-extruder printer they
    # never reached extruder 0. Now partitioned like everything else and
    # emitted in every extruder's scope, after the machine-class values so
    # they still win (a later -s in the same scope overrides an earlier one).
    override_pairs: List[tuple] = (
        list(config.material_overrides.items())
        + _material_flow_cascade(config.material_overrides, machine_class)
        + list(config.explicit_overrides.items())
    )

    g_cls, e_cls = partition_by_scope(class_pairs)
    g_qual, e_qual = partition_by_scope(quality_pairs)
    g_ovr, e_ovr = partition_by_scope(override_pairs)

    # --- GLOBAL scope: everything BEFORE the first -e flag ---
    for k, v in global_pairs + g_cls + g_qual + g_ovr:
        cmd += ["-s", f"{k}={v}"]
    if config.support_enabled:
        # Global copy for single-extruder machines, see the per-extruder copy
        # below (headless support-mesh resolution can't retrieve it from the
        # flattened file alone -> heap corruption once support generation runs).
        cmd += ["-s", "support_z_seam_away_from_model=true"]
        # Tree supports (FC-1 support_structure=tree) abort the slice with
        # "Trying to retrieve setting with no value given: min_wall_line_width"
        # unless it is given explicitly -- same headless failure class as
        # roofing_layer_count/support_z_seam_away_from_model. Found by the
        # 2026-09-21 real-binary check (it was invisible before because
        # support_enable itself never reached the engine). Formula in the
        # vendored def: 0.8 * machine_nozzle_size.
        cmd += ["-s", f"min_wall_line_width={round(_MIN_WALL_LINE_WIDTH_RATIO * resolved_nozzle, 3)}"]
    cmd += ["-s", "roofing_layer_count=1"]

    # --- Extruder Trains Scope (flattened, self-contained) ---
    for idx, extruder in enumerate(setup.extruders):
        pos_flag = f"-e{extruder.position}"
        cmd += [
            pos_flag, "-j", flat_extruder_paths[idx],
            pos_flag, "-s", f"machine_nozzle_size={extruder.nozzle_size_mm}",
            pos_flag, "-s", f"material_print_temperature={effective_print_temp}",
            pos_flag, "-s", "roofing_layer_count=1",
        ]

        # Machine-class record + derived children + infill + support fields
        for k, v in e_cls:
            cmd += [pos_flag, "-s", f"{k}={v}"]

        # Vendored quality-profile literals (brim_width, cool_fan_enabled...)
        for k, v in e_qual:
            cmd += [pos_flag, "-s", f"{k}={v}"]

        # --- Inject Hardware Variant Settings ---
        for k, v in extruder.variant_settings.items():
            if k not in ("layer_height_0", "machine_nozzle_size", "machine_nozzle_id"):
                cmd += [pos_flag, "-s", f"{k}={v}"]

        if config.support_enabled:
            # settable_per_extruder -- same failure shape as roofing_layer_count
            # above: CuraEngine's headless support-mesh resolution can't
            # retrieve it from the flattened file alone (heap corruption once
            # support generation runs). Confirmed live 2026-08-10 on all 3 real
            # machines including the dual-extruder Twin Dragon 600.
            cmd += [pos_flag, "-s", "support_z_seam_away_from_model=true"]
            cmd += [pos_flag, "-s",
                    f"min_wall_line_width={round(_MIN_WALL_LINE_WIDTH_RATIO * extruder.nozzle_size_mm, 3)}"]

        # Material + explicit overrides last, in THIS extruder's scope.
        for k, v in e_ovr:
            cmd += [pos_flag, "-s", f"{k}={v}"]

    # --- Input Model & Output G-code ---
    # CuraEngine attaches `-l`'s mesh to the LAST extruder block given. On a
    # dual/IDEX machine that is extruder 1, so the part printed on T1 while
    # supports (support_extruder_nr = 0) printed on T0: a tool change every
    # supported layer plus a prime tower (Twin Dragon 600, 2026-09-29: 131
    # changes, +3 % time on a supported part). Fracktory puts a
    # single-material part on extruder 0; re-select it before loading.
    if len(setup.extruders) > 1:
        cmd += ["-e0"]
    cmd += [
        "-l", config.stl_path,
        "-o", config.gcode_path,
    ]

    command_line_str = shlex.join(cmd)

    return GeneratedCuraCommand(
        args=cmd,
        command_line=command_line_str,
        printer_model=setup.printer_model,
        machine_definition_path=setup.machine_definition_path,
        extruder_setup=setup,
        material_quality=mat_quality,
        resolved_nozzle_mm=resolved_nozzle,
        resolved_layer_height_mm=resolved_layer_h,
        resolved_initial_layer_height_mm=resolved_initial_layer_h,
        infill_line_distance=infill_distance,
        temp_files=temp_files,
    )
