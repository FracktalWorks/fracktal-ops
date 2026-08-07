import asyncio
from app.api.core.db import db

async def main():
    await db.connect()
    file = await db.uploadedfile.find_first()
    mat = await db.material.find_first()
    proc = await db.process.find_first()
    mach = await db.machine.find_first()
    print("FILE:", file.id if file else None)
    print("MAT:", mat.id if mat else None)
    print("PROC:", proc.id if proc else None)
    print("MACH:", mach.id if mach else None)
    await db.disconnect()

asyncio.run(main())
