import subprocess
import tempfile
import os
from fastapi import HTTPException


def slice_object(stl_path: str, config: dict) -> dict:
    """
    Slices an STL file using CuraEngine.
    Returns the path to the generated G-code file and the raw engine log output.
    The caller is responsible for cleaning up the G-code file after use.
    """
    fd, gcode_path = tempfile.mkstemp(suffix='.gcode')
    os.close(fd)

    cmd = [
        "/app/bin/CuraEngine",
        "slice",
        "-j", f"/app/profiles/definitions/{config['printerId']}.def.json",
        "-s", f"infill_sparse_density={config['infillPercent']}",
        "-s", f"layer_height={config['layerHeight']}",
        "-s", "material_print_temperature=200",
        "-s", "material_bed_temperature=60",
        "-e0",
        "-l", stl_path,
        "-o", gcode_path,
        "-p"
    ]

    result = subprocess.run(cmd, capture_output=True, text=True)

    if result.returncode != 0:
        # Clean up on failure before raising
        if os.path.exists(gcode_path):
            os.remove(gcode_path)
        error_details = result.stderr if result.stderr.strip() else result.stdout
        raise HTTPException(status_code=500, detail=f"CuraEngine error: {error_details}")

    return {
        "gcodePath": gcode_path,
        "logOutput": result.stdout
    }
