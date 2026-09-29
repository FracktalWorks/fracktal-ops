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
`julia_250`, `volterra_300_alf` and `twin_dragon_600` (the three catalog
machines) have real Normal/High/Ultra records, generated from a Fracktory
5.9.13 resolve by `docs/research/fdm-costing/generate_machine_class.py`.
Every other printer model borrows julia_250's record -- see
`MACHINE_CLASS_MAP` below.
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
# Printer model -> machine class. The three catalog machines (seed_catalog.py:
# Julia 250, Volterra 300 ALF, Twin Dragon 600) have their own records,
# generated from Fracktory. Every other model is an explicit placeholder on
# julia_250's record, not a claim that it behaves like one; generate a real
# record (generate_machine_class.py <model>) before selling time on it.
# ---------------------------------------------------------------------------
MACHINE_CLASS_MAP: dict[str, str] = {
    "volterra_300_alf": "volterra_300_alf",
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
    "twin_dragon_600": "twin_dragon_600",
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
class FlowSettings:
    """Extrusion flow, % of nominal. Fracktory's profile prints every feature
    at 95 % (first layer 99.75, support interface/bridge 90.25); leaving it at
    stock 100 over-counts material by ~5 % (2026-09-28 sensitivity run vs a
    Fracktory 5.9.13 resolve). `None` = don't emit (stock engine default)."""

    material_flow_percent: Optional[float] = None
    first_layer_flow_percent: Optional[float] = None
    skin_first_layer_flow_percent: Optional[float] = None
    support_interface_flow_percent: Optional[float] = None


@dataclass(frozen=True)
class TravelSettings:
    """Travel/retraction behaviour that changes print time: Z-hop (+2.2 %
    time on the reference part when missing), combing, seam placement."""

    combing: Optional[str] = None
    hop_mm: Optional[float] = None
    hop_only_when_collides: bool = False
    extra_prime_mm: Optional[float] = None
    z_seam_type: Optional[str] = None
    # Only matters when combing is on (TPU's material file turns it on):
    # travels longer than this retract (and re-prime) instead of combing.
    combing_max_distance_mm: Optional[float] = None


@dataclass(frozen=True)
class BridgeSettings:
    """Bridge detection + its own slower speeds (+1.8 % time when missing)."""

    enabled: bool = False
    wall_speed_mm_s: Optional[float] = None
    skin_speed_mm_s: Optional[float] = None
    skin_speed_2_mm_s: Optional[float] = None
    skin_speed_3_mm_s: Optional[float] = None
    wall_flow_percent: Optional[float] = None
    skin_flow_percent: Optional[float] = None
    wall_min_length_mm: Optional[float] = None
    sparse_infill_max_density_percent: Optional[float] = None


@dataclass(frozen=True)
class SkinSettings:
    """Skin trimming/expansion and infill-overlap rules (~1 % time and
    material together on the reference part)."""

    preshrink_mm: Optional[float] = None
    expand_mm: Optional[float] = None
    min_width_for_expansion_mm: Optional[float] = None
    infill_overlap_percent: Optional[float] = None
    infill_wipe_distance_mm: Optional[float] = None


@dataclass(frozen=True)
class TreeSupportSettings:
    """Tree-support geometry. CuraEngine's stock tree settings build a very
    different tree than Fracktory's (angle 30 vs stock 60, thinner branches):
    -6.7 % time / -4.6 % material when missing on the reference part."""

    angle_deg: Optional[float] = None
    angle_slow_deg: Optional[float] = None
    branch_diameter_mm: Optional[float] = None
    branch_diameter_angle_deg: Optional[float] = None
    max_diameter_mm: Optional[float] = None
    tip_diameter_mm: Optional[float] = None
    top_rate_percent: Optional[float] = None
    branch_reach_limit_mm: Optional[float] = None
    # Enum in fdmprinter (buildplate/graceful); Fracktory's own base profile
    # sends a literal 0 for Julia, which the engine reads as buildplate.
    rest_preference: Optional[str] = None


@dataclass(frozen=True)
class SupportDetailSettings:
    """Support interface/roof/bottom, clearances and support brim. Stock
    CuraEngine prints interfaces 1 mm high at 100 % density (concentric);
    Fracktory prints 0.4 mm at 33.3 % (grid), with 0.2 mm Z / 0.68 mm XY
    clearance -- a large share of a supported part's time and material."""

    interface_height_mm: Optional[float] = None
    interface_density_percent: Optional[float] = None
    interface_pattern: Optional[str] = None
    interface_wall_count: Optional[int] = None
    interface_offset_mm: Optional[float] = None
    minimum_interface_area_mm2: Optional[float] = None
    z_distance_mm: Optional[float] = None
    xy_distance_mm: Optional[float] = None
    bottom_stair_step_height_mm: Optional[float] = None
    minimum_support_area_mm2: Optional[float] = None
    brim_line_count: Optional[int] = None
    brim_width_mm: Optional[float] = None
    use_towers: Optional[bool] = None
    skip_some_zags: Optional[bool] = None
    skip_zag_per_mm: Optional[float] = None
    zag_skip_count: Optional[int] = None
    fan_enable: Optional[bool] = None
    z_seam_min_distance_mm: Optional[float] = None
    infill_layer_thickness_mm: Optional[float] = None
    gradual_infill_step_height_mm: Optional[float] = None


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
    # Fracktory prints fewer solid bottom layers on layer 1 than bottomLayers
    # (3 vs 4 at Normal); None keeps the old behaviour (= bottom_layers).
    initial_bottom_layers: Optional[int] = None
    flow: FlowSettings = field(default_factory=FlowSettings)
    travel: TravelSettings = field(default_factory=TravelSettings)
    bridge: BridgeSettings = field(default_factory=BridgeSettings)
    skin: SkinSettings = field(default_factory=SkinSettings)
    tree_support: TreeSupportSettings = field(default_factory=TreeSupportSettings)
    support_detail: SupportDetailSettings = field(default_factory=SupportDetailSettings)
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


def _opt_float(d: dict, key: str) -> Optional[float]:
    v = d.get(key)
    return float(v) if v is not None else None


def _flow_from_dict(d: Optional[dict]) -> FlowSettings:
    d = d or {}
    return FlowSettings(
        material_flow_percent=_opt_float(d, "materialFlowPercent"),
        first_layer_flow_percent=_opt_float(d, "firstLayerFlowPercent"),
        skin_first_layer_flow_percent=_opt_float(d, "skinFirstLayerFlowPercent"),
        support_interface_flow_percent=_opt_float(d, "supportInterfaceFlowPercent"),
    )


def _travel_from_dict(d: Optional[dict]) -> TravelSettings:
    d = d or {}
    return TravelSettings(
        combing=d.get("combing"),
        hop_mm=_opt_float(d, "hopMm"),
        hop_only_when_collides=bool(d.get("hopOnlyWhenCollides", False)),
        extra_prime_mm=_opt_float(d, "extraPrimeMm"),
        z_seam_type=d.get("zSeamType"),
        combing_max_distance_mm=_opt_float(d, "combingMaxDistanceMm"),
    )


def _bridge_from_dict(d: Optional[dict]) -> BridgeSettings:
    d = d or {}
    return BridgeSettings(
        enabled=bool(d.get("enabled", False)),
        wall_speed_mm_s=_opt_float(d, "wallSpeedMmS"),
        skin_speed_mm_s=_opt_float(d, "skinSpeedMmS"),
        skin_speed_2_mm_s=_opt_float(d, "skinSpeed2MmS"),
        skin_speed_3_mm_s=_opt_float(d, "skinSpeed3MmS"),
        wall_flow_percent=_opt_float(d, "wallFlowPercent"),
        skin_flow_percent=_opt_float(d, "skinFlowPercent"),
        wall_min_length_mm=_opt_float(d, "wallMinLengthMm"),
        sparse_infill_max_density_percent=_opt_float(d, "sparseInfillMaxDensityPercent"),
    )


def _skin_from_dict(d: Optional[dict]) -> SkinSettings:
    d = d or {}
    return SkinSettings(
        preshrink_mm=_opt_float(d, "preshrinkMm"),
        expand_mm=_opt_float(d, "expandMm"),
        min_width_for_expansion_mm=_opt_float(d, "minWidthForExpansionMm"),
        infill_overlap_percent=_opt_float(d, "infillOverlapPercent"),
        infill_wipe_distance_mm=_opt_float(d, "infillWipeDistanceMm"),
    )


def _tree_from_dict(d: Optional[dict]) -> TreeSupportSettings:
    d = d or {}
    rest = d.get("restPreference")
    return TreeSupportSettings(
        angle_deg=_opt_float(d, "angleDeg"),
        angle_slow_deg=_opt_float(d, "angleSlowDeg"),
        branch_diameter_mm=_opt_float(d, "branchDiameterMm"),
        branch_diameter_angle_deg=_opt_float(d, "branchDiameterAngleDeg"),
        max_diameter_mm=_opt_float(d, "maxDiameterMm"),
        tip_diameter_mm=_opt_float(d, "tipDiameterMm"),
        top_rate_percent=_opt_float(d, "topRatePercent"),
        branch_reach_limit_mm=_opt_float(d, "branchReachLimitMm"),
        rest_preference=(str(rest) if rest is not None else None),
    )


def _support_detail_from_dict(d: Optional[dict]) -> SupportDetailSettings:
    d = d or {}

    def opt_int(k):
        return int(d[k]) if d.get(k) is not None else None

    def opt_bool(k):
        return bool(d[k]) if d.get(k) is not None else None

    return SupportDetailSettings(
        interface_height_mm=_opt_float(d, "interfaceHeightMm"),
        interface_density_percent=_opt_float(d, "interfaceDensityPercent"),
        interface_pattern=d.get("interfacePattern"),
        interface_wall_count=opt_int("interfaceWallCount"),
        interface_offset_mm=_opt_float(d, "interfaceOffsetMm"),
        minimum_interface_area_mm2=_opt_float(d, "minimumInterfaceAreaMm2"),
        z_distance_mm=_opt_float(d, "zDistanceMm"),
        xy_distance_mm=_opt_float(d, "xyDistanceMm"),
        bottom_stair_step_height_mm=_opt_float(d, "bottomStairStepHeightMm"),
        minimum_support_area_mm2=_opt_float(d, "minimumSupportAreaMm2"),
        brim_line_count=opt_int("brimLineCount"),
        brim_width_mm=_opt_float(d, "brimWidthMm"),
        use_towers=opt_bool("useTowers"),
        skip_some_zags=opt_bool("skipSomeZags"),
        skip_zag_per_mm=_opt_float(d, "skipZagPerMm"),
        zag_skip_count=opt_int("zagSkipCount"),
        fan_enable=opt_bool("fanEnable"),
        z_seam_min_distance_mm=_opt_float(d, "zSeamMinDistanceMm"),
        infill_layer_thickness_mm=_opt_float(d, "infillLayerThicknessMm"),
        gradual_infill_step_height_mm=_opt_float(d, "gradualInfillStepHeightMm"),
    )


def _parse_machine_class_json(raw: dict, machine_class: str, quality_tier: str) -> MachineClassSettings:
    support_density = raw.get("supportDensityPercent")
    initial_bottom = raw.get("initialBottomLayers")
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
        initial_bottom_layers=(int(initial_bottom) if initial_bottom is not None else None),
        flow=_flow_from_dict(raw.get("flow")),
        travel=_travel_from_dict(raw.get("travel")),
        bridge=_bridge_from_dict(raw.get("bridge")),
        skin=_skin_from_dict(raw.get("skin")),
        tree_support=_tree_from_dict(raw.get("treeSupport")),
        support_detail=_support_detail_from_dict(raw.get("supportDetail")),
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
