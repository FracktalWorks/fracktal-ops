import logging
import subprocess
import tempfile
import os
from fastapi import HTTPException

logger = logging.getLogger("uvicorn")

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


def _quality_profile_path(printer_id: str, quality_type: str) -> str | None:
    """
    Returns the path to the global quality .inst.cfg for the given printer
    and quality type (e.g. 'normal', 'fast', 'draft'), or None if not found.
    These profiles define the key speed / layer settings that match the GUI.
    """
    dir_name = _PRINTER_QUALITY_DIR.get(printer_id, printer_id)
    filename = f"{dir_name}_global_{quality_type}.inst.cfg"
    path = f"/app/profiles/quality/{dir_name}/{filename}"
    return path if os.path.exists(path) else None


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
      printTemperature - optional material print temp °C (default 200)
      bedTemperature   - optional bed temp °C (default 60)
    """
    fd, gcode_path = tempfile.mkstemp(suffix='.gcode')
    os.close(fd)

    printer_id   = config['printerId']
    quality_type = config.get('qualityType', 'normal')

    import json
    
    printer_def_path = f"/app/profiles/definitions/{printer_id}.def.json"
    cmd = [
        "/app/bin/CuraEngine",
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
    # Confirmed live 2026-07-16: identical output across layerHeight
    # 0.1/0.2/0.3 before this fix; correct, large, physically-sensible time
    # differences after moving these two settings here instead.
    bed_temp = config.get('bedTemperature') or 60
    cmd += [
        "-s", f"layer_height={config['layerHeight']}",
        "-s", f"material_bed_temperature={bed_temp}",
    ]

    # Load extruder definitions (required for multi-extruder printers and correct nozzle limits)
    nozzle_size = 0.4
    if os.path.exists(printer_def_path):
        try:
            with open(printer_def_path, 'r', encoding='utf-8') as f:
                printer_data = json.load(f)
                extruders = printer_data.get("metadata", {}).get("machine_extruder_trains", {})
                for idx in sorted(extruders.keys(), key=int):
                    extruder_id = extruders[idx]
                    extruder_path = f"/app/profiles/extruders/{extruder_id}.def.json"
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
    # come from the material's <cura:setting> XML entries — applied AFTER
    # the quality profile so material wins, matching real Cura's precedence
    # (material > quality). E.g. CF-Nylon caps speed_print and disables
    # cooling; PLA runs the fan at 100% with no speed cap. Without this,
    # every material slices at the quality profile's speed regardless of
    # what's actually loaded.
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
    # setting ourselves (same formula CuraEngine uses for the 'grid'
    # pattern, forced explicitly here so the result doesn't depend on
    # whatever pattern a given machine's .def.json happens to bake) and
    # pass it straight through instead of trusting the engine to derive it.
    infill_percent = float(config['infillPercent'])
    infill_line_distance = (
        0 if infill_percent <= 0 else round((nozzle_size * 100) / infill_percent * 2, 3)
    )
    cmd += [
        "-s", f"infill_sparse_density={infill_percent}",
        "-s", "infill_pattern=grid",
        "-s", f"infill_line_distance={infill_line_distance}",
        "-s", f"material_print_temperature={print_temp}",
    ]
    
    if 'supportEnabled' in config and config['supportEnabled']:
        cmd += ["-s", "support_enable=True"]

    # If the caller supplies an explicit speed, forward it so it overrides
    # whatever the quality profile defines.
    if config.get('speedPrint'):
        cmd += ["-s", f"speed_print={config['speedPrint']}"]

    # If -e0 was not added by the nozzle size logic, add it now
    if "-e0" not in cmd:
        cmd += ["-e0"]

    cmd += [
        "-l", stl_path,
        "-o", gcode_path,
        "-p"
    ]
    
    print("CURA COMMAND:", " ".join(cmd), flush=True)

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
