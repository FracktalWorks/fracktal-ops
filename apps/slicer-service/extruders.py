"""
Extruder Definition Mapping & Auto-Selector Module
=================================================
Maps printer models to their respective Cura extruder definitions (.def.json),
super-config (fdmextruder.def.json), and nozzle variant configs (.inst.cfg).

Extruder Architecture Categories:
  1. BASE (Single Extruder):
     - Models: volterra 300 alf, snowflake, julia 200, julia 250, julia advanced,
               julia extended, julia intermediate, julia plus, julia pro single abl,
               dragon 400, dragon 500, dragon 700
     - Definitions: [base_fracktal_extruder_0.def.json] (Position 0, Primary)
  2. IDEX (Independent Dual Extruder):
     - Models: twin dragon 300, twin dragon 400, twin dragon 600, twin dragon 600 x 300
     - Definitions: [base_fracktal_idex_extruder_0.def.json, base_fracktal_idex_extruder_1.def.json]
       (0: Primary, 1: Secondary)
  3. DUAL (Shared Dual Extruder):
     - Models: volterra 400 dual, julia pro dual abl
     - Definitions: [base_fracktal_dual_extruder_0.def.json, base_fracktal_dual_extruder_1.def.json]
       (0: Primary, 1: Secondary)

Super Config:
  - resources/process/FDM/fdmextruder.def.json (inherited by all extruder trains)
"""

from __future__ import annotations

import json
import logging
import os
import configparser
from dataclasses import dataclass, field
from enum import Enum
from typing import Any

from nozzle_selector import select_nozzle

logger = logging.getLogger("uvicorn")


class ExtruderType(str, Enum):
    BASE = "base"
    IDEX = "idex"
    DUAL = "dual"


@dataclass(frozen=True)
class ExtruderTrainConfig:
    position: int
    extruder_nr: int
    name: str
    is_primary: bool
    definition_filename: str
    definition_path: str
    variant_relative_path: str
    variant_path: str
    variant_settings: dict[str, str]
    nozzle_size_mm: float
    material_diameter: float
    nozzle_offset_x: float
    nozzle_offset_y: float
    start_code: str
    end_code: str


def _parse_variant_settings(file_path: str) -> dict[str, str]:
    """Parses key-value pairs from the [values] section of a variant .inst.cfg file."""
    if not os.path.isfile(file_path):
        return {}
    cfg = configparser.ConfigParser()
    cfg.optionxform = str  # Preserve casing of keys
    try:
        cfg.read(file_path, encoding="utf-8")
        if "values" in cfg:
            return dict(cfg["values"])
    except Exception:
        pass
    return {}


@dataclass(frozen=True)
class ResolvedExtruderSetup:
    printer_model: str
    canonical_name: str
    family: str
    extruder_type: ExtruderType
    machine_definition_path: str
    super_config_filename: str
    super_config_path: str
    extruders: list[ExtruderTrainConfig]


# ---------------------------------------------------------------------------
# Printer Model Specs & Extruder Mappings
# ---------------------------------------------------------------------------

@dataclass(frozen=True)
class ModelMetadata:
    canonical_name: str
    family: str
    family_dir: str
    def_filename: str
    variant_dir: str
    variant_prefix: str
    extruder_type: ExtruderType


# All 18 printer models categorized by extruder type
MODEL_REGISTRY: dict[str, ModelMetadata] = {
    # ── 1. BASE (Single Extruder) ──
    "volterra_300_alf": ModelMetadata(
        canonical_name="Volterra 300 Alf",
        family="Volterra",
        family_dir="Volterra",
        def_filename="volterra_300_alf.def.json",
        variant_dir="Volterra 300 Alf",
        variant_prefix="volterra_300_alf",
        extruder_type=ExtruderType.BASE,
    ),
    "snowflake": ModelMetadata(
        canonical_name="Snowflake",
        family="Snowflake",
        family_dir="Snowflake",
        def_filename="snowflake.def.json",
        variant_dir="Snowflake",
        variant_prefix="snowflake",
        extruder_type=ExtruderType.BASE,
    ),
    "julia_200": ModelMetadata(
        canonical_name="Julia 200",
        family="Julia",
        family_dir="Julia",
        def_filename="julia_200.def.json",
        variant_dir="Julia 200",
        variant_prefix="julia_200",
        extruder_type=ExtruderType.BASE,
    ),
    "julia_250": ModelMetadata(
        canonical_name="Julia 250",
        family="Julia",
        family_dir="Julia",
        def_filename="julia_250.def.json",
        variant_dir="Julia 250",
        variant_prefix="julia_250",
        extruder_type=ExtruderType.BASE,
    ),
    "julia_advanced": ModelMetadata(
        canonical_name="Julia Advanced",
        family="Julia",
        family_dir="Julia",
        def_filename="julia_advanced.def.json",
        variant_dir="Julia Advanced",
        variant_prefix="julia_advanced",
        extruder_type=ExtruderType.BASE,
    ),
    "julia_extended": ModelMetadata(
        canonical_name="Julia Extended",
        family="Julia",
        family_dir="Julia",
        def_filename="julia_extended.def.json",
        variant_dir="Julia Extended",
        variant_prefix="julia_extended",
        extruder_type=ExtruderType.BASE,
    ),
    "julia_intermediate": ModelMetadata(
        canonical_name="Julia Intermediate",
        family="Julia",
        family_dir="Julia",
        def_filename="julia_intermediate.def.json",
        variant_dir="Julia Intermediate",
        variant_prefix="julia_intermediate",
        extruder_type=ExtruderType.BASE,
    ),
    "julia_plus": ModelMetadata(
        canonical_name="Julia Plus",
        family="Julia",
        family_dir="Julia",
        def_filename="julia_plus.def.json",
        variant_dir="Julia Plus",
        variant_prefix="julia_plus",
        extruder_type=ExtruderType.BASE,
    ),
    "julia_pro_single": ModelMetadata(
        canonical_name="Julia Pro Single ABL",
        family="Julia",
        family_dir="Julia",
        def_filename="julia_pro_single.def.json",
        variant_dir="Julia Pro Single",
        variant_prefix="julia_pro_single",
        extruder_type=ExtruderType.BASE,
    ),
    "dragon_400": ModelMetadata(
        canonical_name="Dragon 400",
        family="Dragon",
        family_dir="Dragon",
        def_filename="dragon_400.def.json",
        variant_dir="Dragon 400",
        variant_prefix="dragon_400",
        extruder_type=ExtruderType.BASE,
    ),
    "dragon_500": ModelMetadata(
        canonical_name="Dragon 500",
        family="Dragon",
        family_dir="Dragon",
        def_filename="dragon_500.def.json",
        variant_dir="Dragon 500",
        variant_prefix="dragon_500",
        extruder_type=ExtruderType.BASE,
    ),
    "dragon_700": ModelMetadata(
        canonical_name="Dragon 700",
        family="Dragon",
        family_dir="Dragon",
        def_filename="dragon_700.def.json",
        variant_dir="Dragon 700",
        variant_prefix="dragon_700",
        extruder_type=ExtruderType.BASE,
    ),

    # ── 2. IDEX (Independent Dual Extruder) ──
    "twin_dragon_300": ModelMetadata(
        canonical_name="Twin Dragon 300",
        family="Twin Dragon",
        family_dir="Twin-Dragon",
        def_filename="twin_dragon_300.def.json",
        variant_dir="Twin Dragon 300",
        variant_prefix="twin_dragon_300",
        extruder_type=ExtruderType.IDEX,
    ),
    "twin_dragon_400": ModelMetadata(
        canonical_name="Twin Dragon 400",
        family="Twin Dragon",
        family_dir="Twin-Dragon",
        def_filename="twin_dragon_400.def.json",
        variant_dir="Twin Dragon 400",
        variant_prefix="twin_dragon_400",
        extruder_type=ExtruderType.IDEX,
    ),
    "twin_dragon_600": ModelMetadata(
        canonical_name="Twin Dragon 600",
        family="Twin Dragon",
        family_dir="Twin-Dragon",
        def_filename="twin_dragon_600.def.json",
        variant_dir="Twin Dragon 600",
        variant_prefix="twin_dragon_600",
        extruder_type=ExtruderType.IDEX,
    ),
    "twin_dragon_600x300": ModelMetadata(
        canonical_name="Twin Dragon 600 x 300",
        family="Twin Dragon",
        family_dir="Twin-Dragon",
        def_filename="twin_dragon_600x300.def.json",
        variant_dir="Twin Dragon 600x300",
        variant_prefix="twin_dragon_600x300",
        extruder_type=ExtruderType.IDEX,
    ),

    # ── 3. DUAL (Shared Dual Extruder) ──
    "volterra_dual": ModelMetadata(
        canonical_name="Volterra 400 Dual",
        family="Volterra",
        family_dir="Volterra",
        def_filename="volterra_dual.def.json",
        variant_dir="Volterra 400",
        variant_prefix="volterra_dual",
        extruder_type=ExtruderType.DUAL,
    ),
    "julia_pro_dual": ModelMetadata(
        canonical_name="Julia Pro Dual ABL",
        family="Julia",
        family_dir="Julia",
        def_filename="julia_pro_dual.def.json",
        variant_dir="Julia Pro Dual",
        variant_prefix="julia_pro_dual",
        extruder_type=ExtruderType.DUAL,
    ),
}

# Normalization mapping for flexible user input
_MODEL_NORMALIZATION_MAP: dict[str, str] = {
    # Base models
    "volterra 300 alf": "volterra_300_alf",
    "volterra 300": "volterra_300_alf",
    "volterra_300_alf": "volterra_300_alf",
    "volterra_300": "volterra_300_alf",
    "volterra": "volterra_300_alf",
    "snowflake": "snowflake",
    "julia 200": "julia_200",
    "julia_200": "julia_200",
    "julia": "julia_200",
    "julia 250": "julia_250",
    "julia_250": "julia_250",
    "julia advanced": "julia_advanced",
    "julia_advanced": "julia_advanced",
    "julia extended": "julia_extended",
    "julia_extended": "julia_extended",
    "julia intermediate": "julia_intermediate",
    "julia_intermediate": "julia_intermediate",
    "julia plus": "julia_plus",
    "julia_plus": "julia_plus",
    "julia pro single abl": "julia_pro_single",
    "julia pro single": "julia_pro_single",
    "julia_pro_single": "julia_pro_single",
    "julia_pro_single_abl": "julia_pro_single",
    "julia pro": "julia_pro_single",
    "julia_pro": "julia_pro_single",
    "dragon 400": "dragon_400",
    "dragon_400": "dragon_400",
    "dragon": "dragon_400",
    "dragon 500": "dragon_500",
    "dragon_500": "dragon_500",
    "dragon 700": "dragon_700",
    "dragon_700": "dragon_700",

    # IDEX models
    "twin dragon 300": "twin_dragon_300",
    "twin_dragon_300": "twin_dragon_300",
    "twin dragon": "twin_dragon_300",
    "twin_dragon": "twin_dragon_300",
    "twin-dragon": "twin_dragon_300",
    "twindragon": "twin_dragon_300",
    "twin dragon 400": "twin_dragon_400",
    "twin_dragon_400": "twin_dragon_400",
    "twin dragon 600": "twin_dragon_600",
    "twin_dragon_600": "twin_dragon_600",
    "twin dragon 600 x 300": "twin_dragon_600x300",
    "twin dragon 600x300": "twin_dragon_600x300",
    "twin_dragon_600x300": "twin_dragon_600x300",
    "twin_dragon_600_x_300": "twin_dragon_600x300",

    # Dual models
    "volterra 400 dual": "volterra_dual",
    "volterra 400": "volterra_dual",
    "volterra dual": "volterra_dual",
    "volterra_dual": "volterra_dual",
    "volterra_400_dual": "volterra_dual",
    "julia pro dual abl": "julia_pro_dual",
    "julia pro dual": "julia_pro_dual",
    "julia_pro_dual": "julia_pro_dual",
    "julia_pro_dual_abl": "julia_pro_dual",
}

# Extruder definition filename mapping per architecture type
EXTRUDER_DEF_FILES: dict[ExtruderType, list[str]] = {
    ExtruderType.BASE: [
        "base_fracktal_extruder_0.def.json",
    ],
    ExtruderType.IDEX: [
        "base_fracktal_idex_extruder_0.def.json",
        "base_fracktal_idex_extruder_1.def.json",
    ],
    ExtruderType.DUAL: [
        "base_fracktal_dual_extruder_0.def.json",
        "base_fracktal_dual_extruder_1.def.json",
    ],
}


# ---------------------------------------------------------------------------
# Path Helper Functions
# ---------------------------------------------------------------------------

def get_base_resources_dir() -> str:
    """Locates the base resources directory of slicer-service."""
    current_dir = os.path.dirname(os.path.abspath(__file__))
    resources_dir = os.path.join(current_dir, "resources")
    if os.path.isdir(resources_dir):
        return resources_dir

    container_resources = "/app/resources"
    if os.path.isdir(container_resources):
        return container_resources

    return resources_dir


def get_extruders_dir(base_dir: str | None = None) -> str:
    """Returns the absolute path to resources/profiles/Extruders/."""
    root = base_dir or get_base_resources_dir()
    extruders_dir = os.path.join(root, "profiles", "Extruders")
    if not os.path.isdir(extruders_dir):
        # Fallback to direct Extruders if running in flat profiles directory
        flat_extruders = os.path.join(root, "Extruders")
        if os.path.isdir(flat_extruders):
            return flat_extruders
    return extruders_dir


def get_super_config_path(base_dir: str | None = None) -> str:
    """
    Returns the absolute path to the root fdmextruder.def.json super-config.
    """
    root = base_dir or get_base_resources_dir()
    super_config = os.path.join(root, "process", "FDM", "fdmextruder.def.json")
    if os.path.isfile(super_config):
        return os.path.abspath(super_config)

    # Fallback to direct process/ or profiles/ location
    direct = os.path.join(root, "FDM", "fdmextruder.def.json")
    if os.path.isfile(direct):
        return os.path.abspath(direct)

    return os.path.abspath(super_config)


# ---------------------------------------------------------------------------
# Definition JSON Parser Helper
# ---------------------------------------------------------------------------

def parse_extruder_overrides(def_path: str) -> dict[str, Any]:
    """
    Parses overrides from an extruder .def.json file.
    Extracts extruder_nr, material_diameter, nozzle offsets, start and end codes.
    """
    if not os.path.isfile(def_path):
        raise FileNotFoundError(f"Extruder definition file not found: {def_path}")

    logger.debug("[DEBUG-CHAIN] Reading definition file: %s", def_path)
    with open(def_path, "r", encoding="utf-8") as f:
        data = json.load(f)

    logger.debug("[DEBUG-CHAIN] File declares inherits: %s", data.get('inherits'))
    overrides = data.get("overrides", {})
    result: dict[str, Any] = {
        "name": data.get("name", "Extruder"),
        "extruder_nr": 0,
        "material_diameter": 1.75,
        "nozzle_offset_x": 0.0,
        "nozzle_offset_y": 0.0,
        "start_code": "",
        "end_code": "",
    }

    if "extruder_nr" in overrides:
        nr_entry = overrides["extruder_nr"]
        result["extruder_nr"] = int(nr_entry.get("default_value", nr_entry.get("value", 0)))

    if "material_diameter" in overrides:
        mat_entry = overrides["material_diameter"]
        result["material_diameter"] = float(mat_entry.get("default_value", mat_entry.get("value", 1.75)))

    if "machine_nozzle_offset_x" in overrides:
        x_entry = overrides["machine_nozzle_offset_x"]
        result["nozzle_offset_x"] = float(x_entry.get("default_value", x_entry.get("value", 0.0)))

    if "machine_nozzle_offset_y" in overrides:
        y_entry = overrides["machine_nozzle_offset_y"]
        result["nozzle_offset_y"] = float(y_entry.get("default_value", y_entry.get("value", 0.0)))

    if "machine_extruder_start_code" in overrides:
        sc_entry = overrides["machine_extruder_start_code"]
        result["start_code"] = str(sc_entry.get("default_value", sc_entry.get("value", "")))

    if "machine_extruder_end_code" in overrides:
        ec_entry = overrides["machine_extruder_end_code"]
        result["end_code"] = str(ec_entry.get("default_value", ec_entry.get("value", "")))

    logger.debug("[DEBUG-CHAIN] Settings keys extracted from this file: %s", list(result.keys()))
    logger.debug("[DEBUG-CHAIN] Total merged settings count so far: %d", len(result))

    return result


# ---------------------------------------------------------------------------
# Core Extruder Selector & Mapping Function
# ---------------------------------------------------------------------------

def normalize_printer_model(raw_input: str | None) -> str:
    """
    Normalizes raw printer ID or model string into a canonical model key.
    Raises ValueError('Invalid Printer_id') if not recognized.
    """
    if not raw_input or not isinstance(raw_input, str):
        raise ValueError("Invalid Printer_id")

    cleaned = raw_input.strip().lower().replace("-", " ")
    # Replace multiple spaces with single space
    cleaned = " ".join(cleaned.split())

    if cleaned not in _MODEL_NORMALIZATION_MAP:
        raise ValueError(f"Invalid Printer_id: '{raw_input}'")

    return _MODEL_NORMALIZATION_MAP[cleaned]


def resolve_variant_path(
    model_meta: ModelMetadata,
    nozzle_size_mm: float,
    profiles_root: str,
) -> tuple[str, str]:
    """
    Resolves the variant .inst.cfg relative and absolute path for a printer model and nozzle diameter.
    
    Returns:
        (variant_relative_path, variant_absolute_path)
    """
    variants_dir = os.path.join(profiles_root, model_meta.family_dir, "Variants", model_meta.variant_dir)
    if not os.path.isdir(variants_dir):
        raise FileNotFoundError(
            f"Variants directory for model '{model_meta.canonical_name}' not found at: {variants_dir}"
        )

    # Format nozzle string (e.g., 0.25 -> '0.25', 0.4 -> '0.4', 1.0 -> '1.0')
    nozzle_str = f"{nozzle_size_mm:g}" if nozzle_size_mm != 0.4 else "0.4"
    if nozzle_size_mm == 1.0:
        nozzle_str = "1.0"

    expected_filename = f"{model_meta.variant_prefix}_model_{nozzle_str}.inst.cfg"
    candidate_path = os.path.join(variants_dir, expected_filename)

    if os.path.isfile(candidate_path):
        rel_path = os.path.join(model_meta.variant_dir, expected_filename)
        return rel_path, os.path.abspath(candidate_path)

    # If exact match not found, check all available variants for this model
    available_files = [f for f in os.listdir(variants_dir) if f.endswith(".inst.cfg")]
    if not available_files:
        raise FileNotFoundError(f"No variant configuration files found in: {variants_dir}")

    # Fallback to default 0.4mm variant if available
    default_04 = f"{model_meta.variant_prefix}_model_0.4.inst.cfg"
    if default_04 in available_files:
        return os.path.join(model_meta.variant_dir, default_04), os.path.abspath(os.path.join(variants_dir, default_04))

    # Fallback to first available variant
    fallback_file = sorted(available_files)[0]
    return os.path.join(model_meta.variant_dir, fallback_file), os.path.abspath(os.path.join(variants_dir, fallback_file))


def resolve_extruder_setup(
    printer_id: str,
    quality_tier: str | None = None,
    layer_height_mm: float | None = None,
    nozzle_size_mm: float | None = None,
    base_resources_dir: str | None = None,
) -> ResolvedExtruderSetup:
    """
    Resolves the complete extruder configuration train(s) for a given printer model
    and auto-selected or explicit nozzle variant.

    Args:
        printer_id: Name or ID of the printer (e.g. 'Julia 200', 'Twin Dragon 300', 'Volterra Dual').
        quality_tier: Quality tier (e.g. 'ultra', 'high', 'normal', 'low').
        layer_height_mm: Target layer height in mm.
        nozzle_size_mm: Explicit nozzle diameter in mm (if None, auto-selected from quality/layer height).
        base_resources_dir: Optional root path to resources/.

    Returns:
        ResolvedExtruderSetup containing all extruder train configurations,
        super-config path, and architecture classification.
    """
    model_key = normalize_printer_model(printer_id)
    model_meta = MODEL_REGISTRY[model_key]

    resources_root = base_resources_dir or get_base_resources_dir()
    profiles_root = os.path.join(resources_root, "profiles")
    extruders_dir = get_extruders_dir(resources_root)
    super_config_path = get_super_config_path(resources_root)

    if not os.path.isfile(super_config_path):
        raise FileNotFoundError(f"Extruder super-config fdmextruder.def.json not found at: {super_config_path}")

    # 1. Determine optimal nozzle size
    resolved_nozzle_mm: float
    if nozzle_size_mm is not None:
        resolved_nozzle_mm = nozzle_size_mm
    else:
        # Use default 'normal' tier if neither quality nor layer_height is passed
        tier = quality_tier if quality_tier or layer_height_mm is not None else "normal"
        nozzle_selection = select_nozzle(quality_tier=tier, layer_height_mm=layer_height_mm)
        resolved_nozzle_mm = nozzle_selection.nozzle_size_mm

    # 2. Resolve variant path for this printer and nozzle size
    variant_rel, variant_abs = resolve_variant_path(model_meta, resolved_nozzle_mm, profiles_root)

    # 3. Resolve extruder definition files for this extruder architecture type
    def_filenames = EXTRUDER_DEF_FILES[model_meta.extruder_type]
    extruder_trains: list[ExtruderTrainConfig] = []

    for idx, def_filename in enumerate(def_filenames):
        def_path = os.path.join(extruders_dir, def_filename)
        if not os.path.isfile(def_path):
            raise FileNotFoundError(
                f"Extruder definition '{def_filename}' for model '{model_meta.canonical_name}' not found at: {def_path}"
            )

        # Parse overrides from definition JSON
        parsed_config = parse_extruder_overrides(def_path)
        
        # Parse the hardware properties from the chosen variant profile
        variant_settings = _parse_variant_settings(variant_abs)

        train = ExtruderTrainConfig(
            position=idx,
            extruder_nr=parsed_config["extruder_nr"],
            name=parsed_config["name"],
            is_primary=(idx == 0),
            definition_filename=def_filename,
            definition_path=os.path.abspath(def_path),
            variant_relative_path=variant_rel,
            variant_path=variant_abs,
            variant_settings=variant_settings,
            nozzle_size_mm=resolved_nozzle_mm,
            material_diameter=parsed_config["material_diameter"],
            nozzle_offset_x=parsed_config["nozzle_offset_x"],
            nozzle_offset_y=parsed_config["nozzle_offset_y"],
            start_code=parsed_config["start_code"],
            end_code=parsed_config["end_code"],
        )
        extruder_trains.append(train)

    def_subfolder = os.path.join(profiles_root, model_meta.family_dir, "Definition", model_meta.def_filename)
    if os.path.isfile(def_subfolder):
        machine_def_path = os.path.abspath(def_subfolder)
    else:
        machine_def_path = os.path.abspath(
            os.path.join(profiles_root, model_meta.family_dir, model_meta.def_filename)
        )

    return ResolvedExtruderSetup(
        printer_model=model_key,
        canonical_name=model_meta.canonical_name,
        family=model_meta.family,
        extruder_type=model_meta.extruder_type,
        machine_definition_path=machine_def_path,
        super_config_filename="fdmextruder.def.json",
        super_config_path=super_config_path,
        extruders=extruder_trains,
    )
