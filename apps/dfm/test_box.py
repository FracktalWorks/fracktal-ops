import trimesh
import numpy as np
from dfm_logic import _generate_candidate_rotations, analyze_overhangs, _rotation_matrix, _place_on_build_plate

# Create a box
box = trimesh.creation.box(extents=[10, 50, 5])
# Add an indentation to create an overhang when standing vertically
box2 = trimesh.creation.box(extents=[12, 5, 2])
box2.apply_translation([0, 10, 2.5])
mesh = box.difference(box2)

# Stand vertically (longest side along Z)
mesh.apply_transform(trimesh.transformations.rotation_matrix(np.pi/2, [1,0,0]))
mesh.export('test_standing_box.stl')

candidates = _generate_candidate_rotations(mesh)

results = []
for c in candidates:
    rotated = mesh.copy()
    rx, ry, rz = c["rx"], c["ry"], c["rz"]
    rotated.apply_transform(_rotation_matrix(rx, ry, rz))
    _place_on_build_plate(rotated)
    
    oh = analyze_overhangs(rotated, 45.0)
    results.append({
        "rx": rx, "ry": ry, "rz": rz, 
        "oh": oh.overhang_percentage
    })

results.sort(key=lambda x: x["oh"])
for r in results[:10]:
    print(r)

