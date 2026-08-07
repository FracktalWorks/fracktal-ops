import asyncio
from app.api.core.db import db
from prisma import Json

async def main():
    await db.connect()
    
    data = {
        "calculatedPrice": 10.0,
        "taxAmount": 0.0,
        "shippingPrice": 0.0,
        "materialCost": 0.0,
        "machineTimeCost": 0.0,
        "supportCost": 0.0,
        "laborCost": 0.0,
        "quantity": 1,
        "color": None,
        "printTimeSeconds": 0,
        "filamentGrams": 0.0,
        "layers": 0,
        "supportVolumeMm3": 0.0,
        "infillVolumeMm3": 0.0,
        "shellVolumeMm3": 0.0,
        "status": "draft"
    }

    # test materialId scalar
    try:
        await db.quotelineitem.create(data={**data, "materialId": "d657dbfa-0a81-4191-9388-dc9ea8de844c"})
        print("materialId scalar WORKS")
    except Exception as e:
        print("materialId scalar FAILED:", e)

    # test material connect
    try:
        await db.quotelineitem.create(data={**data, "material": {"connect": {"id": "d657dbfa-0a81-4191-9388-dc9ea8de844c"}}})
        print("material connect WORKS")
    except Exception as e:
        print("material connect FAILED:", e)

    # test dfmAnalysisJson None
    try:
        await db.quotelineitem.create(data={**data, "dfmAnalysisJson": None})
        print("dfmAnalysisJson None WORKS")
    except Exception as e:
        print("dfmAnalysisJson None FAILED:", e)

    await db.disconnect()

asyncio.run(main())
