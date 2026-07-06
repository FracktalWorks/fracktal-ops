from fastapi import APIRouter, HTTPException, status
from pydantic import BaseModel, Field
from app.api.core.db import db
from app.services.pricing_engine import calculate_price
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
    layers: int
    supportVolumeMm3: float
    infillVolumeMm3: float
    shellVolumeMm3: float


class JobConfig(BaseModel):
    materialId: str = Field(default="PLA", description="Material ID or Name")
    infillPercent: int = Field(default=20, ge=0, le=100, description="Infill percentage (0-100)")
    precisionId: str = Field(default="standard", description="Precision level (draft, standard, high)")
    quantity: int = Field(default=1, ge=1, le=1000, description="Number of copies")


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
            "marginPercent":      getattr(match, 'marginPercent', None),
            "pricePerArea":       getattr(match, 'pricePerArea', None),
            "startupCostBase":    getattr(match, 'startupCostBase', None),
            "printerCostPerHour": getattr(match, 'printerCostPerHour', None),
        }

    payload = request.model_dump()
    if resolved_material:
        payload["resolvedMaterial"] = resolved_material

    try:
        price_data = calculate_price(payload)
        return PriceResponse(**price_data)
    except Exception as e:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Failed to calculate price: {str(e)}",
        )
