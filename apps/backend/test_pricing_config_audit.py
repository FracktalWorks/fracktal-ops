import unittest
from typing import cast, Any
import uuid
from httpx import AsyncClient
from httpx._transports.asgi import ASGITransport
from main import app
from app.api.core.db import db
from app.api.routes.auth import create_access_token

from local_db_guard import connect_fresh, require_local_database


def setUpModule():
    # Writes real rows: refuse anything but a local database (see local_db_guard).
    require_local_database()


class TestPricingConfigAudit(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        await connect_fresh(db)
        self.staff_user = await db.user.create(data={
            "id": str(uuid.uuid4()),
            "email": f"staff_{uuid.uuid4()}@example.com",
            "role": "internal", "passwordHash": "test-hash-not-a-real-password",
            "name": "Audit Test User"
        })
        self.staff_token = create_access_token(data={"sub": self.staff_user.id, "role": "internal"})
        self.headers = {"Authorization": f"Bearer {self.staff_token}"}
        # No global audit wipe here: get_latest_audit() already filters by
        # this test's own freshly created staff user, so other rows can't
        # interfere. The unscoped delete_many() that used to sit here would
        # erase the whole real audit trail on any database it ran against.

    async def asyncTearDown(self):
        # Remove only what this test created: its user's audit rows first
        # (they reference the user), then the user itself.
        try:
            await db.engineconfigaudit.delete_many(where={"userId": self.staff_user.id})
        except Exception:
            pass
        try:
            await db.user.delete(where={"id": self.staff_user.id})
        except Exception:
            pass
        if db.is_connected():
            await db.disconnect()

    async def get_latest_audit(self, action: str, scope: str, key: str):
        audits = await db.engineconfigaudit.find_many(
            where={"userId": self.staff_user.id, "action": action},
            order=[{"createdAt": "desc"}, {"id": "desc"}]
        )
        for audit in audits:
            if not audit.changes:
                continue
            has_match = any(
                change.get("scope") == scope and change.get("key") == key
                for change in audit.changes
            )
            if has_match:
                return audit
        return None

    async def test_material_audit(self):
        async with AsyncClient(base_url="http://test", transport=ASGITransport(app)) as ac:
            # 1. Create
            res = await ac.post("/api/internal/materials/", headers=self.headers, json={
                "name": f"Test Material {uuid.uuid4()}",
                "colors": ["Black"],
                "pricePerGram": 50
            })
            self.assertEqual(res.status_code, 201, res.text)
            mat_id = res.json()["material"]["id"]
            mat_name = res.json()["material"]["name"]
            
            audit = await self.get_latest_audit("create", "Material", mat_name)
            self.assertIsNotNone(audit)
            self.assertEqual(audit.action, "create")
            self.assertEqual(audit.userId, self.staff_user.id)
            changes = audit.changes
            self.assertEqual(changes[0]["scope"], "Material")
            self.assertEqual(changes[0]["key"], mat_name)
            self.assertIsNone(changes[0]["oldValue"])
            self.assertIn("pricePerGram", changes[0]["newValue"])

            # 2. Update
            res = await ac.patch(f"/api/internal/materials/{mat_id}", headers=self.headers, json={
                "pricePerGram": 60
            })
            self.assertEqual(res.status_code, 200, res.text)
            
            audit = await self.get_latest_audit("update", "Material", f"{mat_name}.pricePerGram")
            self.assertIsNotNone(audit)
            self.assertEqual(audit.action, "update")
            changes = audit.changes
            self.assertEqual(changes[0]["scope"], "Material")
            self.assertEqual(changes[0]["key"], f"{mat_name}.pricePerGram")
            self.assertEqual(changes[0]["oldValue"], 50)
            self.assertEqual(changes[0]["newValue"], 60)

            # 3. Delete
            res = await ac.delete(f"/api/internal/materials/{mat_id}", headers=self.headers)
            self.assertEqual(res.status_code, 200, res.text)
            
            audit = await self.get_latest_audit("delete", "Material", mat_name)
            self.assertIsNotNone(audit)
            self.assertEqual(audit.action, "delete")
            changes = audit.changes
            self.assertEqual(changes[0]["scope"], "Material")
            self.assertEqual(changes[0]["key"], mat_name)
            self.assertEqual(changes[0]["oldValue"]["pricePerGram"], 60)
            self.assertIsNone(changes[0]["newValue"])

    async def test_machine_audit(self):
        # Create process first
        process_res = await db.process.create(data={
            "id": str(uuid.uuid4()),
            "name": f"Proc {uuid.uuid4()}",
            "family": "fdm"
        })
        
        async with AsyncClient(base_url="http://test", transport=ASGITransport(app)) as ac:
            name = f"Test Machine {uuid.uuid4()}"
            res = await ac.post("/api/internal/machines/", headers=self.headers, json={
                "name": name,
                "model": "Mk3",
                "buildVolumeX": 250,
                "buildVolumeY": 210,
                "buildVolumeZ": 210,
                "nozzleSizeMm": 0.4,
                "costPerHour": 100,
                "family": "fdm",
                "processId": process_res.id
            })
            self.assertEqual(res.status_code, 201, res.text)
            machine_id = res.json()["machine"]["id"]
            
            audit = await self.get_latest_audit("create", "Machine", name)
            self.assertIsNotNone(audit)
            self.assertEqual(audit.action, "create")
            changes = audit.changes
            self.assertEqual(changes[0]["scope"], "Machine")
            self.assertEqual(changes[0]["key"], name)
            
            res = await ac.patch(f"/api/internal/machines/{machine_id}", headers=self.headers, json={
                "costPerHour": 150
            })
            self.assertEqual(res.status_code, 200, res.text)
            
            audit = await self.get_latest_audit("update", "Machine", f"{name}.costPerHour")
            self.assertIsNotNone(audit)
            self.assertEqual(audit.action, "update")
            changes = audit.changes
            self.assertEqual(changes[0]["scope"], "Machine")
            self.assertEqual(changes[0]["key"], f"{name}.costPerHour")
            
            res = await ac.delete(f"/api/internal/machines/{machine_id}", headers=self.headers)
            self.assertEqual(res.status_code, 200, res.text)
            
            audit = await self.get_latest_audit("delete", "Machine", name)
            self.assertIsNotNone(audit)
            self.assertEqual(audit.action, "delete")
            changes = audit.changes
            self.assertEqual(changes[0]["scope"], "Machine")
            self.assertEqual(changes[0]["key"], name)
            
        await db.process.delete(where={"id": process_res.id})

    async def test_process_audit(self):
        async with AsyncClient(base_url="http://test", transport=ASGITransport(app)) as ac:
            name = f"Test Process {uuid.uuid4()}"
            res = await ac.post("/api/internal/processes/", headers=self.headers, json={
                "name": name,
                "family": "fdm",
                "multiplier": 1.2
            })
            self.assertEqual(res.status_code, 201, res.text)
            proc_id = res.json()["process"]["id"]
            
            audit = await self.get_latest_audit("create", "Process", name)
            self.assertIsNotNone(audit)
            self.assertEqual(audit.action, "create")
            changes = audit.changes
            self.assertEqual(changes[0]["scope"], "Process")
            self.assertEqual(changes[0]["key"], name)
            
            res = await ac.patch(f"/api/internal/processes/{proc_id}", headers=self.headers, json={
                "multiplier": 1.5
            })
            self.assertEqual(res.status_code, 200, res.text)
            
            audit = await self.get_latest_audit("update", "Process", f"{name}.multiplier")
            self.assertIsNotNone(audit)
            self.assertEqual(audit.action, "update")
            changes = audit.changes
            self.assertEqual(changes[0]["scope"], "Process")
            self.assertEqual(changes[0]["key"], f"{name}.multiplier")
            
            res = await ac.delete(f"/api/internal/processes/{proc_id}", headers=self.headers)
            self.assertEqual(res.status_code, 200, res.text)
            
            audit = await self.get_latest_audit("delete", "Process", name)
            self.assertIsNotNone(audit)
            self.assertEqual(audit.action, "delete")
            changes = audit.changes
            self.assertEqual(changes[0]["scope"], "Process")
            self.assertEqual(changes[0]["key"], name)

    async def test_precision_audit(self):
        async with AsyncClient(base_url="http://test", transport=ASGITransport(app)) as ac:
            name = f"Test Precision {uuid.uuid4()}"
            res = await ac.post("/api/internal/precision/", headers=self.headers, json={
                "name": name,
                "sizeInMm": 0.25,
                "multiplier": 1.0
            })
            self.assertEqual(res.status_code, 201, res.text)
            prec_id = res.json()["precisionLevel"]["id"]
            
            audit = await self.get_latest_audit("create", "Precision", name)
            self.assertIsNotNone(audit)
            self.assertEqual(audit.action, "create")
            changes = audit.changes
            self.assertEqual(changes[0]["scope"], "Precision")
            self.assertEqual(changes[0]["key"], name)
            
            res = await ac.patch(f"/api/internal/precision/{prec_id}", headers=self.headers, json={
                "sizeInMm": 0.3
            })
            self.assertEqual(res.status_code, 200, res.text)
            
            audit = await self.get_latest_audit("update", "Precision", f"{name}.layerHeightMm")
            self.assertIsNotNone(audit)
            self.assertEqual(audit.action, "update")
            changes = audit.changes
            self.assertEqual(changes[0]["scope"], "Precision")
            self.assertEqual(changes[0]["key"], f"{name}.layerHeightMm")
            
            res = await ac.delete(f"/api/internal/precision/{prec_id}", headers=self.headers)
            self.assertEqual(res.status_code, 200, res.text)
            
            audit = await self.get_latest_audit("delete", "Precision", name)
            self.assertIsNotNone(audit)
            self.assertEqual(audit.action, "delete")
            changes = audit.changes
            self.assertEqual(changes[0]["scope"], "Precision")
            self.assertEqual(changes[0]["key"], name)

    async def test_infill_audit(self):
        async with AsyncClient(base_url="http://test", transport=ASGITransport(app)) as ac:
            label = f"Test Infill {uuid.uuid4()}"
            res = await ac.post("/api/internal/infill/", headers=self.headers, json={
                "label": label,
                "percent": 25
            })
            self.assertEqual(res.status_code, 201, res.text)
            infill_id = res.json()["infillOption"]["id"]
            
            audit = await self.get_latest_audit("create", "Infill", label)
            self.assertIsNotNone(audit)
            self.assertEqual(audit.action, "create")
            changes = audit.changes
            self.assertEqual(changes[0]["scope"], "Infill")
            self.assertEqual(changes[0]["key"], label)
            
            res = await ac.patch(f"/api/internal/infill/{infill_id}", headers=self.headers, json={
                "percent": 30
            })
            self.assertEqual(res.status_code, 200, res.text)
            
            audit = await self.get_latest_audit("update", "Infill", f"{label}.percent")
            self.assertIsNotNone(audit)
            self.assertEqual(audit.action, "update")
            changes = audit.changes
            self.assertEqual(changes[0]["scope"], "Infill")
            self.assertEqual(changes[0]["key"], f"{label}.percent")
            
            res = await ac.delete(f"/api/internal/infill/{infill_id}", headers=self.headers)
            self.assertEqual(res.status_code, 200, res.text)
            
            audit = await self.get_latest_audit("delete", "Infill", label)
            self.assertIsNotNone(audit)
            self.assertEqual(audit.action, "delete")
            changes = audit.changes
            self.assertEqual(changes[0]["scope"], "Infill")
            self.assertEqual(changes[0]["key"], label)

if __name__ == "__main__":
    unittest.main()
