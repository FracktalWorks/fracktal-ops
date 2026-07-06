"""
Pricing Engine - Core Calculation Logic
=======================================

Computes a detailed price breakdown for a 3D printing job based on:
1. Geometry data
2. Slicer data
3. Job configuration (material, infill, precision, quantity)
"""

import math

# ---------------------------------------------------------------------------
# Precision (layer height) multipliers — applied to machine + startup cost
# ---------------------------------------------------------------------------
PRECISION_FACTORS: dict[str, float] = {
    "draft":    0.85,   # 0.3 mm — faster, cheaper
    "standard": 1.00,   # 0.2 mm — baseline
    "high":     1.40,   # 0.1 mm — slower, more expensive
}

# ---------------------------------------------------------------------------
# Global defaults (used when the material dict does not supply a value)
# ---------------------------------------------------------------------------
DEFAULT_MARGIN_PERCENT:      float = 25.0
DEFAULT_PRICE_PER_AREA:      float = 0.01    # ₹/mm²
DEFAULT_STARTUP_COST_BASE:   float = 100.0   # ₹ per job
DEFAULT_PRINTER_COST_PER_HR: float = 100.0   # ₹/hour
SUPPORT_COST_FACTOR:         float = 0.5     # support material is cheaper / wasted
MINIMUM_UNIT_PRICE:          float = 150.0   # INR floor

# Shipping constants
SHIPPING_WEIGHT_BUFFER:      float = 1.20    # 20% packaging overhead
SHIPPING_RATE_PER_KG:        float = 80.0    # ₹/kg
SHIPPING_MINIMUM:            float = 40.0    # ₹ minimum per order

LABOR_COST_FACTOR:           float = 1.0     # multiplier reserved for future scaling


def _get(material: dict, key: str, default: float) -> float:
    """Return material[key] if present and non-None, else default."""
    val = material.get(key)
    return float(val) if val is not None else default


def calculate_price(payload: dict) -> dict:
    """
    Core pricing logic.

    Parameters
    ----------
    payload : dict
        Must contain keys: geometry, slicer, config.
        Optionally contains resolvedMaterial (injected by main.py).

    Returns
    -------
    dict   Pricing result with breakdown.
    """
    geometry = payload["geometry"]
    slicer   = payload["slicer"]
    config   = payload["config"]

    # ── Resolve lookups ────────────────────────────────────────────────────
    precision_id = config.get("precisionId", "standard")
    quantity     = max(int(config.get("quantity", 1)), 1)

    material = payload.get("resolvedMaterial", {})

    precision_mul = PRECISION_FACTORS.get(precision_id, 1.0)

    # ── Pull per-material pricing variables (with safe defaults) ───────────
    margin_pct         = _get(material, "marginPercent",      DEFAULT_MARGIN_PERCENT)
    price_per_area     = _get(material, "pricePerArea",       DEFAULT_PRICE_PER_AREA)
    startup_cost_base  = _get(material, "startupCostBase",    DEFAULT_STARTUP_COST_BASE)
    printer_cost_per_h = _get(material, "printerCostPerHour", DEFAULT_PRINTER_COST_PER_HR)
    rate_per_gram      = _get(material, "ratePerGram",        3.5)
    density            = _get(material, "density",            1.24)

    # ── 1. Material cost ───────────────────────────────────────────────────
    filament_grams = slicer.get("filamentGrams", 0.0)
    material_cost  = filament_grams * rate_per_gram

    # ── 2. Machine time cost ───────────────────────────────────────────────
    print_time_hrs = slicer.get("printTimeSeconds", 0.0) / 3600.0
    machine_cost   = print_time_hrs * printer_cost_per_h * precision_mul

    # ── 3. Support material cost ───────────────────────────────────────────
    support_vol_mm3 = slicer.get("supportVolumeMm3", 0.0)
    support_grams   = support_vol_mm3 * (density / 1000.0)
    support_cost    = support_grams * rate_per_gram * SUPPORT_COST_FACTOR

    # ── 4. Labor cost (setup + surface finishing) ──────────────────────────
    surface_area_mm2  = geometry.get("surfaceAreaMm2", 0.0)
    surface_area_cost = surface_area_mm2 * price_per_area
    startup_cost      = (startup_cost_base * precision_mul) / quantity
    labor_cost        = (surface_area_cost + startup_cost) * LABOR_COST_FACTOR

    # ── Subtotal (cost price) ──────────────────────────────────────────────
    cost_price = (
        material_cost
        + machine_cost
        + support_cost
        + labor_cost
    )

    # ── Margin ─────────────────────────────────────────────────────────────
    margin_value = cost_price * (margin_pct / 100.0)

    # ── Calculated unit price ──────────────────────────────────────────────
    calculated_unit = cost_price + margin_value

    # ── Enforce minimum price ──────────────────────────────────────────────
    minimum_applied = calculated_unit < MINIMUM_UNIT_PRICE
    unit_price = max(calculated_unit, MINIMUM_UNIT_PRICE)

    # ── Recalculate margin after minimum floor ─────────────────────────────
    if minimum_applied:
        margin_value = unit_price - cost_price
        margin_pct   = (margin_value / cost_price * 100.0) if cost_price > 0 else 0.0

    # ── Total price (quantity) ─────────────────────────────────────────────
    total_price = unit_price * quantity

    # ── 5. Shipping price ──────────────────────────────────────────────────
    gross_weight_kg  = (filament_grams * SHIPPING_WEIGHT_BUFFER * quantity) / 1000.0
    shipping_price   = max(gross_weight_kg * SHIPPING_RATE_PER_KG, SHIPPING_MINIMUM)

    # ── Round all monetary values to 2 decimal places ─────────────────────
    return {
        "total_price":    round(total_price, 2),
        "unit_price":     round(unit_price, 2),
        "shipping_price": round(shipping_price, 2),
        "break_down": {
            "material_cost":    round(material_cost, 2),
            "machineTime_price": round(machine_cost, 2),
            "support_cost":     round(support_cost, 2),
            "labor_cost":       round(labor_cost, 2),
        },
        "margin_price":    round(margin_value, 2),
        "marginPercent":   round(margin_pct, 2),
        "calculatedPrice": round(calculated_unit, 2),
        "minimumApplied":  minimum_applied,
    }
