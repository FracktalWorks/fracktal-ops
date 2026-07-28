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
  POST /support-risk        — Bridge span (O3) + trapped overhang (O4) only
  POST /warping-risk         — Warping/flat-base risk (S3) only
  POST /sharp-corners           — Sharp/unfilleted concave corner check only
  POST /build-volume              — Build-volume-fit check only
  POST /auto-orient           — Auto-orient analysis only
  GET  /health                  — Health check
"""

import hashlib
import os
import tempfile
from typing import Optional

from fastapi import FastAPI, UploadFile, File, Form, HTTPException
from fastapi.middleware.cors import CORSMiddleware

from checks.mesh_integrity import check_mesh_integrity
from checks.wall_thickness import check_thin_walls
from checks.overhang import analyze_overhangs
from checks.cavity import check_cavities
from checks.sharp_corners import check_sharp_corners
from checks.support_risk import check_support_risk
from checks.warping import check_warping_risk
from checks.build_volume import check_build_volume
from checks.orientation import auto_orient
from material_thresholds import resolve_thresholds, resolve_support_thresholds
from models import DFMReport
from scoring import build_report_summary
from rate_limit import RateLimitMiddleware
import analysis_cache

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


async def _save_upload_to_temp(file: UploadFile) -> tuple[str, str]:
    """Returns (temp_path, sha256_hex) -- the hash is computed in the same
    streaming pass as the size-capped write, so callers get a cache key for
    free instead of re-reading the file to hash it separately."""
    if not file.filename.lower().endswith(".stl"):
        raise HTTPException(status_code=400, detail="Only STL files are supported.")
    fd, temp_path = tempfile.mkstemp(suffix=".stl")
    hasher = hashlib.sha256()
    try:
        size = 0
        with os.fdopen(fd, "wb") as f:
            while chunk := await file.read(1024 * 1024):
                size += len(chunk)
                if size > MAX_UPLOAD_BYTES:
                    raise HTTPException(status_code=413, detail="File exceeds the 50MB limit.")
                hasher.update(chunk)
                f.write(chunk)
    except HTTPException:
        raise
    except Exception:
        raise HTTPException(status_code=400, detail="Failed to read uploaded file.")
    return temp_path, hasher.hexdigest()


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
    bridging/trapped-overhang risk, warping risk, sharp corners, optional
    build-volume fit, optional auto-orient, and a composite score."""
    thinWallLimit, overhangThreshold = resolve_thresholds(materialKey, thinWallLimit, overhangThreshold)
    maxBridgeSpan, warpSafeArea = resolve_support_thresholds(materialKey)
    temp_path, cache_key = await _save_upload_to_temp(file)
    try:
        # Same file re-analyzed with only a different materialKey (the common
        # "toggle through materials" flow) skips STL re-parsing and, most
        # importantly, auto-orient's slicer-service network calls -- see
        # analysis_cache.py. Only the threshold-dependent checks below get
        # recomputed fresh every time.
        cached = analysis_cache.get(cache_key)
        if cached is not None:
            mesh = cached.mesh
            mesh_integrity = cached.mesh_integrity
            cavity = cached.cavity
            sharp_corners = cached.sharp_corners
            orient_result = cached.auto_orient
            if autoOrient and orient_result is None:
                orient_result = auto_orient(mesh, overhangThreshold)
                analysis_cache.set_auto_orient(cache_key, orient_result)
        else:
            mesh_integrity, mesh = check_mesh_integrity(temp_path)
            if mesh is None:
                score, checks, recommendations = build_report_summary(
                    mesh_integrity, None, None, None, None, None, None, None, thinWallLimit  # type: ignore[arg-type]
                )
                return DFMReport(
                    score=score, checks=checks, mesh_integrity=mesh_integrity,
                    wall_thickness=_empty_thin_wall(thinWallLimit), overhang=_empty_overhang(overhangThreshold),
                    cavity=_empty_cavity(), support_risk=_empty_support_risk(),
                    warping_risk=_empty_warping_risk(warpSafeArea), sharp_corners=_empty_sharp_corners(),
                    build_volume=None, auto_orient=None, recommendations=recommendations,
                )
            cavity = check_cavities(mesh)
            sharp_corners = check_sharp_corners(mesh)
            orient_result = auto_orient(mesh, overhangThreshold) if autoOrient else None
            analysis_cache.put(cache_key, mesh, mesh_integrity, cavity, sharp_corners, orient_result)

        overhang = analyze_overhangs(mesh, overhangThreshold)
        thin_wall = check_thin_walls(mesh, thinWallLimit, thinWallSamples)
        support_risk = check_support_risk(mesh, overhang_angle_limit_deg=overhangThreshold, max_bridge_span_mm=maxBridgeSpan)
        warping_risk = check_warping_risk(mesh, warp_safe_area_mm2=warpSafeArea)

        build_volume = None
        if bedX and bedY and bedZ:
            build_volume = check_build_volume(mesh, bedX, bedY, bedZ)

        score, checks, recommendations = build_report_summary(
            mesh_integrity, overhang, thin_wall, cavity, support_risk, warping_risk, sharp_corners,
            build_volume, thinWallLimit,
        )
        if orient_result and orient_result.improvement_percent > 10:
            recommendations.append(
                f"💡 A better orientation reduces overhang by {orient_result.improvement_percent:.1f}% "
                f"(rotate X={orient_result.best_orientation.rotation_x_deg}°, "
                f"Y={orient_result.best_orientation.rotation_y_deg}°)."
            )

        return DFMReport(
            score=score, checks=checks, mesh_integrity=mesh_integrity, wall_thickness=thin_wall,
            overhang=overhang, cavity=cavity, support_risk=support_risk, warping_risk=warping_risk,
            sharp_corners=sharp_corners, build_volume=build_volume, auto_orient=orient_result,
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


def _empty_sharp_corners():
    from models import SharpCornerResult
    return SharpCornerResult(has_sharp_corners=False, sharp_corner_percentage=0.0, corner_count=0, corners=[])


def _empty_support_risk():
    from models import SupportRiskResult
    return SupportRiskResult(has_bridge_risk=False, has_trapped_overhang=False, bridges=[], trapped_overhangs=[])


def _empty_warping_risk(warp_safe_area_mm2: float):
    from models import WarpingRiskResult
    return WarpingRiskResult(
        has_warping_risk=False, largest_flat_base_area_mm2=0.0,
        safe_area_threshold_mm2=warp_safe_area_mm2, location=None,
    )


@app.post("/overhang")
async def endpoint_overhang(file: UploadFile = File(...), threshold: float = Form(45.0)):
    temp_path, _ = await _save_upload_to_temp(file)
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
    temp_path, _ = await _save_upload_to_temp(file)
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
    temp_path, _ = await _save_upload_to_temp(file)
    try:
        result, _ = check_mesh_integrity(temp_path)
        return result
    finally:
        if os.path.exists(temp_path):
            os.remove(temp_path)


@app.post("/cavity")
async def endpoint_cavity(file: UploadFile = File(...)):
    temp_path, _ = await _save_upload_to_temp(file)
    try:
        _, mesh = check_mesh_integrity(temp_path)
        if mesh is None:
            raise HTTPException(status_code=400, detail="Invalid or unparseable STL file.")
        return check_cavities(mesh)
    finally:
        if os.path.exists(temp_path):
            os.remove(temp_path)


@app.post("/support-risk")
async def endpoint_support_risk(
    file: UploadFile = File(...),
    overhangThreshold: float = Form(45.0),
    maxBridgeSpan: float = Form(30.0),
):
    temp_path, _ = await _save_upload_to_temp(file)
    try:
        _, mesh = check_mesh_integrity(temp_path)
        if mesh is None:
            raise HTTPException(status_code=400, detail="Invalid or unparseable STL file.")
        return check_support_risk(mesh, overhang_angle_limit_deg=overhangThreshold, max_bridge_span_mm=maxBridgeSpan)
    finally:
        if os.path.exists(temp_path):
            os.remove(temp_path)


@app.post("/warping-risk")
async def endpoint_warping_risk(file: UploadFile = File(...), warpSafeArea: float = Form(5000.0)):
    temp_path, _ = await _save_upload_to_temp(file)
    try:
        _, mesh = check_mesh_integrity(temp_path)
        if mesh is None:
            raise HTTPException(status_code=400, detail="Invalid or unparseable STL file.")
        return check_warping_risk(mesh, warp_safe_area_mm2=warpSafeArea)
    finally:
        if os.path.exists(temp_path):
            os.remove(temp_path)


@app.post("/sharp-corners")
async def endpoint_sharp_corners(file: UploadFile = File(...)):
    temp_path, _ = await _save_upload_to_temp(file)
    try:
        _, mesh = check_mesh_integrity(temp_path)
        if mesh is None:
            raise HTTPException(status_code=400, detail="Invalid or unparseable STL file.")
        return check_sharp_corners(mesh)
    finally:
        if os.path.exists(temp_path):
            os.remove(temp_path)


@app.post("/build-volume")
async def endpoint_build_volume(
    file: UploadFile = File(...), bedX: float = Form(...), bedY: float = Form(...), bedZ: float = Form(...)
):
    temp_path, _ = await _save_upload_to_temp(file)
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
    temp_path, _ = await _save_upload_to_temp(file)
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
