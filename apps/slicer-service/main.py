import logging
import os
import tempfile
from fastapi import FastAPI, UploadFile, File, Form, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from models import GeometryOutput, AnalyzeResponse
from slicer import slice_object
from geometry import analyze_geometry, parse_print_statistics
from materials import load_material
from profiles import resolve_printer_profile

from material_quality import resolve_fracktal_material

app = FastAPI()

logger = logging.getLogger("uvicorn")

# No size cap existed here at all previously — an unbounded stream could
# fill disk with a temp file of arbitrary size. Matches apps/dfm/main.py's
# and apps/backend/upload.py's/dfm.py's cap, all of which match Supabase's
# real bucket file_size_limit (50MB, decimal) — see upload.py's comment.
MAX_UPLOAD_BYTES = 50 * 1000 * 1000  # 50MB

# CORS_ALLOWED_ORIGINS (comma-separated) makes this configurable for a real
# deployment, mirroring apps/backend/main.py's pattern — unset defaults to
# "*" so local dev (and today's internal-network-only deployments) keep
# working exactly as before.
_cors_env = os.getenv("CORS_ALLOWED_ORIGINS", "")
_cors_origins = [o.strip() for o in _cors_env.split(",") if o.strip()] or ["*"]

app.add_middleware(
    CORSMiddleware,
    allow_origins=_cors_origins,
    allow_methods=["*"],
    allow_headers=["*"],
)

@app.get("/health")
def health_check():
    return {"status": "ok"}

@app.post("/analyze", response_model=AnalyzeResponse)
async def analyze_file(
    file: UploadFile = File(...),
    printerId: str = Form("Julia"),
    infillPercent: int = Form(20),
    layerHeight: float = Form(0.2),
    qualityType: str = Form("normal"),   # e.g. 'normal', 'high', 'ultra', 'low'
    supportEnabled: bool = Form(False),  # whether to enable support structures
    materialKey: str = Form(None),       # e.g. 'pla', 'abs', 'cf-nylon' — resolves density/diameter/temps from profiles/materials
    materialDensity: float = Form(None), # g/cm³ — explicit override for materials outside the library
    nozzleSizeMm: float = Form(None),    # mm — real Machine.nozzleSizeMm override; None keeps the static-file guess
    rotationXDeg: float = Form(0.0),     # degrees — mesh is physically rotated before slicing
    rotationYDeg: float = Form(0.0),     # e.g. from DFM's auto-orient best_orientation
    rotationZDeg: float = Form(0.0),     # composition order MUST match apps/dfm's Rz*Ry*Rx convention — see slicer.py's _rotate_stl()
):
    if not file.filename.lower().endswith(".stl"):
        raise HTTPException(status_code=400, detail="Only STL files are supported")

    # Validate and resolve printer profile according to Task 1 whitelist and defaults.
    # Both resolvers raise ValueError/FileNotFoundError on a bad/unknown id — caught
    # here explicitly since this runs before the main try/except below, which only
    # covers slicing itself; left uncaught this was a raw 500 instead of a clean 400.
    try:
        resolved_profile = resolve_printer_profile(printerId)

        # Validate and resolve Fracktal material physical profile (density, temperatures)
        raw_mat_key = materialKey or "fracktal_pla_175"
        fracktal_mat = resolve_fracktal_material(raw_mat_key)
    except (ValueError, FileNotFoundError) as e:
        raise HTTPException(status_code=400, detail=str(e))

    # Load per-material setting overrides (speed, cooling, etc.) from XML if available
    legacy_mat = load_material(fracktal_mat.slug)
    mat_extra_settings = legacy_mat.extra_settings if legacy_mat else {}

    effective_nozzle = nozzleSizeMm if (nozzleSizeMm and nozzleSizeMm > 0) else None
    effective_density = materialDensity if (materialDensity and materialDensity > 0) else fracktal_mat.density_g_cm3

    fd, temp_path = tempfile.mkstemp(suffix=".stl")
    try:
        size = 0
        with os.fdopen(fd, 'wb') as f:
            while chunk := await file.read(1024 * 1024):
                size += len(chunk)
                if size > MAX_UPLOAD_BYTES:
                    raise HTTPException(status_code=413, detail="File exceeds the 50MB limit.")
                f.write(chunk)

        geometry_data = analyze_geometry(temp_path)

        config = {
            "printerId": resolved_profile.definition_filename.replace(".def.json", ""),
            "printerProfile": resolved_profile,
            "materialKey": fracktal_mat.canonical_key,
            "infillPercent": infillPercent,
            "layerHeight": layerHeight,
            "qualityType": qualityType,
            "supportEnabled": supportEnabled,
            "printTemperature": fracktal_mat.default_print_temperature,
            "bedTemperature": fracktal_mat.default_bed_temperature,
            "materialSettings": mat_extra_settings,
            "nozzleSizeMm": effective_nozzle,
            "rotationXDeg": rotationXDeg,
            "rotationYDeg": rotationYDeg,
            "rotationZDeg": rotationZDeg,
        }

        # Slice the object (returns gcode path + raw logs)
        slice_result = slice_object(temp_path, config)
        gcode_path = slice_result["gcodePath"]

        try:
            # Parse print statistics from logs and generated G-code using auto-resolved material density
            slicer_data = parse_print_statistics(
                slice_result["logOutput"],
                gcode_path,
                material_density_g_cm3=effective_density,
                filament_diameter_mm=1.75,
            )
        finally:
            # Clean up the temporary G-code file
            if os.path.exists(gcode_path):
                os.remove(gcode_path)
        
        return AnalyzeResponse(
            geometry=geometry_data,
            slicer=slicer_data
        )
    except HTTPException:
        raise
    except ValueError as e:
        # Bad input geometry (e.g. empty/corrupted mesh) — not a service bug.
        raise HTTPException(status_code=400, detail=str(e))
    except Exception as e:
        logger.exception(f"Slicer analysis failed unexpectedly for {file.filename}")
        raise HTTPException(status_code=500, detail=str(e))
    finally:
        if os.path.exists(temp_path):
            try:
                os.remove(temp_path)
            except Exception:
                pass

if __name__ == "__main__":
    import uvicorn
    uvicorn.run(
        "main:app",
        host="0.0.0.0",
        port=8002,
        reload=True
    )
