"""
Fracktal Materials & Quality Configuration Resolver
===================================================
Resolves Fracktal Works materials, physical defaults (print/bed temperatures, density),
global quality profiles, and material-specific quality profiles per nozzle diameter.
Strictly excludes generic materials.
"""

import ast
import json
import os
import re
import configparser
import logging
from dataclasses import dataclass, field
from functools import lru_cache
from typing import Optional, Dict, Any

from nozzle_selector import QUALITY_TO_LAYER_HEIGHT
logger = logging.getLogger("uvicorn")


def is_literal_setting_value(raw: str) -> bool:
    """
    True if `raw` (a string from an .inst.cfg [values] entry) is a bare
    literal CuraEngine can consume directly as a -s override -- an int,
    float, bool, or a simple bare word/enum token (e.g. "grid") -- rather
    than a Python expression (e.g. "speed_print * 0.75",
    "min(round(x, 0), 100)") that only Cura's GUI evaluates, the same class
    of formula-valued setting FC-1 (2026-09-19) found headless CuraEngine
    never resolves in the vendored .def.json profile chain.

    Cura's own .inst.cfg "instance container" format is structurally
    different from .def.json "definition" files -- instance containers are
    meant to hold already-resolved overrides, not the two-field
    default_value/value formula scheme .def.json uses -- so in practice
    every value found across this vendored quality tree
    (resources/quality/base_fracktal_printer/**/*.inst.cfg, checked
    2026-09-19 while fixing a bug where two real materials' literal
    overrides were dropped) is a bare literal, none are formulas. This
    check exists as a defensive guard for that assumption, not because a
    formula has actually been found in an .inst.cfg here.

    Known limitation: a bare single identifier with no operators (e.g.
    "grid", "brim") is treated as literal -- an enum-typed setting's raw
    string value looks syntactically identical to a formula that's just a
    bare reference to another setting's name (mirroring how a .def.json
    setting's own "value" field can be as simple as "line_width"). This
    check cannot tell those two apart from syntax alone; it hasn't mattered
    for any value actually found in this vendored tree (which are all
    plain numbers/booleans), but a future .inst.cfg entry using a bare
    setting-name reference as a formula would be misclassified as safe.
    """
    text = raw.strip()
    if text == "":
        return False
    try:
        node = ast.parse(text, mode="eval").body
    except (SyntaxError, ValueError):
        return False
    # A bare literal parses as a Constant (numbers, strings, True/False/
    # None) or Name (a bare word/enum token -- see the limitation above),
    # optionally wrapped in a UnaryOp for a signed number (e.g. "-5").
    # Anything else -- BinOp (a * b), Call (math.ceil(...) or
    # min(...)/round(...)), BoolOp, Compare, IfExp (a Python ternary) -- is
    # a formula expression, not a literal.
    if isinstance(node, ast.UnaryOp):
        node = node.operand
    return isinstance(node, (ast.Constant, ast.Name))


def normalize_literal_setting_value(raw: str) -> str:
    """
    Returns the CLI-ready string form of a literal .inst.cfg value.
    CuraEngine's boolean settings require lowercase "true"/"false" (Cura's
    own JSON/CLI convention) -- Python's str(bool) spelling ("True"/
    "False") reproduced a real CuraEngine crash live before (2026-08-08,
    "malloc(): unsorted double linked list corrupted" -- see the
    support_enable handling in cura_command.py). configparser returns an
    .inst.cfg's raw Python-capitalized "True"/"False" verbatim (e.g.
    Breakaway's `cool_fan_enabled = False`), so it must be normalized here
    before being emitted, not passed through as-is. Non-boolean literals
    are returned completely unchanged (as their original string) to avoid
    reformatting a number CuraEngine already parses fine.
    """
    text = raw.strip()
    if text in ("True", "False"):
        return text.lower()
    return raw


def _get_fdmprinter_def_path() -> str:
    """Locates the vendored fdmprinter.def.json, mirroring extruders.py's
    dev-vs-container resources-dir fallback."""
    local = os.path.join(
        os.path.dirname(os.path.abspath(__file__)),
        "resources", "process", "FDM", "fdmprinter.def.json",
    )
    if os.path.isfile(local):
        return local
    container = "/app/resources/process/FDM/fdmprinter.def.json"
    if os.path.isfile(container):
        return container
    return local


@lru_cache(maxsize=1)
def _load_fdmprinter_settings_index() -> Dict[str, dict]:
    """Parses fdmprinter.def.json once into a flat {setting_key: setting_dict}
    index across its whole nested settings/category/children tree, so a
    setting's own real properties (settable_per_extruder, settable_per_mesh,
    etc.) can be looked up by name without re-walking the tree per call.
    Cached: the vendored file doesn't change at runtime (same tradeoff
    resolve_fracktal_material_quality's own lru_cache already makes)."""
    index: Dict[str, dict] = {}

    def walk(obj: Any) -> None:
        if isinstance(obj, dict):
            for key, value in obj.items():
                if isinstance(value, dict) and (
                    "default_value" in value or "value" in value or "type" in value
                ):
                    index[key] = value
                if isinstance(value, dict):
                    walk(value)

    try:
        with open(_get_fdmprinter_def_path(), "r", encoding="utf-8") as f:
            data = json.load(f)
        walk(data.get("settings", data))
    except (FileNotFoundError, OSError, json.JSONDecodeError):
        logger.warning("Could not load fdmprinter.def.json for settable_per_extruder lookups")
    return index


def is_setting_per_extruder(setting_key: str) -> Optional[bool]:
    """
    Returns the vendored fdmprinter.def.json's own settable_per_extruder
    value for a Cura setting key:
      - True  -- the key has an explicit `"settable_per_extruder": true`
      - False -- the key has an explicit `"settable_per_extruder": false`
      - None  -- the key isn't a recognized setting, OR it is one but
                 carries NO settable_per_extruder entry at all

    A None here is an "inferred, not proven" case -- see the CONFIDENCE
    NOTE in cura_command.py's CRITICAL SCOPING RULE comment for why an
    absent key can't be safely read as False at face value (Cura's own
    `cura/CuraApplication.py` registers this property with `default=True`
    via `SettingDefinition.addSupportedProperty`). Callers should apply
    the SAME "treat as global, but note the caveat" policy this codebase
    already uses elsewhere for that bucket, not silently coerce None to
    either True or False.
    """
    setting = _load_fdmprinter_settings_index().get(setting_key)
    if setting is None or "settable_per_extruder" not in setting:
        return None
    return bool(setting["settable_per_extruder"])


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
