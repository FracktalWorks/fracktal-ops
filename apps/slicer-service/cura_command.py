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
# that actually emits these keys -- if you add or rename a -s key in any
# of build_cura_command's "Machine-Class Settings Record (FC-1)" blocks
# (search that phrase; there are GLOBAL and PER-EXTRUDER variants) or its
# layer_height/roofing_layer_count/support_z_seam_away_from_model
# handling, update this set to match, or a future vendored-material
# literal override with the same key could silently go unfiltered.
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
    "brim_line_count", "retraction_amount", "retraction_speed",
    "speed_support", "speed_support_interface", "support_infill_rate",
    "support_z_seam_away_from_model",
})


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
    cura_engine_bin: str = os.environ.get("CURA_ENGINE_BIN", "/app/bin/CuraEngine")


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

    # 2. Resolve Extruder Setup & Nozzle Auto-Selection
    setup = resolve_extruder_setup(
        printer_id=config.printer_id,
        quality_tier=config.quality_tier,
        layer_height_mm=config.layer_height_mm,
        nozzle_size_mm=config.nozzle_size_mm,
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
    resolved_initial_layer_h = (
        round(float(config.initial_layer_height_mm), 3)
        if config.initial_layer_height_mm is not None
        else nozzle_sel.initial_layer_height_mm
    )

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
    machine_class: MachineClassSettings = load_machine_class(
        printer_id=config.printer_id,
        quality_tier=config.quality_tier,
        material_class="default",
    )
    material_mult = machine_class.material_class("default")
    speed_mult = material_mult.speed_multiplier

    def _scaled_speed(value: float) -> float:
        """Applies the material class's speedMultiplier to a machine-class
        speed field. 1.0 (every seed today) is a no-op; this exists so a
        future non-PLA material_class entry takes effect the moment
        materialKey selection is wired to one, with no cura_command.py
        change needed then."""
        return round(value * speed_mult, 3)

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
    line_width_is_placeholder = "lineWidthMm" in machine_class.placeholder_fields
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
    infill_distance = calculate_infill_line_distance(
        infill_percent=float(config.infill_percent),
        nozzle_size_mm=resolved_nozzle,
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

    # --- CRITICAL SCOPING RULE: Global settings MUST precede any -e flags ---
    # A bare "-s" attaches to whatever CLI scope was last opened (Global
    # Scene until the first -e<N>, that extruder's own scope after it) —
    # CuraEngine never resets back to Global on its own. Every setting
    # below this point is placed by its settable_per_extruder value in the
    # vendored fdmprinter.def.json, or it silently no-ops exactly like the
    # layer_height bug this rule was first written for (2026-07-16).
    #
    # CONFIDENCE NOTE (added after PR #228 review): this classification is
    # SOLID where the vendored JSON has an explicit settable_per_extruder
    # key — true (per-extruder: machine_nozzle_size, speed_travel,
    # speed_travel_layer_0, speed_support[_interface], cool_min_layer_time,
    # cool_min_speed, support_infill_rate, brim_line_count,
    # retraction_amount/speed, material_print_temperature) or false
    # (global: layer_height[_0], material_bed_temperature,
    # machine_acceleration, machine_max_acceleration_x/y,
    # machine_max_jerk_xy, support_structure, adhesion_type) — the false
    # cases include the layer_height/material_bed_temperature pair this
    # rule was already empirically confirmed against in production.
    # For the REMAINING fields below (line_width and its wall/skin/infill
    # children, wall_line_count, top_layers/bottom_layers, speed_wall_0/
    # _x/_wall/_topbottom/_infill/_layer_0, infill_pattern,
    # infill_line_distance, support_angle, support_interface_enable), the
    # vendored fdmprinter.def.json has NO settable_per_extruder key at all
    # — global scope for these was INFERRED (absent key -> treat as
    # false), not read off an explicit value. That inference is NOT
    # confirmed by Cura's own source: `cura/CuraApplication.py` registers
    # settable_per_extruder (and settable_per_mesh/settable_per_meshgroup/
    # settable_globally) via `SettingDefinition.addSupportedProperty(...,
    # default=True, read_only=True)` — i.e. the schema's own default when
    # the key is OMITTED is arguably True, not False, which would argue
    # AGAINST this inference at face value. Cura's real container-stack
    # model likely still falls an unset extruder-level value back to a
    # global-scoped one regardless of that capability flag (which is a
    # different question from what it enables in the GUI), and Cura's
    # container-stack fallback behavior is itself a different question
    # again from what THIS repo's custom flattened-JSON, raw-`-s`-flag
    # CLI harness (no Arcus, no real per-mesh assignment) actually does at
    # the C++ SettingsBase level for a key present only in the global
    # scope — none of which could be verified against the real
    # CuraEngine C++ source or binary from this sandbox (no bin/CuraEngine
    # available; see FC-1's own verification notes). Global scope for
    # these fields is a reasoned, not proven, choice — the settings echo
    # FC-1's own acceptance criterion (d) calls for (parsing CuraEngine's
    # `-p` dump / G-code header to confirm a value actually took effect)
    # is the real way to close this out, and hasn't been done yet.
    cmd += [
        "-s", f"layer_height={resolved_layer_h}",
        "-s", f"layer_height_0={resolved_initial_layer_h}",
        "-s", f"material_bed_temperature={effective_bed_temp}",
        "-s", "roofing_layer_count=1",
    ]

    # --- Machine-Class Settings Record (FC-1) — GLOBAL fields ---
    # nozzleDiameterMm / lineWidthMm: machine_nozzle_size stays per-extruder
    # below (unchanged, settable_per_extruder=true) since nozzle selection
    # is still nozzle_selector.py's job; line_width and its wall/skin/infill
    # children are NOT settable_per_extruder, so they're global here — and
    # must be set explicitly on every child, not just the parent, because
    # each child's own default_value (0.4mm) is what headless CuraEngine
    # would otherwise use: its "value": "line_width" formula never evaluates.
    cmd += [
        "-s", f"line_width={effective_line_width_mm}",
        "-s", f"wall_line_width={effective_line_width_mm}",
        "-s", f"wall_line_width_0={effective_line_width_mm}",
        "-s", f"wall_line_width_x={effective_line_width_mm}",
        "-s", f"skin_line_width={effective_line_width_mm}",
        "-s", f"infill_line_width={effective_line_width_mm}",
        # wallCount -> wall_line_count
        "-s", f"wall_line_count={machine_class.wall_count}",
        # topLayers/bottomLayers -> top_layers/bottom_layers
        "-s", f"top_layers={machine_class.top_layers}",
        "-s", f"bottom_layers={machine_class.bottom_layers}",
        # speeds.wall (outer) -> speed_wall_0
        "-s", f"speed_wall_0={_scaled_speed(machine_class.speeds.wall_outer_mm_s)}",
        # speeds.innerWall -> speed_wall_x AND speed_wall (both, per the
        # Decision block's own field table)
        "-s", f"speed_wall={_scaled_speed(machine_class.speeds.wall_inner_mm_s)}",
        "-s", f"speed_wall_x={_scaled_speed(machine_class.speeds.wall_inner_mm_s)}",
        # speeds.skin -> speed_topbottom
        "-s", f"speed_topbottom={_scaled_speed(machine_class.speeds.skin_mm_s)}",
        # speeds.infill -> speed_infill
        "-s", f"speed_infill={_scaled_speed(machine_class.speeds.infill_mm_s)}",
        # speeds.firstLayer (print half) -> speed_layer_0. The travel half
        # (speed_travel_layer_0) is settable_per_extruder=true — emitted in
        # the per-extruder loop below, not here.
        "-s", f"speed_layer_0={_scaled_speed(machine_class.speeds.first_layer_print_mm_s)}",
        # accelerationMmS2/jerkMmS -> machine_acceleration/machine_max_jerk_xy
        # (+ per-axis max, per the Decision block's own "(+ per-axis max)" note)
        "-s", f"machine_acceleration={machine_class.acceleration_mm_s2}",
        "-s", f"machine_max_acceleration_x={machine_class.acceleration_mm_s2}",
        "-s", f"machine_max_acceleration_y={machine_class.acceleration_mm_s2}",
        "-s", f"machine_max_jerk_xy={machine_class.jerk_mm_s}",
        # adhesionType -> adhesion_type (brimLineCount is settable_per_extruder=true, per-extruder loop)
        "-s", f"adhesion_type={machine_class.adhesion_type}",
    ]

    # --- Vendored Quality-Profile LITERAL Overrides: GLOBAL fields ---
    # See the "4.7." comment above for the full story. False or None
    # (no explicit settable_per_extruder key at all -- speed_print's case)
    # both land here, consistent with how the rest of the "inferred, not
    # proven" bucket is already treated in this function.
    for k, v in _quality_profile_overrides_global.items():
        cmd += ["-s", f"{k}={v}"]

    # --- Infill Settings (H1 Pass-Through + FC-1 scoping fix) ---
    # Moved here from after the per-extruder loop (2026-09-19) — they were
    # previously emitted as bare "-s" calls AFTER every "-e<N>" flag, which
    # silently attached them to the LAST extruder's scope instead of
    # Global — the exact anti-pattern the CRITICAL SCOPING RULE above
    # already exists to prevent, just not yet applied to these three.
    cmd += [
        "-s", f"infill_sparse_density={config.infill_percent}",
        "-s", f"infill_pattern={effective_infill_pattern}",
        "-s", f"infill_line_distance={infill_distance}",
    ]

    # --- Support Settings: GLOBAL fields (FC-1) ---
    # support_structure/support_angle are not settable_per_extruder either,
    # so they belong here too — consolidated with support_enable (also
    # settable_per_extruder=false) which was previously emitted post-loop
    # with the same scoping bug as the infill settings above; folding it in
    # here fixes that as a side effect, though support_enable itself isn't
    # one of the FC-1 15 fields.
    if config.support_enabled:
        effective_support_angle = (
            config.support_angle
            if config.support_angle is not None
            else machine_class.support_angle_deg
        )
        cmd += [
            # CuraEngine's boolean settings expect lowercase "true"/"false"
            # (standard Cura JSON convention) — the Python-capitalized
            # "True" here reproduced a real CuraEngine crash live
            # (2026-08-08): "malloc(): unsorted double linked list
            # corrupted" on a real STL (laptop-stand.stl) with supports
            # enabled.
            "-s", "support_enable=true",
            # supportType -> support_structure ("tree" for Julia 250, vs
            # CuraEngine's stock "normal")
            "-s", f"support_structure={machine_class.support_type}",
            "-s", f"support_angle={effective_support_angle}",
            # supportInterface -> support_interface_enable
            "-s", f"support_interface_enable={'true' if machine_class.support_interface else 'false'}",
            # Global scope too, for single-extruder machines — see the
            # matching per-extruder override below for why this needs both.
            "-s", "support_z_seam_away_from_model=true",
        ]

    # --- Extruder Trains Scope (flattened, self-contained) ---
    for idx, extruder in enumerate(setup.extruders):
        pos_flag = f"-e{extruder.position}"
        cmd += [
            pos_flag, "-j", flat_extruder_paths[idx],
            pos_flag, "-s", f"machine_nozzle_size={extruder.nozzle_size_mm}",
            pos_flag, "-s", f"material_print_temperature={effective_print_temp}",
            pos_flag, "-s", "roofing_layer_count=1",
        ]

        # --- Machine-Class Settings Record (FC-1) — PER-EXTRUDER fields ---
        # Every field below is settable_per_extruder=true in the vendored
        # fdmprinter.def.json (verified directly, not assumed) — line_width
        # is deliberately NOT repeated here (moved to the global block
        # above; it isn't settable_per_extruder).
        cmd += [
            # speeds.travel -> speed_travel; speeds.firstLayer (travel half) -> speed_travel_layer_0
            pos_flag, "-s", f"speed_travel={_scaled_speed(machine_class.speeds.travel_mm_s)}",
            pos_flag, "-s", f"speed_travel_layer_0={_scaled_speed(machine_class.speeds.first_layer_travel_mm_s)}",
            # minLayerTimeS/minSpeedMmS -> cool_min_layer_time/cool_min_speed
            pos_flag, "-s", f"cool_min_layer_time={machine_class.min_layer_time_s}",
            pos_flag, "-s", f"cool_min_speed={machine_class.min_speed_mm_s}",
            # brimLineCount -> brim_line_count
            pos_flag, "-s", f"brim_line_count={machine_class.brim_line_count}",
            # retractionMm/retractionSpeedMmS -> retraction_amount/retraction_speed
            pos_flag, "-s", f"retraction_amount={machine_class.retraction_mm}",
            pos_flag, "-s", f"retraction_speed={machine_class.retraction_speed_mm_s}",
        ]

        # --- Vendored Quality-Profile LITERAL Overrides: PER-EXTRUDER fields ---
        # See the "4.7." comment above for the full story (bug #2's
        # follow-up fix) — brim_width/cool_fan_enabled land here because
        # they're settable_per_extruder=true in the real vendored
        # fdmprinter.def.json; the same value is applied to every extruder
        # train (no per-extruder-specific override data exists for a
        # material's quality profile any more than for a machine-class
        # field).
        for k, v in _quality_profile_overrides_per_extruder.items():
            cmd += [pos_flag, "-s", f"{k}={v}"]

        # --- Inject Hardware Variant Settings ---
        for k, v in extruder.variant_settings.items():
            if k not in ("layer_height_0", "machine_nozzle_size", "machine_nozzle_id"):
                cmd += [pos_flag, "-s", f"{k}={v}"]

        if config.support_enabled:
            # speeds.support (+ interface x0.7) -> speed_support / speed_support_interface
            cmd += [
                pos_flag, "-s", f"speed_support={_scaled_speed(machine_class.speeds.support_mm_s)}",
                pos_flag, "-s", f"speed_support_interface={_scaled_speed(machine_class.speeds.support_interface_mm_s)}",
            ]
            # supportDensityPercent -> support_infill_rate. The Julia 250
            # seed leaves this "-" (unspecified, see the Decision block's
            # table) -- None here means "no override", so CuraEngine's own
            # stock default (15%) applies, exactly as the seed intends.
            if machine_class.support_density_percent is not None:
                cmd += [pos_flag, "-s", f"support_infill_rate={machine_class.support_density_percent}"]

            # settable_per_extruder — same failure shape as
            # roofing_layer_count above: present with a real default_value
            # in the source .def.json, but CuraEngine's headless support-
            # mesh resolution can't retrieve it from the flattened file
            # alone (crashes with heap corruption once support generation
            # actually runs, not a clean error). An explicit -s override
            # bypasses it entirely — confirmed live 2026-08-10 on all 3
            # real machines including the dual-extruder Twin Dragon 600,
            # which needed it scoped per-extruder, not just globally (see
            # the matching global override in the Support Settings block
            # above for single-extruder machines).
            cmd += [pos_flag, "-s", "support_z_seam_away_from_model=true"]

    # (Vendored Quality-Profile LITERAL Overrides: the GLOBAL half of this
    # was already emitted above, before the first -e flag, and the
    # PER-EXTRUDER half inside the loop just above — see the "4.7."
    # comment near the top of this function for the full story. There is
    # deliberately nothing left to emit here; a single post-loop bare "-s"
    # block was exactly the bug the follow-up review found.)

    # --- Material Extra Overrides ---
    # NOTE (found while rewiring the above, not fixed here — out of FC-1's
    # scope): these are still emitted as bare "-s" after the per-extruder
    # loop, so on a dual-extruder machine they land in the LAST extruder's
    # scope, not Global, the same CLI-scoping failure mode fixed above for
    # infill/support settings. Harmless on every single-extruder machine
    # (the only extruder IS "the last one"), but worth a human decision on
    # dual-extruder machines before it's relied on there.
    for k, v in config.material_overrides.items():
        cmd += ["-s", f"{k}={v}"]

    # --- Explicit Caller Overrides ---
    # Same scoping note as Material Extra Overrides above.
    for k, v in config.explicit_overrides.items():
        cmd += ["-s", f"{k}={v}"]

    # --- Input Model & Output G-code ---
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
