import subprocess
import tempfile
import os
from fastapi import HTTPException
from printer_registry import get_printer_definition_path

# Maps printer ID to the global quality profile directory name.
# CuraEngine inherits from a parent definition; the quality profiles
# are stored under the parent's name in /app/profiles/quality/.
_PRINTER_QUALITY_DIR = {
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
    path = f"/app/resources/quality/{dir_name}/{filename}"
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
    
    printer_def_path = get_printer_definition_path(printer_id)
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
    nozzle_size = None
    print_temp = config.get('printTemperature') or 200

    extruder_settings = []
    
    # Load extruder definitions (required for multi-extruder printers and correct nozzle limits)
    # printer_def_path is guaranteed to exist by the registry — no existence check needed.
    try:
        from printer_registry import resolve_inheritance_chain, DEFINITIONS_DIR
        chain = resolve_inheritance_chain(printer_id)
        extruders = {}
        for ancestor in chain:
            ancestor_path = os.path.join(DEFINITIONS_DIR, f"{ancestor}.def.json")
            with open(ancestor_path, 'r', encoding='utf-8') as af:
                ancestor_data = json.load(af)
                trains = ancestor_data.get("metadata", {}).get("machine_extruder_trains", {})
                if trains:
                    extruders = trains
                    break
        with open(printer_def_path, 'r', encoding='utf-8') as f:
            printer_data = json.load(f)
            for idx in sorted(extruders.keys(), key=int):
                extruder_id = extruders[idx]
                extruder_path = f"/app/resources/extruders/{extruder_id}.def.json"
                if os.path.exists(extruder_path):
                    cmd += ["-j", extruder_path]
                    # --- BYPASS PLAN (Extruder) ---
                    with open(extruder_path, 'r', encoding='utf-8') as ef:
                        e_data = json.load(ef)
                        for k, v in e_data.get("overrides", {}).items():
                            if isinstance(v, dict) and "value" not in v:
                                extruder_settings.append(f"{k}={v.get('default_value', 0)}")
            
            # Extract the nozzle size from the preferred variant (e.g., "Model 0.6 mm" -> 0.6)
            variant_name = printer_data.get("metadata", {}).get("preferred_variant_name", "")
            import re
            match = re.search(r'([\d\.]+)', variant_name)
            if match:
                nozzle_size = float(match.group(1))
    except Exception:
        pass

    # ─── Build the global settings block (must come BEFORE -l / -g / -e flags) ──
    # The GUI's JSON resources use "default_value" instead of "value" for overrides.
    # CuraEngine CLI crashes with "no value given" when "value" is missing.
    # We parse the definitions and inject all missing values as command-line arguments to satisfy the engine instantly!

    global_settings = [
        ("-s", f"layer_height={config['layerHeight']}"),
        ("-s", f"material_bed_temperature={bed_temp}"),
    ]

    try:
        with open(printer_def_path, 'r', encoding='utf-8') as f:
            p_data = json.load(f)
            for k, v in p_data.get("overrides", {}).items():
                if isinstance(v, dict) and "value" not in v:
                    global_settings.append(("-s", f"{k}={v.get('default_value', 0)}"))
    except Exception:
        pass

    # CuraEngine's CLI scopes every -s to the "current object" at the time it
    # global or extruder stacks. That means fdmprinter.def.json is used for
    # global resolution, and since overrides use "value" (which the C++ engine
    # ignores at load time), the engine crashes with "no value given" for any
    # setting that is only defined via "value" in the override chain.
    #
    # Correct order: -j defs → -s globals → -g → -s extruder0 → -e0 → -l stl

    global_settings = [
        ("-s", f"layer_height={config['layerHeight']}"),
        ("-s", f"material_bed_temperature={bed_temp}"),
    ]

    # Load the global quality profile settings
    quality_path = _quality_profile_path(printer_id, quality_type)
    if quality_path:
        import configparser
        cfg = configparser.ConfigParser()
        cfg.optionxform = str
        cfg.read(quality_path)
        if 'values' in cfg:
            for key, val in cfg['values'].items():
                global_settings.append(("-s", f"{key}={val}"))

    # Material overrides
    for key, val in (config.get('materialSettings') or {}).items():
        global_settings.append(("-s", f"{key}={val}"))

    # Infill and temperature (extruder-scoped, but safe to put in global too)
    global_settings.append(("-s", f"infill_sparse_density={config['infillPercent']}"))
    global_settings.append(("-s", f"material_print_temperature={print_temp}"))

    if 'supportEnabled' in config and config['supportEnabled']:
        global_settings.append(("-s", "support_enable=True"))

    # Apply all global settings BEFORE the -g scope switch
    for flag, val in global_settings:
        cmd += [flag, val]

    # Switch to global scope then extruder scope, THEN attach the STL
    cmd += ["-g"]

    # Extruder 0 settings (nozzle size etc.)
    if nozzle_size:
        extruder_settings += [
            f"machine_nozzle_size={nozzle_size}",
            f"line_width={nozzle_size}",
        ]
    if extruder_settings:
        cmd += ["-e0"]
        for s in extruder_settings:
            cmd += ["-s", s]
    elif "-e0" not in cmd:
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
