"""
DFM Service — FastAPI Application
====================================
Design for Manufacturing analysis endpoints for 3D printing.

Provides 5 endpoints:
  POST /analyze       — Full DFM analysis (all 4 checks)
  POST /overhang      — Overhang detection only
  POST /auto-orient   — Auto-orient analysis
  POST /thin-walls    — Thin wall check only
  POST /manifold      — Manifold check only
  GET  /health        — Health check
"""

import logging
import os
import tempfile

import trimesh
from fastapi import FastAPI, UploadFile, File, Form, HTTPException
from fastapi.middleware.cors import CORSMiddleware

from models import (
    OverhangResult,
    AutoOrientResult,
    ThinWallResult,
    ManifoldResult,
    DFMAnalysisResponse,
)
from dfm_logic import (
    analyze_overhangs,
    auto_orient,
    check_thin_walls,
    check_manifold,
    run_full_analysis,
    ensure_nonempty_mesh,
)

app = FastAPI(
    title="Fracktal DFM Service",
    description=(
        "Design for Manufacturing (DFM) analysis for 3D printing. "
        "Solves 4 core problems: overhang detection, auto-orient, "
        "thin wall check, and manifold validation."
    ),
    version="2.0.0",
)

logger = logging.getLogger("uvicorn")

# CORS Setup
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

SLICER_SERVICE_URL = os.getenv("SLICER_SERVICE_URL", "http://localhost:8002")


# ── Helpers ─────────────────────────────────────────────────────────────────

async def _save_upload_to_temp(file: UploadFile) -> str:
    """Save an uploaded file to a temp path. Caller must clean up."""
    if not file.filename.lower().endswith(".stl"):
        raise HTTPException(status_code=400, detail="Only STL files are supported.")
    fd, temp_path = tempfile.mkstemp(suffix=".stl")
    try:
        content = await file.read()
        with os.fdopen(fd, "wb") as f:
            f.write(content)
    except Exception:
        os.close(fd)
        raise
    return temp_path


def _load_mesh(stl_path: str) -> trimesh.Trimesh:
    """Load a mesh from an STL file path."""
    try:
        mesh = trimesh.load(stl_path, force="mesh")
    except Exception as e:
        raise HTTPException(status_code=400, detail=f"Failed to parse STL file: {e}")
    try:
        ensure_nonempty_mesh(mesh)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    return mesh


# ── Endpoints ───────────────────────────────────────────────────────────────

@app.get("/health")
def health_check():
    """Health check endpoint."""
    return {"status": "ok", "service": "dfm-service", "version": "2.0.0"}


@app.post("/analyze", response_model=DFMAnalysisResponse)
async def analyze_full(
    file: UploadFile = File(..., description="STL file to analyze"),
    overhangThreshold: float = Form(45.0, description="Overhang angle threshold in degrees"),
    thinWallLimit: float = Form(0.4, description="Minimum wall thickness limit in mm"),
    thinWallSamples: int = Form(1000, description="Number of surface samples for thin wall check"),
    autoOrient: bool = Form(False, description="Whether to run auto-orient analysis"),
    useSlicerForOrient: bool = Form(False, description="Score top orientation candidates with real slices (slow: 1-5 min). Off = geometry-only scoring (seconds), which uses largest-face + stability heuristics."),
    printerId: str = Form("julia_basic", description="Printer ID for slicer (auto-orient only)"),
    layerHeight: float = Form(0.2, description="Layer height in mm (auto-orient only)"),
    infillPercent: int = Form(20, description="Infill percentage (auto-orient only)"),
):
    """
    Full DFM analysis — runs all 4 checks on the uploaded STL file.

    Returns overhang detection, thin wall analysis, manifold check, and
    optionally auto-orient results with an overall printability score.

    Auto-orient defaults to geometry-only scoring so this endpoint stays
    fast enough for upload-time UX; pass useSlicerForOrient=true for the
    slicer-verified ranking (internal/batch use).
    """
    temp_path = await _save_upload_to_temp(file)
    try:
        slicer_config = {
            "printerId": printerId,
            "layerHeight": layerHeight,
            "infillPercent": infillPercent,
            "qualityType": "normal",
            "supportEnabled": True,
        }

        result = await run_full_analysis(
            stl_path=temp_path,
            overhang_threshold_deg=overhangThreshold,
            thin_wall_limit_mm=thinWallLimit,
            thin_wall_samples=thinWallSamples,
            run_auto_orient=autoOrient,
            slicer_service_url=SLICER_SERVICE_URL if (autoOrient and useSlicerForOrient) else None,
            slicer_config=slicer_config,
        )

        return DFMAnalysisResponse(**result)
    except HTTPException:
        raise
    except ValueError as e:
        # Bad input geometry (e.g. empty/corrupted mesh) — not a service bug.
        raise HTTPException(status_code=400, detail=str(e))
    except Exception as e:
        logger.exception(f"DFM analysis failed unexpectedly for {file.filename}")
        raise HTTPException(status_code=500, detail=f"DFM analysis failed: {e}")
    finally:
        if os.path.exists(temp_path):
            os.remove(temp_path)


@app.post("/overhang", response_model=OverhangResult)
async def analyze_overhang(
    file: UploadFile = File(..., description="STL file to analyze"),
    threshold: float = Form(45.0, description="Overhang angle threshold in degrees"),
):
    """
    Overhang detection — find the percentage of overhanging surface area.

    Analyzes each face of the mesh and classifies it as overhanging if the
    face normal angle from vertical exceeds the threshold. Returns the
    percentage of total surface area that is overhanging.
    """
    temp_path = await _save_upload_to_temp(file)
    try:
        mesh = _load_mesh(temp_path)
        return analyze_overhangs(mesh, threshold)
    finally:
        if os.path.exists(temp_path):
            os.remove(temp_path)


@app.post("/auto-orient", response_model=AutoOrientResult)
async def analyze_auto_orient(
    file: UploadFile = File(..., description="STL file to analyze"),
    threshold: float = Form(45.0, description="Overhang angle threshold in degrees"),
    useSlicer: bool = Form(False, description="Whether to use slicer for print time estimates"),
    printerId: str = Form("julia_basic", description="Printer ID for slicer"),
    layerHeight: float = Form(0.2, description="Layer height in mm"),
    infillPercent: int = Form(20, description="Infill percentage"),
):
    """
    Auto-orient — find the best print orientation to minimize overhangs.

    Tests multiple candidate rotations of the model and ranks them by
    overhang percentage (and optionally print time from the slicer service).
    Returns the best orientation and all evaluated candidates.
    """
    temp_path = await _save_upload_to_temp(file)
    try:
        slicer_url = SLICER_SERVICE_URL if useSlicer else None
        slicer_config = {
            "printerId": printerId,
            "layerHeight": layerHeight,
            "infillPercent": infillPercent,
            "qualityType": "normal",
            "supportEnabled": True,
        }

        return await auto_orient(
            stl_path=temp_path,
            threshold_angle_deg=threshold,
            slicer_service_url=slicer_url,
            slicer_config=slicer_config,
        )
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    finally:
        if os.path.exists(temp_path):
            os.remove(temp_path)


@app.post("/thin-walls", response_model=ThinWallResult)
async def analyze_thin_walls(
    file: UploadFile = File(..., description="STL file to analyze"),
    limit: float = Form(0.4, description="Minimum wall thickness in mm"),
    samples: int = Form(1000, description="Number of surface samples"),
):
    """
    Thin wall check — ensure no features are thinner than the limit.

    Samples points on the mesh surface and casts rays inward to measure
    wall thickness at each point. Flags regions below the minimum limit.
    """
    temp_path = await _save_upload_to_temp(file)
    try:
        mesh = _load_mesh(temp_path)
        return check_thin_walls(mesh, limit, samples)
    finally:
        if os.path.exists(temp_path):
            os.remove(temp_path)


@app.post("/manifold", response_model=ManifoldResult)
async def analyze_manifold(
    file: UploadFile = File(..., description="STL file to analyze"),
):
    """
    Manifold check — validate mesh integrity for 3D printing.

    Checks if the STL is watertight, has consistent face normals, no
    degenerate triangles, and encloses a valid volume. Returns a list
    of detected issues with recommendations.
    """
    temp_path = await _save_upload_to_temp(file)
    try:
        mesh = _load_mesh(temp_path)
        return check_manifold(mesh)
    finally:
        if os.path.exists(temp_path):
            os.remove(temp_path)


if __name__ == "__main__":
    import uvicorn
    uvicorn.run(
        "main:app",
        host="0.0.0.0",
        port=8005,
        reload=True,
    )
