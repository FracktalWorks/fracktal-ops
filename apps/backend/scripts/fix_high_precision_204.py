"""
Fixes Issue #204: PrecisionOption "High" layer height correction (0.12mm -> 0.15mm)

This script is idempotent and targeted. It safely updates the live database's
"High" PrecisionOption row to have a layerHeightMm of 0.15mm if it is currently 0.12mm.
This is necessary because `seed_catalog.py` is upsert-only and won't overwrite
an existing row created before the fix.
"""

import asyncio
from prisma import Prisma

async def fix_high_precision():
    db = Prisma()
    await db.connect()
    
    try:
        # Fetch the PrecisionOption with label "High"
        option = await db.precisionoption.find_unique(where={"label": "High"})
        
        if not option:
            print("PrecisionOption 'High' not found in database. Exiting.")
            return

        # Check the current layerHeightMm value (with float precision safety)
        if abs(option.layerHeightMm - 0.12) < 0.001:
            print(f"Found High precision with layerHeightMm={option.layerHeightMm}. Correcting to 0.15...")
            await db.precisionoption.update(
                where={"label": "High"},
                data={"layerHeightMm": 0.15}
            )
            print("SUCCESS: High precision layerHeightMm corrected to 0.15mm.")
        elif abs(option.layerHeightMm - 0.15) < 0.001:
            print("SUCCESS: High precision is already correct at 0.15mm. No action taken.")
        else:
            print(f"WARNING: High precision has unexpected layerHeightMm={option.layerHeightMm}. Leaving unmodified to avoid breaking custom values.")
            
    finally:
        await db.disconnect()

if __name__ == "__main__":
    asyncio.run(fix_high_precision())
