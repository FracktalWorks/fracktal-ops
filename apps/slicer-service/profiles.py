"""
Printer profile and definition path filtration module
=====================================================
Validates printer_id against the allowed printer families and model variants:
- Julia: [Julia, julia_200, julia_250, julia_advanced, julia_extended, julia_intermediate, julia_plus, julia_pro, julia_pro_dual, julia_pro_single]
- Dragon: [Dragon, dragon_400, dragon_500, dragon_700]
- Twin Dragon: [Twin Dragon, twin_dragon_300, twin_dragon_400, twin_dragon_600, twin_dragon_600x300]
- Volterra: [Volterra, volterra_300_alf, volterra_dual]
- Snowflake: [Snowflake, snowflake]

Resolves the corresponding printer definition (.def.json) and variant (.inst.cfg) paths.
"""

import os
from dataclasses import dataclass


@dataclass(frozen=True)
class ResolvedPrinterProfile:
    printer_id: str
    family: str
    directory_name: str
    definition_filename: str
    definition_path: str
    variant_relative_path: str
    variant_path: str


# Canonical family definitions and default paths (used when a family name is given)
FAMILY_DEFAULTS: dict[str, dict[str, str]] = {
    "Julia": {
        "dir_name": "Julia",
        "default_def": "julia_200.def.json",
        "default_variant": "Julia 200/julia_200_model_0.4.inst.cfg",
    },
    "Dragon": {
        "dir_name": "Dragon",
        "default_def": "dragon_400.def.json",
        "default_variant": "Dragon 400/dragon_400_model_0.4.inst.cfg",
    },
    "Snowflake": {
        "dir_name": "Snowflake",
        "default_def": "snowflake.def.json",
        "default_variant": "Snowflake/snowflake_model_0.4.inst.cfg",
    },
    "Twin Dragon": {
        "dir_name": "Twin-Dragon",
        "default_def": "twin_dragon_300.def.json",
        "default_variant": "Twin Dragon 300/twin_dragon_300_model_0.4.inst.cfg",
    },
    "Volterra": {
        "dir_name": "Volterra",
        "default_def": "volterra_300_alf.def.json",
        "default_variant": "Volterra 300 Alf/volterra_300_alf_model_0.4.inst.cfg",
    },
}

# Specific model definitions and default variants (used when a specific model variant is given)
MODEL_PROFILES: dict[str, dict[str, str]] = {
    # Julia family
    "julia_200": {
        "family": "Julia",
        "dir_name": "Julia",
        "def_filename": "julia_200.def.json",
        "default_variant": "Julia 200/julia_200_model_0.4.inst.cfg",
    },
    "julia_250": {
        "family": "Julia",
        "dir_name": "Julia",
        "def_filename": "julia_250.def.json",
        "default_variant": "Julia 250/julia_250_model_0.4.inst.cfg",
    },
    "julia_advanced": {
        "family": "Julia",
        "dir_name": "Julia",
        "def_filename": "julia_advanced.def.json",
        "default_variant": "Julia Advanced/julia_advanced_model_0.4.inst.cfg",
    },
    "julia_extended": {
        "family": "Julia",
        "dir_name": "Julia",
        "def_filename": "julia_extended.def.json",
        "default_variant": "Julia Extended/julia_extended_model_0.4.inst.cfg",
    },
    "julia_intermediate": {
        "family": "Julia",
        "dir_name": "Julia",
        "def_filename": "julia_intermediate.def.json",
        "default_variant": "Julia Intermediate/julia_intermediate_model_0.4.inst.cfg",
    },
    "julia_plus": {
        "family": "Julia",
        "dir_name": "Julia",
        "def_filename": "julia_plus.def.json",
        "default_variant": "Julia Plus/julia_plus_model_0.4.inst.cfg",
    },
    "julia_pro_single": {
        "family": "Julia",
        "dir_name": "Julia",
        "def_filename": "julia_pro_single.def.json",
        "default_variant": "Julia Pro Single/julia_pro_single_model_0.4.inst.cfg",
    },
    "julia_pro_dual": {
        "family": "Julia",
        "dir_name": "Julia",
        "def_filename": "julia_pro_dual.def.json",
        "default_variant": "Julia Pro Dual/julia_pro_dual_model_0.4.inst.cfg",
    },

    # Dragon family
    "dragon_400": {
        "family": "Dragon",
        "dir_name": "Dragon",
        "def_filename": "dragon_400.def.json",
        "default_variant": "Dragon 400/dragon_400_model_0.4.inst.cfg",
    },
    "dragon_500": {
        "family": "Dragon",
        "dir_name": "Dragon",
        "def_filename": "dragon_500.def.json",
        "default_variant": "Dragon 500/dragon_500_model_0.4.inst.cfg",
    },
    "dragon_700": {
        "family": "Dragon",
        "dir_name": "Dragon",
        "def_filename": "dragon_700.def.json",
        "default_variant": "Dragon 700/dragon_700_model_0.4.inst.cfg",
    },

    # Twin Dragon family
    "twin_dragon_300": {
        "family": "Twin Dragon",
        "dir_name": "Twin-Dragon",
        "def_filename": "twin_dragon_300.def.json",
        "default_variant": "Twin Dragon 300/twin_dragon_300_model_0.4.inst.cfg",
    },
    "twin_dragon_400": {
        "family": "Twin Dragon",
        "dir_name": "Twin-Dragon",
        "def_filename": "twin_dragon_400.def.json",
        "default_variant": "Twin Dragon 400/twin_dragon_400_model_0.4.inst.cfg",
    },
    "twin_dragon_600": {
        "family": "Twin Dragon",
        "dir_name": "Twin-Dragon",
        "def_filename": "twin_dragon_600.def.json",
        "default_variant": "Twin Dragon 600/twin_dragon_600_model_0.4.inst.cfg",
    },
    "twin_dragon_600x300": {
        "family": "Twin Dragon",
        "dir_name": "Twin-Dragon",
        "def_filename": "twin_dragon_600x300.def.json",
        "default_variant": "Twin Dragon 600x300/twin_dragon_600x300_model_0.4.inst.cfg",
    },

    # Volterra family
    "volterra_300_alf": {
        "family": "Volterra",
        "dir_name": "Volterra",
        "def_filename": "volterra_300_alf.def.json",
        "default_variant": "Volterra 300 Alf/volterra_300_alf_model_0.4.inst.cfg",
    },
    "volterra_dual": {
        "family": "Volterra",
        "dir_name": "Volterra",
        "def_filename": "volterra_dual.def.json",
        "default_variant": "Volterra 400/volterra_dual_model_0.4.inst.cfg",
    },

    # Snowflake family
    "snowflake": {
        "family": "Snowflake",
        "dir_name": "Snowflake",
        "def_filename": "snowflake.def.json",
        "default_variant": "Snowflake/snowflake_model_0.4.inst.cfg",
    },
}

# Normalization map for both family names and model variants
_NORMALIZATION_MAP: dict[str, str] = {
    # Families
    "julia": "Julia",
    "dragon": "Dragon",
    "snowflake": "Snowflake",
    "twin dragon": "Twin Dragon",
    "twin-dragon": "Twin Dragon",
    "twin_dragon": "Twin Dragon",
    "twindragon": "Twin Dragon",
    "volterra": "Volterra",

    # Julia models
    "julia 200": "julia_200",
    "julia_200": "julia_200",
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
    "julia pro": "julia_pro_single",
    "julia_pro": "julia_pro_single",
    "julia pro single": "julia_pro_single",
    "julia_pro_single": "julia_pro_single",
    "julia pro single abl": "julia_pro_single",
    "julia_pro_single_abl": "julia_pro_single",
    "julia pro dual": "julia_pro_dual",
    "julia_pro_dual": "julia_pro_dual",
    "julia pro dual abl": "julia_pro_dual",
    "julia_pro_dual_abl": "julia_pro_dual",

    # Dragon models
    "dragon 400": "dragon_400",
    "dragon_400": "dragon_400",
    "dragon 500": "dragon_500",
    "dragon_500": "dragon_500",
    "dragon 700": "dragon_700",
    "dragon_700": "dragon_700",

    # Twin Dragon models
    "twin dragon 300": "twin_dragon_300",
    "twin_dragon_300": "twin_dragon_300",
    "twin dragon 400": "twin_dragon_400",
    "twin_dragon_400": "twin_dragon_400",
    "twin dragon 600": "twin_dragon_600",
    "twin_dragon_600": "twin_dragon_600",
    "twin dragon 600 x 300": "twin_dragon_600x300",
    "twin dragon 600x300": "twin_dragon_600x300",
    "twin_dragon_600x300": "twin_dragon_600x300",
    "twin_dragon_600_x_300": "twin_dragon_600x300",

    # Volterra models
    "volterra 300 alf": "volterra_300_alf",
    "volterra 300": "volterra_300_alf",
    "volterra_300_alf": "volterra_300_alf",
    "volterra_300": "volterra_300_alf",
    "volterra 400 dual": "volterra_dual",
    "volterra 400": "volterra_dual",
    "volterra dual": "volterra_dual",
    "volterra_dual": "volterra_dual",
    "volterra_400_dual": "volterra_dual",
}


def get_profiles_base_dir() -> str:
    """
    Locates the base profiles directory.
    Checks environment variable PROFILES_DIR, then local resources/profiles,
    and falls back to /app/profiles if running in a container.
    """
    if "PROFILES_DIR" in os.environ and os.path.isdir(os.environ["PROFILES_DIR"]):
        return os.path.abspath(os.environ["PROFILES_DIR"])

    current_dir = os.path.dirname(os.path.abspath(__file__))
    resources_profiles = os.path.join(current_dir, "resources", "profiles")
    if os.path.isdir(resources_profiles):
        return resources_profiles

    local_profiles = os.path.join(current_dir, "profiles")
    if os.path.isdir(local_profiles):
        return local_profiles

    container_profiles = "/app/profiles"
    if os.path.isdir(container_profiles):
        return container_profiles

    # Default fallback to resources/profiles relative to this file
    return resources_profiles


def validate_printer_id(raw_printer_id: str | None) -> str:
    """
    Validates that printer_id is a non-empty string within the allowed whitelist:
    - Families: [Julia, Dragon, Twin Dragon, Snowflake, Volterra]
    - Specific Models: [julia_200, julia_250, julia_advanced, julia_extended,
                        julia_intermediate, julia_plus, julia_pro_single, julia_pro_dual,
                        dragon_400, dragon_500, dragon_700,
                        twin_dragon_300, twin_dragon_400, twin_dragon_600, twin_dragon_600x300,
                        volterra_300_alf, volterra_dual, snowflake]

    Raises ValueError("Invalid Printer_id") if invalid or not found in whitelist.
    """
    if not raw_printer_id or not isinstance(raw_printer_id, str):
        raise ValueError("Invalid Printer_id")

    cleaned = raw_printer_id.strip().lower()
    if cleaned in _NORMALIZATION_MAP:
        return _NORMALIZATION_MAP[cleaned]

    # Try replacing hyphens with spaces (e.g. "twin-dragon-300")
    cleaned_spaces = cleaned.replace("-", " ")
    cleaned_spaces = " ".join(cleaned_spaces.split())
    if cleaned_spaces in _NORMALIZATION_MAP:
        return _NORMALIZATION_MAP[cleaned_spaces]

    raise ValueError("Invalid Printer_id")


def resolve_printer_profile(
    printer_id: str,
    base_dir: str | None = None
) -> ResolvedPrinterProfile:
    """
    Resolves the printer definition (.def.json) and variant (.inst.cfg) for a given printer_id.
    
    1. Validates printer_id against families and specific model variants.
    2. If a family is given, uses that family's default definition and variant.
    3. If a specific model variant is given, uses that exact model's definition and variant.
    4. Locates the files under resources/profiles/<dir_name>/.
    
    Raises:
        ValueError("Invalid Printer_id") on validation failure.
        FileNotFoundError if definition or variant files do not exist on disk.
    """
    canonical_id = validate_printer_id(printer_id)

    if canonical_id in FAMILY_DEFAULTS:
        config = FAMILY_DEFAULTS[canonical_id]
        family = canonical_id
        dir_name = config["dir_name"]
        def_filename = config["default_def"]
        variant_rel_path = config["default_variant"]
    elif canonical_id in MODEL_PROFILES:
        config = MODEL_PROFILES[canonical_id]
        family = config["family"]
        dir_name = config["dir_name"]
        def_filename = config["def_filename"]
        variant_rel_path = config["default_variant"]
    else:
        raise ValueError(f"Invalid Printer_id: '{printer_id}'")

    profiles_root = base_dir or get_profiles_base_dir()
    family_dir = os.path.join(profiles_root, dir_name)

    if not os.path.isdir(family_dir):
        raise FileNotFoundError(
            f"Directory for printer family '{family}' not found at: {family_dir}"
        )

    # 1. Resolve Definition (.def.json) path
    def_dir = os.path.join(family_dir, "Definition")
    def_path = os.path.join(def_dir, def_filename)

    if not os.path.isfile(def_path):
        raise FileNotFoundError(
            f"Definition '{def_filename}' for '{printer_id}' not found at: {def_path}"
        )

    # 2. Resolve Variant (.inst.cfg) path
    variants_dir = os.path.join(family_dir, "Variants")
    variant_path = os.path.join(variants_dir, variant_rel_path)

    if not os.path.isfile(variant_path):
        raise FileNotFoundError(
            f"Variant '{variant_rel_path}' for '{printer_id}' not found at: {variant_path}"
        )

    return ResolvedPrinterProfile(
        printer_id=printer_id,
        family=family,
        directory_name=dir_name,
        definition_filename=def_filename,
        definition_path=os.path.abspath(def_path),
        variant_relative_path=variant_rel_path,
        variant_path=os.path.abspath(variant_path),
    )
