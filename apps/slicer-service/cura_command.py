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
)
from def_json_resolver import generate_flattened_file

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
    multiplier (2), which is today's only behavior — no caller passes a
    non-default infill_pattern yet (SlicerJobConfig.infill_pattern defaults
    to "grid"), so this is a no-op change for every existing caller until
    pattern selection is actually wired through from a request.
    """
    if infill_percent <= 0:
        return 0.0
    multiplier = _INFILL_PATTERN_MULTIPLIER.get(
        infill_pattern, _INFILL_PATTERN_MULTIPLIER[_DEFAULT_INFILL_PATTERN]
    )
    return round((nozzle_size_mm * 100.0) / infill_percent * multiplier, 3)


def _format_setting_value(v: Any) -> str:
    """
    Format setting values for CuraEngine CLI correctly.
    CuraEngine strict-parses booleans as lowercase 'true'/'false'.
    Passing 'True' or 'False' to it corrupts the heap (std::bad_alloc).
    """
    if isinstance(v, bool):
        return str(v).lower()
    v_str = str(v)
    if v_str in ("True", "False"):
        return v_str.lower()
    return v_str


def _resolve_setting_value(v: Any, base_print_temp: float) -> Any:
    """
    Evaluates Cura relative-value formulas (e.g. '=default_material_print_temperature + 10').
    Currently supports temperature offsets and basic min() logic found in intent profiles.
    """
    if not isinstance(v, str) or not v.startswith("="):
        return v
        
    formula = v[1:].strip()
    try:
        if "default_material_print_temperature" in formula:
            eval_str = formula.replace("default_material_print_temperature", str(base_print_temp))
            return eval(eval_str, {"__builtins__": None})
            
        if "machine_visual_print_speed" in formula:
            # Basic fallback for visual print speed if not resolved from printer.def
            eval_str = formula.replace("machine_visual_print_speed", "30.0")
            return eval(eval_str, {"__builtins__": None, "min": min, "max": max})
            
        # Add basic math parsing without full evaluator
        return eval(formula, {"__builtins__": None, "min": min, "max": max})
    except Exception as e:
        logger.warning(f"Failed to evaluate intent formula '{formula}': {e}")
        return v


@dataclass
class SlicerJobConfig:
    """Input configuration for a single slicing job."""

    stl_path: str
    gcode_path: str
    printer_id: str
    material_key: str = "fracktal_pla_175"
    quality_tier: str = "normal"
    intent_category: str = "default"
    layer_height_mm: Optional[float] = None
    initial_layer_height_mm: Optional[float] = None
    nozzle_size_mm: Optional[float] = None
    infill_percent: float = 20.0
    infill_pattern: str = "grid"
    support_enabled: bool = False
    support_angle: Optional[float] = None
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
    mat_quality = resolve_fracktal_material_quality(
        material_key=config.material_key,
        quality_tier=config.quality_tier,
        intent_category=config.intent_category,
        nozzle_size_mm=resolved_nozzle,
    )

    # 5. Effective Temperatures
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

    # 6. Calculate High-Precision Infill Distance
    infill_distance = calculate_infill_line_distance(
        infill_percent=float(config.infill_percent),
        nozzle_size_mm=resolved_nozzle,
        infill_pattern=config.infill_pattern,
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
    ]

    # --- Machine Definition (flattened, self-contained) ---
    cmd += ["-j", flat_printer_path]

    # --- CRITICAL SCOPING RULE: Global settings MUST precede any -e flags ---
    cmd += [
        "-s", f"layer_height={resolved_layer_h}",
        "-s", f"layer_height_0={resolved_initial_layer_h}",
        "-s", f"material_bed_temperature={effective_bed_temp}",
        "-s", "roofing_layer_count=1",
    ]

    # --- Extruder Trains Scope (flattened, self-contained) ---
    for idx, extruder in enumerate(setup.extruders):
        pos_flag = f"-e{extruder.position}"
        cmd += [
            pos_flag, "-j", flat_extruder_paths[idx],
            pos_flag, "-s", f"machine_nozzle_size={extruder.nozzle_size_mm}",
            pos_flag, "-s", f"line_width={extruder.nozzle_size_mm}",
            pos_flag, "-s", f"material_print_temperature={effective_print_temp}",
            pos_flag, "-s", "roofing_layer_count=1",
        ]
        
        # --- Inject Hardware Variant Settings ---
        for k, v in extruder.variant_settings.items():
            if k not in ("layer_height_0", "machine_nozzle_size", "machine_nozzle_id"):
                cmd += [pos_flag, "-s", f"{k}={_format_setting_value(v)}"]

        if config.support_enabled:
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
            # below for single-extruder machines).
            cmd += [pos_flag, "-s", "support_z_seam_away_from_model=true"]

    # --- Global Quality Profile Values ---
    for k, v in mat_quality.global_settings.items():
        if k not in ("layer_height", "layer_height_0", "material_bed_temperature"):
            cmd += ["-s", f"{k}={_format_setting_value(v)}"]

    # --- Material-Specific Quality Profile Values ---
    for k, v in mat_quality.material_quality_settings.items():
        resolved_v = _resolve_setting_value(v, effective_print_temp)
        cmd += ["-s", f"{k}={_format_setting_value(resolved_v)}"]

    # --- Intent Profile Values ---
    for k, v in mat_quality.intent_settings.items():
        resolved_v = _resolve_setting_value(v, effective_print_temp)
        cmd += ["-s", f"{k}={_format_setting_value(resolved_v)}"]

    # --- Infill Settings (H1 Pass-Through) ---
    cmd += [
        "-s", f"infill_sparse_density={config.infill_percent}",
        "-s", f"infill_pattern={config.infill_pattern}",
        "-s", f"infill_line_distance={infill_distance}",
    ]

    # --- Support Settings ---
    if config.support_enabled:
        # CuraEngine's boolean settings expect lowercase "true"/"false"
        # (standard Cura JSON convention) — the Python-capitalized "True"
        # here reproduced a real CuraEngine crash live (2026-08-08):
        # "malloc(): unsorted double linked list corrupted" on a real STL
        # (laptop-stand.stl) with supports enabled, hardened into an
        # actual memory-corruption crash by whatever CuraEngine's support-
        # generation code does when it fails to parse this setting as the
        # boolean it expects.
        cmd += ["-s", "support_enable=true"]
        if config.support_angle is not None:
            cmd += ["-s", f"support_angle={config.support_angle}"]
        # Global scope too, for single-extruder machines — see the matching
        # per-extruder override above for why this needs both.
        cmd += ["-s", "support_z_seam_away_from_model=true"]

    # --- Speed Override ---
    if config.speed_print is not None:
        cmd += ["-s", f"speed_print={config.speed_print}"]

    # --- Material Extra Overrides ---
    for k, v in config.material_overrides.items():
        cmd += ["-s", f"{k}={_format_setting_value(v)}"]

    # --- Explicit Caller Overrides ---
    for k, v in config.explicit_overrides.items():
        cmd += ["-s", f"{k}={_format_setting_value(v)}"]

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
