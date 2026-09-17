"""Generate a corpus of test parts spanning the shapes where estimators fail."""
import os, sys
import numpy as np
import trimesh
from trimesh.creation import box, cylinder, icosphere, annulus

OUT = sys.argv[1] if len(sys.argv) > 1 else "models"
os.makedirs(OUT, exist_ok=True)

def save(name, m):
    m = m.copy()
    m.apply_translation(-m.bounds[0])           # z_min = 0, positive quadrant
    m.export(os.path.join(OUT, f"{name}.stl"))
    print(f"{name:28s} tris={len(m.faces):7d} bbox={np.round(m.extents,1)} vol={m.volume:10.1f} wt={m.is_watertight}")

# 1. Solid block (the case volume-based heuristics get right)
save("solid_block_60x40x20", box(extents=[60, 40, 20]))
# 2. Tiny cube — cooling-floor dominated
save("tiny_cube_8", box(extents=[8, 8, 8]))
# 3. Solid cube 20
save("cube_20", box(extents=[20, 20, 20]))
# 4. Hollow enclosure — open-top box, 2mm walls, 1.6mm floor
outer = box(extents=[80, 60, 40]); inner = box(extents=[76, 56, 40]); inner.apply_translation([0, 0, 1.6])
save("hollow_box_80x60x40_w2", outer.difference(inner))
# 5. Tall thin column — min-layer-time dominated
save("column_10x10x150", box(extents=[10, 10, 150]))
# 6. Cylinder — many short segments per perimeter
save("cylinder_d40_h60", cylinder(radius=20, height=60, sections=128))
# 7. Thin flat plate — almost all skin
save("plate_100x100x3", box(extents=[100, 100, 3]))
# 8. Plate with 25 pegs — many islands per layer (travel-heavy)
plate = box(extents=[80, 80, 4])
pegs = []
for i in range(5):
    for j in range(5):
        p = cylinder(radius=3, height=20, sections=32); p.apply_translation([-32 + i*16, -32 + j*16, 12]); pegs.append(p)
save("plate_25_pegs", trimesh.util.concatenate([plate] + pegs))
# 9. L-bracket with a 30mm unsupported horizontal arm (overhang → supports)
base = box(extents=[60, 30, 6]); base.apply_translation([0, 0, 3])
wall = box(extents=[6, 30, 50]); wall.apply_translation([-27, 0, 25])
arm = box(extents=[36, 30, 6]); arm.apply_translation([-9, 0, 47])
save("l_bracket_overhang", trimesh.util.concatenate([base, wall, arm]))
# 10. Sphere — every layer a different area; top/bottom overhang
s = icosphere(subdivisions=4, radius=20); save("sphere_d40", s)
# 11. Ring / tube — thin annular walls
save("tube_d40_d34_h50", annulus(r_min=17, r_max=20, height=50, sections=128))
# 12. Perforated block — grid of holes (lots of perimeter per area)
blk = box(extents=[60, 60, 15])
holes = []
for i in range(6):
    for j in range(6):
        h = cylinder(radius=3, height=20, sections=32); h.apply_translation([-25 + i*10, -25 + j*10, 0]); holes.append(h)
save("perforated_block", blk.difference(trimesh.util.concatenate(holes)))
# 13. Large solid-ish part near 200mm
save("big_block_180x120x40", box(extents=[180, 120, 40]))
# 14. Thin-walled cup (1.2mm walls, 3 lines)
oc = cylinder(radius=30, height=70, sections=128); ic = cylinder(radius=28.8, height=70, sections=128); ic.apply_translation([0,0,1.6])
save("cup_d60_h70_w1.2", oc.difference(ic))

# Real-world meshes fetched from public repos (scaled to sensible sizes)
SRC = os.path.join(os.path.dirname(OUT), "models_src")
for fn, target_mm, name in [("bunny.ply", 60, "bunny_60mm"), ("cycloidal.ply", 50, "cycloidal_50mm"), ("featuretype.STL", 80, "featuretype_80mm")]:
    p = os.path.join(SRC, fn)
    if os.path.exists(p):
        m = trimesh.load(p, force="mesh")
        if not m.is_watertight:
            trimesh.repair.fill_holes(m)
        m.apply_scale(target_mm / m.extents.max())
        save(name, m)
