import trimesh
import numpy as np
from checks.orientation import auto_orient

# Create a box that is 250 x 100 x 20 (lays flat naturally)
box = trimesh.creation.box(extents=(250, 100, 20))
# Let's say it has a 45 degree chamfer on one side, making it an overhang if laid flat in one direction.
# Actually, let's just make it a pyramid frustum to ensure all sides slope inwards when laid on the big face!
# Base 250x100. Top 240x90. Height 20.
v = np.array([
    [-125, -50, 0], [125, -50, 0], [125, 50, 0], [-125, 50, 0],
    [-120, -45, 20], [120, -45, 20], [120, 45, 20], [-120, 45, 20]
])
f = np.array([
    [0, 1, 2], [0, 2, 3], # bottom
    [4, 5, 6], [4, 6, 7], # top
    [0, 1, 5], [0, 5, 4], # front
    [1, 2, 6], [1, 6, 5], # right
    [2, 3, 7], [2, 7, 6], # back
    [3, 0, 4], [3, 4, 7]  # left
])
mesh = trimesh.Trimesh(vertices=v, faces=f)

res = auto_orient(mesh)
print(f"Best: rx={res.best_orientation.rotation_x_deg}, ry={res.best_orientation.rotation_y_deg}, rz={res.best_orientation.rotation_z_deg}")
print(f"Score: {res.best_orientation.composite_score}")
print(f"Overhang %: {res.best_orientation.overhang_percentage}")
print(f"Z-height: {res.best_orientation.z_height_mm}")
print("All candidates:")
for c in res.checks[3].detail if hasattr(res, 'checks') else []: pass
# Wait, auto_orient doesn't return all candidates. Let me hack it to return them.
