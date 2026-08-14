"""
Fracktal Materials & Quality Configuration Resolver
===================================================
Resolves Fracktal Works materials, physical defaults (print/bed temperatures, density),
global quality profiles, and material-specific quality profiles per nozzle diameter.
Strictly excludes generic materials.
"""

import os
import re
import configparser
import logging
from dataclasses import dataclass, field
from typing import Optional, Dict, Any

from nozzle_selector import QUALITY_TO_LAYER_HEIGHT

logger = logging.getLogger("uvicorn")

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
QUALITY_ROOT_DIR = os.path.join(BASE_DIR, "resources", "quality", "base_fracktal_printer")


@dataclass(frozen=True)
class FracktalMaterialMeta:
    canonical_key: str
    display_name: str
    dir_name: str
    slug: str
    default_print_temperature: float
    default_bed_temperature: float
    density_g_cm3: float
    aliases: tuple[str, ...] = field(default_factory=tuple)


# Registry of 14 supported Fracktal Works materials
FRACKTAL_MATERIALS: dict[str, FracktalMaterialMeta] = {
    "fracktal_pla_175": FracktalMaterialMeta(
        canonical_key="fracktal_pla_175",
        display_name="PLA",
        dir_name="PLA",
        slug="pla",
        default_print_temperature=190.0,
        default_bed_temperature=60.0,
        density_g_cm3=1.24,
        aliases=("pla", "fracktal_pla", "fracktal-pla", "pla_175", "pla-175"),
    ),
    "fracktal_abs_175": FracktalMaterialMeta(
        canonical_key="fracktal_abs_175",
        display_name="ABS",
        dir_name="ABS",
        slug="abs",
        default_print_temperature=240.0,
        default_bed_temperature=100.0,
        density_g_cm3=1.1,
        aliases=("abs", "fracktal_abs", "fracktal-abs", "abs_175", "abs-175"),
    ),
    "fracktal_cf-nylon_175": FracktalMaterialMeta(
        canonical_key="fracktal_cf-nylon_175",
        display_name="CF-Nylon",
        dir_name="CF-Nylon",
        slug="cf-nylon",
        default_print_temperature=260.0,
        default_bed_temperature=90.0,
        density_g_cm3=1.14,
        aliases=(
            "cf-nylon",
            "cf_nylon",
            "cfnylon",
            "fracktal_cf_nylon",
            "fracktal_cf_nylon_175",
            "fracktal-cf-nylon-175",
            "pa6",
            "fr/pa6",
        ),
    ),
    "fracktal_petg_175": FracktalMaterialMeta(
        canonical_key="fracktal_petg_175",
        display_name="PETG",
        dir_name="PETG",
        slug="petg",
        default_print_temperature=240.0,
        default_bed_temperature=80.0,
        density_g_cm3=1.27,
        aliases=("petg", "fracktal_petg", "fracktal-petg", "petg_175", "petg-175"),
    ),
    "fracktal_pc_175": FracktalMaterialMeta(
        canonical_key="fracktal_pc_175",
        display_name="PC",
        dir_name="PC",
        slug="pc",
        default_print_temperature=270.0,
        default_bed_temperature=110.0,
        density_g_cm3=1.19,
        aliases=("pc", "polycarbonate", "fracktal_pc", "fracktal-pc", "pc_175", "pc-175"),
    ),
    "fracktal_hips_175": FracktalMaterialMeta(
        canonical_key="fracktal_hips_175",
        display_name="HIPS",
        dir_name="HIPS",
        slug="hips",
        default_print_temperature=240.0,
        default_bed_temperature=100.0,
        density_g_cm3=1.24,
        aliases=("hips", "fracktal_hips", "fracktal-hips", "hips_175", "hips-175"),
    ),
    "fracktal_nylon_175": FracktalMaterialMeta(
        canonical_key="fracktal_nylon_175",
        display_name="Nylon",
        dir_name="Nylon",
        slug="nylon",
        default_print_temperature=260.0,
        default_bed_temperature=90.0,
        density_g_cm3=1.14,
        aliases=("nylon", "pa", "fracktal_nylon", "fracktal-nylon", "nylon_175", "nylon-175"),
    ),
    "fracktal_peek_175": FracktalMaterialMeta(
        canonical_key="fracktal_peek_175",
        display_name="PEEK",
        dir_name="PEEK",
        slug="peek",
        default_print_temperature=420.0,
        default_bed_temperature=180.0,
        density_g_cm3=1.30,
        aliases=("peek", "fracktal_peek", "fracktal-peek", "peek_175", "peek-175"),
    ),
    "fracktal_pva_175": FracktalMaterialMeta(
        canonical_key="fracktal_pva_175",
        display_name="PVA",
        dir_name="PVA",
        slug="pva",
        default_print_temperature=230.0,
        # No "heated bed temperature" setting exists in the real material
        # XML at all — its own adhesion_info says to use the build
        # material's bed temp instead (PVA is a soluble support material,
        # never printed alone). 60.0 kept as a reasonable PLA-companion
        # fallback, not a verified real value.
        default_bed_temperature=60.0,
        density_g_cm3=1.23,
        aliases=("pva", "fracktal_pva", "fracktal-pva", "pva_175", "pva-175"),
    ),
    "fracktal_bvoh_175": FracktalMaterialMeta(
        canonical_key="fracktal_bvoh_175",
        display_name="BVOH",
        dir_name="BVOH",
        slug="bvoh",
        default_print_temperature=230.0,
        # Same as PVA above — no real "heated bed temperature" in the XML,
        # its own adhesion_info says to match the build material's bed temp.
        default_bed_temperature=60.0,
        density_g_cm3=1.14,
        aliases=("bvoh", "fracktal_bvoh", "fracktal-bvoh", "bvoh_175", "bvoh-175"),
    ),
    "fracktal_breakaway_175": FracktalMaterialMeta(
        canonical_key="fracktal_breakaway_175",
        display_name="Breakaway",
        dir_name="Breakaway",
        slug="breakaway",
        default_print_temperature=240.0,
        default_bed_temperature=100.0,
        density_g_cm3=1.24,
        aliases=(
            "breakaway",
            "fracktal_breakaway",
            "fracktal-breakaway",
            "breakaway_175",
            "breakaway-175",
        ),
    ),
    "fracktal_tpu85a_175": FracktalMaterialMeta(
        canonical_key="fracktal_tpu85a_175",
        display_name="TPU 85A",
        dir_name="TPU 85A",
        slug="tpu85a",
        default_print_temperature=240.0,
        default_bed_temperature=45.0,
        density_g_cm3=1.22,
        aliases=(
            "tpu 85a",
            "tpu_85a",
            "tpu-85a",
            "tpu85a",
            "fracktal_tpu85a",
            "fracktal_tpu_85a",
            "fracktal_tpu_85a_175",
        ),
    ),
    "fracktal_tpu95a_175": FracktalMaterialMeta(
        canonical_key="fracktal_tpu95a_175",
        display_name="TPU 95A",
        dir_name="TPU 95A",
        slug="tpu95a",
        default_print_temperature=240.0,
        default_bed_temperature=45.0,
        density_g_cm3=1.22,
        aliases=(
            "tpu",
            "fracktal_tpu",
            "fracktal-tpu",
            "fracktal_tpu_175",
            "fracktal-tpu-175",
            "tpu 95a",
            "tpu_95a",
            "tpu-95a",
            "tpu95a",
            "fracktal_tpu95a",
            "fracktal_tpu_95a",
            "fracktal_tpu_95a_175",
        ),
    ),
    "fracktal_ultem9085_175": FracktalMaterialMeta(
        canonical_key="fracktal_ultem9085_175",
        display_name="ULTEM 9085",
        dir_name="ULTEM 9085",
        slug="ultem9085",
        default_print_temperature=410.0,
        default_bed_temperature=140.0,
        density_g_cm3=1.1,
        aliases=(
            "ultem 9085",
            "ultem_9085",
            "ultem-9085",
            "ultem9085",
            "ultem",
            "fracktal_ultem9085",
            "fracktal_ultem_9085",
            "fracktal_ultem_9085_175",
        ),
    ),
    "fracktal_ultem_175": FracktalMaterialMeta(
        canonical_key="fracktal_ultem_175",
        display_name="ULTEM (PEI 1010)",
        dir_name="ULTEM 9085",
        slug="ultem",
        default_print_temperature=380.0,
        default_bed_temperature=140.0,
        density_g_cm3=1.27,
        aliases=(
            "ultem 1010",
            "ultem1010",
            "ultem_1010",
            "pei 1010",
            "fracktal_ultem",
            "fracktal_ultem_175",
            "ultem",
        ),
    ),
}

# Precompute lookup index
_MATERIAL_LOOKUP: dict[str, FracktalMaterialMeta] = {}
_MATERIAL_ALPHANUMERIC_LOOKUP: dict[str, FracktalMaterialMeta] = {}

for _meta in FRACKTAL_MATERIALS.values():
    _MATERIAL_LOOKUP[_meta.canonical_key.lower()] = _meta
    _MATERIAL_ALPHANUMERIC_LOOKUP[re.sub(r"[^a-z0-9]", "", _meta.canonical_key.lower())] = _meta
    for _alias in _meta.aliases:
        _alias_clean = _alias.strip().lower()
        _MATERIAL_LOOKUP[_alias_clean] = _meta
        _MATERIAL_ALPHANUMERIC_LOOKUP[re.sub(r"[^a-z0-9]", "", _alias_clean)] = _meta


def resolve_fracktal_material(raw_key: str | None) -> FracktalMaterialMeta:
    """
    Resolves a raw material string to its FracktalMaterialMeta.
    Strictly rejects generic materials (e.g. 'generic_pla') and unknown keys.
    Gracefully handles Swagger defaults ('string', 'none', empty string) by defaulting to PLA.
    """
    if not raw_key or not isinstance(raw_key, str):
        return FRACKTAL_MATERIALS["fracktal_pla_175"]

    normalized = raw_key.strip().lower()
    if normalized in ("", "string", "none", "null", "undefined"):
        return FRACKTAL_MATERIALS["fracktal_pla_175"]

    if normalized.startswith("generic_") or normalized.startswith("generic-"):
        raise ValueError(
            f"Generic materials are not supported: '{raw_key}'. Please specify a Fracktal material (e.g. 'PLA', 'fracktal_pla_175', 'CF-Nylon')."
        )

    if normalized in _MATERIAL_LOOKUP:
        return _MATERIAL_LOOKUP[normalized]

    # Attempt normalized punctuation match
    slug_key = re.sub(r"[\s_]+", "-", normalized)
    if slug_key in _MATERIAL_LOOKUP:
        return _MATERIAL_LOOKUP[slug_key]

    # Attempt alphanumeric match (e.g. 'fracktal_pla175' -> 'fracktalpla175')
    alpha_key = re.sub(r"[^a-z0-9]", "", normalized)
    if alpha_key in _MATERIAL_ALPHANUMERIC_LOOKUP:
        return _MATERIAL_ALPHANUMERIC_LOOKUP[alpha_key]

    raise ValueError(
        f"Invalid or unsupported Fracktal material_key: '{raw_key}'. "
        f"Supported materials: {list(FRACKTAL_MATERIALS.keys())}"
    )


@dataclass
class ResolvedMaterialQuality:
    material: FracktalMaterialMeta
    quality_tier: str
    nozzle_size_mm: float
    global_quality_path: str
    material_quality_path: Optional[str]
    global_settings: dict[str, str] = field(default_factory=dict)
    material_quality_settings: dict[str, str] = field(default_factory=dict)
    print_temperature: float = 205.0
    bed_temperature: float = 60.0


def _parse_inst_cfg_values(file_path: str) -> dict[str, str]:
    """Parses key-value pairs from the [values] section of an .inst.cfg file."""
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


def resolve_fracktal_material_quality(
    material_key: str,
    quality_tier: str,
    nozzle_size_mm: float,
    quality_root: str = QUALITY_ROOT_DIR,
) -> ResolvedMaterialQuality:
    """
    Resolves both global quality configuration and material-specific quality configuration
    for the given Fracktal material, quality tier, and nozzle size.
    """
    material = resolve_fracktal_material(material_key)
    tier_lower = quality_tier.strip().lower()
    from nozzle_selector import _QUALITY_ALIAS
    canonical_tier = _QUALITY_ALIAS.get(tier_lower, tier_lower)

    if canonical_tier not in QUALITY_TO_LAYER_HEIGHT:
        raise ValueError(
            f"Unsupported quality_tier: '{quality_tier}'. "
            f"Valid tiers: {list(QUALITY_TO_LAYER_HEIGHT.keys())}"
        )

    # 1. Global Quality Profile
    global_cfg_name = f"base_fracktal_printer_global_{canonical_tier}.inst.cfg"
    global_cfg_path = os.path.join(quality_root, global_cfg_name)
    logger.info(f"Searching for global quality profile: {global_cfg_path}")
    if not os.path.isfile(global_cfg_path):
        logger.error(f"Global quality configuration not found: {global_cfg_path}")
        raise FileNotFoundError(f"Global quality configuration not found: {global_cfg_path}")

    logger.info(f"Successfully loaded global quality profile: {global_cfg_path}")
    global_settings = _parse_inst_cfg_values(global_cfg_path)

    # 2. Material-Specific Quality Profile
    # Format nozzle directory: e.g. "Model 0.4 mm", "Model 0.25 mm", "Model 1.0 mm"
    # Note: 0.4 -> "0.4", 0.25 -> "0.25", 1.0 -> "1.0"
    nozzle_str = f"{nozzle_size_mm:g}"
    nozzle_dir_name = f"Model {nozzle_str} mm"
    mat_quality_dir = os.path.join(quality_root, material.dir_name, nozzle_dir_name)

    mat_cfg_path = None
    mat_settings: dict[str, str] = {}

    logger.info(f"Searching for material-specific quality directory: {mat_quality_dir}")
    if os.path.isdir(mat_quality_dir):
        logger.info(f"Found material directory. Searching for suffix '_{canonical_tier}.inst.cfg'...")
        # Search for file matching _{canonical_tier}.inst.cfg
        suffix = f"_{canonical_tier}.inst.cfg"
        for fname in os.listdir(mat_quality_dir):
            if fname.lower().endswith(suffix.lower()):
                mat_cfg_path = os.path.join(mat_quality_dir, fname)
                logger.info(f"Successfully matched material-specific quality profile: {mat_cfg_path}")
                mat_settings = _parse_inst_cfg_values(mat_cfg_path)
                break
        if not mat_cfg_path:
            logger.info(f"No specific '{canonical_tier}' profile found inside {mat_quality_dir}. Falling back to global only.")
    else:
        logger.info(f"Material directory does not exist: {mat_quality_dir}. Falling back to global only.")

    return ResolvedMaterialQuality(
        material=material,
        quality_tier=canonical_tier,
        nozzle_size_mm=nozzle_size_mm,
        global_quality_path=global_cfg_path,
        material_quality_path=mat_cfg_path,
        global_settings=global_settings,
        material_quality_settings=mat_settings,
        print_temperature=material.default_print_temperature,
        bed_temperature=material.default_bed_temperature,
    )
