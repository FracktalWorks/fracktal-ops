"""
Printer profile and definition path filtration module
=====================================================
Validates printer_id against the allowed whitelist:
[Julia, Dragon, Twin Dragon, Snowflake, Volterra]
and resolves the corresponding printer definition (.def.json) and variant (.inst.cfg) paths.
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


# Canonical family definitions and default paths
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

# Normalization map for flexible user input
_NORMALIZATION_MAP: dict[str, str] = {
    "julia": "Julia",
    "dragon": "Dragon",
    "snowflake": "Snowflake",
    "twin dragon": "Twin Dragon",
    "twin-dragon": "Twin Dragon",
    "twin_dragon": "Twin Dragon",
    "twindragon": "Twin Dragon",
    "volterra": "Volterra",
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
    [Julia, Dragon, Twin Dragon, Snowflake, Volterra]

    Raises ValueError("Invalid Printer_id") if invalid or not found in whitelist.
    """
    if not raw_printer_id or not isinstance(raw_printer_id, str):
        raise ValueError("Invalid Printer_id")

    cleaned = raw_printer_id.strip().lower()
    if cleaned not in _NORMALIZATION_MAP:
        raise ValueError("Invalid Printer_id")

    return _NORMALIZATION_MAP[cleaned]


def resolve_printer_profile(
    printer_id: str,
    base_dir: str | None = None
) -> ResolvedPrinterProfile:
    """
    Resolves the printer definition (.def.json) and variant (.inst.cfg) for a given printer_id.
    
    1. Validates printer_id against the whitelist [Julia, Dragon, Twin Dragon, Snowflake, Volterra].
    2. Locates the family directory under resources/profiles/.
    3. Finds the default definition in Definition/.
    4. Finds the default variant in Variants/.
    
    Raises:
        ValueError("Invalid Printer_id") on validation failure.
        FileNotFoundError if definition or variant files do not exist on disk.
    """
    canonical_family = validate_printer_id(printer_id)
    config = FAMILY_DEFAULTS[canonical_family]

    profiles_root = base_dir or get_profiles_base_dir()
    family_dir = os.path.join(profiles_root, config["dir_name"])

    if not os.path.isdir(family_dir):
        raise FileNotFoundError(
            f"Directory for printer family '{canonical_family}' not found at: {family_dir}"
        )

    # 1. Resolve Definition (.def.json) path
    def_dir = os.path.join(family_dir, "Definition")
    def_filename = config["default_def"]
    def_path = os.path.join(def_dir, def_filename)

    if not os.path.isfile(def_path):
        raise FileNotFoundError(
            f"Default definition '{def_filename}' for '{canonical_family}' not found at: {def_path}"
        )

    # 2. Resolve Variant (.inst.cfg) path
    variants_dir = os.path.join(family_dir, "Variants")
    variant_rel_path = config["default_variant"]
    variant_path = os.path.join(variants_dir, variant_rel_path)

    if not os.path.isfile(variant_path):
        raise FileNotFoundError(
            f"Default variant '{variant_rel_path}' for '{canonical_family}' not found at: {variant_path}"
        )

    return ResolvedPrinterProfile(
        printer_id=printer_id,
        family=canonical_family,
        directory_name=config["dir_name"],
        definition_filename=def_filename,
        definition_path=os.path.abspath(def_path),
        variant_relative_path=variant_rel_path,
        variant_path=os.path.abspath(variant_path),
    )
