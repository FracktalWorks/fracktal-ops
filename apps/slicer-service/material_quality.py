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
from functools import lru_cache
from typing import Optional, Dict, Any

from nozzle_selector import QUALITY_TO_LAYER_HEIGHT
logger = logging.getLogger("uvicorn")

# Quality profile base directory is usually apps/slicer-service/resources/quality/base_fracktal_printer
QUALITY_ROOT_DIR = os.environ.get(
    "QUALITY_ROOT_DIR", 
    os.path.join(os.path.dirname(os.path.abspath(__file__)), "resources", "quality", "base_fracktal_printer")
)

@dataclass
class ResolvedMaterialQuality:
    material: Any  # MaterialProfile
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


def _parse_inst_cfg_metadata(file_path: str) -> dict[str, str]:
    """Parses key-value pairs from the [metadata] section of an .inst.cfg file."""
    if not os.path.isfile(file_path):
        return {}

    cfg = configparser.ConfigParser()
    cfg.optionxform = str
    try:
        cfg.read(file_path, encoding="utf-8")
        if "metadata" in cfg:
            return dict(cfg["metadata"])
    except Exception:
        pass
    return {}


@lru_cache(maxsize=256)
def resolve_fracktal_material_quality(
    material_key: str,
    quality_tier: str,
    nozzle_size_mm: float,
    quality_root: str = QUALITY_ROOT_DIR,
) -> ResolvedMaterialQuality:
    """
    Resolves both global quality configuration and material-specific quality configuration
    dynamically by scanning .inst.cfg files.

    Cached (2026-08-17): this walks the full vendored quality tree (290
    .inst.cfg files today) and parses metadata out of candidates until it
    finds a match -- measured ~93ms per call on the real tree, on every
    single /analyze request. The underlying files are vendored, shipped
    with the image, and don't change at runtime, so a plain lru_cache
    keyed on the (small, hashable) arguments is safe -- same tradeoff
    apps/dfm's own analysis_cache.py already makes for the same reason.
    """
    # 1. Resolve physics dynamically from XML files
    from materials import load_material
    material_profile = load_material(material_key)
    
    if material_profile.source == "default":
        raise ValueError(f"Invalid material id: '{material_key}'. No matching XML configuration found.")

    tier_lower = quality_tier.strip().lower()
    from nozzle_selector import _QUALITY_ALIAS
    canonical_tier = _QUALITY_ALIAS.get(tier_lower, tier_lower)

    if canonical_tier not in QUALITY_TO_LAYER_HEIGHT:
        raise ValueError(
            f"Unsupported quality_tier: '{quality_tier}'. "
            f"Valid tiers: {list(QUALITY_TO_LAYER_HEIGHT.keys())}"
        )

    # 2. Global Quality Profile
    global_cfg_name = f"base_fracktal_printer_global_{canonical_tier}.inst.cfg"
    global_cfg_path = os.path.join(quality_root, global_cfg_name)
    logger.info(f"Searching for global quality profile: {global_cfg_path}")
    if not os.path.isfile(global_cfg_path):
        logger.error(f"Global quality configuration not found: {global_cfg_path}")
        raise FileNotFoundError(f"Global quality configuration not found: {global_cfg_path}")

    logger.info(f"Successfully loaded global quality profile: {global_cfg_path}")
    global_settings = _parse_inst_cfg_values(global_cfg_path)

    # 3. Material-Specific Quality Profile
    nozzle_str = f"{nozzle_size_mm:g}"
    expected_variant = f"Model {nozzle_str} mm"
    
    # We must match the material string exactly as it appears in the .inst.cfg metadata
    # The convention is that the .inst.cfg "material" metadata matches the XML filename without extension.
    expected_material_id = material_profile.source.replace(".xml.fdm_material", "")

    mat_cfg_path = None
    mat_settings: dict[str, str] = {}

    logger.info(f"Scanning {quality_root} for material={expected_material_id}, variant={expected_variant}, tier={canonical_tier}")
    
    # Perform a dynamic tree scan
    for root, dirs, files in os.walk(quality_root):
        for fname in files:
            if not fname.lower().endswith(f"_{canonical_tier}.inst.cfg"):
                continue
                 
            path = os.path.join(root, fname)
            metadata = _parse_inst_cfg_metadata(path)
            
            file_material = metadata.get("material", "")
            file_variant = metadata.get("variant", "")
            
            # If the file's internal metadata matches the XML filename and variant size!
            if file_material == expected_material_id and file_variant == expected_variant:
                mat_cfg_path = path
                logger.info(f"Successfully matched material-specific quality profile: {mat_cfg_path}")
                mat_settings = _parse_inst_cfg_values(mat_cfg_path)
                break
                
        if mat_cfg_path:
            break
            
    if not mat_cfg_path:
        logger.info(f"No specific '{canonical_tier}' profile found for material={expected_material_id}. Falling back to global only.")

    return ResolvedMaterialQuality(
        material=material_profile,
        quality_tier=canonical_tier,
        nozzle_size_mm=nozzle_size_mm,
        global_quality_path=global_cfg_path,
        material_quality_path=mat_cfg_path,
        global_settings=global_settings,
        material_quality_settings=mat_settings,
        print_temperature=material_profile.print_temperature_c or 205.0,
        bed_temperature=material_profile.bed_temperature_c or 60.0,
    )
