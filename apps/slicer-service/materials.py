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
from dataclasses import dataclass, asdict, field

_NS = {
    "m": "http://www.ultimaker.com/material",
    "cura": "http://www.ultimaker.com/cura",
}

# profiles/ sits next to this module both locally and in the Docker image (/app).
_PROFILES_DIR = os.environ.get(
    "PROFILES_DIR", os.path.join(os.path.dirname(os.path.abspath(__file__)), "profiles")
)
_MATERIALS_DIR = os.path.join(_PROFILES_DIR, "materials")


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


def normalize_key(raw: str) -> str:
    """'CF Nylon' / 'cf_nylon' / ' CF-NYLON ' → 'cf-nylon'"""
    return re.sub(r"[\s_]+", "-", raw.strip().lower())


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
        return PLA_DEFAULT

    key = normalize_key(raw_key)
    for fname in _candidate_files(key):
        path = os.path.join(_MATERIALS_DIR, fname)
        if os.path.exists(path):
            try:
                return _parse_fdm_material(path, key, fname)
            except Exception:
                continue  # malformed file — try the next candidate
    return PLA_DEFAULT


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
