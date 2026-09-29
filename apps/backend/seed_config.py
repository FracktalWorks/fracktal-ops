"""
Seed the Pricing Engine V2 config tables with the engine's previous
hardcoded constants — behavior is byte-identical until an admin edits a row.

Idempotent: upserts by key, never overwrites an admin-modified value
(only inserts missing rows). Run:  uv run python seed_config.py
"""

import asyncio

from prisma import Prisma
from prisma.enums import ProcessFamily

from app.services.process_models import PROCESS_PARAMS

# key: (value, unit, min, max, description) — mirrors pricing_engine.py constants
ENGINE_SETTINGS = {
    "default_margin_percent":        (25.0, "%",          0,    95,   "Margin applied when the material has no override"),
    "minimum_unit_price":            (150.0, "inr",       0,    None, "Price floor per unit (INR)"),
    "support_cost_factor":           (1.0, "ratio",       0,    2,    "Support filament priced at this fraction of the part-material rate (FDM); 1.0 = same spool price"),
    "shipping_rate_per_kg":          (80.0, "inr_per_kg", 0,    None, "Shipping cost per kg of gross weight"),
    "shipping_minimum":              (40.0, "inr",        0,    None, "Minimum shipping charge per order line"),
    "shipping_weight_buffer":        (1.2, "ratio",       1,    3,    "Packaging overhead multiplier on part mass"),
    "default_printer_cost_per_hour": (100.0, "inr",       0,    None, "Machine rate when no printer is selected and material has no override"),
    "startup_cost_base":             (100.0, "inr",       0,    None, "Per-job setup cost, amortized across quantity (fallback when material has no override)"),
    "price_per_area":                (0.01, "inr_per_mm2", 0,   1,    "Surface-finishing labor per mm2 (fallback when material has no override)"),
    "default_rate_per_gram":         (3.5, "inr",         0,    None, "Material rate fallback when material record is missing"),
    "default_density":               (1.24, "g_cm3",      0.5,  25,   "Density fallback (PLA) when material record has none"),
    "precision_factor_draft":        (0.85, "ratio",      0.1,  5,    "Startup cost multiplier for draft precision (FDM machine time comes from the real slice; other processes: machine + startup)"),
    "precision_factor_standard":     (1.0, "ratio",       0.1,  5,    "Startup cost multiplier for standard precision (FDM machine time comes from the real slice; other processes: machine + startup)"),
    "precision_factor_high":         (1.4, "ratio",       0.1,  5,    "Startup cost multiplier for high precision (FDM machine time comes from the real slice; other processes: machine + startup)"),
    # Admin kill-switch for the manual-confirmation checkout path
    # (bank_transfer/pay_later) -- 1 = offered as before, 0 = checkout
    # only accepts card/upi. See customer.py::place_order's own comment
    # on this gate (P1-4 remainder, ROADMAP.md).
    "PAY_LATER_ENABLED":             (1.0, "flag",        0,    1,    "1 = bank transfer/pay-later offered at checkout, 0 = card/UPI only"),
    # docs/contracts/estimate.md §4 — caller obligations when /estimate
    # answers from the Tier 1 estimator because CuraEngine was unavailable.
    # Read by app/services/estimator_client.py (code defaults match these).
    "fallback_margin_buffer_percent":   (10.0, "%",     0,    100,  "Fallback (slicer-unavailable) quotes: print time + material inputs scaled up by this % so they are never cheaper than a sliced quote"),
    "fallback_manual_review_threshold": (5000.0, "inr", 0,    None, "Fallback quotes whose line value exceeds this need staff review before they can become an order"),
}

# Per-process parameter descriptions (fall back to the key itself if missing)
PARAM_DESCRIPTIONS = {
    "layer_height_mm": "Layer height used for layer-count estimates",
    "recoat_s_per_layer": "Recoat/peel time per layer (seconds)",
    "laser_s_per_cm2_layer": "Laser trace time per cm2 of layer area (SLA)",
    "exposure_s_per_layer": "Projector exposure per layer (DLP)",
    "pass_s_per_layer": "Print-head pass time per layer (PolyJet)",
    "resin_cost_per_g": "Resin cost per gram",
    "resin_density_g_cm3": "Resin density",
    "support_volume_fraction": "Support material as fraction of part volume",
    "support_cost_per_g": "Support material cost per gram",
    "machine_cost_per_hour": "Machine occupancy rate per hour",
    "post_process_labor": "Post-processing labor per job (INR)",
    "build_share_fraction": "This part's share of a packed build (time amortization)",
    "powder_cost_per_g": "Powder cost per gram",
    "powder_density_g_cm3": "Sintered material density",
    "powder_refresh_factor": "Virgin powder mix factor (consumption vs part mass)",
    "mold_cost_per_cm3_bbox": "Silicone mold cost per cm3 of bounding box",
    "mold_base_cost": "Fixed mold making cost (master prep, pour, cure)",
    "mold_lifespan_casts": "Casts per silicone mold before replacement",
    "labor_per_cast": "Manual labor per cast (degas, pour, demold, trim)",
    "cast_cycle_hours": "Chamber occupancy per cast cycle",
}

# processFamily=None means "applies to every family" — was previously the
# "*" string sentinel before the per-process schema redesign made
# processFamily a real nullable ProcessFamily enum (see schema.prisma).
DFM_RULES = [
    # (processFamily, check, threshold, severity, action)
    (ProcessFamily.fdm, "thin_wall",    0.4,  "warning",  "warn"),
    (None,              "manifold",     None, "critical", "consult"),
    (ProcessFamily.fdm, "overhang",     50.0, "warning",  "warn"),
    (ProcessFamily.fdm, "support_burn", 0.6,  "warning",  "consult"),
    (None,              "oversize",     None, "warning",  "consult"),
    # SLA Rules
    (ProcessFamily.sla, "thin_wall",      0.6,    "warning",  "warn"),
    (ProcessFamily.sla, "trapped_volume", 1000.0, "warning",  "consult"),
    # SLS Rules
    (ProcessFamily.sls, "thin_wall",      1.0,    "warning",  "warn"),
    (ProcessFamily.sls, "powder_escape",  3.0,    "warning",  "consult"),
    # MJF Rules
    (ProcessFamily.mjf, "thin_wall",      1.0,    "warning",  "warn"),
    (ProcessFamily.mjf, "powder_escape",  3.0,    "warning",  "consult"),
    # PolyJet Rules
    (ProcessFamily.polyjet, "thin_wall",  1.0,    "warning",  "warn"),
    (ProcessFamily.polyjet, "clearance",  0.5,    "warning",  "consult"),
]

CHARGES = [
    # (name, processFamily, trigger, chargeType, amount, description)
    ("Section joining",       ProcessFamily.fdm, "oversize_split", "per_seam", 250.0,
     "Bonding + finishing one seam between printed sections"),
    ("Heavy support removal", ProcessFamily.fdm, "dfm_rule",       "flat",     150.0,
     "Manual support removal for high support-to-part ratio prints"),
]


async def main() -> None:
    db = Prisma()
    await db.connect()
    inserted = 0

    for key, (value, unit, mn, mx, desc) in ENGINE_SETTINGS.items():
        existing = await db.enginesetting.find_unique(where={"key": key})
        if existing is None:
            await db.enginesetting.create(data={  # type: ignore
                "key": key, "value": value, "unit": unit,
                "minValue": mn, "maxValue": mx, "description": desc,
            })
            inserted += 1

    for family, params in PROCESS_PARAMS.items():
        for key, value in params.items():
            existing_param = await db.processparameter.find_first(
                where={"processFamily": family, "key": key})
            if existing_param is None:
                await db.processparameter.create(data={  # type: ignore
                    "processFamily": family, "key": key, "value": float(value),
                    "description": PARAM_DESCRIPTIONS.get(key, key),
                })
                inserted += 1

    for family, check, threshold, severity, action in DFM_RULES:
        existing_rule = await db.dfmrule.find_first(
            where={"processFamily": family, "check": check}  # type: ignore
        )
        if existing_rule is None:
            await db.dfmrule.create(data={  # type: ignore
                "processFamily": family, "check": check, "threshold": threshold,
                "severity": severity, "action": action,
            })
            inserted += 1

    for name, family, trigger, charge_type, amount, desc in CHARGES:
        existing_charge = await db.postprocessingcharge.find_first(where={"name": name})
        if existing_charge is None:
            await db.postprocessingcharge.create(data={  # type: ignore
                "name": name, "processFamily": family, "trigger": trigger,
                "chargeType": charge_type, "amount": amount, "description": desc,
            })
            inserted += 1

    counts = {
        "engine_settings": await db.enginesetting.count(),
        "process_parameters": await db.processparameter.count(),
        "dfm_rules": await db.dfmrule.count(),
        "post_processing_charges": await db.postprocessingcharge.count(),
    }
    await db.disconnect()
    print(f"inserted {inserted} new rows; totals: {counts}")


if __name__ == "__main__":
    asyncio.run(main())
