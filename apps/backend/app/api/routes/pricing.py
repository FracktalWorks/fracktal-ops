from fastapi import APIRouter, HTTPException, status
from pydantic import BaseModel, Field
from app.api.core.db import db
from app.services.pricing_engine import calculate_price
from app.services import config as engine_config
from prisma.enums import ProcessFamily
from typing import Optional

router = APIRouter()

# ── Pydantic Models ────────────────────────────────────────────────────────

class GeometryInput(BaseModel):
    volumeMm3: float
    surfaceAreaMm2: float
    boundingBox: list[float]
    triangleCount: int
    isManifold: bool


class SlicerInput(BaseModel):
    printTimeSeconds: float
    filamentGrams: float
    filamentMeters: float
    # Density-independent extruded volume from the slicer — preferred mass basis.
    # Optional so older cached slicer results keep working (falls back to filamentGrams).
    filamentVolumeMm3: Optional[float] = None
    layers: int
    supportVolumeMm3: float
    infillVolumeMm3: float
    shellVolumeMm3: float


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
    labor_cost:       float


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
        resolved_process = {"family": proc_match.family, "multiplier": proc_match.multiplier}

    # Try to find the material by exact name or ID
    # Since find_first doesn't support case-insensitive easily across all Prisma DBs,
    # we fetch all active materials and do the match in Python, matching the old logic.
    materials = await db.material.find_many(where={"isActive": True})

    match = next(
        (m for m in materials if m.name.lower() == material_id.lower() or m.id == material_id),
        None,
    )
    if match is None and materials:
        match = materials[0] # Fallback to first material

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

    payload = request.model_dump()
    if resolved_material:
        payload["resolvedMaterial"] = resolved_material
    if resolved_machine:
        payload["resolvedMachine"] = resolved_machine
    if resolved_process:
        payload["resolvedProcess"] = resolved_process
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
