import math

def rotation_matrix_3x3(rx_deg: float, ry_deg: float, rz_deg: float) -> list[list[float]]:
    """
    Composes a 3x3 rotation matrix as Rz * Ry * Rx (rotate about X first,
    then Y, then Z) -- MUST match apps/dfm/checks/orientation.py's
    _rotation_matrix() composition order exactly (DFM-Engine's
    HOW_IT_WORKS.md §3.9). A different order gives a different pose for the
    same (rx, ry, rz) whenever more than one axis is non-zero, so DFM's
    recommended orientation would silently not be what gets sliced.
    """
    rx, ry, rz = math.radians(rx_deg), math.radians(ry_deg), math.radians(rz_deg)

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
