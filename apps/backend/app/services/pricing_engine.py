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

POST_PROCESSING_COST_FACTOR: float = 1.0     # multiplier reserved for future scaling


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
        Optionally contains resolvedMaterial and resolvedMachine
        (injected by the /pricing/calculate route).

    Returns
    -------
    dict   Pricing result with breakdown.
    """
    geometry = payload["geometry"]
    slicer   = payload["slicer"]
    config   = payload["config"]

    # ── Engine settings: DB-configured values injected by the route (like
    #    resolvedMaterial); code constants remain the fallback so this stays
    #    a pure function and works without any config (tests, scripts).
    engine = (payload.get("resolvedConfig") or {}).get("settings", {})

    def _setting(key: str, default: float) -> float:
        val = engine.get(key)
        return float(val) if val is not None else default

    # ── Resolve lookups ────────────────────────────────────────────────────
    material = payload.get("resolvedMaterial", {})
    machine  = payload.get("resolvedMachine", {})

    # A real DB PrecisionOption (resolved by the route) wins over the
    # hardcoded PRECISION_FACTORS table — previously an admin editing a
    # precision's multiplier in Admin had zero effect on the actual quote,
    # since this always fell back to the code constant regardless of what
    # was stored. Same "engine setting overrides code default" pattern the
    # rest of this function already uses for material fields.
    precision_info = payload.get("resolvedPrecision") or {}
    if precision_info and "multiplier" in precision_info:
        precision_mul = float(precision_info["multiplier"])
    else:
        precision_id = config.get("precisionId", "standard")
        precision_mul = _setting(
            f"precision_factor_{precision_id}",
            PRECISION_FACTORS.get(precision_id, 1.0),
        )
    quantity = max(int(config.get("quantity", 1)), 1)

    # ── Pull per-material pricing variables (material override → engine
    #    setting → code default) ────────────────────────────────────────────
    margin_pct         = _get(material, "marginPercent",      _setting("default_margin_percent", DEFAULT_MARGIN_PERCENT))
    price_per_area     = _get(material, "pricePerArea",       _setting("price_per_area", DEFAULT_PRICE_PER_AREA))
    startup_cost_base  = _get(material, "startupCostBase",    _setting("startup_cost_base", DEFAULT_STARTUP_COST_BASE))
    rate_per_gram      = _get(material, "ratePerGram",        _setting("default_rate_per_gram", 3.5))
    density            = _get(material, "density",            _setting("default_density", 1.24))

    # ── Machine hourly rate: the machine owns its economics ────────────────
    # Precedence: explicit per-material override (admin exception, e.g. a
    # material that requires a hardened-nozzle machine) → the selected
    # machine's costPerHour (the normal case — each Julia variant has its
    # own rate) → global default.
    if material.get("machineCostPerHour") is not None:
        machine_cost_per_h = float(material["machineCostPerHour"])
    elif machine.get("costPerHour") is not None:
        machine_cost_per_h = float(machine["costPerHour"])
    else:
        machine_cost_per_h = _setting("default_printer_cost_per_hour", DEFAULT_PRINTER_COST_PER_HR)

    # ── Process dispatch ────────────────────────────────────────────────────
    # FDM (the default) prices from REAL slicer output. Every other family
    # (SLA/DLP/SLS/MJF/PolyJet/Vacuum Casting) has its own first-principles
    # cost model in process_models.py, since no slicer exists for them.
    resolved_process = payload.get("resolvedProcess") or {}
    process_family = resolved_process.get("family") or "fdm"
    process_multiplier = float(resolved_process.get("multiplier") or 1.0)

    if process_family != "fdm":
        from app.services.process_models import compute_process_costs
        param_overrides = (payload.get("resolvedConfig") or {}).get("processParams", {}).get(process_family)
        pc = compute_process_costs(process_family, geometry, quantity, material,
                                   params_override=param_overrides)
    else:
        pc = None

    # Additive per-process detail (see PriceResponse.processBreakdown) — the
    # raw model output before pricing_engine.py layers precision/finishing/
    # startup costs on top, so a caller can see e.g. vacuum casting's mold
    # amortization or SLS's powder refresh instead of everything collapsing
    # into the generic 4-bucket break_down below. None for FDM.
    process_breakdown = {"family": process_family, "modelOutput": pc} if pc is not None else None

    if pc is not None:
        material_cost  = pc["material_cost"]
        machine_cost   = pc["machine_cost"] * precision_mul
        support_cost   = pc["support_cost"]
        # Surface-area finishing + amortized startup apply across processes.
        surface_area_mm2  = geometry.get("surfaceAreaMm2", 0.0)
        startup_cost      = (startup_cost_base * precision_mul) / quantity
        post_processing_cost = (pc["post_processing_cost"] + surface_area_mm2 * price_per_area + startup_cost) * POST_PROCESSING_COST_FACTOR
        filament_grams    = pc["mass_grams"]   # feeds shipping weight below
    else:
        # ── 1. Material cost — mass from extruded VOLUME × the chosen material's
        #       density. filamentVolumeMm3 is density-independent slicer output;
        #       filamentGrams (legacy, PLA-normalized) is only a fallback for old
        #       slicer responses that lack the volume field.
        filament_volume_mm3 = slicer.get("filamentVolumeMm3") or 0.0
        if filament_volume_mm3 > 0:
            filament_grams = filament_volume_mm3 * (density / 1000.0)
        else:
            filament_grams = slicer.get("filamentGrams", 0.0)
        material_cost = filament_grams * rate_per_gram

        # ── 2. Machine time cost ───────────────────────────────────────────
        print_time_hrs = slicer.get("printTimeSeconds", 0.0) / 3600.0
        machine_cost   = print_time_hrs * machine_cost_per_h * precision_mul

        # ── 3. Support material cost ───────────────────────────────────────
        support_vol_mm3 = slicer.get("supportVolumeMm3", 0.0)
        support_grams   = support_vol_mm3 * (density / 1000.0)
        support_cost    = support_grams * rate_per_gram * _setting("support_cost_factor", SUPPORT_COST_FACTOR)

        # ── 4. Post-processing cost (setup + surface finishing) ─────────────
        surface_area_mm2  = geometry.get("surfaceAreaMm2", 0.0)
        surface_area_cost = surface_area_mm2 * price_per_area
        startup_cost      = (startup_cost_base * precision_mul) / quantity
        post_processing_cost = (surface_area_cost + startup_cost) * POST_PROCESSING_COST_FACTOR

    # ── Subtotal (cost price) ──────────────────────────────────────────────
    # The admin-configured Process.multiplier scales the whole cost base —
    # a shop-level knob for a process running hotter/cooler than its model.
    cost_price = (
        material_cost
        + machine_cost
        + support_cost
        + post_processing_cost
    ) * process_multiplier

    # ── Margin ─────────────────────────────────────────────────────────────
    margin_value = cost_price * (margin_pct / 100.0)

    # ── Calculated unit price ──────────────────────────────────────────────
    calculated_unit = cost_price + margin_value

    # ── Enforce minimum price ──────────────────────────────────────────────
    min_unit_price = _setting("minimum_unit_price", MINIMUM_UNIT_PRICE)
    minimum_applied = calculated_unit < min_unit_price
    unit_price = max(calculated_unit, min_unit_price)

    # ── Recalculate margin after minimum floor ─────────────────────────────
    if minimum_applied:
        margin_value = unit_price - cost_price
        margin_pct   = (margin_value / cost_price * 100.0) if cost_price > 0 else 0.0

    # ── 5. DFM Surcharge (Option 2: auto-quote-with-charges) ──────────────
    dfm_score = config.get("dfmScore")
    is_dfm_fail = config.get("isDfmFail") or (dfm_score is not None and float(dfm_score) < 50.0)
    charges = []
    total_charges = 0.0

    if is_dfm_fail:
        dfm_surcharge = 500.0
        score_label = f"{float(dfm_score):.0f}" if dfm_score is not None else "<50"
        charges.append({
            "label": "DFM Engineering & Support Surcharge",
            "description": f"Mandatory preparation & support removal for high printability risk (DFM Score {score_label}/100)",
            "amount": round(dfm_surcharge, 2)
        })
        total_charges += dfm_surcharge
        unit_price += dfm_surcharge

    # ── Total price (quantity) ─────────────────────────────────────────────
    total_price = unit_price * quantity

    # ── 6. Shipping price ──────────────────────────────────────────────────
    gross_weight_kg  = (filament_grams * _setting("shipping_weight_buffer", SHIPPING_WEIGHT_BUFFER) * quantity) / 1000.0
    shipping_price   = max(gross_weight_kg * _setting("shipping_rate_per_kg", SHIPPING_RATE_PER_KG), _setting("shipping_minimum", SHIPPING_MINIMUM))

    # ── Round all monetary values to 2 decimal places ─────────────────────
    return {
        "total_price":    round(total_price, 2),
        "unit_price":     round(unit_price, 2),
        "shipping_price": round(shipping_price, 2),
        "break_down": {
            "material_cost":    round(material_cost, 2),
            "machineTime_price": round(machine_cost, 2),
            "support_cost":     round(support_cost, 2),
            "post_processing_cost": round(post_processing_cost, 2),
        },
        "margin_price":    round(margin_value, 2),
        "marginPercent":   round(margin_pct, 2),
        "calculatedPrice": round(calculated_unit, 2),
        "minimumApplied":  minimum_applied,
        "charges":         charges,
        "totalCharges":    round(total_charges, 2),
        "processBreakdown": process_breakdown,
    }
