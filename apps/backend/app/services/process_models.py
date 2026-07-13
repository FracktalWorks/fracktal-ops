"""
Per-process cost models
=======================
Each AM/manufacturing process has genuinely different cost physics — a single
formula with fudge factors is how quotes drift from reality. Every model here
computes the same four cost components from first principles for its process:

    material_cost      what is consumed (resin / powder / filament / casting PU)
    machine_cost       occupancy time × the machine's hourly rate
    support_cost       process-specific (powder-bed processes have NONE)
    labor_cost         setup + post-processing touch time

FDM is NOT here — it stays in pricing_engine.py because it is the only process
backed by a real CuraEngine slice (measured time/mass). The models below are
parametric by necessity (no slicer exists for them) but each parameter is a
named, documented physical quantity — tune PROCESS_PARAMS to your shop's
measured reality, ideally moving them into the Process DB table later
(see CLAUDE.md backlog).

Key physics encoded per family:
  SLA (laser vat photopolymerization):
      time = layers × (recoat + laser trace ∝ per-layer area)
      supports required (resin, ~15% of part volume typical)
  DLP (projector vat): whole layer cures at once →
      time = layers × (exposure + recoat)  — INDEPENDENT of XY area/volume
  SLS / MJF (powder bed fusion):
      time ∝ build height (recoat per layer), amortized across a packed build
      NO supports; powder refresh economics (unsintered powder partially reused)
  PolyJet (material jetting):
      very thin layers (~28 µm), time ∝ layers; expensive resin per gram;
      dissolvable support ≈ overhang-driven, approximated by bbox-void fraction
  Vacuum Casting:
      silicone mold amortized over its lifespan (~20 shots) + per-cast PU pour
      + significant per-cast labor; mold cost scales with bbox volume
"""

from __future__ import annotations

# ────────────────────────────────────────────────────────────────────────────
# Family detection — maps a DB Process name/description or a raw UI keyword
# ("SLA", "Multi Jet Fusion (MJF)", "vacuum casting") to a model family key.
# ────────────────────────────────────────────────────────────────────────────

_FAMILY_KEYWORDS = [
    ("fdm",            ("fdm", "fused deposition")),
    ("sla",            ("sla", "stereolith")),
    ("dlp",            ("dlp", "digital light")),
    ("mjf",            ("mjf", "multi jet fusion", "multijet fusion")),
    ("sls",            ("sls", "selective laser sintering", "laser sintering")),
    ("polyjet",        ("polyjet", "poly jet", "material jetting")),
    ("vacuum_casting", ("vacuum", "casting")),
]


def resolve_process_family(text: str | None) -> str | None:
    """'Stereolithography (SLA)' → 'sla'; unknown → None (caller defaults to fdm)."""
    if not text:
        return None
    t = text.strip().lower()
    for family, keywords in _FAMILY_KEYWORDS:
        if any(k in t for k in keywords):
            return family
    return None


# ────────────────────────────────────────────────────────────────────────────
# Shop parameters per process — physical quantities with honest defaults (INR).
# TUNE THESE to measured shop data; treat defaults as starting points only.
# ────────────────────────────────────────────────────────────────────────────

PROCESS_PARAMS: dict[str, dict] = {
    "sla": {
        "layer_height_mm": 0.1,
        "recoat_s_per_layer": 9.0,        # peel + recoat + settle
        "laser_s_per_cm2_layer": 1.8,     # laser trace time per cm² of layer area
        "resin_cost_per_g": 6.0,          # standard resin ₹/g
        "resin_density_g_cm3": 1.12,
        "support_volume_fraction": 0.15,  # typical support resin vs part volume
        "machine_cost_per_hour": 120.0,
        "post_process_labor": 120.0,      # wash + UV cure + support removal, per job
    },
    "dlp": {
        "layer_height_mm": 0.05,
        "exposure_s_per_layer": 8.0,      # whole layer at once — area-independent
        "recoat_s_per_layer": 4.0,
        "resin_cost_per_g": 7.0,
        "resin_density_g_cm3": 1.12,
        "support_volume_fraction": 0.15,
        "machine_cost_per_hour": 100.0,
        "post_process_labor": 120.0,
    },
    "sls": {
        "layer_height_mm": 0.12,
        "recoat_s_per_layer": 10.0,       # powder spread per layer (build-wide)
        "build_share_fraction": 0.10,     # slice of a packed build this part occupies → time amortization
        "powder_cost_per_g": 8.0,         # PA12 ₹/g
        "powder_density_g_cm3": 0.95,     # sintered PA12
        "powder_refresh_factor": 1.5,     # virgin powder mix — consumes more than part mass
        "machine_cost_per_hour": 400.0,   # industrial machine + inert atmosphere
        "post_process_labor": 150.0,      # depowder + bead blast
    },
    "mjf": {
        "layer_height_mm": 0.08,
        "recoat_s_per_layer": 8.0,
        "build_share_fraction": 0.08,
        "powder_cost_per_g": 7.0,
        "powder_density_g_cm3": 1.01,
        "powder_refresh_factor": 1.25,    # MJF reuses powder better than SLS
        "machine_cost_per_hour": 500.0,
        "post_process_labor": 150.0,
    },
    "polyjet": {
        "layer_height_mm": 0.028,
        "pass_s_per_layer": 4.0,          # print-head pass per layer
        "resin_cost_per_g": 18.0,         # jetting photopolymer is premium
        "resin_density_g_cm3": 1.18,
        "support_volume_fraction": 0.30,  # dissolvable support usage is high
        "support_cost_per_g": 9.0,
        "machine_cost_per_hour": 450.0,
        "post_process_labor": 100.0,      # water-jet support removal
    },
    "vacuum_casting": {
        "mold_cost_per_cm3_bbox": 4.0,    # silicone volume ≈ bounding box + margin
        "mold_base_cost": 2500.0,         # master prep + pour + cure labor baked in
        "mold_lifespan_casts": 20,
        "resin_cost_per_g": 3.0,          # casting PU
        "resin_density_g_cm3": 1.15,
        "labor_per_cast": 250.0,          # degas, pour, demold, trim — manual process
        "machine_cost_per_hour": 60.0,    # chamber occupancy
        "cast_cycle_hours": 1.0,          # pour-to-demold per cycle
    },
}


# ────────────────────────────────────────────────────────────────────────────
# Cost models — each returns the four components + mass (for shipping).
# All take the same inputs: geometry dict, quantity, and material overrides
# (a DB material's ratePerGram/density win over process defaults when set).
# ────────────────────────────────────────────────────────────────────────────

def _mm3_to_g(volume_mm3: float, density_g_cm3: float) -> float:
    return (volume_mm3 / 1000.0) * density_g_cm3


def _bbox_height_mm(geometry: dict) -> float:
    bbox = geometry.get("boundingBox") or []
    return float(bbox[2]) if len(bbox) >= 3 else 0.0


def _bbox_volume_mm3(geometry: dict) -> float:
    bbox = geometry.get("boundingBox") or []
    if len(bbox) >= 3:
        return float(bbox[0]) * float(bbox[1]) * float(bbox[2])
    return 0.0


def _vat_model(family: str, geometry: dict, quantity: int, material: dict, p: dict) -> dict:
    """SLA and DLP share vat-photopolymerization structure; they differ in the
    per-layer time law (laser traces area; projector cures the whole layer)."""
    volume_mm3 = float(geometry.get("volumeMm3") or 0.0)
    height_mm = _bbox_height_mm(geometry)
    layers = max(1, int(height_mm / p["layer_height_mm"])) if height_mm else 1

    density = float(material.get("density") or p["resin_density_g_cm3"])
    rate = float(material.get("ratePerGram") or p["resin_cost_per_g"])

    part_g = _mm3_to_g(volume_mm3, density)
    support_g = part_g * p["support_volume_fraction"]

    if family == "dlp":
        layer_s = p["exposure_s_per_layer"] + p["recoat_s_per_layer"]
        time_s = layers * layer_s
    else:  # sla — laser must trace each layer's area
        avg_layer_area_cm2 = (volume_mm3 / height_mm) / 100.0 if height_mm else 0.0
        time_s = layers * (p["recoat_s_per_layer"] + avg_layer_area_cm2 * p["laser_s_per_cm2_layer"])

    hours = time_s / 3600.0
    return {
        "material_cost": part_g * rate,
        "machine_cost": hours * p["machine_cost_per_hour"],
        "support_cost": support_g * rate,
        "labor_cost": p["post_process_labor"] / max(quantity, 1),
        "mass_grams": part_g + support_g,
        "print_time_hours": hours,
    }


def _powder_bed_model(family: str, geometry: dict, quantity: int, material: dict, p: dict) -> dict:
    """SLS / MJF: no supports; machine time is per-build recoat over height,
    amortized by this part's share of a packed build; powder refresh economics."""
    volume_mm3 = float(geometry.get("volumeMm3") or 0.0)
    height_mm = _bbox_height_mm(geometry)
    layers = max(1, int(height_mm / p["layer_height_mm"])) if height_mm else 1

    density = float(material.get("density") or p["powder_density_g_cm3"])
    rate = float(material.get("ratePerGram") or p["powder_cost_per_g"])

    part_g = _mm3_to_g(volume_mm3, density)
    consumed_g = part_g * p["powder_refresh_factor"]

    build_time_s = layers * p["recoat_s_per_layer"]
    hours = (build_time_s * p["build_share_fraction"]) / 3600.0
    # A whole packed build's recoat time scaled by the fraction this part occupies.

    return {
        "material_cost": consumed_g * rate,
        "machine_cost": hours * p["machine_cost_per_hour"],
        "support_cost": 0.0,   # the powder bed IS the support — a real SLS/MJF advantage
        "labor_cost": p["post_process_labor"] / max(quantity, 1),
        "mass_grams": part_g,
        "print_time_hours": hours,
    }


def _polyjet_model(geometry: dict, quantity: int, material: dict, p: dict) -> dict:
    volume_mm3 = float(geometry.get("volumeMm3") or 0.0)
    height_mm = _bbox_height_mm(geometry)
    layers = max(1, int(height_mm / p["layer_height_mm"])) if height_mm else 1

    density = float(material.get("density") or p["resin_density_g_cm3"])
    rate = float(material.get("ratePerGram") or p["resin_cost_per_g"])

    part_g = _mm3_to_g(volume_mm3, density)
    # Dissolvable support fills the bbox voids under overhangs — approximate by
    # the void fraction of the bounding box, damped (most voids don't need fill).
    bbox_mm3 = _bbox_volume_mm3(geometry)
    void_fraction = max(0.0, 1.0 - (volume_mm3 / bbox_mm3)) if bbox_mm3 else 0.0
    support_g = _mm3_to_g(bbox_mm3 * void_fraction * p["support_volume_fraction"], density)

    hours = (layers * p["pass_s_per_layer"]) / 3600.0
    return {
        "material_cost": part_g * rate,
        "machine_cost": hours * p["machine_cost_per_hour"],
        "support_cost": support_g * p["support_cost_per_g"],
        "labor_cost": p["post_process_labor"] / max(quantity, 1),
        "mass_grams": part_g + support_g,
        "print_time_hours": hours,
    }


def _vacuum_casting_model(geometry: dict, quantity: int, material: dict, p: dict) -> dict:
    """Mold economics dominate: one silicone mold amortizes over min(quantity,
    lifespan) casts; each cast then costs PU + manual labor + chamber time."""
    volume_mm3 = float(geometry.get("volumeMm3") or 0.0)
    bbox_cm3 = _bbox_volume_mm3(geometry) / 1000.0

    density = float(material.get("density") or p["resin_density_g_cm3"])
    rate = float(material.get("ratePerGram") or p["resin_cost_per_g"])

    part_g = _mm3_to_g(volume_mm3, density)

    molds_needed = max(1, -(-quantity // p["mold_lifespan_casts"]))  # ceil div
    mold_total = molds_needed * (p["mold_base_cost"] + bbox_cm3 * p["mold_cost_per_cm3_bbox"])
    mold_per_unit = mold_total / max(quantity, 1)

    return {
        "material_cost": part_g * rate,
        "machine_cost": p["cast_cycle_hours"] * p["machine_cost_per_hour"],
        "support_cost": 0.0,
        "labor_cost": p["labor_per_cast"] + mold_per_unit,  # mold amortization rides labor
        "mass_grams": part_g,
        "print_time_hours": p["cast_cycle_hours"],
    }


def compute_process_costs(
    family: str,
    geometry: dict,
    quantity: int,
    material: dict,
    params_override: dict | None = None,
) -> dict | None:
    """Dispatch to the family's cost model. Returns None for unknown families
    (and for 'fdm', which is priced from real slicer output in pricing_engine).

    params_override: DB-configured ProcessParameter rows for this family,
    merged over the code defaults — finance tunes these from the admin
    portal without a deploy (docs/PRICING-ENGINE-V2-PROPOSAL.md P1).
    """
    quantity = max(int(quantity or 1), 1)
    material = material or {}
    if family not in PROCESS_PARAMS:
        return None
    p = {**PROCESS_PARAMS[family], **(params_override or {})}
    if family in ("sla", "dlp"):
        return _vat_model(family, geometry, quantity, material, p)
    if family in ("sls", "mjf"):
        return _powder_bed_model(family, geometry, quantity, material, p)
    if family == "polyjet":
        return _polyjet_model(geometry, quantity, material, p)
    if family == "vacuum_casting":
        return _vacuum_casting_model(geometry, quantity, material, p)
    return None
