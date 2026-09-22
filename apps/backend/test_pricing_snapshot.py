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

    async def test_snapshot_features(self):
        # 1. Immutability Test
        mat = await db.material.create(data={
            "name": f"Snapshot Test Material {uuid.uuid4()}",
            "family": "fdm",
            "pricePerGram": 2.5,
            "density": 1.25,
            "colors": ["Black"]
        })
        
        payload = {
            "config": {"quantity": 10},
            "resolvedMaterial": mat.model_dump(),
            "slicer": {"filamentGrams": 50},
            "geometry": {}
        }
        result = calculate_price(payload)
        
        snapshot = build_engine_snapshot(payload, result)
        from prisma import Json
        quote = await db.quotelineitem.create(data={
            "calculatedPrice": result["unit_price"],
            "quantity": 10,
            "engineSnapshotJson": Json(snapshot),
            "engineVersion": PRICING_ENGINE_VERSION,
            "status": "draft"
        })
        
        await db.material.update(where={"id": mat.id}, data={"pricePerGram": 5.0})
        reloaded_quote = await db.quotelineitem.find_unique(where={"id": quote.id})
        snap_json = json.loads(reloaded_quote.engineSnapshotJson) if isinstance(reloaded_quote.engineSnapshotJson, str) else reloaded_quote.engineSnapshotJson
        self.assertEqual(snap_json["resolved"]["material"]["pricePerGram"], 2.5)
        current_mat = await db.material.find_unique(where={"id": mat.id})
        self.assertNotEqual(snap_json["resolved"]["material"]["pricePerGram"], current_mat.pricePerGram)

        # 2. Manual PATCH Invalidates Snapshot Test
        from app.api.routes.quotes import update_quote_line_item, QuoteLineItemUpdate
        body = QuoteLineItemUpdate(calculatedPrice=200.0)
        updated = await update_quote_line_item(quote.id, body)
        reloaded = await db.quotelineitem.find_unique(where={"id": quote.id})
        self.assertEqual(reloaded.calculatedPrice, 200.0)
        self.assertIsNone(reloaded.engineSnapshotJson)
        self.assertIsNone(reloaded.engineVersion)
        
        # Test non-price field doesn't invalidate
        await db.quotelineitem.update(where={"id": quote.id}, data={
            "engineSnapshotJson": Json({"total_price": 200.0}),
            "engineVersion": "1.0"
        })
        body_notes = QuoteLineItemUpdate(internalNotes="test note")
        await update_quote_line_item(quote.id, body_notes)
        reloaded2 = await db.quotelineitem.find_unique(where={"id": quote.id})
        self.assertEqual(reloaded2.internalNotes, "test note")
        self.assertIsNotNone(reloaded2.engineSnapshotJson)

        # 3. Non-FDM Process Params Test
        proc_id = str(uuid.uuid4())
        proc = await db.process.create(data={
            "id": proc_id,
            "name": f"SLA Process {proc_id}",
            "family": "sla",
            "isActive": True,
        })
        param = await db.processparameter.create(data={
            "processId": proc.id,
            "key": "sla_resin_cost_multiplier",
            "value": 1.5,
            "description": "SLA Resin Multiplier"
        })
        
        payload2 = {
            "config": {"quantity": 1},
            "resolvedProcess": proc.model_dump(),
            "resolvedConfig": {
                "processParams": {"sla": [param.model_dump()]}
            }
        }
        result2 = {"unit_price": 10.0, "total_price": 10.0}
        snapshot2 = build_engine_snapshot(payload2, result2)
        
        self.assertIn("processParams", snapshot2["resolved"])
        self.assertIn("sla_resin_cost_multiplier", snapshot2["resolved"]["processParams"])
        self.assertEqual(snapshot2["resolved"]["processParams"]["sla_resin_cost_multiplier"], 1.5)
        
        # Clean up all
        await db.processparameter.delete(where={"id": param.id})
        await db.process.delete(where={"id": proc.id})
        await db.quotelineitem.delete(where={"id": quote.id})
        await db.material.delete(where={"id": mat.id})
