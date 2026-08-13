import logging
import math
import subprocess
import tempfile
import os
from typing import Any
from fastapi import HTTPException

from cura_command import SlicerJobConfig, build_cura_command

logger = logging.getLogger("uvicorn")

# Mirrors fdmprinter.def.json's own infill_line_distance formula:
#   (infill_line_width * 100) / infill_sparse_density * PATTERN_MULTIPLIER
# Values per Cura's own definition (search infill_line_distance's "value").
_INFILL_PATTERN_MULTIPLIER = {
    "grid": 2,
    "triangles": 3,
    "trihexagon": 3,
    "cubic": 3,
    "cubicsubdiv": 3,
    "tetrahedral": 2,
    "quarter_cubic": 2,
    "cross": 1,
    "cross_3d": 1,
    "lightning": 1.6,
}
_DEFAULT_INFILL_PATTERN = "grid"

# Maps printer ID to the global quality profile directory name.
# CuraEngine inherits from a parent definition; the quality profiles
# are stored under the parent's name in /app/profiles/quality/.
_PRINTER_QUALITY_DIR = {
    "julia_basic":        "julia_extended",
    "julia_extended":     "julia_extended",
    "julia_intermediate": "julia_extended",
    "julia_advanced":     "julia_extended",
    "julia_plus":         "julia_extended",
    "julia_pro_single":   "julia_extended",
    "julia_pro_dual":     "julia_pro_dual",
    "snowflake":          "julia_extended",
    # Interim: these machines have definitions but no dedicated quality dir yet,
    # so they borrow julia_extended speeds. Print-time accuracy for them improves
    # only when real per-variant quality profiles are authored (see CLAUDE.md backlog).
    "twin_dragon_600":    "julia_extended",
    "volterra_dual":      "julia_pro_dual",
}


def _rotation_matrix_3x3(rx_deg: float, ry_deg: float, rz_deg: float) -> list[list[float]]:
    """
    Composes a 3x3 rotation matrix as Rz * Ry * Rx (rotate about X first,
    then Y, then Z) — MUST match apps/dfm/checks/orientation.py's
    _rotation_matrix() composition order exactly. That module's own
    HOW_IT_WORKS.md §3.9 documents this explicitly: a different order
    (e.g. Rx*Ry*Rz) produces a genuinely different final pose for the same
    (rx, ry, rz) triple whenever more than one axis is non-zero, so DFM's
    scored "best orientation" would silently NOT be what actually gets
    sliced if this drifted from that convention.
    """
    rx, ry, rz = math.radians(rx_deg), math.radians(ry_deg), math.radians(rz_deg)

    cx, sx = math.cos(rx), math.sin(rx)
    cy, sy = math.cos(ry), math.sin(ry)
    cz, sz = math.cos(rz), math.sin(rz)

    # Rx
    rx_m = [[1.0, 0.0, 0.0], [0.0, cx, -sx], [0.0, sx, cx]]
    # Ry
    ry_m = [[cy, 0.0, sy], [0.0, 1.0, 0.0], [-sy, 0.0, cy]]
    # Rz
    rz_m = [[cz, -sz, 0.0], [sz, cz, 0.0], [0.0, 0.0, 1.0]]

    def matmul(a, b):
        return [
            [sum(a[i][k] * b[k][j] for k in range(3)) for j in range(3)]
            for i in range(3)
        ]

    # Rz . Ry . Rx
    return matmul(matmul(rz_m, ry_m), rx_m)


def _rotate_stl(stl_path: str, rx_deg: float, ry_deg: float, rz_deg: float) -> str:
    """
    Physically rotates the mesh's vertices and writes a new temp STL file,
    returning its path. The caller is responsible for cleaning it up.

    Root cause (2026-08-04): CuraEngine's own `mesh_rotation_matrix` CLI
    setting (fdmprinter.def.json's "command_line_settings" category,
    explicitly documented as "only used if CuraEngine isn't called from
    the Cura frontend") turned out to be non-functional in this vendored
    engine build (5.5.0) — confirmed empirically: passing
    `-s mesh_rotation_matrix="[[...]]"` scoped to the loaded mesh produced
    byte-identical G-code to no rotation at all, at every scope tried,
    despite the setting having no "value" formula (i.e. not the H1-style
    frozen-formula issue) and being correctly attached to the mesh object
    per the engine's own -v debug dump. The desktop Cura app evidently
    applies mesh transforms to the mesh data itself before ever handing it
    to the engine, rather than relying on the engine to apply a transform
    setting — so that's what this does too. Verified working: rotating a
    20mm test cube 45° about X changed print time 2559s -> 3247s and
    filament 2373mm^3 -> 2801mm^3 (previously identical either way).
    Re-grounds to the bed after rotating (2026-08-13): the rotation above is
    applied about the mesh's original coordinate origin, not its footprint,
    so an arbitrary (rx, ry, rz) routinely leaves the mesh sitting partly or
    entirely at Z<0 — invisible to CuraEngine, which only slices geometry
    above the bed plane. Confirmed live: DFM's own recommended orientation
    for a real customer file (a 10x34x36mm part, applied rotation
    [0, 90, 0]) put the whole mesh at Z in [-10, 0] post-rotation. CuraEngine
    (both our vendored 5.5.0 build and Fracktory's real 5.9.2) slices this
    "successfully" — exit code 0 — but produces genuinely empty G-code: 0
    print time, 0 filament, 0 layers. Nothing downstream treats that as a
    failure (pricing.py only checks the HTTP status, not whether the
    numbers are non-zero), so the customer sees a real "Measured (Slice)"
    badge and gets charged the minimum-price floor for a slice that never
    actually happened. Translating the mesh so its lowest point sits at
    Z=0 (the same convention every un-rotated upload already satisfies)
    fixes it — verified: the same file/rotation went from 0s/0mm^3 to a
    real 3738s/8278mm^3 slice once re-grounded.
    """
    import trimesh
    mesh = trimesh.load(stl_path)
    matrix_3x3 = _rotation_matrix_3x3(rx_deg, ry_deg, rz_deg)
    transform_4x4 = [row + [0] for row in matrix_3x3] + [[0, 0, 0, 1]]
    mesh.apply_transform(transform_4x4)
    mesh.apply_translation([0, 0, -mesh.bounds[0][2]])

    fd, rotated_path = tempfile.mkstemp(suffix='.stl')
    os.close(fd)
    mesh.export(rotated_path)
    return rotated_path


def _quality_profile_path(printer_id: str, quality_type: str) -> str | None:
    """Return the path to the global quality .inst.cfg for this printer+quality,
    or None if no matching file exists."""
    quality_dir = _PRINTER_QUALITY_DIR.get(printer_id)
    if not quality_dir:
        return None
    path = f"/app/resources/quality/{quality_dir}/{quality_type}.inst.cfg"
    return path if os.path.exists(path) else None


def slice_object(stl_path: str, config: dict[str, Any]) -> dict[str, Any]:
    """
    Slices an STL file using CuraEngine via deterministic CLI command generation.
    Returns the path to the generated G-code file and the raw engine log output.
    The caller is responsible for cleaning up the G-code file after use.
    """
    fd, gcode_path = tempfile.mkstemp(suffix=".gcode")
    os.close(fd)

    printer_id = config.get('printerId', 'julia_200')
    quality_type = config.get('qualityType', 'normal')
    material_key = config.get('materialKey', 'fracktal_pla_175')
    layer_height = config.get('layerHeight')
    infill_percent = float(config.get('infillPercent', 20.0))
    support_enabled = bool(config.get('supportEnabled', False))
    speed_print = config.get('speedPrint')
    nozzle_size_mm = config.get('nozzleSizeMm')
    bed_temperature = config.get('bedTemperature')
    print_temperature = config.get('printTemperature')
    material_settings = config.get('materialSettings') or {}

    # Applies DFM's accepted auto-orient recommendation before slicing, so
    # the pricing-determining slice actually reflects the orientation DFM
    # scored as low-overhang — previously the part always sliced exactly
    # as uploaded regardless of what DFM recommended (2026-08-04). Rotates
    # the mesh itself rather than passing CuraEngine's mesh_rotation_matrix
    # CLI setting — see _rotate_stl()'s docstring for why that setting
    # turned out to be non-functional despite being the documented
    # mechanism. rotated_stl_path is cleaned up in the finally block below.
    rotation_x = float(config.get('rotationXDeg') or config.get('rotationX') or 0.0)
    rotation_y = float(config.get('rotationYDeg') or config.get('rotationY') or 0.0)
    rotation_z = float(config.get('rotationZDeg') or config.get('rotationZ') or 0.0)
    rotated_stl_path = None
    if rotation_x or rotation_y or rotation_z:
        rotated_stl_path = _rotate_stl(stl_path, rotation_x, rotation_y, rotation_z)
    effective_stl_path = rotated_stl_path or stl_path

    try:
        job_config = SlicerJobConfig(
            stl_path=effective_stl_path,
            gcode_path=gcode_path,
            printer_id=printer_id,
            material_key=material_key,
            quality_tier=quality_type,
            layer_height_mm=layer_height,
            nozzle_size_mm=nozzle_size_mm,
            infill_percent=infill_percent,
            support_enabled=support_enabled,
            speed_print=speed_print,
            bed_temperature=bed_temperature,
            print_temperature=print_temperature,
            material_overrides=material_settings,
        )

        generated = build_cura_command(job_config)
        logger.info(f"CURA COMMAND: {generated.command_line}")

        result = subprocess.run(generated.args, capture_output=True, text=True)

        if result.returncode != 0:
            if os.path.exists(gcode_path):
                os.remove(gcode_path)
            error_details = (result.stderr or result.stdout or f"Process exited with code {result.returncode}").strip()
            raise HTTPException(
                status_code=500,
                detail=f"CuraEngine error: {error_details}\nCommand: {generated.command_line}"
            )

        return {
            "gcodePath": gcode_path,
            "logOutput": result.stdout,
            "command": generated.command_line,
        }
    finally:
        # Clean up rotated STL temp file
        if rotated_stl_path and os.path.exists(rotated_stl_path):
            try:
                os.remove(rotated_stl_path)
            except Exception:
                pass
        # Clean up flattened definition temp files
        if 'generated' in dir():
            for tmp in generated.temp_files:
                try:
                    os.unlink(tmp)
                except OSError:
                    pass
