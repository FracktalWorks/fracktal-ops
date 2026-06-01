import re
import math
import trimesh
from pathlib import Path


def analyze_geometry(stl_path: str) -> dict:
    """
    Analyzes an STL mesh and returns geometric properties.
    """
    mesh = trimesh.load(stl_path, force='mesh')

    try:
        volume = float(mesh.volume)
    except Exception:
        volume = 0.0

    return {
        "volumeMm3": volume,
        "surfaceAreaMm2": float(mesh.area),
        "boundingBox": mesh.extents.tolist(),
        "triangleCount": len(mesh.faces),
        "isManifold": bool(mesh.is_watertight)
    }


def parse_print_statistics(log_output: str, gcode_path: str) -> dict:
    """
    Parses CuraEngine log output and the generated G-code file to extract
    print statistics such as time, filament usage, layers, and extrusion
    breakdowns by type (support, infill, shell).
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

    # --- Calculate filament weight and length ---
    pla_density = 0.00124  # g/mm³
    filament_grams = filament_volume_mm3 * pla_density

    radius = 0.875  # mm (for 1.75mm filament)
    cross_section_area = math.pi * (radius ** 2)

    if cross_section_area > 0:
        filament_meters = (filament_volume_mm3 / cross_section_area) / 1000.0
    else:
        filament_meters = 0.0

    # --- Parse G-code for layer count and extrusion breakdown ---
    layers = 0
    support_extrusion_mm = 0.0
    infill_extrusion_mm = 0.0
    shell_extrusion_mm = 0.0

    current_state = None
    previous_e = 0.0

    if Path(gcode_path).exists():
        with open(gcode_path, 'r', encoding='utf-8') as f:
            for line in f:
                line = line.strip()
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
                    parts = line.split()
                    for part in parts[1:]:
                        if part.startswith('E'):
                            try:
                                current_e = float(part[1:])
                                delta_e = current_e - previous_e
                                if delta_e > 0:
                                    if current_state == "SUPPORT":
                                        support_extrusion_mm += delta_e
                                    elif current_state == "INFILL":
                                        infill_extrusion_mm += delta_e
                                    elif current_state == "SHELL":
                                        shell_extrusion_mm += delta_e
                                previous_e = current_e
                            except ValueError:
                                pass
                            break
                elif line.startswith('G92 '):
                    parts = line.split()
                    for part in parts[1:]:
                        if part.startswith('E'):
                            try:
                                previous_e = float(part[1:])
                            except ValueError:
                                pass
                            break

    support_volume_mm3 = support_extrusion_mm * cross_section_area
    infill_volume_mm3 = infill_extrusion_mm * cross_section_area
    shell_volume_mm3 = shell_extrusion_mm * cross_section_area

    return {
        "printTimeSeconds": print_time_seconds,
        "filamentGrams": float(filament_grams),
        "filamentMeters": float(filament_meters),
        "layers": int(layers),
        "supportVolumeMm3": float(support_volume_mm3),
        "infillVolumeMm3": float(infill_volume_mm3),
        "shellVolumeMm3": float(shell_volume_mm3)
    }
