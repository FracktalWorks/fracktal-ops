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
import logging
import xml.etree.ElementTree as ET
from dataclasses import dataclass, asdict, field, replace

logger = logging.getLogger("uvicorn")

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

# No per-material support_angle is injected here. An earlier hand-written
# table (PLA 55, ABS 45, CF-Nylon 40, ...) was applied as a material
# override and so beat the FC-1 machine-class record; Fracktory 5.9.13's
# own material files set no support angle (every material prints at the
# record's 50 deg). Removed 2026-09-28 -- the record is the one source.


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


def _normalize_material_key(raw_key: str) -> str:
    """Accepts any caller form and returns the canonical fracktal_<stem>_175.

    Supported input forms (all produce the same canonical output):
        PLA              →  fracktal_pla_175
        pla              →  fracktal_pla_175
        cf-nylon         →  fracktal_cf-nylon_175
        tpu85a           →  fracktal_tpu85a_175
        fracktal_pla     →  fracktal_pla_175
        fracktal_pla_175 →  fracktal_pla_175   (already canonical, pass through)

    NOTE: normalize_key() must NOT be applied to the full raw_key string
    because it converts underscores to dashes. That would turn 'fracktal_pla'
    into 'fracktal-pla', breaking the prefix detection. Instead we strip the
    known prefix/suffix first using the original underscores, then apply
    normalize_key() only to the bare stem.
    """
    stripped = raw_key.strip()

    # Step 1: Strip brand prefix using the original underscores (not after normalize)
    if stripped.lower().startswith("fracktal_"):
        base = stripped[len("fracktal_"):]
    else:
        base = stripped

    # Step 2: Strip _175 suffix if present (using original underscores)
    if base.lower().endswith("_175"):
        base = base[:-4]

    # Step 3: Normalize only the stem (lowercase, spaces/underscores → dashes)
    stem = normalize_key(base)   # e.g. 'CF Nylon' → 'cf-nylon', 'PLA' → 'pla'

    # Step 4: Apply catalog aliases
    stem = _KEY_ALIASES.get(stem, stem)

    return f"fracktal_{stem}_175"


def load_material(raw_key: str | None, printer_id: str | None = None) -> MaterialProfile:
    """
    Resolve a material key to a MaterialProfile using a two-tier strategy.

    Accepts all caller forms — bare names ('PLA'), short keys ('cf-nylon'),
    prefix-only ('fracktal_pla'), and fully canonical ('fracktal_pla_175') —
    all normalised to the canonical fracktal_<stem>_175 form before lookup.
    Unknown values that cannot be resolved to any XML file raise ValueError
    rather than silently falling back to PLA.

    Tier 1 — filename stem matching (2026-08-17, primary path):
      Constructs candidate filenames from the canonical stem and checks
      _MATERIAL_SEARCH_DIRS. This is fast and deterministic, and it correctly
      prefers Fracktal-branded files over generic ones (e.g. fracktal_petg_175
      over generic_petg_175) because the Fracktal Works directory is listed
      first. This tier MUST be checked before Tier 2: several materials whose
      XML <material> tag doesn't textually match the DB slicerMaterialKey
      (cf-nylon's tag reads "Carbon Fiber"; pc/hips/pva/bvoh have no <label>)
      would fall through to the wrong generic file if Tier 1 were skipped.

    Tier 2 — XML content matching (fallback):
      Scans every .xml.fdm_material file for a matching <label> or <material>
      tag. Only reached when Tier 1 finds nothing.

    printer_id, if given, activates any <machine>-specific override block in
    the resolved XML (issue #140 part 2: e.g. fracktal_cf-nylon_175 has one
    for volterra_300_alf that drops bed temp from 90 C to 70 C).
    """
    if not raw_key:
        return PLA_DEFAULT

    # Normalize to canonical fracktal_<stem>_175 before any lookup
    canonical = _normalize_material_key(raw_key)
    base_key = canonical[len("fracktal_"):-len("_175")]  # stem only, e.g. 'pla'
    aliased_key = base_key   # alias-resolution already applied by _normalize_material_key
    lookup_key = _normalize_text(aliased_key)

    candidate_fnames = [
        f"{canonical}.xml.fdm_material",           # e.g. fracktal_pla_175.xml.fdm_material
        f"generic_{aliased_key}_175.xml.fdm_material",
        f"generic_{aliased_key}.xml.fdm_material",
        f"{raw_key.strip()}.xml.fdm_material",     # original input as last-resort fallback
    ]
    for fname in candidate_fnames:
        for sdir in _MATERIAL_SEARCH_DIRS:
            path = os.path.join(sdir, fname)
            if os.path.isfile(path):
                try:
                    profile = _parse_fdm_material(path, raw_key, fname, printer_id=printer_id)
                    if fname.lower().startswith("generic_"):
                        logger.warning(f"No Fracktal Works material found for '{raw_key}', falling back to generic profile: {fname}")
                    else:
                        logger.info(f"Successfully loaded material XML: {path}")
                    return profile
                except Exception:
                    continue  # malformed file — try the next candidate

    # Tier 2: exact <label> or <material> tag match, scanning every XML.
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
                    profile = _parse_fdm_material(path, raw_key, fname, printer_id=printer_id)
                    if fname.lower().startswith("generic_"):
                        logger.warning(f"No Fracktal Works material found for '{raw_key}', falling back to generic profile: {fname}")
                    return profile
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
        if chosen[1].lower().startswith("generic_"):
            logger.warning(f"No Fracktal Works material found for '{raw_key}', falling back to generic profile: {chosen[1]}")
        return _parse_fdm_material(chosen[0], raw_key, chosen[1], printer_id=printer_id)

    # Fallback if nothing matches
    raise ValueError(f"Invalid material id: '{raw_key}'. No matching XML configuration found.")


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
    # Standard (non-Cura) keys Fracktory maps onto engine settings
    # (Cura's XmlMaterialProfile __material_settings_setting_map). TPU sets
    # "retraction amount" 0.5 this way; without it the record's 1.2 mm
    # applied (+4.6 % time on a TPU part vs Fracktory, 2026-09-29). The
    # engine reads the retract-speed child, not the parent.
    mapped_settings: dict[str, str] = {}
    for setting in root.findall("m:settings/m:setting", _NS):
        skey = setting.get("key", "")
        if skey == "print temperature" and setting.text:
            print_temp = float(setting.text.strip())
        elif skey == "heated bed temperature" and setting.text:
            bed_temp = float(setting.text.strip())
        elif skey == "retraction amount" and setting.text:
            mapped_settings["retraction_amount"] = setting.text.strip()
        elif skey == "retraction speed" and setting.text:
            mapped_settings["retraction_speed"] = setting.text.strip()
            mapped_settings["retraction_retract_speed"] = setting.text.strip()

    # <cura:setting> entries are raw CuraEngine setting names (speed_print,
    # cool_fan_speed, brim_line_count, ...) — a different XML namespace than
    # the <m:setting key="print temperature"> style entries above. Only
    # direct children of <settings> are read here — <machine> override
    # blocks (nested one level deeper) are handled separately below by
    # _apply_machine_override, not lost.
    extra_settings: dict[str, str] = dict(mapped_settings)  # cura:setting below wins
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
