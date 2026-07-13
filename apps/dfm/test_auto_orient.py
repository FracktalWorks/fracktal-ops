import asyncio
from dfm_logic import auto_orient
import trimesh

async def test():
    # Make a simple box mesh
    mesh = trimesh.creation.box(extents=[10, 5, 2])
    # Give it an arbitrary rotation so it's not aligned
    mesh.apply_transform(trimesh.transformations.rotation_matrix(0.5, [1, 1, 0]))
    mesh.export('test_box.stl')
    
    res = await auto_orient('test_box.stl')
    print("Best candidate:", res.best_orientation)

asyncio.run(test())
