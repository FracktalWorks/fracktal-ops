"""
Pricing Engine - Core Calculation Logic
=======================================

Computes a detailed price breakdown for a 3D printing job based on:
1. Geometry data
2. Slicer data
3. Job configuration (material, infill, precision, quantity)
"""

import math
from app.services.money import (
    to_paise,
    compute_shipping_price,
    SHIPPING_WEIGHT_BUFFER,
    SHIPPING_RATE_PER_KG,
    SHIPPING_MINIMUM,
)

PRICING_ENGINE_VERSION = "1.0.0"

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
# Support filament is the same spool as the part: 1.0 prices it like any
# other gram (Fracktory's own cost = every extruded gram x spool price).
# Admin-overridable via EngineSetting support_cost_factor.
SUPPORT_COST_FACTOR:         float = 1.0
MINIMUM_UNIT_PRICE:          float = 150.0   # INR floor

# Shipping constants + compute_shipping_price() now live in money.py (see
# its own comment) so customer.py's real checkout and the internal quote
# builder can share them -- SHIPPING_WEIGHT_BUFFER/SHIPPING_RATE_PER_KG/
# SHIPPING_MINIMUM are imported above, not redeclared here.

POST_PROCESSING_COST_FACTOR: float = 1.0     # multiplier reserved for future scaling


def _get(material: dict, key: str, default: float) -> float:
    """Return material[key] if present and non-None, else default."""
    val = material.get(key)
    return float(val) if val is not None else default


def compute_startup_cost(payload: dict) -> dict:
    """
    Phase A — validation-time startup cost.

    Computes the portion of post_processing_cost that depends only on
    already-resolved configuration (material, precision, quantity) and
    requires NO slicer output or geometry.

    Formula
    -------
    startup_cost = (startup_cost_base × precision_mul) / quantity

    Parameters
    ----------
    payload : dict
        Same structure as calculate_price()'s payload — only the keys
        ``config``, ``resolvedMaterial``, ``resolvedPrecision``, and
        ``resolvedConfig`` are read here.

    Returns
    -------
    dict
        {
          "startup_cost":  float,  # amortised per-unit setup cost (₹)
          "precision_mul": float,  # resolved precision multiplier
          "quantity":      int,
        }
    """
    config = payload.get("config") or {}
    material = payload.get("resolvedMaterial") or {}
    engine = (payload.get("resolvedConfig") or {}).get("settings", {})

    def _setting(key: str, default: float) -> float:
        val = engine.get(key)
        return float(val) if val is not None else default

    # Precision multiplier — same precedence chain as calculate_price().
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
    startup_cost_base = _get(
        material, "startupCostBase",
        _setting("startup_cost_base", DEFAULT_STARTUP_COST_BASE),
    )

    startup_cost = (startup_cost_base * precision_mul) / quantity

    return {
        "startup_cost":  startup_cost,
        "precision_mul": precision_mul,
        "quantity":      quantity,
    }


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
    geometry = payload.get("geometry") or {}
    slicer   = payload.get("slicer") or {}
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
    # Precision multiplier resolved below — but only when phaseA is absent
    # (see the phase_a block after quantity is resolved).
    precision_info = payload.get("resolvedPrecision") or {}
    if precision_info and "multiplier" in precision_info:
        precision_mul = float(precision_info["multiplier"])
    else:
        precision_id = config.get("precisionId", "standard")
        precision_mul = _setting(
            f"precision_factor_{precision_id}",
            PRECISION_FACTORS.get(precision_id, 1.0),
        )
    # ── Phase A: re-use pre-computed startup cost when the route has already
    #    run compute_startup_cost() before the slicer call (two-phase flow).
    #    Falls back to computing it here for backward-compat (tests, scripts,
    #    any caller that does not inject phaseA).
    phase_a = payload.get("phaseA") or {}
    if phase_a:
        precision_mul = float(phase_a["precision_mul"])
        quantity      = int(phase_a["quantity"])
    else:
        quantity = max(int(config.get("quantity", 1)), 1)

    # ── Pull per-material pricing variables (material override → engine
    #    setting → code default) ────────────────────────────────────────────
    margin_pct         = _get(material, "marginPercent",      _setting("default_margin_percent", DEFAULT_MARGIN_PERCENT))
    price_per_area     = _get(material, "pricePerArea",       _setting("price_per_area", DEFAULT_PRICE_PER_AREA))
    startup_cost_base  = _get(material, "startupCostBase",    _setting("startup_cost_base", DEFAULT_STARTUP_COST_BASE))
    rate_per_gram      = _get(material, "ratePerGram",        _setting("default_rate_per_gram", 3.5))
    density            = _get(material, "density",            _setting("default_density", 1.24))

    # ── Machine hourly rate: the machine owns its economics ────────────────
    # Most specific wins:
    #   1. Material × machine rate for this pair (resolvedMachine carries it,
    #      flagged materialRateOverride)
    #   2. the material's own "Machine cost (₹/hr)", on any machine
    #   3. the machine's costPerHour (the normal case)
    #   4. global default
    # Until 2026-12-17 the material's own rate came first, so a pair rate
    # set for that material was silently ignored.
    if machine.get("materialRateOverride") and machine.get("costPerHour") is not None:
        machine_cost_per_h = float(machine["costPerHour"])
    elif material.get("machineCostPerHour") is not None:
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
    process_id = resolved_process.get("id")

    if process_family != "fdm":
        from app.services.process_models import compute_process_costs
        from app.services.config import process_params_for
        resolved_config = payload.get("resolvedConfig") or {}
        param_overrides = process_params_for(resolved_config, process_family, process_id) or None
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
        #       density. filamentVolumeMm3 is density-independent slicer output
        #       and INCLUDES support; filamentGrams (legacy, PLA-normalized) is
        #       only a fallback for old slicer responses without the volume.
        filament_volume_mm3 = slicer.get("filamentVolumeMm3") or 0.0
        if filament_volume_mm3 > 0:
            filament_grams = filament_volume_mm3 * (density / 1000.0)
        else:
            filament_grams = slicer.get("filamentGrams", 0.0)

        # ── Supports: priced as their own line (material + print time) and
        #    taken OUT of the part's material/machine lines. Both used to
        #    include them, so support grams were charged 1.5x (full rate in
        #    material_cost + 0.5x again here).
        support_vol_mm3 = float(slicer.get("supportVolumeMm3") or 0.0)
        support_grams   = min(support_vol_mm3 * (density / 1000.0), filament_grams)
        total_time_s    = float(slicer.get("printTimeSeconds") or 0.0)
        support_time_s  = min(float(slicer.get("supportTimeS") or 0.0), total_time_s)

        material_cost = (filament_grams - support_grams) * rate_per_gram

        # ── 2. Machine time cost ───────────────────────────────────────────
        #    No precision multiplier on FDM: the slice already ran at the
        #    chosen layer height, so a finer tier's longer print time is in
        #    printTimeSeconds. Multiplying it again double-charged High.
        #    (precision_mul still scales the startup cost below.)
        machine_cost = (total_time_s - support_time_s) / 3600.0 * machine_cost_per_h

        # ── 3. Support cost: support filament + the machine time printing it
        support_cost = (support_grams * rate_per_gram * _setting("support_cost_factor", SUPPORT_COST_FACTOR)
                        + support_time_s / 3600.0 * machine_cost_per_h)

        # ── 4. Post-processing cost ────────────────────────────────────────
        #
        #   Phase A (startup amortisation) — may already be computed by the
        #   route before the slicer ran; fall back to computing it here for
        #   backward-compat (tests / scripts / one-shot callers).
        #   Formula: (startup_cost_base × precision_mul) / quantity
        #
        #   Phase B (surface finishing) — requires slicer geometry output.
        #   Formula: surfaceAreaMm2 × price_per_area
        #
        if phase_a:
            startup_cost = float(phase_a["startup_cost"])
        else:
            startup_cost = (startup_cost_base * precision_mul) / quantity

        surface_area_mm2  = geometry.get("surfaceAreaMm2", 0.0)   # Phase B
        surface_area_cost = surface_area_mm2 * price_per_area       # Phase B
        post_processing_cost = (surface_area_cost + startup_cost) * POST_PROCESSING_COST_FACTOR
    # ── DFM Surcharges ─────────────────────────────────────────────────────
    dfm_charges = payload.get("dfmCharges", [])
    dfm_surcharge_total = 0.0
    
    for charge in dfm_charges:
        c_type = charge.get("chargeType")
        amt = float(charge.get("amount", 0.0))
        
        if c_type == "flat":
            dfm_surcharge_total += amt
        elif c_type == "per_cm2":
            dfm_surcharge_total += amt * (geometry.get("surfaceAreaMm2", 0.0) / 100.0)
        elif c_type == "per_seam":
            # Estimate seams for oversized models: max part dim / max machine dim
            bbox = geometry.get("boundingBox", [0.0, 0.0, 0.0])
            max_dim = max(bbox) if bbox else 0.0
            
            machine_max = 0.0
            if machine:
                machine_max = max(
                    float(machine.get("buildVolumeX", 0)),
                    float(machine.get("buildVolumeY", 0)),
                    float(machine.get("buildVolumeZ", 0))
                )
            if machine_max <= 0:
                machine_max = 250.0  # Fallback
                
            seams = max(1, int(max_dim / machine_max))
            dfm_surcharge_total += amt * seams
        elif c_type == "per_hour":
            dfm_surcharge_total += amt  # Fallback to 1 hour if not specified

    post_processing_cost += dfm_surcharge_total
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

    # ── Total price (quantity) ─────────────────────────────────────────────
    total_price = unit_price * quantity

    # ── 5. Shipping price ──────────────────────────────────────────────────
    # Formula lives in money.py (compute_shipping_price) so customer.py's
    # real checkout can use the exact same one instead of an unrelated
    # hardcoded flat rate -- this function still owns resolving the
    # admin-configurable inputs (EngineSetting overrides, code default
    # otherwise), it just no longer duplicates the arithmetic itself.
    shipping_price = compute_shipping_price(
        filament_grams * quantity,
        weight_buffer=_setting("shipping_weight_buffer", SHIPPING_WEIGHT_BUFFER),
        rate_per_kg=_setting("shipping_rate_per_kg", SHIPPING_RATE_PER_KG),
        minimum=_setting("shipping_minimum", SHIPPING_MINIMUM),
    )

    # ── Round all monetary values to 2 decimal places & compute paise ─────
    total_price_rnd = round(total_price, 2)
    unit_price_rnd = round(unit_price, 2)
    shipping_price_rnd = round(shipping_price, 2)
    material_cost_rnd = round(material_cost, 2)
    machine_cost_rnd = round(machine_cost, 2)
    support_cost_rnd = round(support_cost, 2)
    post_processing_cost_rnd = round(post_processing_cost, 2)
    margin_value_rnd = round(margin_value, 2)
    calculated_unit_rnd = round(calculated_unit, 2)

    return {
        "total_price":    total_price_rnd,
        "total_price_paise": to_paise(total_price_rnd),
        "unit_price":     unit_price_rnd,
        "unit_price_paise": to_paise(unit_price_rnd),
        "shipping_price": shipping_price_rnd,
        "shipping_price_paise": to_paise(shipping_price_rnd),
        "break_down": {
            "material_cost":    material_cost_rnd,
            "material_cost_paise": to_paise(material_cost_rnd),
            "machineTime_price": machine_cost_rnd,
            "machineTime_price_paise": to_paise(machine_cost_rnd),
            "support_cost":     support_cost_rnd,
            "support_cost_paise": to_paise(support_cost_rnd),
            "post_processing_cost": post_processing_cost_rnd,
            "post_processing_cost_paise": to_paise(post_processing_cost_rnd),
        },
        "margin_price":    margin_value_rnd,
        "margin_price_paise": to_paise(margin_value_rnd),
        "marginPercent":   round(margin_pct, 2),
        "calculatedPrice": calculated_unit_rnd,
        "calculated_price_paise": to_paise(calculated_unit_rnd),
        "minimumApplied":  minimum_applied,
        "processBreakdown": process_breakdown,
        "dfmVerdict":      payload.get("dfmVerdict"),
        "fitReport":       payload.get("fitReport"),
        "charges":         payload.get("dfmCharges"),
    }


def build_engine_snapshot(payload: dict, result: dict) -> dict:
    """
    Build a complete, immutable snapshot of the inputs, resolved pricing
    configuration, and calculated output used to generate a quote.
    
    This ensures that historical quotes can be reconstructed even if the
    underlying Material, Machine, Process, Precision, or Infill rows change.
    """
    def _clean(obj):
        if obj is None:
            return None
        if hasattr(obj, "model_dump"):
            return obj.model_dump(mode="json")
        if hasattr(obj, "dict"):
            return obj.dict()
        if isinstance(obj, dict):
            return {k: _clean(v) for k, v in obj.items() if k not in ["createdAt", "updatedAt"]}
        if isinstance(obj, list):
            return [_clean(v) for v in obj]
        import datetime
        from decimal import Decimal
        import uuid
        if isinstance(obj, (datetime.datetime, datetime.date)):
            return obj.isoformat()
        if isinstance(obj, Decimal):
            return float(obj)
        if isinstance(obj, uuid.UUID):
            return str(obj)
        return obj

    from app.services.config import process_params_for
    resolved_process = payload.get("resolvedProcess", {})
    process_family = resolved_process.get("family") or "fdm"
    process_id = resolved_process.get("id")
    resolved_config = payload.get("resolvedConfig", {})
    process_params = process_params_for(resolved_config, process_family, str(process_id) if process_id else None)

    return {
        "engineVersion": PRICING_ENGINE_VERSION,
        "inputs": _clean(payload.get("config", {})),
        "resolved": {
            "material": _clean(payload.get("resolvedMaterial", {})),
            "process": _clean(resolved_process),
            "machine": _clean(payload.get("resolvedMachine", {})),
            "precision": _clean(payload.get("resolvedPrecision", {})),
            "infill": _clean(payload.get("resolvedInfill", {})),
            "settings": _clean(resolved_config.get("settings", {})),
            "processParams": _clean(process_params),
        },
        "slicer": _clean(payload.get("slicer", {})),
        "geometry": _clean(payload.get("geometry", {})),
        "result": _clean(result),
    }
