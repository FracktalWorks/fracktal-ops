import trimesh
import numpy as np
from checks.orientation import auto_orient

# Create a box standing on edge
main_body = trimesh.creation.box(extents=(128, 29.5, 296))
# Shift it so it's centered appropriately
main_body.apply_translation([0, 0, 148])

# Add a flange so it's not perfectly symmetric
flange = trimesh.creation.box(extents=(128, 20, 20))
flange.apply_translation([0, 20, 10])

mesh = main_body.union(flange)

# Save to test if we want to view it
mesh.export("test_part.stl")

res = auto_orient(mesh)
print("Best orientation:", res.best_orientation.model_dump())
print("All candidates:")
for c in res.candidates:
    print(c.model_dump())

