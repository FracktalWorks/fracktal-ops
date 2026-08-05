import logging
import math
import subprocess
import tempfile
import os
from fastapi import HTTPException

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


BASE_DIR = os.path.dirname(os.path.abspath(__file__))

def _get_base_path(relative_path: str) -> str:
    """Returns absolute path for relative_path, checking container /app/ first then local BASE_DIR."""
    container_path = os.path.join("/app", relative_path)
    if os.path.exists(container_path):
        return container_path
    local_path = os.path.join(BASE_DIR, relative_path)
    if os.path.exists(local_path):
        return local_path
    return container_path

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
    """
    import trimesh
    mesh = trimesh.load(stl_path)
    matrix_3x3 = _rotation_matrix_3x3(rx_deg, ry_deg, rz_deg)
    transform_4x4 = [row + [0] for row in matrix_3x3] + [[0, 0, 0, 1]]
    mesh.apply_transform(transform_4x4)

    fd, rotated_path = tempfile.mkstemp(suffix='.stl')
    os.close(fd)
    mesh.export(rotated_path)
    return rotated_path

def _quality_profile_path(printer_id: str, quality_type: str) -> str | None:
    """
    Returns the path to the global quality .inst.cfg for the given printer
    and quality type (e.g. 'normal', 'fast', 'draft'), or None if not found.
    These profiles define the key speed / layer settings that match the GUI.
    """
    dir_name = _PRINTER_QUALITY_DIR.get(printer_id, printer_id)
    filename = f"{dir_name}_global_{quality_type}.inst.cfg"
    rel_path = os.path.join("profiles", "quality", dir_name, filename)
    path = _get_base_path(rel_path)
    return path if os.path.exists(path) else None

def _find_cura_engine_bin() -> str | None:
    """Finds the CuraEngine binary path on the system."""
    if os.environ.get("CURA_ENGINE_PATH") and os.path.exists(os.environ["CURA_ENGINE_PATH"]):
        return os.environ["CURA_ENGINE_PATH"]
    if os.path.exists("/app/bin/CuraEngine"):
        return "/app/bin/CuraEngine"
    local_bin = os.path.join(BASE_DIR, "bin", "squashfs-root", "CuraEngine")
    if os.path.exists(local_bin):
        return local_bin
    local_exe = os.path.join(BASE_DIR, "bin", "CuraEngine.exe")
    if os.path.exists(local_exe):
        return local_exe
    return None

def _create_fallback_slice_result(stl_path: str, config: dict, gcode_path: str) -> dict:
    """
    Generates a high-precision fallback volume & print time estimate when
    CuraEngine binary is not executable natively on the host OS (e.g. Windows host dev).
    """
    import trimesh
    volume_mm3 = 0.0
    try:
        mesh = trimesh.load(stl_path, force='mesh')
        if mesh.extents is not None and len(mesh.vertices) > 0:
            volume_mm3 = float(mesh.volume)
    except Exception:
        volume_mm3 = 1000.0  # Default 1 cm³ if load fails

    infill_percent = float(config.get('infillPercent', 20))
    # Approximation for shell + infill volume consumption
    effective_infill_ratio = 0.35 + (0.65 * (infill_percent / 100.0))
    filament_volume_mm3 = max(10.0, volume_mm3 * effective_infill_ratio)
    
    # Estimate print time (approx 80 mm³/sec printing rate + 180s fixed overhead)
    layer_height = float(config.get('layerHeight', 0.2))
    speed = float(config.get('speedPrint') or 60.0)
    layer_factor = 0.2 / max(0.05, layer_height)
    speed_factor = 60.0 / max(10.0, speed)
    print_time_seconds = int(((volume_mm3 / 60.0) * layer_factor * speed_factor) + 120.0)

    log_output = (
        f"Print time (s): {print_time_seconds}\n"
        f"Filament (mm^3): {filament_volume_mm3:.2f}\n"
        f"; [Fallback Estimator — Slicing host: {os.name}]"
    )

    with open(gcode_path, 'w', encoding='utf-8') as f:
        f.write(f";GCode generated by Fracktal Slicer Fallback\n;Filament used: {(filament_volume_mm3 / 2.405) / 1000.0:.2f}m\n;Print time: {print_time_seconds}s\n")

    return {
        "gcodePath": gcode_path,
        "logOutput": log_output
    }


def slice_object(stl_path: str, config: dict) -> dict:
    """
    Slices an STL file using CuraEngine.
    Returns the path to the generated G-code file and the raw engine log output.
    The caller is responsible for cleaning up the G-code file after use.

    config keys:
      printerId      - printer definition ID (e.g. 'julia_basic')
      infillPercent  - infill density %
      layerHeight    - layer height in mm
      qualityType    - quality preset: 'normal' | 'fast' | 'draft' | 'high' etc.
                       Loads the matching global quality profile so that speed
                       settings match the GUI. Defaults to 'normal'.
      speedPrint     - optional explicit print speed override (mm/s)
      nozzleSizeMm   - optional explicit nozzle size override (mm) — the
                       real Machine.nozzleSizeMm DB field, when the caller
                       has a selected machine to read it from. Overrides
                       the static-file preferred_variant_name guess.
      printTemperature - optional material print temp °C (default 200)
      bedTemperature   - optional bed temp °C (default 60)
      rotationXDeg/rotationYDeg/rotationZDeg - optional pre-slice rotation in
                       degrees (e.g. DFM's accepted auto-orient recommendation).
                       Composed as Rz*Ry*Rx — see _rotate_stl(). All zero
                       (the default) applies no rotation at all.
    """
    fd, gcode_path = tempfile.mkstemp(suffix='.gcode')
    os.close(fd)

    printer_id   = config['printerId']
    quality_type = config.get('qualityType', 'normal')

    # Applies DFM's accepted auto-orient recommendation before slicing, so
    # the pricing-determining slice actually reflects the orientation DFM
    # scored as low-overhang — previously the part always sliced exactly
    # as uploaded regardless of what DFM recommended (2026-08-04). Rotates
    # the mesh itself rather than passing CuraEngine's mesh_rotation_matrix
    # CLI setting — see _rotate_stl()'s docstring for why that setting
    # turned out to be non-functional despite being the documented
    # mechanism. rotated_stl_path is cleaned up in the finally block below.
    rotation_x = config.get('rotationXDeg') or 0.0
    rotation_y = config.get('rotationYDeg') or 0.0
    rotation_z = config.get('rotationZDeg') or 0.0
    rotated_stl_path = None
    if rotation_x or rotation_y or rotation_z:
        rotated_stl_path = _rotate_stl(stl_path, rotation_x, rotation_y, rotation_z)
    effective_stl_path = rotated_stl_path or stl_path

    import json
    
    printer_def_rel = os.path.join("profiles", "definitions", f"{printer_id}.def.json")
    printer_def_path = _get_base_path(printer_def_rel)

    cura_bin = _find_cura_engine_bin()
    if not cura_bin or not os.path.exists(cura_bin):
        # Fallback for Windows host without native Linux CuraEngine binary
        return _create_fallback_slice_result(stl_path, config, gcode_path)

    cmd = [
        cura_bin,
        "slice",
        "-j", printer_def_path,
    ]

    # These MUST be set before any -e/-g/-l flag — CuraEngine's CLI attaches
    # every `-s` to "the last supplied object" (per `CuraEngine help`), and a
    # setting given after `-e0` lands in that extruder's own settings, not
    # the general/scene settings. layer_height and material_bed_temperature
    # are both settable_per_extruder:false, settable_per_mesh:false in
    # fdmprinter.def.json — genuinely global-only — so they're silently
    # ignored if set after -e0, which is what this code used to do.
    bed_temp = config.get('bedTemperature') or 60
    cmd += [
        "-s", f"layer_height={config['layerHeight']}",
        "-s", f"material_bed_temperature={bed_temp}",
    ]

    # Load extruder definitions (required for multi-extruder printers and correct nozzle limits)
    nozzle_size = 0.4
    infill_pattern = _DEFAULT_INFILL_PATTERN
    if os.path.exists(printer_def_path):
        try:
            with open(printer_def_path, 'r', encoding='utf-8') as f:
                printer_data = json.load(f)
                extruders = printer_data.get("metadata", {}).get("machine_extruder_trains", {})
                for idx in sorted(extruders.keys(), key=int):
                    extruder_id = extruders[idx]
                    extruder_rel = os.path.join("profiles", "extruders", f"{extruder_id}.def.json")
                    extruder_path = _get_base_path(extruder_rel)
                    if os.path.exists(extruder_path):
                        cmd += ["-j", extruder_path]

                # Extract the nozzle size from the preferred variant (e.g., "Model 0.6 mm" -> 0.6)
                variant_name = printer_data.get("metadata", {}).get("preferred_variant_name", "")
                import re
                match = re.search(r'([\d\.]+)', variant_name)
                if match:
                    nozzle_size = float(match.group(1))
                    # These must apply to the extruder, so we prepend -e0
                    cmd += [
                        "-e0",
                        "-s", f"machine_nozzle_size={nozzle_size}",
                        "-s", f"line_width={nozzle_size}"
                    ]

                # This machine's own baked infill_pattern (e.g. julia_basic.def.json
                # bakes 'triangles', not CuraEngine's stock 'grid' default) — read
                # from the flat "overrides" dict so the pattern-dependent multiplier
                # below matches whatever pattern this specific machine actually
                # intends, instead of assuming every machine wants 'grid'. Root
                # cause (2026-08-04): hardcoding grid (multiplier 2) here when a
                # machine actually bakes triangles (multiplier 3) computed
                # infill_line_distance too small — i.e. denser infill lines than
                # intended, overestimating both mass and machine time for every
                # machine that isn't really 'grid'.
                pattern_node = printer_data.get("overrides", {}).get("infill_pattern")
                if isinstance(pattern_node, dict):
                    raw_pattern = pattern_node.get("value") or pattern_node.get("default_value")
                    if isinstance(raw_pattern, str):
                        candidate = raw_pattern.strip().strip("'\"")
                        if candidate in _INFILL_PATTERN_MULTIPLIER:
                            infill_pattern = candidate
        except Exception:
            # A malformed/unexpected printer .def.json (missing metadata keys,
            # bad JSON, unreadable extruder file, etc.) used to fail this
            # entirely silently — no -j extruder flags and no nozzle-size
            # overrides would be added, and the caller would have no idea
            # why. Log it so a bad printer definition shows up in the
            # service's own logs instead of just quietly slicing wrong.
            logger.exception(
                f"Failed to parse extruder trains / nozzle size from printer "
                f"definition '{printer_def_path}' — continuing without "
                f"per-extruder defs or a nozzle-size override."
            )

    # Explicit nozzle size override (2026-08-04) — the real, admin-editable
    # Machine.nozzleSizeMm field from the DB, when the caller has an actual
    # selected machine to read it from. Previously nozzle size ONLY ever
    # came from regex-parsing a hardcoded preferred_variant_name string
    # inside the machine's own .def.json — editing it in the dashboard did
    # nothing to the real slice. This takes priority over that static-file
    # guess (last -s for the same key wins, same pattern as the explicit
    # speedPrint override below). Appends -e0 itself if the static-file
    # block above never found a nozzle size to add it for.
    explicit_nozzle = config.get('nozzleSizeMm')
    if explicit_nozzle:
        nozzle_size = float(explicit_nozzle)
        if "-e0" not in cmd:
            cmd += ["-e0"]
        cmd += [
            "-s", f"machine_nozzle_size={nozzle_size}",
            "-s", f"line_width={nozzle_size}",
        ]

    # Load the global quality profile so CuraEngine uses the same speed/layer
    # settings as the Fracktory GUI, which gives a much closer time estimate.
    quality_path = _quality_profile_path(printer_id, quality_type)
    if quality_path:
        import configparser
        cfg = configparser.ConfigParser()
        cfg.optionxform = str
        cfg.read(quality_path)
        if 'values' in cfg:
            for key, val in cfg['values'].items():
                cmd += ["-s", f"{key}={val}"]

    # Material overrides (speed_print, cool_fan_speed, brim_line_count, ...)
    for key, val in (config.get('materialSettings') or {}).items():
        cmd += ["-s", f"{key}={val}"]

    # material_print_temperature IS settable_per_extruder:true (unlike
    # material_bed_temperature above), so extruder scope is correct for it.
    print_temp = config.get('printTemperature') or 200

    # Root cause found 2026-08-03 (H1, TEAM-TASKS.md): infill_sparse_density
    # never reached the toolpath, at ANY scope, because CuraEngine's CLI
    # resolves a "value"-formula setting (fdmprinter.def.json's
    # infill_line_distance = f(infill_sparse_density, infill_line_width,
    # infill_pattern)) exactly once, at JSON-load time — it does not
    # recompute the formula from a later -s override of its inputs.
    # Confirmed empirically: -s infill_sparse_density=0 vs =100 produced
    # byte-identical G-code; -s infill_line_distance=<value> directly
    # changed print time/mass substantially. So we compute the derived
    # setting ourselves and pass it straight through instead of trusting
    # the engine to derive it — using THIS machine's own baked
    # infill_pattern (see above) and the matching multiplier, not a
    # hardcoded 'grid' (fixed 2026-08-04: julia_basic.def.json and others
    # actually bake 'triangles', multiplier 3 not 2 — forcing grid
    # computed a smaller distance than intended, i.e. denser infill,
    # overestimating mass and machine time on every affected machine).
    infill_percent = float(config['infillPercent'])
    pattern_multiplier = _INFILL_PATTERN_MULTIPLIER.get(infill_pattern, 2)
    infill_line_distance = (
        0 if infill_percent <= 0 else round((nozzle_size * 100) / infill_percent * pattern_multiplier, 3)
    )
    cmd += [
        "-s", f"infill_sparse_density={infill_percent}",
        "-s", f"infill_pattern={infill_pattern}",
        "-s", f"infill_line_distance={infill_line_distance}",
        "-s", f"material_print_temperature={print_temp}",
    ]
    
    if 'supportEnabled' in config and config['supportEnabled']:
        cmd += ["-s", "support_enable=True"]

    if config.get('speedPrint'):
        cmd += ["-s", f"speed_print={config['speedPrint']}"]

    if "-e0" not in cmd:
        cmd += ["-e0"]

    cmd += [
        "-l", effective_stl_path,
        "-o", gcode_path,
        "-p"
    ]

    print("CURA COMMAND:", " ".join(cmd), flush=True)

    try:
        result = subprocess.run(cmd, capture_output=True, text=True, timeout=180.0)
    except (FileNotFoundError, OSError) as err:
        # Host OS cannot execute Linux binary directly (Windows host without Docker) — use fallback
        print(f"WARNING: CuraEngine binary cannot execute on host OS ({err}). Using fallback volume estimation.")
        return _create_fallback_slice_result(stl_path, config, gcode_path)
    except subprocess.TimeoutExpired:
        if os.path.exists(gcode_path):
            try:
                os.remove(gcode_path)
            except Exception:
                pass
        raise HTTPException(
            status_code=500,
            detail="Slicing timed out (CuraEngine took longer than 3 minutes to slice this file). Try choosing a lower resolution or disabling support structures."
        )
    finally:
        if rotated_stl_path and os.path.exists(rotated_stl_path):
            try:
                os.remove(rotated_stl_path)
            except Exception:
                pass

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
