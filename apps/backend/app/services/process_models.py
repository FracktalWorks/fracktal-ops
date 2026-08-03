"""
Per-process cost models
=======================
Each AM/manufacturing process has genuinely different cost physics — a single
formula with fudge factors is how quotes drift from reality. Every model here
computes the same four cost components from first principles for its process:

    material_cost         what is consumed (resin / powder / filament / casting PU)
    machine_cost          occupancy time × the machine's hourly rate
    support_cost          process-specific (powder-bed processes have NONE)
    post_processing_cost  setup + post-processing touch time

FDM is NOT here — it stays in pricing_engine.py because it is the only process
backed by a real CuraEngine slice (measured time/mass). The models below are
parametric by necessity (no slicer exists for them) but each parameter is a
named, documented physical quantity, now validated by a typed Pydantic model
per family instead of a bare dict — tune PROCESS_PARAMS to your shop's
measured reality via the ProcessParameter admin CRUD (docs/PRICING-ENGINE-V2-
PROPOSAL.md), a bad/misspelled override now fails loudly at request time
instead of silently doing the wrong thing.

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

Adding an 8th process family always requires writing its own cost function
and Pydantic params model here, plus adding it to ProcessFamily in
schema.prisma — this module's registry removes the stringly-typed/untyped-
dict fragility for the 7 families that already exist, it doesn't make "add a
process" a config-only operation.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Callable, Type

from pydantic import BaseModel, ConfigDict
from prisma.enums import ProcessFamily

# ────────────────────────────────────────────────────────────────────────────
# Family detection from free text — ONLY used by the one-time backfill script
# that populates existing Process rows' new `family` column (see
# scripts/backfill_process_family.py). Live request resolution now reads
# Process.family directly (routes/pricing.py) — this no longer runs on every
# /pricing/calculate call, so a bad/ambiguous name can't silently mis-price
# a live quote the way it used to.
# ────────────────────────────────────────────────────────────────────────────

_FAMILY_KEYWORDS = [
    (ProcessFamily.fdm,            ("fdm", "fused deposition")),
    (ProcessFamily.sla,            ("sla", "stereolith")),
    (ProcessFamily.dlp,            ("dlp", "digital light")),
    (ProcessFamily.mjf,            ("mjf", "multi jet fusion", "multijet fusion")),
    (ProcessFamily.sls,            ("sls", "selective laser sintering", "laser sintering")),
    (ProcessFamily.polyjet,        ("polyjet", "poly jet", "material jetting")),
    (ProcessFamily.vacuum_casting, ("vacuum", "casting")),
]


def resolve_process_family(text: str | None) -> ProcessFamily | None:
    """'Stereolithography (SLA)' → ProcessFamily.sla; unknown → None.

    Backfill-only (see module docstring) — not used on the live pricing path.
    """
    if not text:
        return None
    t = text.strip().lower()
    for family, keywords in _FAMILY_KEYWORDS:
        if any(k in t for k in keywords):
            return family
    return None


# ────────────────────────────────────────────────────────────────────────────
# Typed per-family parameter schemas — replaces bare dict[str, float]. Each
# field is a documented physical quantity; a missing/misspelled ProcessParameter
# DB row now raises a pydantic ValidationError at config-load time instead of
# silently producing a wrong (or KeyError-crashing) quote.
# ────────────────────────────────────────────────────────────────────────────


class VatParamsBase(BaseModel):
    """Shared shape for SLA and DLP (vat photopolymerization)."""
    # extra="forbid": pydantic v2's default is "ignore", which would silently
    # DROP a misspelled ProcessParameter key (e.g. "machine_cost_per_hr"
    # instead of "machine_cost_per_hour") instead of raising — exactly the
    # "stray extra key" failure mode this module's docstring claims is
    # already prevented. It wasn't, until this line.
    model_config = ConfigDict(extra="forbid")
    layer_height_mm: float
    recoat_s_per_layer: float          # peel + recoat + settle
    resin_cost_per_g: float
    resin_density_g_cm3: float
    support_volume_fraction: float     # typical support resin vs part volume
    machine_cost_per_hour: float
    post_process_labor: float          # wash + UV cure + support removal, per job


class SLAParams(VatParamsBase):
    laser_s_per_cm2_layer: float       # laser trace time per cm² of layer area


class DLPParams(VatParamsBase):
    exposure_s_per_layer: float        # whole layer at once — area-independent


class PowderBedParams(BaseModel):
    """Shared shape for SLS and MJF (powder bed fusion) — identical fields,
    different tuned values per family."""
    model_config = ConfigDict(extra="forbid")
    layer_height_mm: float
    recoat_s_per_layer: float          # powder spread per layer (build-wide)
    build_share_fraction: float        # slice of a packed build this part occupies → time amortization
    powder_cost_per_g: float
    powder_density_g_cm3: float
    powder_refresh_factor: float       # virgin powder mix — consumes more than part mass
    machine_cost_per_hour: float
    post_process_labor: float          # depowder + bead blast


class PolyJetParams(BaseModel):
    model_config = ConfigDict(extra="forbid")
    layer_height_mm: float
    pass_s_per_layer: float            # print-head pass per layer
    resin_cost_per_g: float            # jetting photopolymer is premium
    resin_density_g_cm3: float
    support_volume_fraction: float     # dissolvable support usage is high
    support_cost_per_g: float
    machine_cost_per_hour: float
    post_process_labor: float          # water-jet support removal


class VacuumCastingParams(BaseModel):
    model_config = ConfigDict(extra="forbid")
    mold_cost_per_cm3_bbox: float      # silicone volume ≈ bounding box + margin
    mold_base_cost: float              # master prep + pour + cure labor baked in
    mold_lifespan_casts: int
    resin_cost_per_g: float            # casting PU
    resin_density_g_cm3: float
    labor_per_cast: float              # degas, pour, demold, trim — manual process
    machine_cost_per_hour: float       # chamber occupancy
    cast_cycle_hours: float            # pour-to-demold per cycle


# ────────────────────────────────────────────────────────────────────────────
# Shop parameters per process — physical quantities with honest defaults (INR).
# TUNE THESE to measured shop data; treat defaults as starting points only.
# Keyed by the ProcessFamily enum (StrEnum, so it's still a plain string at
# runtime — DB-driven overrides via ProcessParameter.processFamily line up
# directly with these keys, no separate string-to-enum mapping needed).
# ────────────────────────────────────────────────────────────────────────────

PROCESS_PARAMS: dict[ProcessFamily, dict] = {
    ProcessFamily.sla: {
        "layer_height_mm": 0.1,
        "recoat_s_per_layer": 9.0,
        "laser_s_per_cm2_layer": 1.8,
        "resin_cost_per_g": 6.0,
        "resin_density_g_cm3": 1.12,
        "support_volume_fraction": 0.15,
        "machine_cost_per_hour": 120.0,
        "post_process_labor": 120.0,
    },
    ProcessFamily.dlp: {
        "layer_height_mm": 0.05,
        "exposure_s_per_layer": 8.0,
        "recoat_s_per_layer": 4.0,
        "resin_cost_per_g": 7.0,
        "resin_density_g_cm3": 1.12,
        "support_volume_fraction": 0.15,
        "machine_cost_per_hour": 100.0,
        "post_process_labor": 120.0,
    },
    ProcessFamily.sls: {
        "layer_height_mm": 0.12,
        "recoat_s_per_layer": 10.0,
        "build_share_fraction": 0.10,
        "powder_cost_per_g": 8.0,          # PA12 ₹/g
        "powder_density_g_cm3": 0.95,       # sintered PA12
        "powder_refresh_factor": 1.5,
        "machine_cost_per_hour": 400.0,      # industrial machine + inert atmosphere
        "post_process_labor": 150.0,        # depowder + bead blast
    },
    ProcessFamily.mjf: {
        "layer_height_mm": 0.08,
        "recoat_s_per_layer": 8.0,
        "build_share_fraction": 0.08,
        "powder_cost_per_g": 7.0,
        "powder_density_g_cm3": 1.01,
        "powder_refresh_factor": 1.25,      # MJF reuses powder better than SLS
        "machine_cost_per_hour": 500.0,
        "post_process_labor": 150.0,
    },
    ProcessFamily.polyjet: {
        "layer_height_mm": 0.028,
        "pass_s_per_layer": 4.0,
        "resin_cost_per_g": 18.0,           # jetting photopolymer is premium
        "resin_density_g_cm3": 1.18,
        "support_volume_fraction": 0.30,    # dissolvable support usage is high
        "support_cost_per_g": 9.0,
        "machine_cost_per_hour": 450.0,
        "post_process_labor": 100.0,        # water-jet support removal
    },
    ProcessFamily.vacuum_casting: {
        "mold_cost_per_cm3_bbox": 4.0,      # silicone volume ≈ bounding box + margin
        "mold_base_cost": 2500.0,           # master prep + pour + cure labor baked in
        "mold_lifespan_casts": 20,
        "resin_cost_per_g": 3.0,            # casting PU
        "resin_density_g_cm3": 1.15,
        "labor_per_cast": 250.0,            # degas, pour, demold, trim — manual process
        "machine_cost_per_hour": 60.0,       # chamber occupancy
        "cast_cycle_hours": 1.0,            # pour-to-demold per cycle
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


def _vat_model(family: ProcessFamily, geometry: dict, quantity: int, material: dict, p: dict) -> dict:
    """SLA and DLP share vat-photopolymerization structure; they differ in the
    per-layer time law (laser traces area; projector cures the whole layer)."""
    volume_mm3 = float(geometry.get("volumeMm3") or 0.0)
    height_mm = _bbox_height_mm(geometry)
    layers = max(1, int(height_mm / p["layer_height_mm"])) if height_mm else 1

    density = float(material.get("density") or p["resin_density_g_cm3"])
    rate = float(material.get("ratePerGram") or p["resin_cost_per_g"])

    part_g = _mm3_to_g(volume_mm3, density)
    support_g = part_g * p["support_volume_fraction"]

    if family == ProcessFamily.dlp:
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
        "post_processing_cost": p["post_process_labor"] / max(quantity, 1),
        "mass_grams": part_g + support_g,
        "print_time_hours": hours,
    }


def _powder_bed_model(family: ProcessFamily, geometry: dict, quantity: int, material: dict, p: dict) -> dict:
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
        "post_processing_cost": p["post_process_labor"] / max(quantity, 1),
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
        "post_processing_cost": p["post_process_labor"] / max(quantity, 1),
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
        "post_processing_cost": p["labor_per_cast"] + mold_per_unit,  # mold amortization rides post-processing
        "mass_grams": part_g,
        "print_time_hours": p["cast_cycle_hours"],
    }


def _compute_sla(geometry: dict, quantity: int, material: dict, params: SLAParams) -> dict:
    return _vat_model(ProcessFamily.sla, geometry, quantity, material, params.model_dump())


def _compute_dlp(geometry: dict, quantity: int, material: dict, params: DLPParams) -> dict:
    return _vat_model(ProcessFamily.dlp, geometry, quantity, material, params.model_dump())


def _compute_sls(geometry: dict, quantity: int, material: dict, params: PowderBedParams) -> dict:
    return _powder_bed_model(ProcessFamily.sls, geometry, quantity, material, params.model_dump())


def _compute_mjf(geometry: dict, quantity: int, material: dict, params: PowderBedParams) -> dict:
    return _powder_bed_model(ProcessFamily.mjf, geometry, quantity, material, params.model_dump())


def _compute_polyjet(geometry: dict, quantity: int, material: dict, params: PolyJetParams) -> dict:
    return _polyjet_model(geometry, quantity, material, params.model_dump())


def _compute_vacuum_casting(geometry: dict, quantity: int, material: dict, params: VacuumCastingParams) -> dict:
    return _vacuum_casting_model(geometry, quantity, material, params.model_dump())


@dataclass(frozen=True)
class ProcessModelEntry:
    params_model: Type[BaseModel]
    compute: Callable[[dict, int, dict, BaseModel], dict]


# Single dispatch table replacing the old if/elif chain — adding a family here
# (plus its Pydantic model, cost function, and an entry in PROCESS_PARAMS/
# schema.prisma's ProcessFamily enum) is the actual extension point.
PROCESS_MODEL_REGISTRY: dict[ProcessFamily, ProcessModelEntry] = {
    ProcessFamily.sla: ProcessModelEntry(SLAParams, _compute_sla),
    ProcessFamily.dlp: ProcessModelEntry(DLPParams, _compute_dlp),
    ProcessFamily.sls: ProcessModelEntry(PowderBedParams, _compute_sls),
    ProcessFamily.mjf: ProcessModelEntry(PowderBedParams, _compute_mjf),
    ProcessFamily.polyjet: ProcessModelEntry(PolyJetParams, _compute_polyjet),
    ProcessFamily.vacuum_casting: ProcessModelEntry(VacuumCastingParams, _compute_vacuum_casting),
}


def compute_process_costs(
    family: ProcessFamily,
    geometry: dict,
    quantity: int,
    material: dict,
    params_override: dict | None = None,
) -> dict | None:
    """Dispatch to the family's cost model via PROCESS_MODEL_REGISTRY. Returns
    None for 'fdm' (priced from real slicer output in pricing_engine.py) and
    for any family with no registry entry.

    params_override: DB-configured ProcessParameter rows for this family,
    merged over the code defaults — finance tunes these from the admin
    portal without a deploy. Now validated through the family's Pydantic
    model, so a misspelled/missing key raises pydantic.ValidationError
    instead of a silent KeyError deep inside a cost function or a wrong
    number computed from a stray extra key.
    """
    quantity = max(int(quantity or 1), 1)
    material = material or {}
    entry = PROCESS_MODEL_REGISTRY.get(family)
    if entry is None:
        return None
    merged = {**PROCESS_PARAMS[family], **(params_override or {})}
    params = entry.params_model(**merged)
    return entry.compute(geometry, quantity, material, params)
