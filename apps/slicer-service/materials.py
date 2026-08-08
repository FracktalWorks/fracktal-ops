"""
Material profile loader
=======================
Loads physical material properties from the Ultimaker .xml.fdm_material files
vendored under profiles/materials/ — the same files the Fracktory GUI uses,
so the service and the shop floor share one source of truth.

Resolution order for a key like "cf-nylon":
  1. fracktal_cf-nylon_175.xml.fdm_material   (Fracktal Works' own filament line)
  2. generic_cf-nylon_175.xml.fdm_material
  3. generic_cf-nylon.xml.fdm_material
A key that resolves to no file returns the PLA defaults (and the caller can
tell, because `source` is "default").

Why this matters for quoting accuracy:
  - density drives mass (g) = extruded volume (mm³) × density — using PLA's
    1.24 g/cm³ for CF-Nylon (1.14) or TPU-85A misprices material by 8-20%.
  - print/bed temperature feed CuraEngine's cooling & minimum-layer-time
    model; engineering materials (CF-Nylon 260 °C, PC, ABS 95 °C bed) print
    measurably slower than the PLA defaults imply.
  - real per-material *speed and cooling* overrides (e.g. CF-Nylon capped at
    speed_print=60mm/s with cooling fan off, vs PLA's uncapped speed with
    fan at 100%) live as <cura:setting> tags in the SAME XML files, in a
    different namespace than density/temperature. Confirmed by diffing
    against github.com/FracktalWorks/Fracktory-5 (the real Cura fork the
    shop floor runs) 2026-07-16 — without this, every material slices at
    the same speed, which is why print time didn't respond to material
    choice at all before this fix.
"""

import os
import re
import xml.etree.ElementTree as ET
from dataclasses import dataclass, asdict, field, replace

_NS = {
    "m": "http://www.ultimaker.com/material",
    "cura": "http://www.ultimaker.com/cura",
}

# Search directories for material XML files (both resources/materials and legacy profiles/materials)
_CURRENT_DIR = os.path.dirname(os.path.abspath(__file__))
_MATERIAL_SEARCH_DIRS = [
    os.path.join(_CURRENT_DIR, "resources", "materials", "Fracktal Works"),
    os.path.join(_CURRENT_DIR, "resources", "materials"),
    os.path.join(_CURRENT_DIR, "resources", "materials", "Fracktal Works Pellet"),
    os.path.join(_CURRENT_DIR, "profiles", "materials"),
    os.path.join(_CURRENT_DIR, "profiles", "materials", "Fracktal Works"),
    os.environ.get("PROFILES_DIR", os.path.join(_CURRENT_DIR, "profiles")),
    os.path.join(os.environ.get("PROFILES_DIR", os.path.join(_CURRENT_DIR, "profiles")), "materials"),
]
_PROFILES_DIR = os.environ.get("PROFILES_DIR", os.path.join(_CURRENT_DIR, "profiles"))
_MATERIALS_DIR = os.path.join(_CURRENT_DIR, "resources", "materials")


@dataclass
class MaterialProfile:
    key: str                     # normalized lookup key, e.g. "cf-nylon"
    name: str                    # display name from the XML, e.g. "CF Nylon"
    density_g_cm3: float         # g/cm³
    diameter_mm: float           # filament diameter
    print_temperature_c: float | None
    bed_temperature_c: float | None
    source: str                  # resolved filename, or "default"
    # Raw CuraEngine setting overrides from the <cura:setting> block (speed,
    # cooling, brim, etc.) — forwarded as-is as `-s key=value` by slicer.py,
    # same precedence Cura itself gives them (material overrides quality).
    extra_settings: dict[str, str] = field(default_factory=dict)

    def as_dict(self) -> dict:
        return asdict(self)


PLA_DEFAULT = MaterialProfile(
    key="pla", name="PLA (default)", density_g_cm3=1.24, diameter_mm=1.75,
    print_temperature_c=None, bed_temperature_c=None, source="default",
)

# Fallback CuraEngine support_angle (degrees — the overhang angle threshold
# above which support is generated) per material, injected into
# extra_settings only when the real vendored XML doesn't already carry one
# (none do today — checked). Engineering estimates (typical FDM guidance
# per material family), not lab-measured — same honest caveat as
# apps/dfm/material_thresholds.py's analogous table, which this
# deliberately does NOT import (apps/dfm is a separate repo/submodule;
# this is an independent, slicing-physics angle, not DFM's detection
# threshold, even though the underlying material behavior driving both is
# the same). Before this, every material generated support at CuraEngine's
# single generic default regardless of how well it actually bridges.
_SUPPORT_ANGLE_FALLBACK_DEG: dict[str, float] = {
    "pla": 55,             # cools fast, bridges well — most tolerant of overhang
    "petg": 50,
    "abs": 45,              # needs an enclosure, sags more without support
    "asa": 45,
    "hips": 48,
    "nylon": 45,
    "cf-nylon": 40,         # engineering material, less forgiving
    "pc": 40,
    "tpu": 45,              # flexible — support is hard to remove regardless
    "tpu85a": 45,
    "tpu95a": 45,
    "pva": 50,              # support/breakaway material itself
    "breakaway": 50,
    "aquatek-bvoh": 50,
    "cpe": 48,
}
_DEFAULT_SUPPORT_ANGLE_DEG = 50  # CuraEngine's own stock default


def normalize_key(raw: str) -> str:
    """'CF Nylon' / 'cf_nylon' / ' CF-NYLON ' → 'cf-nylon'"""
    return re.sub(r"[\s_]+", "-", raw.strip().lower())


# Found 2026-08-04 auditing all 10 live DB materials against the vendored
# physics files: real Fracktal-branded profiles exist for some of these,
# but under a different key than what the DB material is actually named,
# so they were silently missed and fell all the way through to the PLA
# default. Each entry here is a real, existing file — verified, not
# guessed. This is NOT a substitute for adding real profiles for materials
# that genuinely have none yet (PA6, PEEK, ULTEM, ULTEM-9085 as of this
# writing — no fracktal_* or generic_* file exists for any of them; that's
# a missing-vendor-data gap, not a naming fix, and deliberately left
# alone rather than fabricated).
_KEY_ALIASES: dict[str, str] = {
    "polypropylene": "pp",  # DB material "PolyPropylene" -> generic_pp.xml.fdm_material
    "tpu": "tpu85a",        # DB material "TPU" -> fracktal_tpu85a_175 (the common durometer),
                             # instead of falling through to the generic-tier tpu file
}


def _candidate_files(key: str) -> list[str]:
    return [
        f"fracktal_{key}_175.xml.fdm_material",
        f"generic_{key}_175.xml.fdm_material",
        f"generic_{key}.xml.fdm_material",
    ]


def load_material(raw_key: str | None) -> MaterialProfile:
    """
    Resolve a material key to its physical profile. Unknown/None keys return
    PLA defaults with source='default' so callers can distinguish a real hit.
    """
    if not raw_key:
        return _with_support_angle_fallback(PLA_DEFAULT)

    key = normalize_key(raw_key)
    # The alias (if any) is tried FIRST, ahead of the literal key's own
    # candidate tiers — it exists specifically to route to a more specific/
    # branded file the plain key wouldn't reach on its own (e.g. "tpu"
    # alone already resolves via its generic-tier candidate, which would
    # short-circuit before ever trying "tpu85a" if checked second).
    keys_to_try = []
    if key in _KEY_ALIASES:
        keys_to_try.append(_KEY_ALIASES[key])
    keys_to_try.append(key)

    for lookup_key in keys_to_try:
        for fname in _candidate_files(lookup_key):
            for sdir in _MATERIAL_SEARCH_DIRS:
                path = os.path.join(sdir, fname)
                if os.path.isfile(path):
                    try:
                        return _with_support_angle_fallback(_parse_fdm_material(path, key, fname))
                    except Exception:
                        continue  # malformed file — try the next candidate
    return _with_support_angle_fallback(PLA_DEFAULT)


def _with_support_angle_fallback(profile: MaterialProfile) -> MaterialProfile:
    """Returns a copy of profile with a fallback support_angle injected into
    extra_settings, keyed by the profile's own resolved key, only if the
    real XML didn't already supply one (material overrides quality — see
    slicer.py's own precedence comment — so a real vendor-supplied value
    always wins over this). Returns a COPY, never mutates in place —
    PLA_DEFAULT is a shared module-level singleton reused on every
    unmatched lookup, so mutating its extra_settings dict directly would
    leak state across unrelated requests."""
    if "support_angle" in profile.extra_settings:
        return profile
    angle = _SUPPORT_ANGLE_FALLBACK_DEG.get(profile.key, _DEFAULT_SUPPORT_ANGLE_DEG)
    return replace(profile, extra_settings={**profile.extra_settings, "support_angle": str(angle)})


def _parse_fdm_material(path: str, key: str, fname: str) -> MaterialProfile:
    tree = ET.parse(path)
    root = tree.getroot()

    def _text(xpath: str) -> str | None:
        el = root.find(xpath, _NS)
        return el.text.strip() if el is not None and el.text else None

    density = float(_text("m:properties/m:density") or 1.24)
    diameter = float(_text("m:properties/m:diameter") or 1.75)
    name = _text("m:metadata/m:name/m:material") or key

    print_temp = None
    bed_temp = None
    for setting in root.findall("m:settings/m:setting", _NS):
        skey = setting.get("key", "")
        if skey == "print temperature" and setting.text:
            print_temp = float(setting.text.strip())
        elif skey == "heated bed temperature" and setting.text:
            bed_temp = float(setting.text.strip())

    # <cura:setting> entries are raw CuraEngine setting names (speed_print,
    # cool_fan_speed, brim_line_count, ...) — a different XML namespace than
    # the <m:setting key="print temperature"> style entries above. Only
    # direct children of <settings> are read, which naturally excludes
    # anything nested inside a <machine> override block (machine-specific
    # tuning is out of scope for now — this covers the material's own
    # baseline behavior).
    extra_settings: dict[str, str] = {}
    for setting in root.findall("m:settings/cura:setting", _NS):
        skey = setting.get("key", "")
        if skey and setting.text:
            extra_settings[skey] = setting.text.strip()

    return MaterialProfile(
        key=key, name=name, density_g_cm3=density, diameter_mm=diameter,
        print_temperature_c=print_temp, bed_temperature_c=bed_temp, source=fname,
        extra_settings=extra_settings,
    )
