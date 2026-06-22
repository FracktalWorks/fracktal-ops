import os
import json
import math
from typing import Dict, Any, List, Tuple
from models import GeometryOutput, SlicerOutput, DFMCheck, DFMReport

# Hardcoded fallback specifications for fleet printers
PRINTER_SPECS = {
    "snowflake": {
        "width": 200.0, "depth": 200.0, "height": 210.0,
        "extruders": 1, "nozzle": 0.4, "heated_bed": True, "name": "Snowflake"
    },
    "julia_basic": {
        "width": 200.0, "depth": 200.0, "height": 210.0,
        "extruders": 1, "nozzle": 0.4, "heated_bed": False, "name": "Julia Basic"
    },
    "julia_extended": {
        "width": 250.0, "depth": 250.0, "height": 300.0,
        "extruders": 1, "nozzle": 0.4, "heated_bed": True, "name": "Julia Extended"
    },
    "julia_advanced": {
        "width": 200.0, "depth": 200.0, "height": 210.0,
        "extruders": 1, "nozzle": 0.4, "heated_bed": True, "name": "Julia Advanced"
    },
    "julia_intermediate": {
        "width": 200.0, "depth": 200.0, "height": 210.0,
        "extruders": 1, "nozzle": 0.4, "heated_bed": True, "name": "Julia Classic"
    },
    "julia_plus": {
        "width": 210.0, "depth": 250.0, "height": 260.0,
        "extruders": 1, "nozzle": 0.4, "heated_bed": True, "name": "Julia Plus"
    },
    "julia_pro_single": {
        "width": 400.0, "depth": 395.0, "height": 400.0,
        "extruders": 1, "nozzle": 0.6, "heated_bed": True, "name": "Julia Pro Single"
    },
    "julia_pro_dual": {
        "width": 370.0, "depth": 395.0, "height": 400.0,
        "extruders": 2, "nozzle": 0.6, "heated_bed": True, "name": "Julia Pro Dual"
    },
    "twin_dragon_600": {
        "width": 600.0, "depth": 260.0, "height": 390.0,
        "extruders": 2, "nozzle": 0.6, "heated_bed": True, "name": "Twin Dragon 600"
    },
    "volterra_dual": {
        "width": 402.0, "depth": 400.0, "height": 402.0,
        "extruders": 2, "nozzle": 0.6, "heated_bed": True, "name": "Volterra Dual"
    }
}

DEFINITIONS_DIR = os.getenv("DEFINITIONS_DIR", "../slicer-service/profiles/definitions")

def load_resolved_printer_spec(printer_id: str) -> Dict[str, Any]:
    """
    Attempts to load printer specifications dynamically from Cura definition files.
    Falls back to PRINTER_SPECS constants if definition files aren't available.
    """
    fallback = PRINTER_SPECS.get(printer_id, {
        "width": 200.0, "depth": 200.0, "height": 200.0,
        "extruders": 1, "nozzle": 0.4, "heated_bed": True, "name": printer_id.capitalize()
    })

    def_path = os.path.join(DEFINITIONS_DIR, f"{printer_id}.def.json")
    if not os.path.exists(def_path):
        return fallback

    try:
        # Resolve recursively using inheritance if inherits is specified
        profile_chain = []
        curr_id = printer_id
        while curr_id:
            curr_path = os.path.join(DEFINITIONS_DIR, f"{curr_id}.def.json")
            if os.path.exists(curr_path):
                with open(curr_path, 'r', encoding='utf-8') as f:
                    data = json.load(f)
                    profile_chain.append(data)
                    curr_id = data.get("inherits")
            else:
                break

        # Merge chain values (parent first, then child overrides)
        resolved_overrides = {}
        for data in reversed(profile_chain):
            if "overrides" in data:
                for key, val_node in data["overrides"].items():
                    if isinstance(val_node, dict):
                        if "value" in val_node:
                            resolved_overrides[key] = val_node["value"]
                        elif "default_value" in val_node:
                            resolved_overrides[key] = val_node["default_value"]

        # Parse extruders count
        extruders_count = resolved_overrides.get("machine_extruder_count", fallback["extruders"])
        if isinstance(extruders_count, str):
            try:
                extruders_count = int(extruders_count)
            except ValueError:
                extruders_count = fallback["extruders"]

        # Parse nozzle size
        nozzle_size = fallback["nozzle"]
        for data in profile_chain:
            preferred_variant = data.get("metadata", {}).get("preferred_variant_name", "")
            if preferred_variant:
                import re
                match = re.search(r'([\d\.]+)', preferred_variant)
                if match:
                    nozzle_size = float(match.group(1))
                    break

        return {
            "width": float(resolved_overrides.get("machine_width", fallback["width"])),
            "depth": float(resolved_overrides.get("machine_depth", fallback["depth"])),
            "height": float(resolved_overrides.get("machine_height", fallback["height"])),
            "extruders": extruders_count,
            "nozzle": nozzle_size,
            "heated_bed": bool(resolved_overrides.get("machine_heated_bed", fallback["heated_bed"])),
            "name": fallback.get("name", printer_id.capitalize())
        }
    except Exception:
        return fallback

def run_pre_slice_checks(
    geometry: GeometryOutput,
    config: Dict[str, Any]
) -> List[DFMCheck]:
    """
    Run checks that only require geometry and input configuration (no slicing needed).
    """
    checks = []
    
    # ── 1. Mesh Integrity Checks ───────────────────────────────────────────
    if not geometry.isManifold:
        checks.append(DFMCheck(
            checkId="MESH_001",
            category="mesh_integrity",
            severity="error",
            message="The uploaded model is non-manifold (not watertight).",
            recommendation="Repair the 3D model in CAD software or a mesh repair tool (e.g. Netfabb, Meshmixer) to close all holes.",
            affectedMachines=list(PRINTER_SPECS.keys())
        ))

    if geometry.volumeMm3 <= 0:
        checks.append(DFMCheck(
            checkId="MESH_002",
            category="mesh_integrity",
            severity="error",
            message="The model has zero or invalid volume.",
            recommendation="Check the model scale and orientation. Ensure it is a solid 3D manifold object.",
            affectedMachines=list(PRINTER_SPECS.keys())
        ))
    elif geometry.volumeMm3 < 0:
        checks.append(DFMCheck(
            checkId="MESH_003",
            category="mesh_integrity",
            severity="warning",
            message="The model indicates a negative volume (inverted normals).",
            recommendation="Invert/recalculate the normals of the model faces in your CAD/mesh editor.",
            affectedMachines=list(PRINTER_SPECS.keys())
        ))

    if geometry.triangleCount > 500000:
        checks.append(DFMCheck(
            checkId="MESH_004",
            category="mesh_integrity",
            severity="warning",
            message=f"Model has an excessive triangle count ({geometry.triangleCount:,} triangles).",
            recommendation="Decimate or simplify the mesh to reduce polygon count below 500,000 for faster slicing.",
            affectedMachines=list(PRINTER_SPECS.keys())
        ))
    elif geometry.triangleCount < 100:
        checks.append(DFMCheck(
            checkId="MESH_005",
            category="mesh_integrity",
            severity="info",
            message="Model has a very low triangle count.",
            recommendation="Ensure the model has sufficient resolution to prevent visible faceting artifacts.",
            affectedMachines=list(PRINTER_SPECS.keys())
        ))

    # ── 2. Build Volume Checks ─────────────────────────────────────────────
    # Bounding box is [X_size, Y_size, Z_size]
    part_x, part_y, part_z = geometry.boundingBox

    for pid in PRINTER_SPECS.keys():
        spec = load_resolved_printer_spec(pid)
        m_x, m_y, m_z = spec["width"], spec["depth"], spec["height"]

        if part_x > m_x:
            checks.append(DFMCheck(
                checkId="VOL_001",
                category="build_volume",
                severity="error",
                message=f"Part width ({part_x:.1f}mm) exceeds {spec['name']} build width ({m_x}mm).",
                recommendation=f"Rotate the part, scale it down, or select a larger machine like Julia Pro or Volterra.",
                affectedMachines=[pid],
                metadata={"partDimension": part_x, "machineDimension": m_x}
            ))
        if part_y > m_y:
            checks.append(DFMCheck(
                checkId="VOL_002",
                category="build_volume",
                severity="error",
                message=f"Part depth ({part_y:.1f}mm) exceeds {spec['name']} build depth ({m_y}mm).",
                recommendation=f"Rotate the part, scale it down, or select a larger machine.",
                affectedMachines=[pid],
                metadata={"partDimension": part_y, "machineDimension": m_y}
            ))
        if part_z > m_z:
            checks.append(DFMCheck(
                checkId="VOL_003",
                category="build_volume",
                severity="error",
                message=f"Part height ({part_z:.1f}mm) exceeds {spec['name']} build height ({m_z}mm).",
                recommendation=f"Scale down the height or select a taller machine.",
                affectedMachines=[pid],
                metadata={"partDimension": part_z, "machineDimension": m_z}
            ))

        # Check if near build limits (>90%)
        if (m_x >= part_x > 0.9 * m_x) or (m_y >= part_y > 0.9 * m_y) or (m_z >= part_z > 0.9 * m_z):
            checks.append(DFMCheck(
                checkId="VOL_004",
                category="build_volume",
                severity="warning",
                message=f"Part size is very close (>90%) to the build boundaries of {spec['name']}.",
                recommendation="Ensure print adhesion brim/skirt parameters fit within limits or consider a larger printer.",
                affectedMachines=[pid]
            ))

    if part_x < 10 and part_y < 10 and part_z < 10:
        checks.append(DFMCheck(
            checkId="VOL_005",
            category="build_volume",
            severity="info",
            message=f"Part dimensions are extremely small ({part_x:.1f} x {part_y:.1f} x {part_z:.1f} mm).",
            recommendation="Verify that the file was exported in correct units (mm vs inches).",
            affectedMachines=list(PRINTER_SPECS.keys())
        ))

    # ── 3. Geometry Complexity Checks ──────────────────────────────────────
    # aspect ratio: height vs min of width, depth
    min_horizontal = min(part_x, part_y)
    if min_horizontal > 0:
        aspect_ratio = part_z / min_horizontal
        if aspect_ratio > 5.0:
            checks.append(DFMCheck(
                checkId="GEO_005",
                category="geometry",
                severity="warning",
                message=f"Part has a high aspect ratio height-to-width ({aspect_ratio:.1f}:1).",
                recommendation="Use a brim or helper raft to prevent the model from toppling over during printing.",
                affectedMachines=list(PRINTER_SPECS.keys())
            ))

    if geometry.volumeMm3 > 1000000:
        checks.append(DFMCheck(
            checkId="GEO_006",
            category="geometry",
            severity="info",
            message="This is an extremely large volume part (>1,000 cm³).",
            recommendation="Consider splitting the model into multiple smaller parts to assemble post-printing.",
            affectedMachines=list(PRINTER_SPECS.keys())
        ))

    # Surface Area to Volume Complexity Ratio
    if geometry.volumeMm3 > 0:
        sa_vol_ratio = geometry.surfaceAreaMm2 / geometry.volumeMm3
        if sa_vol_ratio > 1.5:
            checks.append(DFMCheck(
                checkId="GEO_004",
                category="geometry",
                severity="info",
                message=f"High surface area to volume ratio ({sa_vol_ratio:.2f}).",
                recommendation="Complex details detected; this will result in longer print times due to extra boundary walls.",
                affectedMachines=list(PRINTER_SPECS.keys())
            ))

    # ── 4. Material Compatibility Checks (Pre-slice) ───────────────────────
    material_id = config.get("materialId", "PLA").upper()
    active_printer = config.get("printerId", "fdmprinter")
    
    spec = load_resolved_printer_spec(active_printer)

    if material_id in ["ABS", "NYLON", "PC"] and not spec["heated_bed"]:
        checks.append(DFMCheck(
            checkId="MAT_001",
            category="material",
            severity="error",
            message=f"Material {material_id} requires a heated print bed, which {spec['name']} does not have.",
            recommendation="Choose a printer with a heated bed (e.g. Snowflake, Julia Advanced) or use PLA/TPU.",
            affectedMachines=[active_printer]
        ))

    if material_id in ["PVA", "BVOH"] and spec["extruders"] < 2:
        checks.append(DFMCheck(
            checkId="MAT_003",
            category="material",
            severity="error",
            message=f"Soluble support material ({material_id}) requires a dual-extruder machine.",
            recommendation="Select a dual-extruder printer like Julia Pro Dual, Twin Dragon, or Volterra.",
            affectedMachines=[active_printer]
        ))

    if material_id == "CF NYLON" and spec["nozzle"] < 0.6:
        checks.append(DFMCheck(
            checkId="MAT_002",
            category="material",
            severity="warning",
            message="Carbon Fiber Nylon is highly abrasive and can quickly wear out standard 0.4mm nozzles.",
            recommendation="It is highly recommended to use a hardened nozzle of 0.6mm or larger (e.g. Julia Pro Series).",
            affectedMachines=[active_printer]
        ))

    if material_id == "TPU" and config.get("speedPrint") and config["speedPrint"] > 30:
        checks.append(DFMCheck(
            checkId="MAT_004",
            category="material",
            severity="info",
            message="TPU (flexible filament) is selected but print speed is high.",
            recommendation="Set the printing speed to ≤30 mm/s to prevent extrusion issues or clogging.",
            affectedMachines=[active_printer]
        ))

    # ── 5. Print Parameter Checks ──────────────────────────────────────────
    layer_height = config.get("layerHeight", 0.2)
    nozzle_size = spec["nozzle"]

    if layer_height > nozzle_size * 0.8:
        checks.append(DFMCheck(
            checkId="PRM_001",
            category="print_parameters",
            severity="warning",
            message=f"Layer height ({layer_height}mm) is too high for the nozzle size ({nozzle_size}mm).",
            recommendation=f"Set layer height to ≤ {nozzle_size * 0.8:.2f}mm (80% of nozzle diameter).",
            affectedMachines=[active_printer]
        ))
    elif layer_height < nozzle_size * 0.1:
        checks.append(DFMCheck(
            checkId="PRM_002",
            category="print_parameters",
            severity="warning",
            message=f"Layer height ({layer_height}mm) is extremely fine for the nozzle size.",
            recommendation="This will result in very long print times. Consider increasing the layer height.",
            affectedMachines=[active_printer]
        ))

    infill = config.get("infillPercent", 20)
    if infill == 100:
        checks.append(DFMCheck(
            checkId="PRM_004",
            category="print_parameters",
            severity="info",
            message="100% infill selected.",
            recommendation="This results in a solid plastic part with maximum strength, but consumes much more material and print time.",
            affectedMachines=[active_printer]
        ))

    return checks

def run_post_slice_checks(
    slicer: SlicerOutput,
    geometry: GeometryOutput,
    config: Dict[str, Any]
) -> List[DFMCheck]:
    """
    Run checks that require Cura slicer statistics (print time, support volume).
    """
    checks = []
    active_printer = config.get("printerId", "fdmprinter")
    spec = load_resolved_printer_spec(active_printer)

    # ── 1. Support Analysis Checks ─────────────────────────────────────────
    total_volume = geometry.volumeMm3
    support_volume = slicer.supportVolumeMm3

    if total_volume > 0:
        support_ratio = support_volume / total_volume
        if support_ratio > 0.3:
            checks.append(DFMCheck(
                checkId="SUP_001",
                category="support",
                severity="warning",
                message=f"High support volume detected ({support_ratio * 100:.1f}% of total volume is support structures).",
                recommendation="Try to reorient the model on the build plate or redesign the part to reduce overhangs.",
                affectedMachines=[active_printer],
                metadata={"supportRatio": support_ratio}
            ))

        if support_volume > 0 and spec["extruders"] < 2:
            checks.append(DFMCheck(
                checkId="SUP_004",
                category="support",
                severity="info",
                message="Support material is generated on a single-extruder machine.",
                recommendation="For complex geometries requiring lots of support, consider a dual-extruder machine using soluble support (PVA/BVOH) to improve surface finish.",
                affectedMachines=[active_printer]
            ))

    if support_volume == 0 and not config.get("supportEnabled", False):
        # We can't definitively check if supports are required post-slice since Cura didn't generate any,
        # but if we notice complex geometries or high aspect ratios, we can warn the user to double check.
        pass

    # ── 2. Print Parameter Checks (Post-slice) ─────────────────────────────
    infill = config.get("infillPercent", 20)
    if infill < 15 and geometry.volumeMm3 > 0:
        sa_vol_ratio = geometry.surfaceAreaMm2 / geometry.volumeMm3
        if sa_vol_ratio > 1.2:
            checks.append(DFMCheck(
                checkId="PRM_003",
                category="print_parameters",
                severity="info",
                message="Low infill percent (<15%) selected with high complexity geometry.",
                recommendation="Make sure the part is not structural, as low infill on complex parts reduces strength.",
                affectedMachines=[active_printer]
            ))

    return checks

def evaluate_dfm_report(
    pre_checks: List[DFMCheck],
    post_checks: List[DFMCheck],
    geometry: GeometryOutput,
    slicer: SlicerOutput = None
) -> DFMReport:
    """
    Combines all checks, computes compatibility, and generates the final DFMReport.
    """
    all_checks = pre_checks + post_checks
    
    # Determine overall status
    has_errors = any(c.severity == "error" for c in all_checks)
    has_warnings = any(c.severity == "warning" for c in all_checks)
    
    if has_errors:
        overall_status = "fail"
    elif has_warnings:
        overall_status = "warnings"
    else:
        overall_status = "pass"

    # Evaluate machine compatibility
    machine_compatibility = {}
    for pid in PRINTER_SPECS.keys():
        # A machine is incompatible (False) if there is an error check that affects ONLY that machine
        # or globally affects all machines.
        incompatible = False
        for c in all_checks:
            if c.severity == "error" and (pid in c.affectedMachines or not c.affectedMachines):
                incompatible = True
                break
        machine_compatibility[pid] = not incompatible

    # List suggested/compatible machines
    suggested_machines = [pid for pid, comp in machine_compatibility.items() if comp]

    # Calculate complexity score (0.0 to 1.0)
    # Based on triangle count and surface area to volume ratio
    complexity_score = 0.1
    if geometry.volumeMm3 > 0:
        sa_ratio = geometry.surfaceAreaMm2 / geometry.volumeMm3
        # Normalize sa_ratio (capped at 3.0)
        complexity_score += min(sa_ratio / 3.0, 0.4)
    if geometry.triangleCount > 0:
        # Normalize triangle count (capped at 500,000)
        complexity_score += min(geometry.triangleCount / 500000.0, 0.5)
    complexity_score = min(round(complexity_score, 2), 1.0)

    # Support ratio
    support_ratio = 0.0
    if slicer and slicer.supportVolumeMm3 > 0 and geometry.volumeMm3 > 0:
        support_ratio = round(slicer.supportVolumeMm3 / geometry.volumeMm3, 3)

    # Printability Score calculation (starts at 1.0, drops for errors/warnings)
    printability_score = 1.0
    for c in all_checks:
        if c.severity == "error":
            printability_score -= 0.3
        elif c.severity == "warning":
            printability_score -= 0.1
        elif c.severity == "info":
            printability_score -= 0.02
    printability_score = max(round(printability_score, 2), 0.0)

    return DFMReport(
        overallStatus=overall_status,
        checks=all_checks,
        machineCompatibility=machine_compatibility,
        complexityScore=complexity_score,
        supportRatio=support_ratio,
        printabilityScore=printability_score,
        suggestedMachines=suggested_machines
    )
