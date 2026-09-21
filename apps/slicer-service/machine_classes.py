"""
Machine-Class Settings Record (FC-1)
=====================================
Decided 2026-09-19 (Pavan) — see `docs/FDM-COSTING-RESEARCH.md`'s Decision
block and `docs/TEAM-TASKS.md` FC-1, tracked in GitHub issue #218.

Headless CuraEngine never evaluates the vendored Fracktal profiles'
formula-valued settings (`speed_wall = speed_print * ratio`-style
expressions) — only literal `default_value`s are read, so every slice has
been silently running on CuraEngine's stock `fdmprinter` defaults
regardless of which Julia profile was nominally selected. Rather than
building a restricted Python evaluator for Cura's `value` formulas, the
decision was to stop depending on the profile inheritance chain entirely
and drive both CuraEngine (Tier 2, this module's consumer) and the future
per-layer estimator (Tier 1) from one explicit, generic **machine-class
settings record**: ~15 fields per machine class x quality tier, plus a
per-material-class multiplier block, versioned as seed JSON so the slicer
works with no DB (an admin-editable JSON column on `Machine` is a later,
separate Track A schema change).

This module owns the record's shape (`MachineClassSettings` and its
sub-dataclasses) and the loader that reads the versioned seed JSON. It
does NOT decide CLI scoping (global vs per-extruder) — that's
`cura_command.py`'s job (`partition_by_scope`). NOTE: the scope rule is
empirical, not derived from `settable_per_extruder` (2026-09-21 real-binary
check: almost every field must be emitted in extruder scope, because the
flattened extruder definition's stock defaults shadow a global `-s`).

Seed data lives in `resources/machine_classes/{machine_class}/{quality_tier}.json`.
Today only `julia_250` (Normal/High/Ultra) has real seed data — see
`MACHINE_CLASS_MAP` below for how every other printer model is resolved to
it as a placeholder, exactly the same "borrow another profile's numbers"
shim already established for quality-speed families elsewhere in this
service (see the `slicer-service` skill's printer-definitions table).
"""

from __future__ import annotations

import json
import logging
import os
from dataclasses import dataclass, field
from functools import lru_cache
from typing import Optional

from extruders import normalize_printer_model
from nozzle_selector import _QUALITY_ALIAS

logger = logging.getLogger("uvicorn")

# The Decision block's "+ interface x0.7" note: support interface speed is
# never an independent seed value, it's always this fraction of
# `speeds.supportMmS` — single source of truth, computed, not stored, so it
# can't drift from the base support speed if that's ever edited.
SUPPORT_INTERFACE_SPEED_RATIO = 0.7

_DEFAULT_MACHINE_CLASS = "julia_250"

# ---------------------------------------------------------------------------
# Printer model -> machine class. Only julia_250 has a real seed today (FC-1
# scope). Every other printer model is temporarily pointed at it so
# cura_command.py has *something* to load for every printer this service
# already supports — an explicit placeholder, not a claim that a Twin Dragon
# 600 actually behaves like a Julia 250. Matches CLAUDE.md backlog item #20
# ("real per-variant quality profiles ... all currently borrow julia_extended
# (or pro_dual) speeds via the shim map") — same shape of gap, new mechanism.
# Expand this map (and add real seed JSON) machine class by machine class as
# real settings dumps become available; don't treat this as a completed table.
# ---------------------------------------------------------------------------
MACHINE_CLASS_MAP: dict[str, str] = {
    "volterra_300_alf": _DEFAULT_MACHINE_CLASS,
    "snowflake": _DEFAULT_MACHINE_CLASS,
    "julia_200": _DEFAULT_MACHINE_CLASS,
    "julia_250": _DEFAULT_MACHINE_CLASS,
    "julia_advanced": _DEFAULT_MACHINE_CLASS,
    "julia_extended": _DEFAULT_MACHINE_CLASS,
    "julia_intermediate": _DEFAULT_MACHINE_CLASS,
    "julia_plus": _DEFAULT_MACHINE_CLASS,
    "julia_pro_single": _DEFAULT_MACHINE_CLASS,
    "dragon_400": _DEFAULT_MACHINE_CLASS,
    "dragon_500": _DEFAULT_MACHINE_CLASS,
    "dragon_700": _DEFAULT_MACHINE_CLASS,
    "twin_dragon_300": _DEFAULT_MACHINE_CLASS,
    "twin_dragon_400": _DEFAULT_MACHINE_CLASS,
    "twin_dragon_600": _DEFAULT_MACHINE_CLASS,
    "twin_dragon_600x300": _DEFAULT_MACHINE_CLASS,
    "volterra_dual": _DEFAULT_MACHINE_CLASS,
    "julia_pro_dual": _DEFAULT_MACHINE_CLASS,
}


@dataclass(frozen=True)
class SpeedSettings:
    """The Decision block's per-feature speeds. `wall_inner_mm_s` drives
    both `speed_wall_x` and `speed_wall` (the doc lists both Cura settings
    for one field); `support_interface` is deliberately absent — see
    SUPPORT_INTERFACE_SPEED_RATIO above."""

    wall_outer_mm_s: float
    wall_inner_mm_s: float
    skin_mm_s: float
    infill_mm_s: float
    travel_mm_s: float
    first_layer_print_mm_s: float
    first_layer_travel_mm_s: float
    support_mm_s: float

    @property
    def support_interface_mm_s(self) -> float:
        return round(self.support_mm_s * SUPPORT_INTERFACE_SPEED_RATIO, 3)


@dataclass(frozen=True)
class MaterialClassMultiplier:
    """Per-material-class scaling, from the .fdm_material XML today for
    printTempC/bedTempC (this block mirrors those values for a
    self-contained record Tier 1 can read without touching materials.py) —
    speedMultiplier and maxFlowMm3S are the two genuinely new knobs."""

    speed_multiplier: float = 1.0
    max_flow_mm3_s: float = 12.0
    print_temp_c: float = 190.0
    bed_temp_c: float = 60.0
    density_g_cm3: float = 1.24


@dataclass(frozen=True)
class Calibration:
    """Reserved for the fitted per-machine (a, b) calibration coefficients
    FC-7 will populate (`T = a * T_estimate + b`). Deliberately inert here —
    no fitting logic lives in this module, just the field, so FC-7 doesn't
    need a schema migration to land."""

    a: float = 1.0
    b: float = 0.0


@dataclass(frozen=True)
class MachineClassSettings:
    """The ~15-field explicit settings record for one (machine class,
    quality tier) pair, per `docs/FDM-COSTING-RESEARCH.md`'s Decision
    block. `source_verified_at` is a human sign-off field — see the
    module-level note in `load_machine_class` — and must never be set by
    code."""

    machine_class: str
    quality_tier: str
    nozzle_diameter_mm: float
    line_width_mm: float
    layer_height_mm: float
    initial_layer_height_mm: float
    wall_count: int
    top_layers: int
    bottom_layers: int
    speeds: SpeedSettings
    acceleration_mm_s2: float
    jerk_mm_s: float
    min_layer_time_s: float
    min_speed_mm_s: float
    infill_pattern: str
    infill_zigzag_above_density_percent: float
    support_type: str
    support_angle_deg: float
    # None ("-" in the Decision block's table) means: no seed override,
    # leave CuraEngine's own stock default (`support_infill_rate`) in
    # effect. Do not coerce this to a number.
    support_density_percent: Optional[float]
    support_interface: bool
    adhesion_type: str
    brim_line_count: int
    retraction_mm: float
    retraction_speed_mm_s: float
    material_classes: dict[str, MaterialClassMultiplier] = field(default_factory=dict)
    calibration: Calibration = field(default_factory=Calibration)
    # Human sign-off only (FC-1 acceptance criterion (a)) — confirmed
    # against a real Fracktory desktop-app settings dump. Never set this
    # from code; it must stay None until a person does that diff and
    # records it in PROGRESS.md.
    source_verified_at: Optional[str] = None
    placeholder_fields: tuple[str, ...] = ()

    def material_class(self, name: str = "default") -> MaterialClassMultiplier:
        """Looks up a material-class multiplier, falling back to a neutral
        (1.0x, no-op) multiplier if the record doesn't define `name` — so a
        yet-unclassified material never silently loses its printability,
        it just gets no speed/flow adjustment."""
        return self.material_classes.get(name, MaterialClassMultiplier())


def get_machine_classes_dir(base_dir: Optional[str] = None) -> str:
    """Locates resources/machine_classes/, mirroring extruders.py's
    get_base_resources_dir() dev-vs-container fallback."""
    if base_dir:
        return os.path.join(base_dir, "machine_classes")

    current_dir = os.path.dirname(os.path.abspath(__file__))
    local = os.path.join(current_dir, "resources", "machine_classes")
    if os.path.isdir(local):
        return local

    container = "/app/resources/machine_classes"
    if os.path.isdir(container):
        return container

    return local


def _resolve_machine_class_name(printer_id: str) -> str:
    canonical = normalize_printer_model(printer_id)
    return MACHINE_CLASS_MAP.get(canonical, _DEFAULT_MACHINE_CLASS)


def _resolve_quality_tier_name(quality_tier: str) -> str:
    key = (quality_tier or "normal").strip().lower()
    return _QUALITY_ALIAS.get(key, key)


def _speeds_from_dict(d: dict) -> SpeedSettings:
    return SpeedSettings(
        wall_outer_mm_s=float(d["wallOuterMmS"]),
        wall_inner_mm_s=float(d["wallInnerMmS"]),
        skin_mm_s=float(d["skinMmS"]),
        infill_mm_s=float(d["infillMmS"]),
        travel_mm_s=float(d["travelMmS"]),
        first_layer_print_mm_s=float(d["firstLayerPrintMmS"]),
        first_layer_travel_mm_s=float(d["firstLayerTravelMmS"]),
        support_mm_s=float(d["supportMmS"]),
    )


def _material_classes_from_dict(d: dict) -> dict[str, MaterialClassMultiplier]:
    result: dict[str, MaterialClassMultiplier] = {}
    for name, mc in (d or {}).items():
        result[name] = MaterialClassMultiplier(
            speed_multiplier=float(mc.get("speedMultiplier", 1.0)),
            max_flow_mm3_s=float(mc.get("maxFlowMm3S", 12.0)),
            print_temp_c=float(mc.get("printTempC", 190.0)),
            bed_temp_c=float(mc.get("bedTempC", 60.0)),
            density_g_cm3=float(mc.get("densityGCm3", 1.24)),
        )
    return result


def _parse_machine_class_json(raw: dict, machine_class: str, quality_tier: str) -> MachineClassSettings:
    support_density = raw.get("supportDensityPercent")
    return MachineClassSettings(
        machine_class=raw.get("machineClass", machine_class),
        quality_tier=raw.get("qualityTier", quality_tier),
        nozzle_diameter_mm=float(raw["nozzleDiameterMm"]),
        line_width_mm=float(raw["lineWidthMm"]),
        layer_height_mm=float(raw["layerHeightMm"]),
        initial_layer_height_mm=float(raw["initialLayerHeightMm"]),
        wall_count=int(raw["wallCount"]),
        top_layers=int(raw["topLayers"]),
        bottom_layers=int(raw["bottomLayers"]),
        speeds=_speeds_from_dict(raw["speeds"]),
        acceleration_mm_s2=float(raw["accelerationMmS2"]),
        jerk_mm_s=float(raw["jerkMmS"]),
        min_layer_time_s=float(raw["minLayerTimeS"]),
        min_speed_mm_s=float(raw["minSpeedMmS"]),
        infill_pattern=str(raw["infillPattern"]),
        infill_zigzag_above_density_percent=float(raw["infillZigzagAboveDensityPercent"]),
        support_type=str(raw["supportType"]),
        support_angle_deg=float(raw["supportAngleDeg"]),
        support_density_percent=(float(support_density) if support_density is not None else None),
        support_interface=bool(raw["supportInterface"]),
        adhesion_type=str(raw["adhesionType"]),
        brim_line_count=int(raw["brimLineCount"]),
        retraction_mm=float(raw["retractionMm"]),
        retraction_speed_mm_s=float(raw["retractionSpeedMmS"]),
        material_classes=_material_classes_from_dict(raw.get("materialClasses", {})),
        calibration=Calibration(
            a=float(raw.get("calibration", {}).get("a", 1.0)),
            b=float(raw.get("calibration", {}).get("b", 0.0)),
        ),
        source_verified_at=raw.get("sourceVerifiedAt"),
        placeholder_fields=tuple(raw.get("placeholderFields", ())),
    )


@lru_cache(maxsize=64)
def load_machine_class(
    printer_id: str,
    quality_tier: str,
    material_class: str = "default",
    base_dir: Optional[str] = None,
) -> MachineClassSettings:
    """
    Loads the machine-class settings record for a printer + quality tier.

    `material_class` is accepted (per FC-1's requested signature) but is not
    used to select *which JSON file* loads — every quality-tier file already
    carries its full `materialClasses` map, and callers read the specific
    multiplier back out via `.material_class(name)`. Real materialKey ->
    material_class categorization (grouping PLA/CF-Nylon/TPU/etc into
    speed-multiplier tiers) doesn't exist yet — this is the same still-open
    gap as CLAUDE.md backlog item #22 ("materialKey never reaches the live
    slice"), just now expressed as a machine-class concept too. Every seed
    file today only defines a "default" entry (PLA's numbers), so an
    unrecognized `material_class` name safely falls back to a neutral (1.0x)
    multiplier via `MachineClassSettings.material_class()` rather than
    raising.

    Falls back to the "normal" tier's JSON (with a warning) if the
    requested tier has no seed file yet — e.g. "low", which nozzle_selector
    supports but FC-1's scope explicitly only seeds Normal/High/Ultra.
    """
    machine_class_name = _resolve_machine_class_name(printer_id)
    tier = _resolve_quality_tier_name(quality_tier)

    classes_dir = get_machine_classes_dir(base_dir)
    class_dir = os.path.join(classes_dir, machine_class_name)
    tier_path = os.path.join(class_dir, f"{tier}.json")

    if not os.path.isfile(tier_path):
        fallback_path = os.path.join(class_dir, "normal.json")
        if tier != "normal" and os.path.isfile(fallback_path):
            logger.warning(
                "No machine-class seed for %s/%s (%s) -- falling back to "
                "normal.json. FC-1 only seeded Normal/High/Ultra for "
                "julia_250; add a real seed file for this tier when data "
                "is available.",
                machine_class_name, tier, tier_path,
            )
            tier_path = fallback_path
        else:
            raise FileNotFoundError(
                f"No machine-class settings JSON for machine_class="
                f"'{machine_class_name}', quality_tier='{tier}' "
                f"(looked in {class_dir})"
            )

    with open(tier_path, "r", encoding="utf-8") as f:
        raw = json.load(f)

    return _parse_machine_class_json(raw, machine_class_name, tier)
