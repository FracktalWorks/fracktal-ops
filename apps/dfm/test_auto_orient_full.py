import asyncio
from dfm_logic import auto_orient

# We need an STL file. Let's see if there are any STLs in the uploads directory or frontend public
import glob
stls = glob.glob('/Users/sandhanam/Documents/Projects/fractal/fractal-ops/fracktal-ops/apps/backend/uploads/*.stl')
if not stls:
    print("No STLs found in backend/uploads/")
else:
    print("Found STLs:", stls)
    for stl in stls:
        print(f"Analyzing {stl}")
        res = asyncio.run(auto_orient(stl))
        print("Best candidate:", res.best_orientation)
        print("Improvement:", res.improvement_percent)

