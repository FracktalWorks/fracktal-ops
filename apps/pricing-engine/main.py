"""
Pricing Engine — FastAPI Service
=================================
Exposes a POST /calculate endpoint that accepts geometry + slicer +
config data (as returned by the slicer-service /analyze endpoint) and
returns a detailed price breakdown.

The actual calculation is delegated to price.py which is invoked as a
subprocess for isolation — the FastAPI layer handles validation, HTTP
concerns, and subprocess orchestration.

Runs on port 8003 by default.
"""

import json
import subprocess
import sys
import os
from pathlib import Path
from typing import Optional

from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, Field


# ── Pydantic Models ────────────────────────────────────────────────────────

class GeometryInput(BaseModel):
    """Geometry analysis output from slicer-service /analyze."""
    volumeMm3: float
    surfaceAreaMm2: float
    boundingBox: list[float]
    triangleCount: int
    isManifold: bool


class SlicerInput(BaseModel):
    """Slicer output from slicer-service /analyze."""
    printTimeSeconds: float
    filamentGrams: float
    filamentMeters: float
    layers: int
    supportVolumeMm3: float
    infillVolumeMm3: float
    shellVolumeMm3: float


class JobConfig(BaseModel):
    """Job configuration chosen by the customer / internal user."""
    materialId: str = Field(default="PLA", description="Material ID (PLA, ABS, PETG, TPU, Nylon, Resin)")
    infillPercent: int = Field(default=20, ge=0, le=100, description="Infill percentage (0-100)")
    precisionId: str = Field(default="standard", description="Precision level (draft, standard, high)")
    quantity: int = Field(default=1, ge=1, le=1000, description="Number of copies")


class PriceRequest(BaseModel):
    """Full pricing request — mirrors the /analyze response + config."""
    geometry: GeometryInput
    slicer: SlicerInput
    config: JobConfig


class PriceBreakdown(BaseModel):
    materialCost: float
    machineTimeCost: float
    supportCost: float
    laborCost: float
    overheadCost: float


class PriceResponse(BaseModel):
    unitPrice: float
    totalPrice: float
    breakdown: PriceBreakdown
    margin: float
    marginPercent: float
    calculatedPrice: float
    minimumApplied: bool


# ── App setup ──────────────────────────────────────────────────────────────

app = FastAPI(
    title="Fracktal Pricing Engine",
    description="Calculates 3D printing prices from geometry + slicer analysis data.",
    version="0.1.0",
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# Resolve the path to price.py relative to this file
PRICE_SCRIPT = str(Path(__file__).resolve().parent / "price.py")


# ── Endpoints ──────────────────────────────────────────────────────────────

@app.get("/health")
def health_check():
    return {"status": "ok", "service": "pricing-engine"}


@app.post("/calculate", response_model=PriceResponse)
async def calculate_price(request: PriceRequest):
    """
    Calculate the price for a 3D-printed part.

    Accepts the geometry + slicer output from the slicer-service /analyze
    endpoint, plus a job configuration object (material, infill, precision,
    quantity).

    The calculation is performed by invoking `price.py` as a subprocess
    for process isolation.
    """
    payload = request.model_dump()

    try:
        result = subprocess.run(
            [sys.executable, PRICE_SCRIPT],
            input=json.dumps(payload),
            capture_output=True,
            text=True,
            timeout=10,
        )
    except subprocess.TimeoutExpired:
        raise HTTPException(
            status_code=504,
            detail="Pricing calculation timed out.",
        )
    except FileNotFoundError:
        raise HTTPException(
            status_code=500,
            detail=f"price.py not found at {PRICE_SCRIPT}",
        )

    if result.returncode != 0:
        error_detail = result.stderr.strip() or "Unknown error in pricing subprocess."
        raise HTTPException(status_code=500, detail=error_detail)

    try:
        price_data = json.loads(result.stdout)
    except json.JSONDecodeError:
        raise HTTPException(
            status_code=500,
            detail=f"Invalid JSON from pricing subprocess: {result.stdout[:200]}",
        )

    if "error" in price_data:
        raise HTTPException(status_code=422, detail=price_data["error"])

    return PriceResponse(**price_data)


# ── Dev server ─────────────────────────────────────────────────────────────

if __name__ == "__main__":
    import uvicorn
    uvicorn.run(
        "main:app",
        host="0.0.0.0",
        port=8003,
        reload=True,
    )
