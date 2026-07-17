from fastapi import APIRouter, HTTPException, status
from pydantic import BaseModel, Field
from app.api.core.db import db
from app.services.pricing_engine import calculate_price
from app.services.process_models import resolve_process_family
from app.services import config as engine_config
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
    printerId: Optional[str] = Field(default=None, description="Printer ID or name — machine cost comes from its costPerHour")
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


# ── Endpoints ──────────────────────────────────────────────────────────────

@router.post("/calculate", response_model=PriceResponse)
async def calculate_price_endpoint(request: PriceRequest):
    """
    Calculate the price for a 3D-printed part based on geometry and slicer data.
    """
    material_id = request.config.materialId
    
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

    resolved_material = None
    if match:
        resolved_material = {
            "ratePerGram":        match.pricePerGram,
            "density":            match.density or 1.24,
            "label":              match.name,
            "marginPercent":      match.marginPercent,
            "pricePerArea":       match.pricePerArea,
            "startupCostBase":    match.startupCostBase,
            "printerCostPerHour": match.printerCostPerHour,
        }

    # Resolve the printer so machine cost comes from the machine's own
    # economics (Printer.costPerHour per Julia variant), not a material-level
    # constant. Matches by DB id or (case-insensitive) name.
    resolved_printer = None
    printer_id = request.config.printerId
    if printer_id:
        printers = await db.printer.find_many(where={"isAvailable": True})
        printer_match = next(
            (p for p in printers if p.id == printer_id or p.name.lower() == printer_id.lower()),
            None,
        )
        if printer_match:
            resolved_printer = {
                "name":        printer_match.name,
                "costPerHour": printer_match.costPerHour,
            }

    # Resolve the manufacturing process family. Accepts a DB Process id/name
    # (uses its admin-set multiplier) or a raw keyword like "SLA"/"MJF" from
    # the configurator. Unresolvable/absent → FDM (the slicer-backed default).
    resolved_process = None
    process_ref = request.config.processId
    if process_ref:
        processes = await db.process.find_many(where={"isActive": True})
        proc_match = next(
            (p for p in processes if p.id == process_ref or p.name.lower() == process_ref.lower()),
            None,
        )
        if proc_match:
            family = resolve_process_family(proc_match.name) or resolve_process_family(proc_match.description)
            resolved_process = {"family": family or "fdm", "multiplier": proc_match.multiplier}
        else:
            family = resolve_process_family(process_ref)
            if family:
                resolved_process = {"family": family, "multiplier": 1.0}

    payload = request.model_dump()
    if resolved_material:
        payload["resolvedMaterial"] = resolved_material
    if resolved_printer:
        payload["resolvedPrinter"] = resolved_printer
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
