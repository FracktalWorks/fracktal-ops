import logging
import os
import tempfile
from fastapi import FastAPI, UploadFile, File, Form, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from models import GeometryOutput, AnalyzeResponse
from slicer import slice_object
from geometry import analyze_geometry, parse_print_statistics
from materials import load_material

app = FastAPI()

logger = logging.getLogger("uvicorn")

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],  # Adjust in production
    allow_methods=["*"],
    allow_headers=["*"],
)

@app.get("/health")
def health_check():
    return {"status": "ok"}

import trimesh
import math

@app.post("/analyze", response_model=AnalyzeResponse)
async def analyze_file(
    file: UploadFile = File(...),
    printerId: str = Form("julia_basic"),
    infillPercent: int = Form(20),
    layerHeight: float = Form(0.2),
    qualityType: str = Form("normal"),   # e.g. 'normal', 'fast', 'draft', 'high'
    speedPrint: float = Form(None),      # mm/s — overrides quality profile speed
    supportEnabled: bool = Form(False),  # whether to enable support structures
    materialKey: str = Form(None),       # e.g. 'pla', 'abs', 'cf-nylon' — resolves density/diameter/temps from profiles/materials
    materialDensity: float = Form(None), # g/cm³ — explicit override for materials outside the library
    rotationX: float = Form(0.0),        # degrees
    rotationY: float = Form(0.0),        # degrees
    rotationZ: float = Form(0.0),        # degrees
):
    if not file.filename.lower().endswith(".stl"):
        raise HTTPException(status_code=400, detail="Only STL files are supported")

    fd, temp_path = tempfile.mkstemp(suffix=".stl")
    try:
        with os.fdopen(fd, 'wb') as f:
            while chunk := await file.read(1024 * 1024):
                f.write(chunk)

        # Apply rotation if any axis is non-zero
        if rotationX != 0.0 or rotationY != 0.0 or rotationZ != 0.0:
            mesh = trimesh.load(temp_path, force='mesh')
            # Convert degrees to radians
            rx = math.radians(rotationX)
            ry = math.radians(rotationY)
            rz = math.radians(rotationZ)
            matrix = trimesh.transformations.euler_matrix(rx, ry, rz, 'sxyz')
            mesh.apply_transform(matrix)
            mesh.export(temp_path)

        geometry_data = analyze_geometry(temp_path)

        # Resolve the material's physical profile (density, diameter, temps).
        # Falls back to PLA defaults when no key given — same as legacy behavior.
        material = load_material(materialKey)
        density = materialDensity if materialDensity else material.density_g_cm3

        config = {
            "printerId": printerId,
            "infillPercent": infillPercent,
            "layerHeight": layerHeight,
            "qualityType": qualityType,
            "speedPrint": speedPrint,
            "supportEnabled": supportEnabled,
            "printTemperature": material.print_temperature_c,
            "bedTemperature": material.bed_temperature_c,
            "materialSettings": material.extra_settings,
        }

        # Slice the object (returns gcode path + raw logs)
        slice_result = slice_object(temp_path, config)
        gcode_path = slice_result["gcodePath"]

        try:
            # Parse print statistics from logs and generated G-code
            slicer_data = parse_print_statistics(
                slice_result["logOutput"],
                gcode_path,
                material_density_g_cm3=density,
                filament_diameter_mm=material.diameter_mm,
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
