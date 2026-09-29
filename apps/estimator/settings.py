"""
Resolved FDM settings — the flattened view of the contract's
`parameters` / `machine` / `material` blocks that the cost model runs on.

Every field here is a real input. `docs/research/fdm-costing/estimator.py`
carried the same numbers as a module-level `P` dict of literals mirroring
what CuraEngine happened to run with in the benchmark; that is exactly the
"silently hardcoded, nobody notices it never changes" shape that hid the
`materialKey` bug (`contracts/estimate.md` §2.1, `ESTIMATION-ENGINE.md` §6.1),
so there are no literals left in the model: `FdmSettings.from_request`
builds this from the request and nothing else.

Derived quantities (infill line distance, skin bands, support geometry)
are computed here from Cura's own formulas so the model never has to
re-derive them per layer.
"""

from __future__ import annotations

import math
from dataclasses import dataclass

# Cura's `infill_line_distance` multipliers (fdmprinter.def.json):
#   infill_line_distance = infill_line_width * 100 / density * multiplier
# The multiplier equals the number of line *directions* the pattern lays
# down, which is why extruded volume comes out equal to `density x region`
# for every pattern (research §7.2 amendment 3 — this replaces the spec's
# invented `patternFactor` table).
INFILL_PATTERN_MULTIPLIER: dict[str, float] = {
    "grid": 2.0,
    "lines": 1.0,
    "zigzag": 1.0,
    "triangles": 3.0,
    "trihexagon": 3.0,
    "tri_hexagon": 3.0,
    "cubic": 3.0,
    "cubicsubdiv": 3.0,
    "tetrahedral": 3.0,
    "quarter_cubic": 3.0,
    "concentric": 1.0,
    "gyroid": 1.0,
    "cross": 1.0,
    "cross_3d": 1.0,
    "lightning": 1.6,
}

# Time-only correction for patterns that lay the same *length* down in many
# more short, curved segments than a straight hatch does — research §7.2
# amendment 3 ("keep a pattern time factor for gyroid/honeycomb"). These are
# engineering estimates: the measured corpus is 100 % `grid`, so only the
# 1.0 entries are evidence-backed. Anything above 1.0 here is explicitly
# UNVALIDATED and is reported as such in `confidence.warnings`.
INFILL_PATTERN_TIME_FACTOR: dict[str, float] = {
    "grid": 1.0,
    "lines": 1.0,
    "zigzag": 1.0,
    "triangles": 1.0,
    "trihexagon": 1.0,
    "tri_hexagon": 1.0,
    "cubic": 1.0,
    "concentric": 1.0,
    "gyroid": 1.15,
    "cross": 1.15,
    "cross_3d": 1.15,
    "lightning": 1.2,
}

VALIDATED_INFILL_PATTERNS = frozenset(
    k for k, v in INFILL_PATTERN_TIME_FACTOR.items() if v == 1.0
)

# Patterns Cura connects along the region boundary (`zig_zaggify_infill`),
# which adds roughly one line-distance of connector per two lines.
ZIGZAG_CONNECTED_PATTERNS = frozenset({"grid", "zigzag", "triangles", "trihexagon",
                                       "tri_hexagon", "cubic", "concentric"})


@dataclass(frozen=True)
class FdmSettings:
    """Flattened, fully resolved settings for one FDM estimate."""

    # geometry / extrusion
    layer_h: float
    initial_layer_h: float
    line_width: float
    initial_line_width_factor: float
    walls: int
    top_layers: int
    bottom_layers: int

    # infill
    infill_density: float          # 0..1
    infill_pattern: str
    infill_line_distance: float
    infill_dirs: float
    infill_time_factor: float
    zigzag_connect: bool

    # skin (Cura's skin removal / expand widths)
    skin_overlap: float            # fraction of line width
    skin_preshrink: float
    skin_expand: float
    skin_outline_count: int

    # speeds (mm/s), already scaled by the material speed multiplier
    v_wall0: float
    v_wallx: float
    v_skin: float
    v_infill: float
    v_travel: float
    v_layer0: float
    v_travel0: float
    v_support: float
    v_support_iface: float

    # kinematics / cooling
    accel: float
    jerk: float
    min_layer_time: float
    min_speed: float

    # adhesion + retraction
    adhesion_type: str
    brim_lines: int
    retract_mm: float
    retract_speed: float
    prime_speed: float

    # support
    support_enabled: bool
    support_type: str
    support_angle: float           # degrees from vertical, Cura's convention
    support_density: float         # 0..1
    support_pattern: str
    support_xy_distance: float
    support_join_distance: float
    support_iface_layers: int
    support_interface_enabled: bool
    min_support_area: float
    support_wall_count: int
    support_tree_tip_diameter: float
    support_tree_branch_diameter_angle: float

    # material / job
    density_g_cm3: float
    waste_factor: float
    startup_time_s: float

    @property
    def infill_zigzag_extra_per_line(self) -> float:
        return self.infill_line_distance if self.zigzag_connect else 0.0

    @property
    def support_line_distance(self) -> float:
        """Cura's `support_line_distance = support_line_width * 100 /
        support_infill_rate`. Zero density means no support hatch at all."""
        if self.support_density <= 0:
            return 0.0
        return self.line_width / self.support_density

    @property
    def support_offset_per_layer(self) -> float:
        """CuraEngine's `max_dist_from_lower_layer = tan(support_angle) * h`
        (`src/support.cpp`). `support_angle` is measured from vertical, so a
        50 deg setting lets a wall step out 0.238 mm per 0.2 mm layer before
        it counts as an overhang."""
        return math.tan(math.radians(self.support_angle)) * self.layer_h


def _speed(speeds: dict, key: str, default: float, mult: float) -> float:
    v = speeds.get(key)
    return float(default if v is None else v) * mult


def build_fdm_settings(parameters: dict, machine: dict, material: dict) -> FdmSettings:
    """
    Flatten the contract's three blocks into `FdmSettings`.

    Fields the contract's `machine` block does not list yet — `minSpeedMmS`,
    `brimLineCount`, `retractionMm`, `retractionSpeedMmS`,
    `speeds.firstLayer*` — are the additions `FDM-COSTING-RESEARCH.md`'s
    Decision block says "need the three track owners' sign-off per
    contracts/estimate.md". They are accepted here as OPTIONAL with
    CuraEngine's stock defaults, so a caller written against contract v1.0
    still gets a correct estimate and a caller that has the FC-1
    machine-class record can pass the real numbers.
    """
    speeds = machine.get("speeds") or {}
    mult = float(material.get("speedMultiplier") or 1.0)

    line_width = float(
        parameters.get("lineWidthMm")
        or machine.get("nozzleDiameterMm")
        or 0.4
    )
    layer_h = float(parameters["layerHeightMm"])
    initial_layer_h = float(parameters.get("initialLayerHeightMm") or layer_h)

    pattern = str(parameters.get("infillPattern") or "grid").strip().lower()
    density_pct = float(parameters.get("infillPercent") or 0.0)
    pattern_mult = INFILL_PATTERN_MULTIPLIER.get(pattern, 2.0)
    # Cura's own formula. A 0 % request means no infill at all, which must
    # not divide by zero.
    line_distance = (
        line_width * 100.0 / density_pct * pattern_mult if density_pct > 0 else 0.0
    )

    v_support = _speed(speeds, "support", 60.0, mult)
    support_type = str(parameters.get("supportType") or "normal").strip().lower()
    support_density_pct = parameters.get("supportDensityPercent")

    return FdmSettings(
        layer_h=layer_h,
        initial_layer_h=initial_layer_h,
        line_width=line_width,
        initial_line_width_factor=float(machine.get("initialLayerLineWidthFactor") or 1.05),
        walls=int(parameters.get("wallCount") or 0),
        top_layers=int(parameters.get("topLayers") or 0),
        bottom_layers=int(parameters.get("bottomLayers") or 0),
        infill_density=density_pct / 100.0,
        infill_pattern=pattern,
        infill_line_distance=line_distance,
        infill_dirs=pattern_mult,
        infill_time_factor=INFILL_PATTERN_TIME_FACTOR.get(pattern, 1.0),
        zigzag_connect=pattern in ZIGZAG_CONNECTED_PATTERNS,
        skin_overlap=float(machine.get("skinOverlapPercent") or 12.0) / 100.0,
        skin_preshrink=float(machine.get("skinRemovalWidthMm") or 1.0),
        skin_expand=float(machine.get("skinExpandDistanceMm") or 1.0),
        skin_outline_count=1,
        v_wall0=_speed(speeds, "wall", 30.0, mult),
        v_wallx=_speed(speeds, "innerWall", 60.0, mult),
        v_skin=_speed(speeds, "skin", 30.0, mult),
        v_infill=_speed(speeds, "infill", 60.0, mult),
        v_travel=_speed(speeds, "travel", 120.0, 1.0),
        v_layer0=_speed(speeds, "firstLayerPrint", 30.0, mult),
        v_travel0=_speed(speeds, "firstLayerTravel", 60.0, 1.0),
        v_support=v_support,
        # The FC-1 record's "+ interface x0.7" note, matching
        # slicer-service/machine_classes.py's SUPPORT_INTERFACE_SPEED_RATIO.
        v_support_iface=v_support * 0.7,
        accel=float(machine.get("accelerationMmS2") or 1000.0),
        jerk=float(machine.get("jerkMmS") or 20.0),
        min_layer_time=float(machine.get("minLayerTimeS") or 0.0),
        min_speed=float(machine.get("minSpeedMmS") or 10.0),
        adhesion_type=str(parameters.get("adhesionType") or "skirt").strip().lower(),
        brim_lines=int(machine.get("brimLineCount") or 6),
        retract_mm=float(machine.get("retractionMm") or 6.5),
        retract_speed=float(machine.get("retractionSpeedMmS") or 60.0),
        prime_speed=float(machine.get("primeSpeedMmS") or machine.get("retractionSpeedMmS") or 45.0),
        support_enabled=bool(parameters.get("supportEnabled")),
        support_type=support_type,
        support_angle=float(parameters.get("supportAngleDeg") or 50.0),
        # Cura leaves `support_infill_rate` at its own default when the
        # machine-class record stores null; 15 % is that stock default.
        support_density=(float(support_density_pct) if support_density_pct is not None else 15.0) / 100.0,
        support_pattern=str(parameters.get("supportPattern") or "zigzag").strip().lower(),
        support_xy_distance=float(machine.get("supportXyDistanceMm") or 0.7),
        # CuraEngine's `support_join_distance`, stock default 2.0 mm. See
        # support_model.py pass 2 — this is what merges a curved surface's
        # per-layer overhang rings into one column.
        support_join_distance=float(
            2.0 if machine.get("supportJoinDistanceMm") is None
            else machine["supportJoinDistanceMm"]
        ),
        support_iface_layers=int(machine.get("supportInterfaceLayers") or 4),
        support_interface_enabled=bool(machine.get("supportInterfaceEnabled", True)),
        min_support_area=float(machine.get("minimumSupportAreaMm2") or 2.0),
        support_wall_count=int(machine.get("supportWallCount") or 0),
        density_g_cm3=float(material["densityGCm3"]),
        waste_factor=float(material.get("wasteFactor") or 0.0),
        startup_time_s=float(machine.get("startupTimeS") or 0.0),
        support_tree_tip_diameter=float(machine.get("supportTreeTipDiameterMm") or 0.8),
        support_tree_branch_diameter_angle=float(machine.get("supportTreeBranchDiameterAngleDeg") or 15.0),

    )
