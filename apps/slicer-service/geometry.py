import re
import math
import trimesh
from pathlib import Path


def analyze_geometry(stl_path: str) -> dict:
    """
    Analyzes an STL mesh and returns geometric properties.
    """
    mesh = trimesh.load(stl_path, force='mesh')

    # trimesh.load() can succeed but return a mesh with zero vertices (a
    # corrupted/empty STL export) — mesh.extents is then None, and
    # mesh.extents.tolist() below would crash with a raw
    # 'NoneType' object has no attribute 'tolist'.
    if mesh.extents is None or len(mesh.vertices) == 0:
        raise ValueError(
            "The STL file has no valid geometry (empty or corrupted mesh) — "
            "re-export the STL and try again."
        )

    try:
        volume = float(mesh.volume)
    except Exception:
        volume = 0.0

    return {
        "volumeMm3": volume,
        "surfaceAreaMm2": float(mesh.area),
        "boundingBox": mesh.extents.tolist(),
        "triangleCount": len(mesh.faces),
        "isManifold": bool(mesh.is_watertight) #
    }


def parse_print_statistics(
    log_output: str,
    gcode_path: str,
    material_density_g_cm3: float = 1.24,
    filament_diameter_mm: float = 1.75,
) -> dict:
    """
    Parses CuraEngine log output and the generated G-code file to extract
    print statistics such as time, filament usage, layers, and extrusion
    breakdowns by type (support, infill, shell).

    Mass calculation:
      CuraEngine reports total extruded filament volume in mm³ (stdout log).
      massGrams = filament_volume_mm³ × material density (g/mm³)
      This is the definitive mass of material consumed to print the object.
      A G-code header fallback is used if stdout does not contain the volume.

    Args:
      material_density_g_cm3: density of the actual material being quoted
        (PLA 1.24, ABS 1.04, CF-Nylon 1.14, ...). Defaults to PLA for
        backward compatibility with callers that don't pass a material.
      filament_diameter_mm: filament stock diameter — drives both the
        volume↔length conversion and the per-type extrusion volumes.
    """
    # --- Parse from CuraEngine stdout logs ---
    print_time_seconds = 0
    filament_volume_mm3 = 0.0

    time_match = re.search(r'Print time \(s\):\s*(\d+)', log_output)
    if time_match:
        print_time_seconds = int(time_match.group(1))

    filament_match = re.search(r'Filament \(mm\^3\):\s*([\d\.]+)', log_output)
    if filament_match:
        filament_volume_mm3 = float(filament_match.group(1))

    # --- Material physics (parameterized, not assumed) ---
    density_g_per_mm3 = material_density_g_cm3 / 1000.0   # g/cm³ → g/mm³
    filament_radius_mm = filament_diameter_mm / 2.0
    cross_section_area = math.pi * (filament_radius_mm ** 2)

    # --- Filament length ---
    if cross_section_area > 0:
        filament_meters = (filament_volume_mm3 / cross_section_area) / 1000.0
    else:
        filament_meters = 0.0

    # --- Mass of material: primary source is CuraEngine stdout volume ---
    #     Fallback: parse the G-code header  ";Filament used: X.XXm"
    #     so we always return a reliable value.
    if filament_volume_mm3 == 0.0:
        gcode_filament_match = None
        if Path(gcode_path).exists():
            with open(gcode_path, 'r', encoding='utf-8') as _f:
                for _line in _f:
                    _line = _line.strip()
                    if not _line.startswith(';'):
                        break  # Stop at first non-comment (header is at the top)
                    m = re.search(r';Filament used:\s*([\d\.]+)m', _line)
                    if m:
                        gcode_filament_match = float(m.group(1))
                        break
        if gcode_filament_match is not None:
            # Convert meters → mm³ using filament cross-section
            filament_volume_mm3 = (gcode_filament_match * 1000.0) * cross_section_area

    # massGrams = volume of extruded filament (mm³) × material density (g/mm³)
    mass_grams = filament_volume_mm3 * density_g_per_mm3
    filament_grams = mass_grams  # kept for backward compatibility

    # --- Parse G-code for layer count and extrusion breakdown ---
    layers = 0
    support_extrusion_mm = 0.0
    infill_extrusion_mm = 0.0
    shell_extrusion_mm = 0.0

    current_state = None
    max_e = 0.0

    if Path(gcode_path).exists():
        with open(gcode_path, 'r', encoding='utf-8') as f:
            for line in f:
                if line.startswith(';LAYER:'):
                    layers += 1
                elif line.startswith(';TYPE:'):
                    type_str = line[6:].strip().upper()
                    if "SUPPORT" in type_str:
                        current_state = "SUPPORT"
                    elif "FILL" in type_str:
                        current_state = "INFILL"
                    elif "WALL" in type_str or "SKIN" in type_str:
                        current_state = "SHELL"
                elif line.startswith('G1 '):
                    idx = line.find(' E')
                    if idx != -1:
                        val_start = idx + 2
                        val_end = line.find(' ', val_start)
                        if val_end == -1:
                            val_end = line.find(';', val_start)
                        if val_end == -1:
                            val_end = line.find('\r', val_start)
                        if val_end == -1:
                            val_end = line.find('\n', val_start)
                        val_str = line[val_start:val_end] if val_end != -1 else line[val_start:]
                        try:
                            current_e = float(val_str)
                            if current_e > max_e:
                                delta_e = current_e - max_e
                                max_e = current_e
                                if current_state == "SUPPORT":
                                    support_extrusion_mm += delta_e
                                elif current_state == "INFILL":
                                    infill_extrusion_mm += delta_e
                                elif current_state == "SHELL":
                                    shell_extrusion_mm += delta_e
                        except ValueError:
                            pass
                elif line.startswith('G92 '):
                    idx = line.find(' E')
                    if idx != -1:
                        val_start = idx + 2
                        val_end = line.find(' ', val_start)
                        if val_end == -1:
                            val_end = line.find(';', val_start)
                        if val_end == -1:
                            val_end = line.find('\r', val_start)
                        if val_end == -1:
                            val_end = line.find('\n', val_start)
                        val_str = line[val_start:val_end] if val_end != -1 else line[val_start:]
                        try:
                            max_e = float(val_str)
                        except ValueError:
                            pass

    support_volume_mm3 = support_extrusion_mm * cross_section_area
    infill_volume_mm3 = infill_extrusion_mm * cross_section_area
    shell_volume_mm3 = shell_extrusion_mm * cross_section_area

    return {
        "printTimeSeconds": print_time_seconds,
        "filamentGrams": float(filament_grams),
        "filamentMeters": float(filament_meters),
        "filamentVolumeMm3": float(filament_volume_mm3),  # density-independent — lets the pricing engine re-mass for any material
        "massGrams": float(mass_grams),   # mass of material used to print, in grams
        "layers": int(layers),
        "supportVolumeMm3": float(support_volume_mm3),
        "infillVolumeMm3": float(infill_volume_mm3),
        "shellVolumeMm3": float(shell_volume_mm3)
    }
