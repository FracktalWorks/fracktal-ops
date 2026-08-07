from fastapi import APIRouter, HTTPException, status
from pydantic import BaseModel, Field
from app.api.core.db import db
from app.services.pricing_engine import calculate_price
from app.services import config as engine_config
from app.services import machine_selection
from prisma.enums import ProcessFamily
from typing import Optional

router = APIRouter()

# ── Pydantic Models ────────────────────────────────────────────────────────

class GeometryInput(BaseModel):
    # ge=0 on every physical quantity below: without it a negative volume/area
    # (a malformed upload, a buggy caller) flows straight into arithmetic and
    # silently produces a negative material_cost / discounted price instead of
    # a 400 — see process_models.py's per-part cost models, which trust these
    # values as-is.
    volumeMm3: float = Field(ge=0)
    surfaceAreaMm2: float = Field(ge=0)
    boundingBox: list[float]
    triangleCount: int = Field(ge=0)
    isManifold: bool


class SlicerInput(BaseModel):
    printTimeSeconds: float = Field(ge=0)
    filamentGrams: float = Field(ge=0)
    filamentMeters: float = Field(ge=0)
    # Density-independent extruded volume from the slicer — preferred mass basis.
    # Optional so older cached slicer results keep working (falls back to filamentGrams).
    filamentVolumeMm3: Optional[float] = Field(default=None, ge=0)
    layers: int = Field(ge=0)
    supportVolumeMm3: float = Field(ge=0)
    infillVolumeMm3: float = Field(ge=0)
    shellVolumeMm3: float = Field(ge=0)
    # Per-TYPE time breakdown derived from G-code distance/modal-feedrate —
    # see geometry.py::parse_print_statistics in apps/slicer-service.
    # Optional/additive plumbing for a future pricing refinement; not yet
    # consumed by calculate_price()'s cost formula.
    wallTimeS: Optional[float] = Field(default=None, ge=0)
    infillTimeS: Optional[float] = Field(default=None, ge=0)
    supportTimeS: Optional[float] = Field(default=None, ge=0)
    skirtTimeS: Optional[float] = Field(default=None, ge=0)


class JobConfig(BaseModel):
    materialId: str = Field(default="PLA", description="Material ID or Name")
    infillPercent: int = Field(default=20, ge=0, le=100, description="Infill percentage (0-100)")
    precisionId: str = Field(default="standard", description="Precision level (draft, standard, high)")
    quantity: int = Field(default=1, ge=1, le=1000, description="Number of copies")
    machineId: Optional[str] = Field(default=None, description="Machine ID or name — machine cost comes from its costPerHour")
    processId: Optional[str] = Field(default=None, description="Process ID, name, or keyword (FDM/SLA/DLP/SLS/MJF/PolyJet/Vacuum Casting). Defaults to FDM.")


class PriceRequest(BaseModel):
    geometry: GeometryInput
    slicer: SlicerInput
    config: JobConfig


class BreakDown(BaseModel):
    material_cost:    float
    machineTime_price: float
    support_cost:     float
    post_processing_cost: float


class PriceResponse(BaseModel):
    total_price:    float
    unit_price:     float
    shipping_price: float
    break_down:     BreakDown
    margin_price:   float
    marginPercent:  float
    calculatedPrice: float
    minimumApplied:  bool
    # Additive, optional — real per-process cost detail (e.g. vacuum casting's
    # mold amortization, SLS's powder refresh) that the generic break_down
    # buckets above collapse away. None for FDM; every existing consumer of
    # break_down.* is unaffected since that shape is untouched.
    processBreakdown: Optional[dict] = None


# ── Endpoints ──────────────────────────────────────────────────────────────

@router.post("/calculate", response_model=PriceResponse)
async def calculate_price_endpoint(request: PriceRequest):
    """
    Calculate the price for a 3D-printed part based on geometry and slicer data.
    """
    material_id = request.config.materialId

    # Resolve the manufacturing process family FIRST — Material/Machine
    # compatibility below is validated against it. Reads Process.family
    # directly (an admin-set enum) instead of keyword-matching name/
    # description text, which used to silently default unrecognized
    # processes to FDM pricing with no error anywhere. A processId that
    # doesn't match any Process row is now a hard 400, not a guess.
    resolved_process = None
    effective_family: ProcessFamily = ProcessFamily.fdm
    process_ref = request.config.processId
    if process_ref:
        processes = await db.process.find_many(where={"isActive": True})
        proc_match = next(
            (p for p in processes if p.id == process_ref or p.name.lower() == process_ref.lower()),
            None,
        )
        if proc_match is None:
            raise HTTPException(
                status.HTTP_400_BAD_REQUEST,
                f"Unknown process '{process_ref}' — no active Process row matches this id or name.",
            )
        effective_family = proc_match.family
        resolved_process = {"id": proc_match.id, "family": proc_match.family, "multiplier": proc_match.multiplier}
    else:
        # No processId supplied (the customer flow has no process picker —
        # every real caller today defaults here). Previously this left
        # resolved_process as None, meaning Process.multiplier was silently
        # NEVER applied to a real customer quote — admins editing "Base
        # Multiplier" saw no effect, since nothing populated it here.
        # Resolve the default active Process for the assumed family (fdm)
        # instead, same as an explicit selection would. Oldest-first is an
        # arbitrary but stable tiebreak for today's real case (exactly one
        # Process per family) — a real picker is backlog #21 (auto process/
        # machine selection), not solved here.
        default_proc = await db.process.find_first(
            where={"isActive": True, "family": effective_family},
            order={"createdAt": "asc"},
        )
        if default_proc is not None:
            resolved_process = {"id": default_proc.id, "family": default_proc.family, "multiplier": default_proc.multiplier}

    # Try to find the material by exact name or ID
    # Since find_first doesn't support case-insensitive easily across all Prisma DBs,
    # we fetch all active materials and do the match in Python, matching the old logic.
    materials = await db.material.find_many(where={"isActive": True})

    match = next(
        (m for m in materials if m.name.lower() == material_id.lower() or m.id == material_id),
        None,
    )
    # An unmatched materialId used to silently fall back to materials[0] —
    # whatever the DB happened to return first — so a stale/typo'd/deleted
    # material id quoted using a COMPLETELY DIFFERENT material's rate/density/
    # margin with no error anywhere. printerId/processId below already 400 on
    # no match; materialId is now consistent with that instead of being the
    # one silent-substitution path into the price.
    if match is None and materials:
        raise HTTPException(
            status.HTTP_400_BAD_REQUEST,
            f"Unknown material '{material_id}' — no active Material row matches this id or name.",
        )

    if match and match.family != effective_family:
        raise HTTPException(
            status.HTTP_400_BAD_REQUEST,
            f"Material '{match.name}' is a {match.family} material, not compatible with the {effective_family} process.",
        )

    resolved_material = None
    if match:
        resolved_material = {
            "ratePerGram":        match.pricePerGram,
            "density":            match.density or 1.24,
            "label":              match.name,
            "marginPercent":      match.marginPercent,
            "pricePerArea":       match.pricePerArea,
            "startupCostBase":    match.startupCostBase,
            "machineCostPerHour": match.machineCostPerHour,
        }

    # Resolve the machine so machine cost comes from the machine's own
    # economics (Machine.costPerHour per Julia variant), not a material-level
    # constant. Matches by DB id or (case-insensitive) name.
    resolved_machine = None
    machine_id = request.config.machineId
    if machine_id:
        machines = await db.machine.find_many(where={"isAvailable": True})
        machine_match = next(
            (m for m in machines if m.id == machine_id or m.name.lower() == machine_id.lower()),
            None,
        )
        if machine_match is None:
            raise HTTPException(status.HTTP_400_BAD_REQUEST, f"Unknown machine '{machine_id}'.")
        if machine_match.family != effective_family:
            raise HTTPException(
                status.HTTP_400_BAD_REQUEST,
                f"Machine '{machine_match.name}' is a {machine_match.family} machine, not compatible with the {effective_family} process.",
            )
        resolved_machine = {
            "name":        machine_match.name,
            "costPerHour": machine_match.costPerHour,
        }
    else:
        # No machineId supplied — the real customer flow's actual state
        # today, since it has no machine picker at all. Previously this
        # left resolved_machine as None, meaning every such quote silently
        # fell back to the flat EngineSetting.default_printer_cost_per_hour
        # rate regardless of the part's size or the material's real print
        # temperature. Auto-select the cheapest available machine whose
        # build volume actually fits the part and whose temperature
        # capability covers the material, when known. Additive only —
        # doesn't touch the real slice-time printerId (see
        # machine_selection.py's own docstring for why that's still
        # blocked). "Nothing fits" is not an error here — resolved_machine
        # just stays None and pricing falls back exactly as it does today.
        auto_selected = await machine_selection.select_machine(
            db,
            bounding_box=request.geometry.boundingBox,
            process_family=effective_family,
            material_print_temp_c=match.printTemperatureC if match else None,
        )
        if auto_selected:
            resolved_machine = auto_selected

    # Resolve precision against the real DB PrecisionOption record (by UUID,
    # label, or keyword) instead of pricing_engine.py's own hardcoded
    # PRECISION_FACTORS fallback — an admin editing a precision's multiplier
    # in Admin previously had zero effect on the actual quote.
    resolved_precision = None
    precision_ref = request.config.precisionId
    if precision_ref:
        precisions = await db.precisionoption.find_many(where={"isActive": True})
        prec_match = next(
            (p for p in precisions if p.id == precision_ref or p.label.lower() == precision_ref.lower() or precision_ref.lower() in p.label.lower()),
            None,
        )
        if prec_match:
            resolved_precision = {
                "id": prec_match.id,
                "label": prec_match.label,
                "multiplier": prec_match.multiplier,
                "layerHeightMm": prec_match.layerHeightMm,
            }

    payload = request.model_dump()
    if resolved_material:
        payload["resolvedMaterial"] = resolved_material
    if resolved_machine:
        payload["resolvedMachine"] = resolved_machine
    if resolved_process:
        payload["resolvedProcess"] = resolved_process
    if resolved_precision:
        payload["resolvedPrecision"] = resolved_precision
    # DB-configured engine settings + process params (cached; falls back to
    # the engine's code defaults if config is empty/unavailable).
    payload["resolvedConfig"] = await engine_config.get_config()

    try:
        price_data = calculate_price(payload)
        return PriceResponse(**price_data)
    except Exception as e:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Failed to calculate price: {str(e)}",
        )
