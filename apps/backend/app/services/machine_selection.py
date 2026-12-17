"""
Auto machine selection — server-side only, additive.

Picks the cheapest available Machine whose build volume fits the part
(any of the 6 axis-orientation permutations — a part can be rotated to
fit) and whose temperature capability covers the selected material, when
known. Ported from apps/dfm's check_build_volume (checks/build_volume.py)
— same permutation algorithm, reimplemented here rather than imported
since DFM moved to its own repo (FracktalWorks/DFM-Engine) 2026-07-29 and
this is a small, self-contained piece of geometry math, not worth a
network hop for a fast synchronous pricing step.

Called from pricing.py's /calculate only when the caller doesn't supply
an explicit machineId — the customer flow (no machine picker exists) and
today's real default. Explicit machineId (internal quote builder) bypasses
this entirely and is unaffected.

Also feeds the real slice-time printerId now (2026-08-08, once the
julia_250/volterra_300_alf definitions were vendored into the live
apps/slicer-service tree — see CLAUDE.md backlog #21 and the B0.5
resolution) via the returned "slicerPrinterId" — pricing.py's single
authoritative slice uses it directly instead of the machine's display
name, which never matched a real .def.json id.
"""

import logging
import math
from itertools import permutations
from typing import Optional

logger = logging.getLogger("uvicorn")

# No machine in the seeded catalog states an explicit temperature ceiling
# unless it's a special heated-chamber tier (Volterra 300 ALF, 450C — see
# seed_catalog.py). A machine with Machine.maxNozzleTempC left null is
# assumed to cover "standard" filaments up to this stock threshold — chosen
# to sit just below CF-Nylon/PC's real print temps (260C/270C, per our own
# vendored fracktal_cf-nylon_175.xml.fdm_material) so those two are the
# first materials that actually require a machine with an explicit,
# sufficient maxNozzleTempC set. Not a verified hardware spec — a
# conservative placeholder to gate on, same spirit as the pricing
# placeholders in seed_catalog.py. Adjust once real per-machine hot-end
# limits are confirmed.
ASSUMED_STOCK_MAX_PRINT_TEMP_C = 250.0


def _rotation_matrix_3x3(rx_deg: float, ry_deg: float, rz_deg: float) -> list:
    """Rz · Ry · Rx — matches apps/dfm and slicer-service exactly."""
    rx = math.radians(rx_deg)
    ry = math.radians(ry_deg)
    rz = math.radians(rz_deg)

    cx, sx = math.cos(rx), math.sin(rx)
    cy, sy = math.cos(ry), math.sin(ry)
    cz, sz = math.cos(rz), math.sin(rz)

    rx_m = [[1.0, 0.0, 0.0], [0.0, cx, -sx], [0.0, sx, cx]]
    ry_m = [[cy, 0.0, sy], [0.0, 1.0, 0.0], [-sy, 0.0, cy]]
    rz_m = [[cz, -sz, 0.0], [sz, cz, 0.0], [0.0, 0.0, 1.0]]

    def matmul(a, b):
        return [
            [sum(a[i][k] * b[k][j] for k in range(3)) for j in range(3)]
            for i in range(3)
        ]

    return matmul(matmul(rz_m, ry_m), rx_m)


def _get_rotated_bounding_box(bounding_box: list[float], rx_deg: float, ry_deg: float, rz_deg: float) -> list[float]:
    """
    Computes a conservative axis-aligned bounding box (AABB) for the part after 
    applying the requested rotation. It rotates the 8 corners of the original 
    box and finds the new min/max spanning dimensions.
    """
    if not (rx_deg or ry_deg or rz_deg):
        return bounding_box
    if len(bounding_box) != 3:
        return bounding_box

    w, h, d = bounding_box
    hw, hh, hd = w / 2, h / 2, d / 2
    corners = [
        [hw, hh, hd], [hw, hh, -hd], [hw, -hh, hd], [hw, -hh, -hd],
        [-hw, hh, hd], [-hw, hh, -hd], [-hw, -hh, hd], [-hw, -hh, -hd]
    ]

    mat = _rotation_matrix_3x3(rx_deg, ry_deg, rz_deg)
    
    rotated_corners = []
    for c in corners:
        rotated = [
            sum(mat[0][i] * c[i] for i in range(3)),
            sum(mat[1][i] * c[i] for i in range(3)),
            sum(mat[2][i] * c[i] for i in range(3))
        ]
        rotated_corners.append(rotated)
        
    min_x = min(c[0] for c in rotated_corners)
    max_x = max(c[0] for c in rotated_corners)
    min_y = min(c[1] for c in rotated_corners)
    max_y = max(c[1] for c in rotated_corners)
    min_z = min(c[2] for c in rotated_corners)
    max_z = max(c[2] for c in rotated_corners)
    
    return [max_x - min_x, max_y - min_y, max_z - min_z]


def _fits_any_orientation(part_dims: list[float], bed_dims: list[float]) -> bool:
    """True if the part's bounding box fits the bed in any of the 6 axis
    permutations (the part can be rotated to fit)."""
    if len(part_dims) != 3 or len(bed_dims) != 3:
        return False
    for perm in permutations(range(3)):
        permuted = [part_dims[perm[0]], part_dims[perm[1]], part_dims[perm[2]]]
        if all(permuted[k] <= bed_dims[k] for k in range(3)):
            return True
    return False


def material_rate_on_machine(machine_materials, machine_id: Optional[str], material_id: Optional[str]) -> Optional[float]:
    """The Material × machine rate staff set for this pair (₹/hour), or None.

    The most specific hourly rate there is, so it wins over the material's
    own "Machine cost (₹/hr)" and the machine's cost per hour (see
    pricing_engine.calculate_price for the whole order).
    """
    if not machine_id or not material_id:
        return None
    for mm in machine_materials or []:
        if (
            mm.machineId == machine_id
            and mm.materialId == material_id
            and getattr(mm, "isActive", True)
            and getattr(mm, "costPerHourOverride", None) is not None
        ):
            return float(mm.costPerHourOverride)
    return None


def _is_temp_compatible(material_print_temp: Optional[float], machine_max_temp: Optional[float]) -> bool:
    if material_print_temp is None:
        # Unknown material temperature — don't gate on what we don't know.
        return True
    ceiling = machine_max_temp if machine_max_temp is not None else ASSUMED_STOCK_MAX_PRINT_TEMP_C
    return material_print_temp <= ceiling


async def select_machine(
    db,
    bounding_box: list[float],
    process_family: str,
    material_print_temp_c: Optional[float] = None,
    material_id: Optional[str] = None,
    rotation_x_deg: float = 0.0,
    rotation_y_deg: float = 0.0,
    rotation_z_deg: float = 0.0,
    machines: Optional[list] = None,
    machine_materials: Optional[list] = None,
    material_cost_per_hour: Optional[float] = None,
) -> Optional[dict]:
    """
    Returns the cheapest available, fitting, temperature-compatible
    Machine as {"id", "name", "costPerHour", "slicerPrinterId", "buildVolumeMm"}
    — the same shape pricing.py builds for an explicit machineId — or None if nothing
    fits (never a silent fallback to a machine that doesn't actually fit;
    the caller decides how to surface "nothing fits", matching DFM's own
    build-volume check design).

    Machines are ranked by the hourly rate the quote will actually pay, in
    pricing_engine's order: a Material × machine rate for this material,
    else the material's own rate (material_cost_per_hour), else the
    machine's costPerHour. The returned costPerHour is the pair rate or the
    machine's own; pricing applies the material's rate itself. When costs
    are tied, smallest build volume is the deterministic tie-breaker.
    """
    # machines / machine_materials: the caller's already-cached rows
    # (pricing passes reference_cache's, so a quote costs no extra queries);
    # without them, read the database.
    if machines is None:
        machines = await db.machine.find_many(where={"isAvailable": True, "family": process_family})
    else:
        machines = [m for m in machines if m.isAvailable and m.family == process_family]

    bounding_box = _get_rotated_bounding_box(bounding_box, rotation_x_deg, rotation_y_deg, rotation_z_deg)

    candidates = []
    for m in machines:
        bed = [m.buildVolumeX, m.buildVolumeY, m.buildVolumeZ]
        if not _fits_any_orientation(bounding_box, bed):
            continue
        if not _is_temp_compatible(material_print_temp_c, m.maxNozzleTempC):
            continue
        candidates.append(m)

    if not candidates:
        return None

    overrides: dict[str, float] = {}
    if material_id and (machine_materials is not None or hasattr(db, "machinematerial")):
        try:
            mm_rows = (
                [mm for mm in machine_materials if mm.materialId == material_id and mm.isActive]
                if machine_materials is not None
                else await db.machinematerial.find_many(where={"materialId": material_id, "isActive": True})
            )
            for mm in mm_rows:
                if getattr(mm, "costPerHourOverride", None) is not None:
                    overrides[mm.machineId] = mm.costPerHourOverride
        except Exception as e:
            logger.warning(f"select_machine: could not query MachineMaterial overrides: {e}")

    def effective_cost(m) -> float:
        return overrides.get(m.id, m.costPerHour)

    def rate_paid(m) -> float:
        if m.id in overrides:
            return overrides[m.id]
        if material_cost_per_hour is not None:
            return float(material_cost_per_hour)
        return m.costPerHour

    # Cost optimization with build-volume tie-breaker:
    # 1. Primary sort key: effective hourly cost (incorporating material-specific override if present)
    # 2. Secondary sort key: build volume (smallest first, preventing allocating oversized machines needlessly)
    best = min(
        candidates,
        key=lambda m: (rate_paid(m), m.buildVolumeX * m.buildVolumeY * m.buildVolumeZ),
    )
    return {
        "id": best.id,
        "name": best.name,
        "costPerHour": effective_cost(best),
        "slicerPrinterId": best.slicerPrinterId,
        "buildVolumeMm": [best.buildVolumeX, best.buildVolumeY, best.buildVolumeZ],
    }



async def explain_no_fit(
    db,
    bounding_box: list[float],
    process_family: str,
    material_print_temp_c: Optional[float] = None,
    rotation_x_deg: float = 0.0,
    rotation_y_deg: float = 0.0,
    rotation_z_deg: float = 0.0,
) -> str:
    """
    Builds a human-readable reason for why select_machine() returned None,
    by re-checking each available machine of the family and recording
    which gate it failed. Only called on the "nothing fits" path — never
    on the hot path — so re-querying is fine.

    Distinguishes "too big for anything we have" from "too hot for
    anything we have" from "no FDM machines configured at all", since
    each needs a different fix on the customer's or the shop's side and a
    generic "no machine fits" message is not actionable for either.
    """
    machines = await db.machine.find_many(where={"isAvailable": True, "family": process_family})
    bounding_box = _get_rotated_bounding_box(bounding_box, rotation_x_deg, rotation_y_deg, rotation_z_deg)
    
    if not machines:
        reason = f"No {process_family.upper()} machines are currently available."
        logger.warning(
            f"explain_no_fit: {reason} (bbox={bounding_box}, material_print_temp_c={material_print_temp_c})"
        )
        return reason

    fits_size = [m for m in machines if _fits_any_orientation(bounding_box, [m.buildVolumeX, m.buildVolumeY, m.buildVolumeZ])]
    if not fits_size:
        largest = max(machines, key=lambda m: m.buildVolumeX * m.buildVolumeY * m.buildVolumeZ)
        reason = (
            f"This part doesn't fit in any orientation on our available {process_family.upper()} "
            f"machines. The largest build volume we have is {largest.name} "
            f"({largest.buildVolumeX:.0f} x {largest.buildVolumeY:.0f} x {largest.buildVolumeZ:.0f} mm)."
        )
        logger.warning(f"explain_no_fit: {reason} (bbox={bounding_box}, candidates={[m.name for m in machines]})")
        return reason

    if material_print_temp_c is not None:
        fits_temp = [m for m in fits_size if _is_temp_compatible(material_print_temp_c, m.maxNozzleTempC)]
        if not fits_temp:
            reason = (
                f"This material requires a print temperature of {material_print_temp_c:.0f}°C, "
                f"which exceeds every size-compatible machine's rated ceiling."
            )
            logger.warning(
                f"explain_no_fit: {reason} (bbox={bounding_box}, "
                f"size-fitting candidates={[m.name for m in fits_size]})"
            )
            return reason

    reason = "No available machine currently satisfies both this part's size and this material's requirements."
    logger.warning(f"explain_no_fit: {reason} (bbox={bounding_box}, material_print_temp_c={material_print_temp_c})")
    return reason

