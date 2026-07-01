"""
Pricing Engine - Standalone Calculator
=======================================
Runs as a subprocess invoked by main.py.

Reads JSON input from stdin containing geometry data, slicer data, and
job configuration. Computes a detailed price breakdown and writes JSON
output to stdout.

Input Schema (JSON on stdin):
{
    "geometry": {
        "volumeMm3": float,
        "surfaceAreaMm2": float,
        "boundingBox": [float, float, float],
        "triangleCount": int,
        "isManifold": bool
    },
    "slicer": {
        "printTimeSeconds": float,
        "filamentGrams": float,
        "filamentMeters": float,
        "layers": int,
        "supportVolumeMm3": float,
        "infillVolumeMm3": float,
        "shellVolumeMm3": float
    },
    "config": {
        "materialId": str,
        "infillPercent": int,
        "precisionId": str,
        "quantity": int
    }
}

Output Schema (JSON on stdout):
{
    "total_price": float,          # unit_price × quantity
    "unit_price": float,           # cost_price + margin  (≥ minimum floor)
    "shipping_price": float,       # shipping cost for the whole order
    "break_down": {
        "material_cost": float,    # filament weight × rate_per_gram
        "machineTime_price": float,# print_time_hrs × printer_cost × precision_mul
        "support_cost": float,     # support material cost
        "labor_cost": float        # setup + surface finishing labour
    },
    "margin_price": float,         # absolute margin applied (₹)
    "marginPercent": float,        # effective margin percentage (%)
    "calculatedPrice": float,      # pre-floor unit price (internal)
    "minimumApplied": bool         # true when minimum floor was used
}"""

"""
Pricing Variables Reference
============================
Each material entry (in MATERIALS below, or injected via resolvedMaterial)
may carry the following optional pricing-control fields. Defaults are used
when a field is absent.

  marginPercent       — profit margin applied on top of cost price (%)
                        Default: 25.0
  pricePerArea        — cost per mm² of surface area (₹/mm²)
                        Default: 0.01
  startupCostBase     — fixed setup cost per job, amortised over quantity (₹)
                        Default: 50.0
  printerCostPerHour  — machine operating cost (₹/hour)
                        Default: 80.0

  Speed factors (used for display / future re-estimation only;
  actual print time comes from the slicer service):
  baseSpeedNozzle     — base printing speed (mm/s)
  wallSpeedFactor     — wall speed = base × factor  (0.7–0.9)
  infillSpeedFactor   — infill speed = base × factor (1.1–1.5)
  supportSpeedFactor  — support speed = base × factor (0.9–1.1)
"""

import sys
import json
import math


# ---------------------------------------------------------------------------
# Material catalogue — used as FALLBACK for standalone CLI testing only.
# When invoked from main.py the resolved material comes in via
# payload["resolvedMaterial"].  All pricing-control variables recommended by
# the FDM Pricing Variables Guide are included here.
# ---------------------------------------------------------------------------
MATERIALS: dict[str, dict] = {
    "PLA": {
        "ratePerGram":        8.0,        # ₹8/g  ≈ ₹8,000/kg
        "density":            1.24,
        "label":              "PLA",
        # --- pricing control ---
        "marginPercent":      25.0,
        "pricePerArea":       0.01,
        "startupCostBase":    50.0,
        "printerCostPerHour": 75.0,
        # --- speed parameters (informational) ---
        "baseSpeedNozzle":    60,
        "wallSpeedFactor":    0.8,
        "infillSpeedFactor":  1.2,
        "supportSpeedFactor": 1.0,
    },
    "ABS": {
        "ratePerGram":        9.0,        # ₹9/g  ≈ ₹9,000/kg
        "density":            1.04,
        "label":              "ABS",
        "marginPercent":      25.0,
        "pricePerArea":       0.01,
        "startupCostBase":    75.0,
        "printerCostPerHour": 100.0,
        "baseSpeedNozzle":    50,
        "wallSpeedFactor":    0.8,
        "infillSpeedFactor":  1.2,
        "supportSpeedFactor": 1.0,
    },
    "PETG": {
        "ratePerGram":        2.8,        # ₹2,800/kg
        "density":            1.23,
        "label":              "PETG",
        "marginPercent":      30.0,
        "pricePerArea":       0.01,
        "startupCostBase":    75.0,
        "printerCostPerHour": 100.0,
        "baseSpeedNozzle":    45,
        "wallSpeedFactor":    0.8,
        "infillSpeedFactor":  1.2,
        "supportSpeedFactor": 1.0,
    },
    "TPU": {
        "ratePerGram":        4.0,        # ₹4,000/kg
        "density":            1.45,
        "label":              "TPU",
        "marginPercent":      50.0,
        "pricePerArea":       0.02,
        "startupCostBase":    100.0,
        "printerCostPerHour": 125.0,
        "baseSpeedNozzle":    25,
        "wallSpeedFactor":    0.7,
        "infillSpeedFactor":  1.1,
        "supportSpeedFactor": 0.9,
    },
    "Nylon": {
        "ratePerGram":        10.0,
        "density":            1.14,
        "label":              "Nylon",
        "marginPercent":      30.0,
        "pricePerArea":       0.015,
        "startupCostBase":    100.0,
        "printerCostPerHour": 125.0,
        "baseSpeedNozzle":    40,
        "wallSpeedFactor":    0.8,
        "infillSpeedFactor":  1.2,
        "supportSpeedFactor": 1.0,
    },
    "Carbon Fiber PA12": {
        "ratePerGram":        6.5,        # ₹6,500/kg
        "density":            1.04,
        "label":              "Carbon Fiber PA12",
        "marginPercent":      20.0,
        "pricePerArea":       0.015,
        "startupCostBase":    100.0,
        "printerCostPerHour": 150.0,
        "baseSpeedNozzle":    40,
        "wallSpeedFactor":    0.8,
        "infillSpeedFactor":  1.2,
        "supportSpeedFactor": 1.0,
    },
    "Resin": {
        "ratePerGram":        12.0,
        "density":            1.10,
        "label":              "Resin (SLA)",
        "marginPercent":      35.0,
        "pricePerArea":       0.02,
        "startupCostBase":    100.0,
        "printerCostPerHour": 150.0,
        "baseSpeedNozzle":    30,
        "wallSpeedFactor":    0.8,
        "infillSpeedFactor":  1.2,
        "supportSpeedFactor": 1.0,
    },
}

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
# Estimated part weight = filament_grams × SHIPPING_WEIGHT_BUFFER (packaging overhead)
# Shipping rate is charged per kg of gross weight with a minimum flat charge.
SHIPPING_WEIGHT_BUFFER:      float = 1.20    # 20% packaging overhead
SHIPPING_RATE_PER_KG:        float = 80.0    # ₹/kg
SHIPPING_MINIMUM:            float = 40.0    # ₹ minimum per order

# Labor is calculated as the sum of the surface-area finishing cost and the
# amortised startup / setup cost — both represent manual operator effort.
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

    Pricing Formula
    ---------------
    cost_price = material_cost
               + machine_time_cost      (print_time_hrs × printerCostPerHour × precision_mul)
               + support_cost           (support_grams × ratePerGram × SUPPORT_COST_FACTOR)
               + surface_area_cost      (surfaceAreaMm2 × pricePerArea)
               + startup_cost           (startupCostBase × precision_mul ÷ quantity)

    unit_price  = cost_price × (1 + marginPercent / 100)
    total_price = unit_price × quantity
    """
    geometry = payload["geometry"]
    slicer   = payload["slicer"]
    config   = payload["config"]

    # ── Resolve lookups ────────────────────────────────────────────────────
    material_id  = config.get("materialId", "PLA")
    precision_id = config.get("precisionId", "standard")
    quantity     = max(int(config.get("quantity", 1)), 1)

    # Prefer the material resolved from the DB (injected by main.py).
    # Fall back to the local MATERIALS dict when run as a standalone CLI.
    resolved = payload.get("resolvedMaterial")
    if resolved:
        material = resolved
    else:
        material = MATERIALS.get(material_id, MATERIALS["PLA"])

    precision_mul = PRECISION_FACTORS.get(precision_id, 1.0)

    # ── Pull per-material pricing variables (with safe defaults) ───────────
    margin_pct         = _get(material, "marginPercent",      DEFAULT_MARGIN_PERCENT)
    price_per_area     = _get(material, "pricePerArea",       DEFAULT_PRICE_PER_AREA)
    startup_cost_base  = _get(material, "startupCostBase",    DEFAULT_STARTUP_COST_BASE)
    printer_cost_per_h = _get(material, "printerCostPerHour", DEFAULT_PRINTER_COST_PER_HR)
    rate_per_gram      = _get(material, "ratePerGram",        3.5)
    density            = _get(material, "density",            1.24)

    # ── 1. Material cost ───────────────────────────────────────────────────
    # filamentGrams already accounts for infill %, shells, etc. from slicer
    filament_grams = slicer.get("filamentGrams", 0.0)
    material_cost  = filament_grams * rate_per_gram

    # ── 2. Machine time cost ───────────────────────────────────────────────
    # printTimeSeconds comes from the slicer and reflects actual speeds
    print_time_hrs = slicer.get("printTimeSeconds", 0.0) / 3600.0
    machine_cost   = print_time_hrs * printer_cost_per_h * precision_mul

    # ── 3. Support material cost ───────────────────────────────────────────
    support_vol_mm3 = slicer.get("supportVolumeMm3", 0.0)
    # Convert mm³ → grams  (density stored as g/cm³, so ÷ 1000 to get g/mm³)
    support_grams   = support_vol_mm3 * (density / 1000.0)
    support_cost    = support_grams * rate_per_gram * SUPPORT_COST_FACTOR

    # ── 4. Labor cost (setup + surface finishing) ──────────────────────────
    # Labor encompasses two manual-effort components:
    #   a) Surface area finishing cost — proportional to part complexity
    #   b) Startup / setup cost       — amortised fixed effort over quantity
    # Both are scaled by LABOR_COST_FACTOR for future calibration.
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
    # margin_pct is sourced from the material record (set by Sales/Finance)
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
    # Gross weight = filament used × packaging overhead buffer, scaled by qty.
    # Charged at ₹/kg with a minimum floor per order.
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


# ---------------------------------------------------------------------------
# CLI entry-point — reads JSON from stdin, writes result to stdout
# ---------------------------------------------------------------------------
if __name__ == "__main__":
    try:
        raw = sys.stdin.read()
        payload = json.loads(raw)
        result = calculate_price(payload)
        json.dump(result, sys.stdout, indent=2)
        sys.exit(0)
    except json.JSONDecodeError as exc:
        json.dump({"error": f"Invalid JSON input: {exc}"}, sys.stderr)
        sys.exit(1)
    except KeyError as exc:
        json.dump({"error": f"Missing required field: {exc}"}, sys.stderr)
        sys.exit(1)
    except Exception as exc:
        json.dump({"error": str(exc)}, sys.stderr)
        sys.exit(2)
