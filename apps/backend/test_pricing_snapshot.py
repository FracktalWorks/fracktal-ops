import unittest
import asyncio
from app.api.core.db import db
import uuid
from app.services.pricing_engine import build_engine_snapshot, calculate_price, PRICING_ENGINE_VERSION
import json

class TestPricingSnapshot(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        if not db.is_connected():
            await db.connect()

    async def test_snapshot_immutability(self):
        # 1. Create a Material
        mat = await db.material.create(data={
            "name": f"Snapshot Test Material {uuid.uuid4()}",
            "family": "fdm",
            "pricePerGram": 2.5,
            "density": 1.25,
            "colors": ["Black"]
        })
        
        # 2. Build payload and result
        payload = {
            "config": {"quantity": 10},
            "resolvedMaterial": mat.model_dump(),
            "slicer": {"filamentGrams": 50},
            "geometry": {}
        }
        result = calculate_price(payload)
        
        # 3. Create QuoteLineItem with snapshot
        snapshot = build_engine_snapshot(payload, result)
        
        from prisma import Json
        quote = await db.quotelineitem.create(data={
            "calculatedPrice": result["unit_price"],
            "quantity": 10,
            "engineSnapshotJson": Json(snapshot),
            "engineVersion": PRICING_ENGINE_VERSION
        })
        
        # 4. Update the Material
        await db.material.update(where={"id": mat.id}, data={"pricePerGram": 5.0})
        
        # 5. Reload quote
        reloaded_quote = await db.quotelineitem.find_unique(where={"id": quote.id})
        
        # 6. Assert snapshot has original values
        snap_json = json.loads(reloaded_quote.engineSnapshotJson) if isinstance(reloaded_quote.engineSnapshotJson, str) else reloaded_quote.engineSnapshotJson
        
        self.assertEqual(snap_json["resolved"]["material"]["pricePerGram"], 2.5)
        self.assertEqual(snap_json["result"]["break_down"]["material_cost"], result["break_down"]["material_cost"])
        
        # Verify it's different from current DB material
        current_mat = await db.material.find_unique(where={"id": mat.id})
        self.assertNotEqual(snap_json["resolved"]["material"]["pricePerGram"], current_mat.pricePerGram)
        
        # Clean up
        await db.quotelineitem.delete(where={"id": quote.id})
        await db.material.delete(where={"id": mat.id})
