"""
Tier 2 settings resolution and verification — contract §5.
==========================================================

`contracts/estimate.md` §5: "CuraEngine silently ignores settings it does not
recognise ... After every slice the estimator parses the G-code header and
compares the echoed settings against what was requested. Any divergence
populates `settingsEcho.divergences` and, for pricing-relevant settings,
fails the request rather than returning a confidently wrong number."

What `apps/slicer-service` actually exposes shapes how that is done here,
and it is worth being exact about it:

  - `POST /analyze` accepts only `printerId`, `infillPercent` (int),
    `layerHeight`, `qualityType`, `supportEnabled`, `materialKey`,
    `materialDensity`, `nozzleSizeMm` and three rotations. **Every other
    pricing-relevant setting** (walls, top/bottom layers, the per-feature
    speeds, acceleration/jerk, min layer time, infill pattern, support
    structure, adhesion, line width, initial layer height) is fixed on the
    slicer side by the FC-1 machine-class seed record
    (`resources/machine_classes/<class>/<tier>.json`), the nozzle matrix, and
    the material's own `<cura:setting>` overrides — none of it is a request
    field. A caller asking for `wallCount: 3` against a seed that says 2
    gets 2, silently. That is the §5 failure class, one layer up.
  - It deletes the G-code before responding. There is no header to parse on
    this side of the HTTP boundary, only the summary numbers it derived from
    the G-code (`layers`, per-type volumes and times).

So verification has two halves, both real, neither a flag:

  1. **Resolution check (before the slice).** `resolve()` reproduces, from
     the same on-disk records the slicer reads, the value slicer-service will
     emit for every pricing-relevant CuraEngine key, and compares it with
     whatever the caller explicitly requested. A difference is a divergence
     with `source` saying which record overrode the request. This catches
     the material-override case for real: 18 of the vendored materials set
     `speed_print`, which slicer-service turns into a scale on every print
     speed (`cura_command.py` step 4.55), and PEEK/ULTEM/TPU override the
     wall/skin/support speeds outright.
  2. **Observation check (after the slice).** `observe()` checks the numbers
     that come back against what those applied settings imply: the layer
     count against the part height and applied layer heights (the
     2026-07-16 "identical output across layer heights" bug, and — found
     while building this — slicer-service slicing only the half of an
     un-grounded mesh above z = 0), support volume when supports were
     requested off (both blocking), infill extruded at a 0 % request
     (blocking), and — advisory only, see INFILL_RATIO_BAND for the measured
     reason — infill volume against a Tier 1 shadow estimate run with the
     applied settings (the B0 "identical G-code at 5 % and 80 %" class).

Everything `resolve()` mirrors is a rule in `apps/slicer-service`. Each
constant below names its source, and `test_tier2_settings.py` imports the
real slicer-service modules in a subprocess and asserts the two agree on a
grid of printers x tiers x materials x infill x support, by parsing the
actual CuraEngine command `build_cura_command` emits. If slicer-service
changes a rule, that test fails rather than this module drifting quietly.

The honest limit: this verifies what slicer-service *emits* and what the
slice *measurably did*. It does not see CuraEngine's per-setting echo,
because slicer-service does not return one. The clean fix is on that side
(return the resolved `-s` pairs and the G-code header with `/analyze`); see
the E11 report.
"""

from __future__ import annotations

import hashlib
import json
import math
import os
import re
import xml.etree.ElementTree as ET
from dataclasses import dataclass, field
from functools import lru_cache
from typing import Any, Optional

import profiles as profile_catalog

# ---------------------------------------------------------------- mirrored rules

# slicer-service/nozzle_selector.py QUALITY_TO_LAYER_HEIGHT / _QUALITY_ALIAS.
QUALITY_TO_LAYER_HEIGHT: dict[str, float] = {
    "ultra": 0.10,
    "high": 0.15,
    "normal": 0.20,
    "low": 0.30,
}
QUALITY_ALIAS: dict[str, str] = {
    "normal": "normal", "standard": "normal", "medium": "normal",
    "high": "high", "fine": "high", "ultra": "ultra",
    "low": "low", "draft": "low", "fast": "low",
}

# slicer-service/nozzle_selector.py NOZZLE_MATRIX, smallest nozzle first:
# (nozzle, valid tiers, min layer h, max layer h, default initial layer h).
NOZZLE_MATRIX: tuple[tuple[float, frozenset, float, float, float], ...] = (
    (0.25, frozenset({"ultra", "high", "normal"}), 0.05, 0.18, 0.20),
    (0.40, frozenset({"ultra", "high", "normal", "low"}), 0.08, 0.30, 0.30),
    (0.60, frozenset({"high", "normal", "low"}), 0.15, 0.45, 0.30),
    (0.80, frozenset({"normal", "low"}), 0.20, 0.60, 0.30),
    (1.00, frozenset({"low"}), 0.30, 0.75, 0.50),
)

# slicer-service/machine_classes.py MACHINE_CLASS_MAP: every printer model is
# pointed at the one real seed today.
DEFAULT_MACHINE_CLASS = "julia_250"
SUPPORT_INTERFACE_SPEED_RATIO = 0.7

# slicer-service/materials.py _KEY_ALIASES and _SUPPORT_ANGLE_FALLBACK_DEG.
MATERIAL_KEY_ALIASES: dict[str, str] = {
    "polypropylene": "pp",
    "tpu": "tpu85a",
    "pa6": "cf-nylon",
    "fr/pa6": "cf-nylon",
}
SUPPORT_ANGLE_FALLBACK_DEG: dict[str, float] = {
    "pla": 55, "petg": 50, "abs": 45, "asa": 45, "hips": 48, "nylon": 45,
    "cf-nylon": 40, "pc": 40, "tpu": 45, "tpu85a": 45, "tpu95a": 45,
    "pva": 50, "breakaway": 50, "aquatek-bvoh": 50, "cpe": 48,
}
DEFAULT_SUPPORT_ANGLE_DEG = 50.0

# slicer-service/materials.py _MATERIAL_SEARCH_DIRS (relative to resources/),
# in its order.
_MATERIAL_SUBDIRS = (
    os.path.join("materials", "Fracktal Works"),
    "materials",
    os.path.join("materials", "Fracktal Works Pellet"),
)

# -------------------------------------------------------- the verified key set
#
# (contract field path, CuraEngine key, pricing-relevant). The CuraEngine key
# is the one the engine actually READS, per cura_command.py's 2026-09-21
# real-binary notes — e.g. the first-layer print speed is read from
# `speed_print_layer_0`, not its `speed_layer_0` parent, and support speed
# from `speed_support_infill`, not `speed_support`.

FIELD_KEYS: tuple[tuple[str, str, bool], ...] = (
    ("parameters.layerHeightMm", "layer_height", True),
    ("parameters.initialLayerHeightMm", "layer_height_0", True),
    ("parameters.lineWidthMm", "line_width", True),
    ("parameters.wallCount", "wall_line_count", True),
    ("parameters.topLayers", "top_layers", True),
    ("parameters.bottomLayers", "bottom_layers", True),
    ("parameters.infillPercent", "infill_sparse_density", True),
    ("parameters.infillPattern", "infill_pattern", True),
    ("parameters.supportEnabled", "support_enable", True),
    ("parameters.supportType", "support_structure", True),
    ("parameters.supportAngleDeg", "support_angle", True),
    ("parameters.supportDensityPercent", "support_infill_rate", True),
    ("parameters.supportPattern", "support_pattern", False),
    ("parameters.adhesionType", "adhesion_type", True),
    ("machine.nozzleDiameterMm", "machine_nozzle_size", True),
    ("machine.speeds.wall", "speed_wall_0", True),
    ("machine.speeds.innerWall", "speed_wall_x", True),
    ("machine.speeds.skin", "speed_topbottom", True),
    ("machine.speeds.infill", "speed_infill", True),
    ("machine.speeds.support", "speed_support_infill", True),
    ("machine.speeds.travel", "speed_travel", True),
    ("machine.speeds.firstLayerPrint", "speed_print_layer_0", True),
    ("machine.speeds.firstLayerTravel", "speed_travel_layer_0", True),
    ("machine.accelerationMmS2", "machine_acceleration", True),
    ("machine.jerkMmS", "machine_max_jerk_xy", True),
    ("machine.minLayerTimeS", "cool_min_layer_time", True),
    ("machine.minSpeedMmS", "cool_min_speed", True),
    ("machine.brimLineCount", "brim_line_count", True),
    ("machine.retractionMm", "retraction_amount", True),
    ("machine.retractionSpeedMmS", "retraction_retract_speed", True),
)

# Print speeds are scaled by `material.speedMultiplier` in Tier 1
# (settings.build_fdm_settings); travel speeds are not. The request's
# effective speed is compared, so a multiplier the slicer cannot honour is a
# divergence too.
_PRINT_SPEED_KEYS = frozenset({
    "speed_wall_0", "speed_wall_x", "speed_topbottom", "speed_infill",
    "speed_support_infill", "speed_print_layer_0",
})

# Only meaningful when the feature they describe is on.
_SUPPORT_ONLY_KEYS = frozenset({
    "support_structure", "support_angle", "support_infill_rate",
    "support_pattern", "speed_support_infill",
})


class Tier2RequestError(ValueError):
    """The request cannot be expressed as a slicer-service call at all —
    e.g. a layer height no nozzle in the matrix supports, or a material key
    that resolves to no file. slicer-service would 400 it."""


class Tier2CatalogUnavailable(RuntimeError):
    """The resources this module mirrors are not on disk, so nothing can be
    verified. Treated as Tier 2 unavailable, never as 'verified'."""


# ------------------------------------------------------------------ catalogue


def _resources() -> str:
    return profile_catalog.resources_dir()


def material_search_dirs() -> list[str]:
    root = _resources()
    return [os.path.join(root, sub) for sub in _MATERIAL_SUBDIRS]


def normalize_material_key(raw: str) -> str:
    """slicer-service/materials.py normalize_key: 'CF Nylon' -> 'cf-nylon'."""
    return re.sub(r"[\s_]+", "-", raw.strip().lower())


@dataclass(frozen=True)
class ResolvedMaterial:
    transmit_key: str      # what goes in /analyze's materialKey
    normalized_key: str    # what slicer-service keys its fallbacks on
    path: str
    filename: str


def resolve_material(raw_key: str) -> ResolvedMaterial:
    """
    Map a contract `slicerMaterialKey` to the exact `materialKey` shape
    slicer-service resolves, by the same filename rules it uses
    (`materials.load_material` tier 1).

    Issue #248 is why this exists: `apps/backend`'s `pricing.py` prefixes
    `fracktal_` and stops, producing `fracktal_cf-nylon` — which is neither a
    bare key (`cf-nylon`) nor the full stem (`fracktal_cf-nylon_175`), so
    slicer-service 400s it ("Invalid material id"). Confirmed against the
    real service. Both accepted shapes are handled here:

      - a bare key (`pla`, `CF Nylon`, `tpu`) is sent as its normalised bare
        key. The bare form is preferred on purpose: slicer-service keys its
        per-material support-angle fallback on the normalised key, and the
        full stem normalises to `fracktal-pla-175`, which misses that table
        and silently gets the generic 50 deg instead of PLA's 55 deg.
      - a full stem (`fracktal_cf-nylon_175`) or the broken half-prefixed
        shape (`fracktal_cf-nylon`) is reduced to its bare key first.

    A key that resolves to no file is a `Tier2RequestError`: better a clear
    400 from here than the slicer's, and never a silent PLA default.
    """
    if not raw_key or not raw_key.strip():
        raise Tier2RequestError("material.slicerMaterialKey is empty")
    dirs = material_search_dirs()
    if not any(os.path.isdir(d) for d in dirs):
        raise Tier2CatalogUnavailable(
            f"no material library under {_resources()} — cannot resolve or "
            "verify slicerMaterialKey"
        )

    stripped = raw_key.strip()
    bare = re.sub(r"^(fracktal|generic)_", "", stripped, flags=re.I)
    bare = re.sub(r"_(175|285)$", "", bare)
    key = normalize_material_key(bare)
    aliased = MATERIAL_KEY_ALIASES.get(key, key)

    candidates = [
        f"fracktal_{aliased}_175.xml.fdm_material",
        f"generic_{aliased}_175.xml.fdm_material",
        f"generic_{aliased}.xml.fdm_material",
    ]
    for fname in candidates:
        for d in dirs:
            path = os.path.join(d, fname)
            if os.path.isfile(path):
                return ResolvedMaterial(
                    transmit_key=key, normalized_key=key, path=path, filename=fname
                )
    # Only resolvable by its exact stem (a file with no fracktal_/generic_
    # naming). Send the stem verbatim; slicer-service's 4th candidate is
    # `{raw_key}.xml.fdm_material`.
    for d in dirs:
        path = os.path.join(d, f"{stripped}.xml.fdm_material")
        if os.path.isfile(path):
            return ResolvedMaterial(
                transmit_key=stripped,
                normalized_key=normalize_material_key(stripped),
                path=path,
                filename=os.path.basename(path),
            )
    raise Tier2RequestError(
        f"material.slicerMaterialKey '{raw_key}' does not resolve to any "
        "material profile slicer-service can load (see GET /estimator/profiles)"
    )


@lru_cache(maxsize=256)
def material_overrides(path: str) -> dict[str, str]:
    """
    The `<cura:setting>` direct children of `<settings>` — what
    slicer-service forwards as `-s` overrides, after the machine-class values
    (so they win). `<machine>` blocks are deliberately not read: across the
    whole vendored library they carry only `<setting>` (not `<cura:setting>`)
    keys plus `ring_heater_*`, none of which touch a verified key.
    """
    ns = {"m": "http://www.ultimaker.com/material", "cura": "http://www.ultimaker.com/cura"}
    root = ET.parse(path).getroot()
    out: dict[str, str] = {}
    for el in root.findall("m:settings/cura:setting", ns):
        k = el.get("key", "")
        if k and el.text:
            out[k] = el.text.strip()
    return out


def _literal(v: Any) -> Any:
    """Parse a Cura literal the way the engine would read it."""
    if isinstance(v, (int, float, bool)):
        return v
    s = str(v).strip().strip('"').strip("'")
    low = s.lower()
    if low in ("true", "false"):
        return low == "true"
    try:
        f = float(s)
        return int(f) if f.is_integer() and "." not in s else f
    except ValueError:
        return s


def quality_tier_for(quality_key: Optional[str], layer_height_mm: float) -> str:
    """
    The `qualityType` to send. An explicit `machine.qualityProfileKey` must be
    a tier (or alias) slicer-service knows; with none, the tier is inferred
    from the layer height exactly as nozzle_selector._infer_quality_tier
    does. It is always sent explicitly — /analyze's own default is 'normal'.
    """
    if quality_key:
        k = quality_key.strip().lower()
        if k not in QUALITY_ALIAS:
            raise Tier2RequestError(
                f"machine.qualityProfileKey '{quality_key}' is not a quality tier "
                f"slicer-service resolves (valid: {sorted(QUALITY_TO_LAYER_HEIGHT)})"
            )
        return QUALITY_ALIAS[k]
    return min(QUALITY_TO_LAYER_HEIGHT.items(), key=lambda kv: abs(kv[1] - layer_height_mm))[0]


def select_nozzle(tier: str, layer_h: float) -> tuple[float, float]:
    """nozzle_selector.select_nozzle -> (nozzle mm, initial layer height mm)."""
    cands = [row for row in NOZZLE_MATRIX if row[2] <= layer_h <= row[3]]
    if not cands:
        raise Tier2RequestError(
            f"layer height {layer_h} mm is outside every nozzle's range "
            f"({NOZZLE_MATRIX[0][2]}-{NOZZLE_MATRIX[-1][3]} mm)"
        )
    matched = [row for row in cands if tier in row[1]]
    chosen = (matched or cands)[0]
    nozzle = chosen[0]
    if not (round(0.20 * nozzle, 4) <= layer_h <= round(0.75 * nozzle, 4)):
        raise Tier2RequestError(
            f"layer height {layer_h} mm violates FDM mechanics for the "
            f"{nozzle} mm nozzle slicer-service would select"
        )
    return nozzle, chosen[4]


def machine_class_for(_printer_id: str) -> str:
    return DEFAULT_MACHINE_CLASS


@lru_cache(maxsize=32)
def load_seed(machine_class: str, tier: str) -> dict:
    """machine_classes.load_machine_class: `<tier>.json`, else `normal.json`."""
    d = os.path.join(_resources(), "machine_classes", machine_class)
    path = os.path.join(d, f"{tier}.json")
    if not os.path.isfile(path):
        path = os.path.join(d, "normal.json")
    if not os.path.isfile(path):
        raise Tier2CatalogUnavailable(
            f"no machine-class seed for {machine_class}/{tier} under {d}"
        )
    with open(path, "r", encoding="utf-8") as fh:
        raw = json.load(fh)
    raw["_path"] = path
    return raw


def printer_ids() -> list[str]:
    """
    Printer ids slicer-service resolves: a `<model>.def.json` under
    `profiles/<family>/Definition/` with a matching
    `<model>_model_0.4.inst.cfg` variant — the pair
    `profiles.resolve_printer_profile` requires. Families' bare names
    ('Julia' etc.) also resolve on the slicer, but only to a default model,
    so only canonical model ids are offered.
    """
    root = os.path.join(_resources(), "profiles")
    out: set[str] = set()
    try:
        families = sorted(os.listdir(root))
    except OSError:
        return []
    for fam in families:
        def_dir = os.path.join(root, fam, "Definition")
        var_dir = os.path.join(root, fam, "Variants")
        if not os.path.isdir(def_dir):
            continue
        variants: set[str] = set()
        for _dp, _dn, files in os.walk(var_dir):
            variants.update(files)
        for f in os.listdir(def_dir):
            if f.endswith(".def.json"):
                model = f[: -len(".def.json")]
                if f"{model}_model_0.4.inst.cfg" in variants:
                    out.add(model)
    return sorted(out)


def material_keys() -> list[str]:
    """Bare keys that `resolve_material` maps to a file (pellet stock and
    anything only reachable by XML-content matching are excluded)."""
    keys: set[str] = set()
    for d in material_search_dirs():
        try:
            files = os.listdir(d)
        except OSError:
            continue
        for f in files:
            m = re.match(r"^(fracktal|generic)_(.+?)(_175)?\.xml\.fdm_material$", f)
            if not m or "pellet" in f.lower():
                continue
            key = normalize_material_key(m.group(2))
            try:
                resolve_material(key)
            except (Tier2RequestError, Tier2CatalogUnavailable):
                continue
            keys.add(key)
    return sorted(keys)


def quality_tiers_with_seed() -> list[str]:
    """Tiers with a REAL seed file. 'low' resolves on the slicer but silently
    borrows normal.json's speeds, so it is not offered."""
    d = os.path.join(_resources(), "machine_classes", DEFAULT_MACHINE_CLASS)
    return sorted(t for t in QUALITY_TO_LAYER_HEIGHT if os.path.isfile(os.path.join(d, f"{t}.json")))


# ------------------------------------------------------------------ resolution


@dataclass
class Tier2Plan:
    """Everything the Tier 2 call needs, and what it will actually run with."""

    form: dict[str, str]                       # /analyze form fields
    applied: dict[str, Any]                    # CuraEngine key -> value slicer-service emits
    sources: dict[str, str]                    # CuraEngine key -> which record set it
    requested: dict[str, tuple[str, Any]]      # CuraEngine key -> (contract path, value)
    divergences: list[dict] = field(default_factory=list)
    material: Optional[ResolvedMaterial] = None
    quality_tier: str = "normal"
    machine_class: str = DEFAULT_MACHINE_CLASS

    @property
    def blocking(self) -> list[dict]:
        return [d for d in self.divergences if d.get("pricingRelevant")]

    def settings_hash(self) -> str:
        payload = {
            "printerId": self.form.get("printerId"),
            "qualityType": self.quality_tier,
            "materialKey": self.form.get("materialKey"),
            "applied": self.applied,
        }
        blob = json.dumps(payload, sort_keys=True, default=str).encode()
        return "sha256:" + hashlib.sha256(blob).hexdigest()[:32]


def _get(d: dict, dotted: str) -> Any:
    cur: Any = d
    for part in dotted.split("."):
        if not isinstance(cur, dict):
            return None
        cur = cur.get(part)
    return cur


def _same(requested: Any, applied: Any) -> bool:
    if applied is None:
        return False
    if isinstance(requested, bool) or isinstance(applied, bool):
        return bool(requested) == bool(applied)
    if isinstance(requested, (int, float)) and isinstance(applied, (int, float)):
        a, b = float(requested), float(applied)
        return abs(a - b) <= max(1e-3, 5e-3 * max(abs(a), abs(b)))
    return str(requested).strip().lower() == str(applied).strip().lower()


def resolve(req) -> Tier2Plan:
    """
    Build the /analyze call for `req` and reproduce what slicer-service will
    apply for each verified key (cura_command.build_cura_command's order:
    machine-class record, then the material's `<cura:setting>` overrides,
    which win). Compare against the request's explicit values.
    """
    params = req.parameters.model_dump(exclude_none=True)
    machine = req.machine.model_dump(exclude_none=True)
    machine["speeds"] = req.machine.speeds.model_dump(exclude_none=True)
    material = req.material.model_dump(exclude_none=True)

    printer_id = (req.machine.slicerPrinterId or "").strip()
    if not printer_id:
        raise Tier2RequestError(
            "machine.slicerPrinterId is required for a Tier 2 (slicer) estimate"
        )
    if printer_id not in set(printer_ids()):
        raise Tier2RequestError(
            f"machine.slicerPrinterId '{printer_id}' is not a printer slicer-service "
            "resolves (see GET /estimator/profiles)"
        )

    mat = resolve_material(req.material.slicerMaterialKey or "")
    layer_h = round(float(params["layerHeightMm"]), 3)
    tier = quality_tier_for(req.machine.qualityProfileKey, layer_h)
    auto_nozzle, initial_h = select_nozzle(tier, layer_h)
    nozzle = float(req.machine.nozzleDiameterMm) if req.machine.nozzleDiameterMm else auto_nozzle

    mclass = machine_class_for(printer_id)
    seed = load_seed(mclass, tier)
    seed_src = f"machine-class seed {mclass}/{os.path.basename(seed['_path'])}"
    spd = seed["speeds"]

    # /analyze takes an int. A fractional request cannot be sent, and that is
    # a divergence, not a rounding detail.
    infill_req = params.get("infillPercent")
    infill_sent = int(round(float(infill_req))) if infill_req is not None else 20
    support_on = bool(params.get("supportEnabled", False))

    overrides = material_overrides(mat.path)
    speed_print = None
    if "speed_print" in overrides:
        try:
            speed_print = float(_literal(overrides["speed_print"]))
        except (TypeError, ValueError):
            speed_print = None
    scale = speed_print / float(spd["infillMmS"]) if speed_print and speed_print > 0 else 1.0
    mult = float(((seed.get("materialClasses") or {}).get("default") or {}).get("speedMultiplier", 1.0))

    def pspeed(v: float) -> float:
        return round(float(v) * mult * scale, 3)

    def tspeed(v: float) -> float:
        return round(float(v) * mult, 3)

    line_width = (
        round(nozzle * 1.05, 2)
        if "lineWidthMm" in (seed.get("placeholderFields") or [])
        else float(seed["lineWidthMm"])
    )
    pattern = (
        "zigzag"
        if float(infill_sent) > float(seed["infillZigzagAboveDensityPercent"])
        else str(seed["infillPattern"])
    )

    applied: dict[str, Any] = {
        "layer_height": layer_h,
        "layer_height_0": initial_h,
        "line_width": line_width,
        "wall_line_count": int(seed["wallCount"]),
        "top_layers": int(seed["topLayers"]),
        "bottom_layers": int(seed["bottomLayers"]),
        "infill_sparse_density": infill_sent,
        "infill_pattern": pattern,
        "support_enable": support_on,
        "adhesion_type": str(seed["adhesionType"]),
        "machine_nozzle_size": nozzle,
        "speed_wall_0": pspeed(spd["wallOuterMmS"]),
        "speed_wall_x": pspeed(spd["wallInnerMmS"]),
        "speed_topbottom": pspeed(spd["skinMmS"]),
        "speed_infill": pspeed(spd["infillMmS"]),
        "speed_travel": tspeed(spd["travelMmS"]),
        "speed_print_layer_0": pspeed(spd["firstLayerPrintMmS"]),
        "speed_travel_layer_0": tspeed(spd["firstLayerTravelMmS"]),
        "machine_acceleration": float(seed["accelerationMmS2"]),
        "machine_max_jerk_xy": float(seed["jerkMmS"]),
        "cool_min_layer_time": float(seed["minLayerTimeS"]),
        "cool_min_speed": float(seed["minSpeedMmS"]),
        "brim_line_count": int(seed["brimLineCount"]),
        "retraction_amount": float(seed["retractionMm"]),
        "retraction_retract_speed": float(seed["retractionSpeedMmS"]),
    }
    sources = {k: seed_src for k in applied}
    for k in ("layer_height", "infill_sparse_density", "support_enable", "machine_nozzle_size"):
        sources[k] = "transmitted"
    sources["layer_height_0"] = "slicer-service nozzle matrix"
    if scale != 1.0:
        for k in _PRINT_SPEED_KEYS & applied.keys():
            sources[k] = f"{seed_src} x speed_print {speed_print:g} from {mat.filename}"

    if support_on:
        applied["support_structure"] = str(seed["supportType"])
        applied["support_angle"] = float(seed["supportAngleDeg"])
        applied["speed_support_infill"] = pspeed(spd["supportMmS"])
        for k in ("support_structure", "support_angle", "speed_support_infill"):
            sources[k] = seed_src
        if seed.get("supportDensityPercent") is not None:
            applied["support_infill_rate"] = float(seed["supportDensityPercent"])
            sources["support_infill_rate"] = seed_src
        else:
            # Not emitted by slicer-service: the flattened printer
            # definition's own value applies, which this service does not
            # reproduce (def_json_resolver's inheritance walk).
            applied["support_infill_rate"] = None
            sources["support_infill_rate"] = "printer definition chain (not reproduced here)"
        applied["support_pattern"] = None
        sources["support_pattern"] = "printer definition chain (not reproduced here)"
        # materials._with_support_angle_fallback injects this into the
        # material overrides whenever the XML has none; it then overrides the
        # seed's support_angle like any material setting.
        if "support_angle" not in overrides:
            applied["support_angle"] = float(
                SUPPORT_ANGLE_FALLBACK_DEG.get(mat.normalized_key, DEFAULT_SUPPORT_ANGLE_DEG)
            )
            sources["support_angle"] = f"slicer-service support-angle fallback for '{mat.normalized_key}'"

    # Material <cura:setting> overrides are emitted last in every extruder's
    # scope, so they win over the machine-class values for the same key.
    for k, v in overrides.items():
        if k in applied and k != "speed_print":
            applied[k] = _literal(v)
            sources[k] = f"material override in {mat.filename}"

    # --- what the caller explicitly asked for ------------------------------
    request_view = {"parameters": params, "machine": machine}
    speed_mult = float(material.get("speedMultiplier") or 1.0)
    requested: dict[str, tuple[str, Any]] = {}
    for path, key, _blocking in FIELD_KEYS:
        v = _get(request_view, path)
        if v is None:
            continue
        if key in _PRINT_SPEED_KEYS:
            v = round(float(v) * speed_mult, 3)
        if key == "infill_pattern" and isinstance(v, str):
            v = v.strip().lower()
        requested[key] = (path, v)

    divergences: list[dict] = []
    blocking_keys = {k: b for _p, k, b in FIELD_KEYS}
    for key, (path, want) in requested.items():
        if key in _SUPPORT_ONLY_KEYS and not support_on:
            continue
        if key == "brim_line_count" and str(applied.get("adhesion_type")).lower() != "brim":
            continue
        have = applied.get(key)
        if have is None and key in applied:
            divergences.append({
                "key": key, "field": path, "requested": want, "applied": None,
                "source": sources.get(key), "pricingRelevant": False,
                "note": "value not controlled by slicer-service; cannot be verified",
            })
            continue
        if not _same(want, have):
            divergences.append({
                "key": key, "field": path, "requested": want, "applied": have,
                "source": sources.get(key), "pricingRelevant": blocking_keys.get(key, True),
            })

    form = {
        "printerId": printer_id,
        "infillPercent": str(infill_sent),
        "layerHeight": f"{layer_h:g}",
        "qualityType": tier,
        "supportEnabled": "true" if support_on else "false",
        "materialKey": mat.transmit_key,
        "materialDensity": f"{float(req.material.densityGCm3):g}",
        # The caller has already rotated the mesh (contract §2.1); the
        # orientation block is recorded, never re-applied.
        "rotationXDeg": "0", "rotationYDeg": "0", "rotationZDeg": "0",
    }
    if req.machine.nozzleDiameterMm:
        form["nozzleSizeMm"] = f"{float(req.machine.nozzleDiameterMm):g}"

    return Tier2Plan(
        form=form, applied=applied, sources=sources, requested=requested,
        divergences=divergences, material=mat, quality_tier=tier, machine_class=mclass,
    )


# ----------------------------------------------------------------- observation

# Layer-count tolerance: CuraEngine and `sections.layer_heights` agree
# exactly on the corpus, but a mesh whose top face lands on a layer boundary
# can round either way. Two layers or 2 %, whichever is larger. A wrong
# layer height is never inside that: 0.2 vs 0.3 mm is a 33 % difference.
LAYER_TOLERANCE_ABS = 2
LAYER_TOLERANCE_REL = 0.02

# Support volume below this with supports requested off is extrusion noise.
SUPPORT_NOISE_MM3 = 1.0

# Infill cross-check: observed infill volume / Tier 1's infill volume for the
# same applied settings. ADVISORY, not blocking, on measured evidence: a
# sweep of the research corpus x {5,10,20,50,80,90} % against the real
# slicer put solid parts at 0.82-1.21 (1.60 on a 10 mm column at 5 %, where
# CuraEngine's infill stops responding to density at all), but the 2 mm-wall
# hollow box at 0.01-0.03 at EVERY density — Tier 1 models infill inside
# walls CuraEngine fills with nothing. A 409 there would block a correct
# quote on a Tier 1 limitation. The blocking protection for infill density
# is the resolution check (the exact `-e0 -s infill_sparse_density=` the
# slicer emits, drift-guarded against slicer-service's own code — the B0
# root cause was that emission's scope). This check still reports a
# disagreement as an unverified divergence.
INFILL_RATIO_BAND = (0.6, 1.7)
INFILL_MIN_EXPECTED_MM3 = 200.0


def expected_layers(height_mm: float, layer_h: float, initial_h: float) -> int:
    """sections.layer_heights' count, which reproduces CuraEngine's."""
    if height_mm <= 0 or layer_h <= 0 or initial_h <= 0:
        return 0
    if height_mm <= initial_h:
        return 1
    return 1 + int(round((height_mm - initial_h) / layer_h + 1e-9))


def observe(
    plan: Tier2Plan,
    slicer: dict,
    height_mm: float,
    shadow_infill_mm3: Optional[float],
) -> list[dict]:
    """Post-slice checks against the numbers /analyze returned."""
    out: list[dict] = []
    applied = plan.applied

    if str(applied.get("adhesion_type", "")).lower() != "raft":
        want = expected_layers(height_mm, float(applied["layer_height"]), float(applied["layer_height_0"]))
        got = int(slicer.get("layers") or 0)
        tol = max(LAYER_TOLERANCE_ABS, int(math.ceil(LAYER_TOLERANCE_REL * want)))
        if abs(got - want) > tol:
            out.append({
                "key": "layer_count",
                "field": "parameters.layerHeightMm",
                "requested": want,
                "applied": got,
                "source": "observed in slice output",
                "pricingRelevant": True,
                "note": (
                    f"a {height_mm:.2f} mm part at layer_height={applied['layer_height']} / "
                    f"layer_height_0={applied['layer_height_0']} is {want} layers; the slice "
                    f"has {got} — the layer height was not applied, or not all of the "
                    "part was sliced"
                ),
            })

    support_vol = float(slicer.get("supportVolumeMm3") or 0.0)
    if not applied.get("support_enable") and support_vol > SUPPORT_NOISE_MM3:
        out.append({
            "key": "support_enable",
            "field": "parameters.supportEnabled",
            "requested": False,
            "applied": True,
            "source": "observed in slice output",
            "pricingRelevant": True,
            "note": f"supports were requested off but the slice extruded {support_vol:.1f} mm³ of support",
        })

    infill_vol = float(slicer.get("infillVolumeMm3") or 0.0)
    density = float(applied.get("infill_sparse_density") or 0)
    if density <= 0 and infill_vol > SUPPORT_NOISE_MM3:
        out.append({
            "key": "infill_sparse_density", "field": "parameters.infillPercent",
            "requested": 0, "applied": None, "source": "observed in slice output",
            "pricingRelevant": True,
            "note": f"0 % infill requested but the slice extruded {infill_vol:.1f} mm³ of infill",
        })
    elif density > 0 and shadow_infill_mm3 is not None and shadow_infill_mm3 >= INFILL_MIN_EXPECTED_MM3:
        ratio = infill_vol / shadow_infill_mm3
        lo, hi = INFILL_RATIO_BAND
        if not (lo <= ratio <= hi):
            out.append({
                "key": "infill_sparse_density",
                "field": "parameters.infillPercent",
                "requested": density,
                "applied": round(density * ratio, 1),
                "source": "observed in slice output (infill volume vs Tier 1 at the applied settings)",
                # Advisory — see INFILL_RATIO_BAND. The slice's own number is
                # what gets priced; this says it could not be corroborated.
                "pricingRelevant": False,
                "note": (
                    f"slice infill {infill_vol:.0f} mm³ vs {shadow_infill_mm3:.0f} mm³ from Tier 1 "
                    f"(ratio {ratio:.2f}, band {lo}-{hi}): either the density was not applied or "
                    "Tier 1 misjudges this geometry (thin walls) — not blocking"
                ),
            })
    return out


# ----------------------------------------------------- Tier 1 shadow settings


def shadow_blocks(plan: Tier2Plan, req) -> tuple[dict, dict]:
    """
    `parameters` and `machine` blocks for a Tier 1 run that models what
    Tier 2 actually ran with — so the calibration sample pairs like with like
    and the infill check compares the same density. Request values the
    slicer cannot see (skin overlap, support XY distance, ...) are kept.
    """
    a = plan.applied
    params = req.parameters.model_dump(exclude_none=True)
    params.update({
        "layerHeightMm": a["layer_height"],
        "initialLayerHeightMm": a["layer_height_0"],
        "lineWidthMm": a["line_width"],
        "wallCount": int(a["wall_line_count"]),
        "topLayers": int(a["top_layers"]),
        "bottomLayers": int(a["bottom_layers"]),
        "infillPercent": float(a["infill_sparse_density"]),
        "infillPattern": str(a["infill_pattern"]),
        "supportEnabled": bool(a["support_enable"]),
        "adhesionType": str(a["adhesion_type"]),
    })
    if a.get("support_enable"):
        params["supportType"] = a.get("support_structure", params.get("supportType"))
        params["supportAngleDeg"] = a.get("support_angle", params.get("supportAngleDeg"))
        if a.get("support_infill_rate") is not None:
            params["supportDensityPercent"] = a["support_infill_rate"]

    machine = req.machine.model_dump(exclude_none=True)
    speeds = dict(req.machine.speeds.model_dump(exclude_none=True))
    # Tier 1 multiplies print speeds by material.speedMultiplier itself; the
    # applied values already include every scale the slicer used, so divide
    # it back out.
    mult = float(req.material.speedMultiplier or 1.0)
    speeds.update({
        "wall": a["speed_wall_0"] / mult,
        "innerWall": a["speed_wall_x"] / mult,
        "skin": a["speed_topbottom"] / mult,
        "infill": a["speed_infill"] / mult,
        "travel": a["speed_travel"],
        "firstLayerPrint": a["speed_print_layer_0"] / mult,
        "firstLayerTravel": a["speed_travel_layer_0"],
    })
    if a.get("speed_support_infill") is not None:
        speeds["support"] = a["speed_support_infill"] / mult
    machine["speeds"] = speeds
    machine.update({
        "nozzleDiameterMm": a["machine_nozzle_size"],
        "accelerationMmS2": a["machine_acceleration"],
        "jerkMmS": a["machine_max_jerk_xy"],
        "minLayerTimeS": a["cool_min_layer_time"],
        "minSpeedMmS": a["cool_min_speed"],
        "brimLineCount": int(a["brim_line_count"]),
        "retractionMm": a["retraction_amount"],
        "retractionSpeedMmS": a["retraction_retract_speed"],
    })
    return params, machine
