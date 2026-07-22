"""
DFM Engine — FastAPI Application
====================================
Standalone printability analysis service — serves both the public /dfm-check
tool and, via apps/backend's proxy routes, the live quoting flow's DFM checks
(the one-time consolidation is documented in docs plan "DFM Checker — standalone
public product + quote-system integration", Phase 2). Previously ran alongside
a separate, now-retired "apps/dfm" service during a shadow-mode evaluation
period; this service (formerly apps/dfm-v2) is what apps/dfm was consolidated
into, not the other way around.

Endpoints:
  POST /analyze       — Full DFM report (all checks + composite score)
  POST /overhang       — Overhang detection only
  POST /thin-walls      — Thin wall check only
  POST /manifold         — Mesh integrity check only
  POST /cavity            — Trapped-volume check only
  POST /build-volume        — Build-volume-fit check only
  POST /auto-orient           — Auto-orient analysis only
  GET  /health                  — Health check
"""

import os
import tempfile
from typing import Optional

from fastapi import FastAPI, UploadFile, File, Form, HTTPException
from fastapi.middleware.cors import CORSMiddleware

from checks.mesh_integrity import check_mesh_integrity
from checks.wall_thickness import check_thin_walls
from checks.overhang import analyze_overhangs
from checks.cavity import check_cavities
from checks.build_volume import check_build_volume
from checks.orientation import auto_orient
from material_thresholds import resolve_thresholds
from models import DFMReport
from scoring import build_report_summary
from rate_limit import RateLimitMiddleware

app = FastAPI(
    title="Fracktal DFM Checker",
    description="Standalone public Design-for-Manufacturing printability analysis for FDM 3D printing.",
    version="1.0.0",
)

# Public, unauthenticated, anonymous-upload endpoints — rate limit before CORS
# so an over-limit caller gets a fast 429 without doing any real work.
app.add_middleware(RateLimitMiddleware)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# Public, unauthenticated upload endpoint — cap file size so an anonymous
# caller can't push arbitrarily large files at this service.
MAX_UPLOAD_BYTES = 50 * 1024 * 1024  # 50MB


async def _save_upload_to_temp(file: UploadFile) -> str:
    if not file.filename.lower().endswith(".stl"):
        raise HTTPException(status_code=400, detail="Only STL files are supported.")
    fd, temp_path = tempfile.mkstemp(suffix=".stl")
    try:
        size = 0
        with os.fdopen(fd, "wb") as f:
            while chunk := await file.read(1024 * 1024):
                size += len(chunk)
                if size > MAX_UPLOAD_BYTES:
                    raise HTTPException(status_code=413, detail="File exceeds the 50MB limit.")
                f.write(chunk)
    except HTTPException:
        raise
    except Exception:
        raise HTTPException(status_code=400, detail="Failed to read uploaded file.")
    return temp_path


@app.get("/health")
def health_check():
    return {"status": "ok", "service": "dfm-checker", "version": "1.0.0"}


@app.post("/analyze", response_model=DFMReport)
async def analyze_full(
    file: UploadFile = File(..., description="STL file to analyze"),
    overhangThreshold: Optional[float] = Form(None, description="Explicit override — takes precedence over materialKey"),
    thinWallLimit: Optional[float] = Form(None, description="Explicit override — takes precedence over materialKey"),
    thinWallSamples: int = Form(1000),
    bedX: float = Form(None, description="Optional — bed X dimension in mm, enables the build-volume check"),
    bedY: float = Form(None),
    bedZ: float = Form(None),
    autoOrient: bool = Form(False),
    materialKey: Optional[str] = Form(None, description="e.g. 'pla', 'tpu', 'cf-nylon' — resolves material-specific thin-wall/overhang thresholds when explicit values aren't given"),
):
    """Full DFM report — mesh integrity, overhang, wall thickness, cavity,
    optional build-volume fit, optional auto-orient, and a composite score."""
    thinWallLimit, overhangThreshold = resolve_thresholds(materialKey, thinWallLimit, overhangThreshold)
    temp_path = await _save_upload_to_temp(file)
    try:
        mesh_integrity, mesh = check_mesh_integrity(temp_path)
        if mesh is None:
            score, checks, recommendations = build_report_summary(
                mesh_integrity, None, None, None, None, thinWallLimit  # type: ignore[arg-type]
            )
            return DFMReport(
                score=score, checks=checks, mesh_integrity=mesh_integrity,
                wall_thickness=_empty_thin_wall(thinWallLimit), overhang=_empty_overhang(overhangThreshold),
                cavity=_empty_cavity(), build_volume=None, auto_orient=None, recommendations=recommendations,
            )

        overhang = analyze_overhangs(mesh, overhangThreshold)
        thin_wall = check_thin_walls(mesh, thinWallLimit, thinWallSamples)
        cavity = check_cavities(mesh)

        build_volume = None
        if bedX and bedY and bedZ:
            build_volume = check_build_volume(mesh, bedX, bedY, bedZ)

        orient_result = auto_orient(mesh, overhangThreshold) if autoOrient else None

        score, checks, recommendations = build_report_summary(
            mesh_integrity, overhang, thin_wall, cavity, build_volume, thinWallLimit
        )
        if orient_result and orient_result.improvement_percent > 10:
            recommendations.append(
                f"💡 A better orientation reduces overhang by {orient_result.improvement_percent:.1f}% "
                f"(rotate X={orient_result.best_orientation.rotation_x_deg}°, "
                f"Y={orient_result.best_orientation.rotation_y_deg}°)."
            )

        return DFMReport(
            score=score, checks=checks, mesh_integrity=mesh_integrity, wall_thickness=thin_wall,
            overhang=overhang, cavity=cavity, build_volume=build_volume, auto_orient=orient_result,
            recommendations=recommendations,
        )
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"DFM analysis failed: {e}")
    finally:
        if os.path.exists(temp_path):
            os.remove(temp_path)


def _empty_overhang(threshold: float):
    from models import OverhangResult
    return OverhangResult(
        overhang_percentage=0.0, total_surface_area_mm2=0.0, overhang_surface_area_mm2=0.0,
        threshold_angle_deg=threshold, total_face_count=0, overhang_face_count=0,
        overhang_face_centroids=[],
    )


def _empty_thin_wall(limit: float):
    from models import ThinWallResult
    return ThinWallResult(
        has_thin_walls=False, min_wall_thickness_mm=0.0, thin_wall_percentage=0.0,
        limit_mm=limit, sample_count=0, thin_sample_count=0, thin_regions=[],
    )


def _empty_cavity():
    from models import CavityResult
    return CavityResult(
        has_trapped_cavity=False, cavity_count=0, total_trapped_volume_mm3=0.0,
        cavities=[], narrow_openings=[],
    )


@app.post("/overhang")
async def endpoint_overhang(file: UploadFile = File(...), threshold: float = Form(45.0)):
    temp_path = await _save_upload_to_temp(file)
    try:
        _, mesh = check_mesh_integrity(temp_path)
        if mesh is None:
            raise HTTPException(status_code=400, detail="Invalid or unparseable STL file.")
        return analyze_overhangs(mesh, threshold)
    finally:
        if os.path.exists(temp_path):
            os.remove(temp_path)


@app.post("/thin-walls")
async def endpoint_thin_walls(file: UploadFile = File(...), limit: float = Form(0.4), samples: int = Form(1000)):
    temp_path = await _save_upload_to_temp(file)
    try:
        _, mesh = check_mesh_integrity(temp_path)
        if mesh is None:
            raise HTTPException(status_code=400, detail="Invalid or unparseable STL file.")
        return check_thin_walls(mesh, limit, samples)
    finally:
        if os.path.exists(temp_path):
            os.remove(temp_path)


@app.post("/manifold")
async def endpoint_manifold(file: UploadFile = File(...)):
    temp_path = await _save_upload_to_temp(file)
    try:
        result, _ = check_mesh_integrity(temp_path)
        return result
    finally:
        if os.path.exists(temp_path):
            os.remove(temp_path)


@app.post("/cavity")
async def endpoint_cavity(file: UploadFile = File(...)):
    temp_path = await _save_upload_to_temp(file)
    try:
        _, mesh = check_mesh_integrity(temp_path)
        if mesh is None:
            raise HTTPException(status_code=400, detail="Invalid or unparseable STL file.")
        return check_cavities(mesh)
    finally:
        if os.path.exists(temp_path):
            os.remove(temp_path)


@app.post("/build-volume")
async def endpoint_build_volume(
    file: UploadFile = File(...), bedX: float = Form(...), bedY: float = Form(...), bedZ: float = Form(...)
):
    temp_path = await _save_upload_to_temp(file)
    try:
        _, mesh = check_mesh_integrity(temp_path)
        if mesh is None:
            raise HTTPException(status_code=400, detail="Invalid or unparseable STL file.")
        return check_build_volume(mesh, bedX, bedY, bedZ)
    finally:
        if os.path.exists(temp_path):
            os.remove(temp_path)


@app.post("/auto-orient")
async def endpoint_auto_orient(file: UploadFile = File(...), threshold: float = Form(45.0)):
    temp_path = await _save_upload_to_temp(file)
    try:
        _, mesh = check_mesh_integrity(temp_path)
        if mesh is None:
            raise HTTPException(status_code=400, detail="Invalid or unparseable STL file.")
        return auto_orient(mesh, threshold)
    finally:
        if os.path.exists(temp_path):
            os.remove(temp_path)


if __name__ == "__main__":
    import uvicorn
    uvicorn.run("main:app", host="0.0.0.0", port=8006, reload=True)
