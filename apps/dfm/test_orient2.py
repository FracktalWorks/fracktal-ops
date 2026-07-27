import trimesh
import numpy as np

# Create a hollow box (open top)
outer = trimesh.creation.box(extents=(128, 296, 29.5))
inner = trimesh.creation.box(extents=(126, 294, 29.5))
inner.apply_translation([0, 0, 1])

# Just mock the mesh metrics
total_surface_area = 100000
footprint_areas = [100, 400, 600, 4000]

for fa in footprint_areas:
    footprint_ratio = fa / total_surface_area
    footprint_penalty = 2.0 if footprint_ratio < 0.005 else 0.0
    print(f"fa={fa} ratio={footprint_ratio} penalty={footprint_penalty}")

