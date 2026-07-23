"""
Material-Aware DFM Thresholds
================================================================================
apps/dfm has no material concept today -- /analyze takes flat global
thinWallLimit/overhangThreshold form params (2mm/45deg is what both live
callers, DfmCheckPage.tsx and InlinePartCard.tsx's Full DFM Report, happen to
use). Different materials have genuinely different printability limits (TPU
needs a much thicker minimum wall than PLA and tolerates far less overhang
before drooping) -- this module is a small, self-contained lookup so those
differences can be honored without apps/dfm gaining a database dependency.

Deliberately NOT backed by the backend's Material table or its DfmRule table
(apps/backend/prisma/schema.prisma) -- both require a DB connection, which
apps/dfm intentionally doesn't have, since it also serves anonymous public
/dfm-check traffic. DfmRule also answers a different question (pricing-gate
surcharge/block decisions), not "what wall thickness can this material
actually print" -- conflating the two would be a scope mismatch, not a reuse.

Keys match apps/slicer-service/materials.py's materialKey convention (pla,
abs, petg, tpu, nylon, cf-nylon, ...) purely for consistency across the two
services -- this table is NOT read by slicer-service and carries no slicing
physics (temperatures, density), only the two geometric limits relevant here.
"""

from dataclasses import dataclass
from typing import Optional

# Global defaults -- used when no materialKey is given, or an unrecognized one.
# Matches what both live callers already send today, so omitting materialKey
# entirely is byte-for-byte identical to pre-this-change behavior.
DEFAULT_MIN_WALL_THICKNESS_MM = 2.0
DEFAULT_MAX_OVERHANG_ANGLE_DEG = 45.0
DEFAULT_MAX_BRIDGE_SPAN_MM = 30.0
DEFAULT_WARP_SAFE_AREA_MM2 = 5000.0


@dataclass(frozen=True)
class MaterialDfmThresholds:
    min_wall_thickness_mm: float
    max_overhang_angle_deg: float
    # How far this material can span unsupported (O3) before sagging --
    # driven mainly by cooling behavior (PLA cools fast and bridges well;
    # ABS/ASA need an enclosure and sag more; TPU is too flexible to bridge
    # meaningfully at all).
    max_bridge_span_mm: float = DEFAULT_MAX_BRIDGE_SPAN_MM
    # Largest flat build-plate contact area this material can hold down
    # before corner-lifting/warping becomes a real risk (S3) -- driven by
    # shrinkage-on-cooling, not bridging behavior. PLA barely shrinks and
    # tolerates huge flat bases; ABS/ASA/Nylon/PC shrink much more and warp
    # at far smaller areas; TPU is flexible enough that it doesn't build up
    # the same corner-lifting stress.
    warp_safe_area_mm2: float = DEFAULT_WARP_SAFE_AREA_MM2


# Values are engineering estimates (typical FDM guidance per material family),
# not lab-measured -- reasonable defaults to replace a one-size-fits-all
# 2mm/45deg, tunable later without an API shape change.
MATERIAL_THRESHOLDS: dict[str, MaterialDfmThresholds] = {
    "pla":            MaterialDfmThresholds(min_wall_thickness_mm=0.8, max_overhang_angle_deg=45.0, max_bridge_span_mm=40.0, warp_safe_area_mm2=10000.0),
    "abs":            MaterialDfmThresholds(min_wall_thickness_mm=1.0, max_overhang_angle_deg=45.0, max_bridge_span_mm=20.0, warp_safe_area_mm2=2500.0),
    "petg":           MaterialDfmThresholds(min_wall_thickness_mm=1.0, max_overhang_angle_deg=40.0, max_bridge_span_mm=30.0, warp_safe_area_mm2=6000.0),
    "asa":            MaterialDfmThresholds(min_wall_thickness_mm=1.0, max_overhang_angle_deg=45.0, max_bridge_span_mm=20.0, warp_safe_area_mm2=2500.0),
    "tpu":            MaterialDfmThresholds(min_wall_thickness_mm=1.2, max_overhang_angle_deg=30.0, max_bridge_span_mm=10.0, warp_safe_area_mm2=15000.0),
    "tpu85a":         MaterialDfmThresholds(min_wall_thickness_mm=1.2, max_overhang_angle_deg=30.0, max_bridge_span_mm=10.0, warp_safe_area_mm2=15000.0),
    "tpu95a":         MaterialDfmThresholds(min_wall_thickness_mm=1.0, max_overhang_angle_deg=35.0, max_bridge_span_mm=15.0, warp_safe_area_mm2=12000.0),
    "nylon":          MaterialDfmThresholds(min_wall_thickness_mm=1.2, max_overhang_angle_deg=40.0, max_bridge_span_mm=20.0, warp_safe_area_mm2=3000.0),
    "cf-nylon":       MaterialDfmThresholds(min_wall_thickness_mm=1.5, max_overhang_angle_deg=40.0, max_bridge_span_mm=25.0, warp_safe_area_mm2=3500.0),
    "pc":             MaterialDfmThresholds(min_wall_thickness_mm=1.2, max_overhang_angle_deg=40.0, max_bridge_span_mm=20.0, warp_safe_area_mm2=2500.0),
    "cpe":            MaterialDfmThresholds(min_wall_thickness_mm=1.0, max_overhang_angle_deg=40.0, max_bridge_span_mm=25.0, warp_safe_area_mm2=5000.0),
    "hips":           MaterialDfmThresholds(min_wall_thickness_mm=1.0, max_overhang_angle_deg=45.0, max_bridge_span_mm=25.0, warp_safe_area_mm2=4000.0),
    "pva":            MaterialDfmThresholds(min_wall_thickness_mm=1.0, max_overhang_angle_deg=45.0, max_bridge_span_mm=20.0, warp_safe_area_mm2=5000.0),
    "aquatek-bvoh":   MaterialDfmThresholds(min_wall_thickness_mm=1.0, max_overhang_angle_deg=45.0, max_bridge_span_mm=20.0, warp_safe_area_mm2=5000.0),
    "breakaway":      MaterialDfmThresholds(min_wall_thickness_mm=1.0, max_overhang_angle_deg=45.0, max_bridge_span_mm=25.0, warp_safe_area_mm2=5000.0),
}


def normalize_key(material_key: str) -> str:
    return material_key.strip().lower().replace(" ", "-")


def resolve_thresholds(
    material_key: Optional[str],
    explicit_thin_wall_limit_mm: Optional[float],
    explicit_overhang_threshold_deg: Optional[float],
) -> tuple[float, float]:
    """
    Precedence: explicit param (caller knows exactly what they want) -> the
    material's own thresholds (if materialKey is recognized) -> global default.
    Returns (thin_wall_limit_mm, overhang_threshold_deg).
    """
    material = MATERIAL_THRESHOLDS.get(normalize_key(material_key)) if material_key else None

    thin_wall_limit_mm = (
        explicit_thin_wall_limit_mm
        if explicit_thin_wall_limit_mm is not None
        else (material.min_wall_thickness_mm if material else DEFAULT_MIN_WALL_THICKNESS_MM)
    )
    overhang_threshold_deg = (
        explicit_overhang_threshold_deg
        if explicit_overhang_threshold_deg is not None
        else (material.max_overhang_angle_deg if material else DEFAULT_MAX_OVERHANG_ANGLE_DEG)
    )
    return thin_wall_limit_mm, overhang_threshold_deg


def resolve_support_thresholds(
    material_key: Optional[str],
    explicit_max_bridge_span_mm: Optional[float] = None,
    explicit_warp_safe_area_mm2: Optional[float] = None,
) -> tuple[float, float]:
    """Same explicit-wins-over-material precedence as resolve_thresholds(),
    for the two support-risk thresholds (O3 bridge span, S3 warping area).
    Kept as a separate function rather than folding into resolve_thresholds()
    so existing callers of that function are unaffected."""
    material = MATERIAL_THRESHOLDS.get(normalize_key(material_key)) if material_key else None

    max_bridge_span_mm = (
        explicit_max_bridge_span_mm
        if explicit_max_bridge_span_mm is not None
        else (material.max_bridge_span_mm if material else DEFAULT_MAX_BRIDGE_SPAN_MM)
    )
    warp_safe_area_mm2 = (
        explicit_warp_safe_area_mm2
        if explicit_warp_safe_area_mm2 is not None
        else (material.warp_safe_area_mm2 if material else DEFAULT_WARP_SAFE_AREA_MM2)
    )
    return max_bridge_span_mm, warp_safe_area_mm2
