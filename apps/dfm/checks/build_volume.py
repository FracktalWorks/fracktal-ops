"""
Build Volume — B1 (build-volume fit)
================================================================================
Compares the part's bounding box against a bed's dimensions, trying every
permutation of which part axis maps to which bed axis (a part can be rotated
to fit). The service doesn't own printer data — bed dimensions are passed in
by the caller.
"""

from itertools import permutations
from typing import List, Optional

import trimesh

from models import BuildVolumeResult

# Rotation hints for the "single 90-degree swap" permutations only — the two
# cyclic permutations (X->Y->Z->X and reverse) need a compound rotation and
# are left unpopulated rather than guessed at, since the exact angle isn't
# essential to the result (fits + dimensions are).
_SWAP_ROTATION_HINTS = {
    (0, 1, 2): [0.0, 0.0, 0.0],     # identity
    (1, 0, 2): [0.0, 0.0, 90.0],    # swap X/Y
    (0, 2, 1): [90.0, 0.0, 0.0],    # swap Y/Z
    (2, 1, 0): [0.0, 90.0, 0.0],    # swap X/Z
}


def check_build_volume(
    mesh: trimesh.Trimesh, bed_x_mm: float, bed_y_mm: float, bed_z_mm: float
) -> BuildVolumeResult:
    part_dims = list(mesh.extents)  # [x, y, z] bounding box size, as uploaded
    bed_dims = [bed_x_mm, bed_y_mm, bed_z_mm]

    fits = False
    fitting_rotation: Optional[List[float]] = None

    for perm in permutations(range(3)):
        permuted = [part_dims[perm[0]], part_dims[perm[1]], part_dims[perm[2]]]
        if all(permuted[k] <= bed_dims[k] for k in range(3)):
            fits = True
            fitting_rotation = _SWAP_ROTATION_HINTS.get(perm)
            break

    return BuildVolumeResult(
        fits=fits,
        part_dimensions_mm=[round(d, 2) for d in part_dims],
        bed_dimensions_mm=[round(d, 2) for d in bed_dims],
        fitting_rotation_deg=fitting_rotation,
    )
