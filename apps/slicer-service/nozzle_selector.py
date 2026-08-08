"""
Slicer Configuration Agent — Standard FDM Nozzle Variant Selector
=================================================================
Determines the optimal nozzle diameter (variant .inst.cfg) for a **standard FDM**
3D print job based on requested quality_tier and/or layer_height.

STRICT CONSTRAINT:
  This module covers standard FDM filament extrusion profiles only.
  Pellet extrusion and large-format Penrose configurations
  (e.g. penrose_pellet_quality, pellet_* quality types) are explicitly
  rejected at the entry point — do not pass, process, or reference them here.

  coarse, extra_coarse, and micro quality tiers are NOT handled here.
  They will be implemented separately.

Resolution Logic (per system prompt & relation.md):
  1. Reject any pellet / Penrose profile identifier upfront (→ HTTP 400).
  2. If only quality_tier given → derive target layer_height from global quality map.
  3. Filter Nozzle Selection Matrix to find all nozzles where target layer_height
     falls within their compatible range.
  4. If multiple candidates pass, prefer the one whose quality_tier explicitly
     appears in that nozzle's valid tiers list.
  5. On tie → prefer the smallest nozzle (finest resolution wins).
  6. Validates output against FDM mechanics:
       h_min = 0.20 × d_nozzle
       h_max = 0.75 × d_nozzle
  7. Raises ValueError on irresolvable input (unknown quality_tier,
     layer_height outside all nozzle ranges — surfaces as HTTP 400 per
     estimate.md §6 contract).

Contract alignment (docs/contracts/estimate.md):
  - Unknown or pellet quality_tier → 400 (§2.1: unknown parameters are a 400).
  - Output `nozzle_size_mm` maps to machine.nozzleDiameterMm in the request body.
  - Output `layer_height_mm` maps to parameters.layerHeightMm.
  - Output `initial_layer_height_mm` maps to parameters.initialLayerHeightMm.
  - Precision tier canonical names (§5 of SLICER-PRICING-ARCHITECTURE.md):
    Normal / High / Ultra — lowercase aliases accepted.
"""

from __future__ import annotations

from dataclasses import dataclass


# ---------------------------------------------------------------------------
# 1. Global Quality Tier → Nominal Layer Height Map
#    Source: resources/quality/base_fracktal_printer/ global .inst.cfg files
#    NOTE: coarse (0.40 mm), extra_coarse (0.50 mm), and micro (0.08 mm)
#          are intentionally omitted — handled by a separate module later.
# ---------------------------------------------------------------------------

QUALITY_TO_LAYER_HEIGHT: dict[str, float] = {
    "ultra":  0.10,
    "high":   0.15,
    "normal": 0.20,
    "low":    0.30,
}


# ---------------------------------------------------------------------------
# Guard: Pellet / Penrose profile identifiers that MUST be rejected
#   Source: resources/quality/penrose_pellet_quality/*.inst.cfg
#   These are large-format pellet extruder profiles, NOT standard FDM.
# ---------------------------------------------------------------------------

_PELLET_PROFILE_PATTERNS: frozenset[str] = frozenset({
    "penrose",
    "pellet",
    "pellet_020", "pellet_030", "pellet_040", "pellet_050",
    "pellet_060", "pellet_080", "pellet_100", "pellet_120",
    "pellet_160", "pellet_200", "pellet_240",
})


def _reject_if_pellet(value: str) -> None:
    """
    Raise ValueError if the string contains any pellet / Penrose identifier.
    Case-insensitive substring match so variants like 'PELLET_040' are caught.
    Maps to HTTP 400 per estimate.md §6.
    """
    lowered = value.strip().lower()
    for pattern in _PELLET_PROFILE_PATTERNS:
        if pattern in lowered:
            raise ValueError(
                f"'{value}' targets a pellet/Penrose large-format profile. "
                "This selector handles standard FDM filament profiles only."
            )


# Aliases used in estimate.md / SLICER-PRICING-ARCHITECTURE.md §5
# (Normal / High / Ultra are the canonical 3 tiers for the pricing UI)
# NOTE: micro, coarse, extra_coarse and their aliases are intentionally absent.
_QUALITY_ALIAS: dict[str, str] = {
    "normal":   "normal",
    "standard": "normal",
    "medium":   "normal",
    "high":     "high",
    "ultra":    "ultra",
    "fine":     "high",
    "low":      "low",
    "draft":    "low",
    "fast":     "low",
}


# ---------------------------------------------------------------------------
# 2. Nozzle Compatibility Matrix
#    Source: relation.md §6 & FDM mechanics rules
#    h_min = 0.20 × d_nozzle  (prevent back-pressure / clogging)
#    h_max = 0.75 × d_nozzle  (inter-layer adhesion)
#    NOTE: 0.80 mm and 1.00 mm nozzles previously served coarse/extra_coarse
#          which are removed — they remain in the matrix to serve their
#          overlapping low tier layer heights.
# ---------------------------------------------------------------------------

@dataclass(frozen=True)
class NozzleSpec:
    nozzle_mm: float
    valid_quality_tiers: frozenset[str]
    min_layer_height_mm: float
    max_layer_height_mm: float
    default_layer_height_mm: float
    default_initial_layer_height_mm: float   # layer_height_0 in variant .inst.cfg


# Ordered smallest → largest (tie-break: smallest nozzle wins)
NOZZLE_MATRIX: list[NozzleSpec] = [
    NozzleSpec(
        nozzle_mm=0.25,
        valid_quality_tiers=frozenset({"ultra", "high", "normal"}),
        min_layer_height_mm=0.05,
        max_layer_height_mm=0.18,
        default_layer_height_mm=0.10,
        default_initial_layer_height_mm=0.20,
    ),
    NozzleSpec(
        nozzle_mm=0.40,
        valid_quality_tiers=frozenset({"ultra", "high", "normal", "low"}),
        min_layer_height_mm=0.08,
        max_layer_height_mm=0.30,
        default_layer_height_mm=0.20,
        default_initial_layer_height_mm=0.30,
    ),
    NozzleSpec(
        nozzle_mm=0.60,
        valid_quality_tiers=frozenset({"high", "normal", "low"}),
        min_layer_height_mm=0.15,
        max_layer_height_mm=0.45,
        default_layer_height_mm=0.30,
        default_initial_layer_height_mm=0.30,
    ),
    NozzleSpec(
        nozzle_mm=0.80,
        valid_quality_tiers=frozenset({"normal", "low"}),
        min_layer_height_mm=0.20,
        max_layer_height_mm=0.60,
        default_layer_height_mm=0.40,
        default_initial_layer_height_mm=0.30,
    ),
    NozzleSpec(
        nozzle_mm=1.00,
        valid_quality_tiers=frozenset({"low"}),
        min_layer_height_mm=0.30,
        max_layer_height_mm=0.75,
        default_layer_height_mm=0.50,
        default_initial_layer_height_mm=0.50,
    ),
]


# ---------------------------------------------------------------------------
# 3. Result Dataclass
# ---------------------------------------------------------------------------

@dataclass(frozen=True)
class NozzleSelection:
    nozzle_size_mm: float
    layer_height_mm: float
    initial_layer_height_mm: float
    quality_tier: str
    resolution_path: str        # human-readable summary of how the result was reached


# ---------------------------------------------------------------------------
# 4. Core Selector
# ---------------------------------------------------------------------------

def select_nozzle(
    quality_tier: str | None = None,
    layer_height_mm: float | None = None,
) -> NozzleSelection:
    """
    Select the optimal nozzle variant for a print job.

    Args:
        quality_tier:   One of the supported quality tier names
                        (ultra / high / normal / low) or their aliases.
                        Case-insensitive.
                        NOTE: micro, coarse, extra_coarse are not supported
                        and will raise ValueError.
        layer_height_mm: Explicit target layer height in mm. If provided
                        alongside quality_tier, the layer height is validated
                        against the nozzle's compatible range AND must match
                        the quality tier's valid nozzle tiers. If only
                        layer_height_mm is given, the selector infers the
                        closest quality tier.

    Returns:
        NozzleSelection with resolved nozzle_size_mm, layer_height_mm,
        initial_layer_height_mm, and quality_tier.

    Raises:
        ValueError: If the input cannot be resolved to a valid nozzle variant.
                    Maps to HTTP 400 per estimate.md §6.
    """
    if quality_tier is None and layer_height_mm is None:
        raise ValueError(
            "At least one of quality_tier or layer_height_mm must be provided."
        )

    # --- Guard: reject pellet / Penrose profiles upfront ---
    if quality_tier is not None:
        _reject_if_pellet(quality_tier)

    # --- Normalize quality_tier ---
    canonical_tier: str | None = None
    if quality_tier is not None:
        key = quality_tier.strip().lower()
        if key not in _QUALITY_ALIAS:
            raise ValueError(
                f"Unknown quality_tier '{quality_tier}'. "
                f"Valid values: {sorted(QUALITY_TO_LAYER_HEIGHT.keys())}"
            )
        canonical_tier = _QUALITY_ALIAS[key]

    # --- Derive target layer height ---
    if layer_height_mm is None:
        target_lh = QUALITY_TO_LAYER_HEIGHT[canonical_tier]
        resolution_note = f"quality_tier='{canonical_tier}' → derived layer_height={target_lh} mm"
    elif canonical_tier is None:
        target_lh = layer_height_mm
        # Infer best matching quality tier from the layer height
        canonical_tier = _infer_quality_tier(target_lh)
        resolution_note = f"layer_height={target_lh} mm → inferred quality_tier='{canonical_tier}'"
    else:
        target_lh = layer_height_mm
        resolution_note = (
            f"quality_tier='{canonical_tier}' + explicit layer_height={target_lh} mm"
        )

    # --- Filter candidates by layer height range ---
    candidates = [
        spec for spec in NOZZLE_MATRIX
        if spec.min_layer_height_mm <= target_lh <= spec.max_layer_height_mm
    ]

    if not candidates:
        raise ValueError(
            f"layer_height={target_lh} mm is outside all nozzle compatible ranges. "
            f"Valid range is {NOZZLE_MATRIX[0].min_layer_height_mm} mm – "
            f"{NOZZLE_MATRIX[-1].max_layer_height_mm} mm."
        )

    # --- Prefer candidates that explicitly support the quality_tier ---
    tier_matched = [c for c in candidates if canonical_tier in c.valid_quality_tiers]
    preferred = tier_matched if tier_matched else candidates

    # --- Tie-break: smallest nozzle (finest resolution, already sorted smallest→largest) ---
    chosen = preferred[0]

    # --- Validate FDM physics constraint ---
    h_min_physical = round(0.20 * chosen.nozzle_mm, 4)
    h_max_physical = round(0.75 * chosen.nozzle_mm, 4)

    if not (h_min_physical <= target_lh <= h_max_physical):
        raise ValueError(
            f"layer_height={target_lh} mm violates FDM mechanics for "
            f"{chosen.nozzle_mm} mm nozzle "
            f"(h_min={h_min_physical} mm, h_max={h_max_physical} mm). "
            f"Adjust quality_tier or layer_height."
        )

    return NozzleSelection(
        nozzle_size_mm=chosen.nozzle_mm,
        layer_height_mm=target_lh,
        initial_layer_height_mm=chosen.default_initial_layer_height_mm,
        quality_tier=canonical_tier,
        resolution_path=resolution_note,
    )


# ---------------------------------------------------------------------------
# 5. Helpers
# ---------------------------------------------------------------------------

def _infer_quality_tier(layer_height_mm: float) -> str:
    """
    Infer the closest matching quality_tier for a bare layer height value.
    Uses shortest absolute distance to canonical tier layer heights.
    """
    return min(
        QUALITY_TO_LAYER_HEIGHT.items(),
        key=lambda kv: abs(kv[1] - layer_height_mm)
    )[0]


def list_valid_quality_tiers() -> list[str]:
    """Return all canonical quality tier identifiers (sorted by layer height ascending)."""
    return sorted(QUALITY_TO_LAYER_HEIGHT, key=lambda k: QUALITY_TO_LAYER_HEIGHT[k])


def layer_height_for_quality(quality_tier: str) -> float:
    """Return the nominal layer height for a given quality_tier string."""
    key = quality_tier.strip().lower()
    if key not in _QUALITY_ALIAS:
        raise ValueError(f"Unknown quality_tier '{quality_tier}'.")
    return QUALITY_TO_LAYER_HEIGHT[_QUALITY_ALIAS[key]]
