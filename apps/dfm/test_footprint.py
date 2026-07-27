import trimesh
import numpy as np
from checks.orientation import auto_orient

box = trimesh.creation.box(extents=(250, 100, 20))
verts = box.vertices.copy()
for i in range(len(verts)):
    if verts[i, 2] < 0:
        verts[i, 2] -= 0.2
        break
box.vertices = verts

res = auto_orient(box)
print("Best:", res.best_orientation)
for c in res.candidates:
    print(f"rot=({c.rotation_x_deg}, {c.rotation_y_deg}, {c.rotation_z_deg}) score={c.composite_score} z={c.z_height_mm} oh={c.overhang_percentage} footprint={c.footprint_area_mm2}")
