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
    "unitPrice": float,
    "totalPrice": float,
    "breakdown": {
        "materialCost": float,
        "machineTimeCost": float,
        "supportCost": float,
        "laborCost": float,
        "overheadCost": float
    },
    "margin": float,
    "marginPercent": float,
    "calculatedPrice": float,
    "minimumApplied": bool
}
"""

import sys
import json
import math


# ---------------------------------------------------------------------------
# Material catalogue  (price per gram in INR)
# ---------------------------------------------------------------------------
MATERIALS: dict[str, dict] = {
    "PLA":  {"ratePerGram": 3.5,  "density": 1.24,  "label": "PLA"},
    "ABS":  {"ratePerGram": 4.0,  "density": 1.04,  "label": "ABS"},
    "PETG": {"ratePerGram": 5.0,  "density": 1.27,  "label": "PETG"},
    "TPU":  {"ratePerGram": 8.0,  "density": 1.21,  "label": "TPU"},
    "Nylon":{"ratePerGram": 10.0, "density": 1.14,  "label": "Nylon"},
    "Resin":{"ratePerGram": 12.0, "density": 1.10,  "label": "Resin (SLA)"},
}

# ---------------------------------------------------------------------------
# Precision (layer height) multipliers
# ---------------------------------------------------------------------------
PRECISION_FACTORS: dict[str, float] = {
    "draft":    0.85,   # 0.3 mm — faster, cheaper
    "standard": 1.00,   # 0.2 mm — baseline
    "high":     1.40,   # 0.1 mm — slower, more expensive
}

# ---------------------------------------------------------------------------
# Machine cost rate (INR per hour of print time)
# ---------------------------------------------------------------------------
MACHINE_RATE_PER_HOUR: float = 80.0

# ---------------------------------------------------------------------------
# Labour & overhead flat rates (INR per print job)
# ---------------------------------------------------------------------------
LABOR_FLAT_RATE: float = 50.0        # post-processing per unit
OVERHEAD_FLAT_RATE: float = 30.0     # electricity, wear, etc.

# ---------------------------------------------------------------------------
# Support material cost multiplier (fraction of main material rate)
# ---------------------------------------------------------------------------
SUPPORT_COST_FACTOR: float = 0.5     # support is cheaper (often wasted)

# ---------------------------------------------------------------------------
# Default margin & minimum unit price
# ---------------------------------------------------------------------------
DEFAULT_MARGIN_PERCENT: float = 35.0
MINIMUM_UNIT_PRICE: float = 150.0    # INR


def calculate_price(payload: dict) -> dict:
    """
    Core pricing logic.

    Parameters
    ----------
    payload : dict
        Must contain keys: geometry, slicer, config

    Returns
    -------
    dict   Pricing result with breakdown.
    """
    geometry = payload["geometry"]
    slicer   = payload["slicer"]
    config   = payload["config"]

    # ── Resolve lookups ────────────────────────────────────────────────
    material_id   = config.get("materialId", "PLA")
    precision_id  = config.get("precisionId", "standard")
    quantity      = max(int(config.get("quantity", 1)), 1)

    material      = MATERIALS.get(material_id, MATERIALS["PLA"])
    precision_mul = PRECISION_FACTORS.get(precision_id, 1.0)

    # ── 1. Material cost ───────────────────────────────────────────────
    # filamentGrams already accounts for infill %, shells, etc. from slicer
    filament_grams  = slicer.get("filamentGrams", 0.0)
    material_cost   = filament_grams * material["ratePerGram"]

    # ── 2. Machine time cost ───────────────────────────────────────────
    print_time_hrs  = slicer.get("printTimeSeconds", 0.0) / 3600.0
    machine_cost    = print_time_hrs * MACHINE_RATE_PER_HOUR

    # ── 3. Support material cost ───────────────────────────────────────
    support_vol_mm3 = slicer.get("supportVolumeMm3", 0.0)
    # Convert mm³ → grams  (vol × density g/mm³  — density stored as g/cm³)
    support_grams   = support_vol_mm3 * (material["density"] / 1000.0)
    support_cost    = support_grams * material["ratePerGram"] * SUPPORT_COST_FACTOR

    # ── 4. Labour cost ─────────────────────────────────────────────────
    labor_cost = LABOR_FLAT_RATE

    # ── 5. Overhead cost ───────────────────────────────────────────────
    overhead_cost = OVERHEAD_FLAT_RATE

    # ── Apply precision multiplier to time-sensitive components ────────
    machine_cost  *= precision_mul
    labor_cost    *= precision_mul

    # ── Subtotal (cost price) ──────────────────────────────────────────
    cost_price = material_cost + machine_cost + support_cost + labor_cost + overhead_cost

    # ── Margin ─────────────────────────────────────────────────────────
    margin_pct   = DEFAULT_MARGIN_PERCENT
    margin_value = cost_price * (margin_pct / 100.0)

    # ── Calculated unit price ──────────────────────────────────────────
    calculated_unit = cost_price + margin_value

    # ── Enforce minimum price ──────────────────────────────────────────
    minimum_applied = calculated_unit < MINIMUM_UNIT_PRICE
    unit_price = max(calculated_unit, MINIMUM_UNIT_PRICE)

    # ── Recalculate margin after minimum floor ─────────────────────────
    if minimum_applied:
        margin_value = unit_price - cost_price
        margin_pct   = (margin_value / cost_price * 100.0) if cost_price > 0 else 0.0

    # ── Total price (quantity) ─────────────────────────────────────────
    total_price = unit_price * quantity

    # ── Round all monetary values to 2 decimal places ──────────────────
    return {
        "unitPrice":       round(unit_price, 2),
        "totalPrice":      round(total_price, 2),
        "breakdown": {
            "materialCost":    round(material_cost, 2),
            "machineTimeCost": round(machine_cost, 2),
            "supportCost":     round(support_cost, 2),
            "laborCost":       round(labor_cost, 2),
            "overheadCost":    round(overhead_cost, 2),
        },
        "margin":          round(margin_value, 2),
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
