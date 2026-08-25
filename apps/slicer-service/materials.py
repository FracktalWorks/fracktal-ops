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
    "polypropylene": "pp",
    "tpu": "tpu85a",
    "pa6": "cf-nylon",
    "fr/pa6": "cf-nylon",
}

def _normalize_text(s: str | None) -> str:
    return s.strip().lower().replace("-", "").replace("_", "").replace(" ", "") if s else ""


def load_material(raw_key: str | None, printer_id: str | None = None) -> MaterialProfile:
    """
    Resolve a material key by filename convention first, falling back to
    parsing <metadata><name><material>/<label> out of the XML itself.

    printer_id, when given, additionally applies that material's <machine>
    override block if one exists for this printer (issue #140 part 2:
    these blocks were previously parsed-out-of-scope entirely — see
    _apply_machine_override's own docstring for why they're real and not
    optional). Not every material XML has one; most don't, in which case
    this is a no-op.

    Filename-stem matching restored 2026-08-17 after finding this PR's
    XML-content-only matching silently broke most of the real catalog:
    12 of the real Fracktal-branded files (verified live) have no <label>
    tag at all, and several -- petg, pc, hips, pva, bvoh, cpe -- have a
    <material> tag that doesn't textually match their own DB
    slicerMaterialKey either (e.g. cf-nylon's <material> reads "Carbon
    Fiber", which normalizes to "carbonfiber", not "cfnylon"). Content-
    matching alone sent every one of those to either PLA defaults or,
    worse, a wrong-but-plausible file — "nylon" resolved to
    fracktal_nylon_pellet.xml.fdm_material (a large-format pellet
    variant) because both files' <material> tag says "Nylon" and nothing
    disambiguated them. The filename itself is the actual authoritative,
    deliberately-authored key (fracktal_{key}_175.xml.fdm_material) --
    restoring it as the first, strongest check fixes all of the above
    without discarding this PR's real win: XML-content matching remains
    as a fallback for keys/aliases that don't map to an exact filename.
    """
    if not raw_key:
        return _with_support_angle_fallback(PLA_DEFAULT)

    key = normalize_key(raw_key)
    aliased_key = _KEY_ALIASES.get(key, key)
    lookup_key = _normalize_text(aliased_key)

    # Tier 1: exact filename-stem match, e.g. "cf-nylon" ->
    # fracktal_cf-nylon_175.xml.fdm_material / generic_cf-nylon_175... /
    # generic_cf-nylon.xml.fdm_material — the same 3 patterns the old
    # (pre-dynamic-scan) resolver used, since they're still how every
    # real file is actually named. Also try the RAW key completely
    # unwrapped (`{raw_key}.xml.fdm_material`, not the hyphen-normalized
    # aliased_key — normalize_key() turns "_" into "-", which would
    # otherwise turn "fracktal_pla_175" into a filename nothing on disk
    # matches) — slicer.py's own default materialKey is the full
    # canonical stem "fracktal_pla_175", not "pla", so a caller can
    # legitimately pass either shape.
    candidate_fnames = [
        f"fracktal_{aliased_key}_175.xml.fdm_material",
        f"generic_{aliased_key}_175.xml.fdm_material",
        f"generic_{aliased_key}.xml.fdm_material",
        f"{raw_key.strip()}.xml.fdm_material",
    ]
    for fname in candidate_fnames:
        for sdir in _MATERIAL_SEARCH_DIRS:
            path = os.path.join(sdir, fname)
            if os.path.isfile(path):
                try:
                    return _with_support_angle_fallback(_parse_fdm_material(path, key, fname, printer_id))
                except Exception:
                    continue  # malformed file — try the next candidate

    # Tier 2: exact <label> or <material> tag match, scanning every XML.
    # Prefer a Fracktal-branded file over a generic one when only the
    # <material> tag matches (multiple real files share the same
    # <material> value — "Carbon Fiber" appears in 4 files, "TPU"/"PLA"/
    # "ABS" in 3 each); walk in sorted order so ties resolve the same way
    # on every filesystem, not whichever os.listdir() happened to list last.
    best_branded_match: tuple[str, str] | None = None
    best_generic_match: tuple[str, str] | None = None

    for sdir in sorted(_MATERIAL_SEARCH_DIRS):
        if not os.path.isdir(sdir):
            continue

        files = [f for f in os.listdir(sdir) if f.endswith(".xml.fdm_material")]
        # Sort by length first (shortest wins), then alphabetically for absolute determinism
        for fname in sorted(files, key=lambda x: (len(x), x)):
            path = os.path.join(sdir, fname)
            try:
                tree = ET.parse(path)
                root = tree.getroot()

                mat_el = root.find("m:metadata/m:name/m:material", _NS)
                mat_text = _normalize_text(mat_el.text if mat_el is not None else None)

                label_el = root.find("m:metadata/m:name/m:label", _NS)
                label_text = _normalize_text(label_el.text if label_el is not None else None)

                if lookup_key == label_text:
                    return _with_support_angle_fallback(_parse_fdm_material(path, key, fname, printer_id))
                if lookup_key == mat_text:
                    is_generic = fname.lower().startswith("generic")
                    if is_generic:
                        if best_generic_match is None:
                            best_generic_match = (path, fname)
                    elif best_branded_match is None:
                        best_branded_match = (path, fname)
            except Exception:
                continue

    chosen = best_branded_match or best_generic_match
    if chosen:
        return _with_support_angle_fallback(_parse_fdm_material(chosen[0], key, chosen[1], printer_id))

    # Fallback if nothing matches
    raise ValueError(f"Invalid material id: '{raw_key}'. No matching XML configuration found.")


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


def _parse_fdm_material(path: str, key: str, fname: str, printer_id: str | None = None) -> MaterialProfile:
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
    # direct children of <settings> are read here — <machine> override
    # blocks (nested one level deeper) are handled separately below by
    # _apply_machine_override, not lost.
    extra_settings: dict[str, str] = {}
    for setting in root.findall("m:settings/cura:setting", _NS):
        skey = setting.get("key", "")
        if skey and setting.text:
            extra_settings[skey] = setting.text.strip()

    profile = MaterialProfile(
        key=key, name=name, density_g_cm3=density, diameter_mm=diameter,
        print_temperature_c=print_temp, bed_temperature_c=bed_temp, source=fname,
        extra_settings=extra_settings,
    )
    return _apply_machine_override(profile, root, printer_id)


def _apply_machine_override(profile: MaterialProfile, root, printer_id: str | None) -> MaterialProfile:
    """
    Applies a material XML's <machine> override block, if the file has one
    for this specific printer_id (issue #140 part 2, confirmed real and
    previously entirely unparsed — materials.py used to only read direct
    children of <settings>, which structurally skips anything nested one
    level deeper inside a <machine> block).

    Real example (fracktal_cf-nylon_175.xml.fdm_material):
        <machine>
            <machine_identifier manufacturer="Volterra ALF Series" product="volterra_300_alf" />
            <setting key="build volume temperature">0</setting>
            <setting key="heated bed temperature">70</setting>
            <cura:setting key="ring_heater_enable">False</cura:setting>
        </machine>
    i.e. Volterra's ring heater lets it hold a heated build chamber, so
    CF-Nylon's bed temp for that one printer (70C) genuinely differs from
    its generic baseline (90C) — a real, physically-meaningful override,
    not a hypothetical case.

    Machine-specific settings win over the material's own generic
    baseline for the same key (more specific always overrides less
    specific — the same precedence direction the material's own
    <cura:setting> block already has over the quality profile, per
    slicer.py's docstring). Keys the <machine> block doesn't mention are
    left at their baseline value, not cleared.

    Most material XMLs have no <machine> block at all, and any given file
    that does have one won't have it for every printer — both are the
    common case, not the exception; this is a no-op for those, most of
    the time.
    """
    if not printer_id:
        return profile

    for machine_el in root.findall("m:settings/m:machine", _NS):
        ident = machine_el.find("m:machine_identifier", _NS)
        if ident is None or ident.get("product") != printer_id:
            continue

        print_temp = profile.print_temperature_c
        bed_temp = profile.bed_temperature_c
        for setting in machine_el.findall("m:setting", _NS):
            skey = setting.get("key", "")
            if skey == "print temperature" and setting.text:
                print_temp = float(setting.text.strip())
            elif skey == "heated bed temperature" and setting.text:
                bed_temp = float(setting.text.strip())

        overridden_extra = dict(profile.extra_settings)
        for setting in machine_el.findall("cura:setting", _NS):
            skey = setting.get("key", "")
            if skey and setting.text:
                overridden_extra[skey] = setting.text.strip()

        return replace(
            profile,
            print_temperature_c=print_temp,
            bed_temperature_c=bed_temp,
            extra_settings=overridden_extra,
        )

    return profile  # no <machine> block for this printer — baseline stands
