"""Metorite 1559: a staff quote's parts were saved with no material.

The New quote builder sends materialId 'PLA' (a name). /pricing/calculate
matches a material by id or name, so the part was priced as PLA, but
POST /api/quotes/ linked only a UUID and dropped the name: the line, the
customer's quote and the order made on accept had no material.

Pins: a name links the material it names (the same lookup pricing uses), a
real id links, an unknown material is a 422 that creates nothing (not part of
the batch), and an omitted material stays unlinked as before. Mocked DB, no
network.
"""
import os
import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

os.environ.setdefault("JWT_SECRET_KEY", "ci-test-secret-not-for-production-use")

from httpx import ASGITransport, AsyncClient  # noqa: E402

from app.api.routes.auth import get_current_user  # noqa: E402
from main import app  # noqa: E402

STAFF = {"id": "55555555-5555-5555-5555-555555555555", "email": "staff@example.com", "role": "internal"}
PLA = SimpleNamespace(id="aaaaaaaa-0000-0000-0000-000000000001", name="PLA")
PETG = SimpleNamespace(id="aaaaaaaa-0000-0000-0000-000000000002", name="PETG")
OLD = SimpleNamespace(id="aaaaaaaa-0000-0000-0000-000000000003", name="Retired resin")


def part(**kw):
    base = {"calculatedPrice": 100.0, "quantity": 1, "status": "draft"}
    base.update(kw)
    return base


class _Base(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        app.dependency_overrides[get_current_user] = lambda: STAFF
        self.created = []
        created = self.created

        class Tx:
            async def __aenter__(self):
                tx = MagicMock()

                async def create(data, include=None):
                    created.append(data)
                    return SimpleNamespace(id=f"id-{len(created)}")

                tx.quotelineitem.create = create
                tx.quotelineitem.update_many = AsyncMock(return_value=0)
                return tx

            async def __aexit__(self, *a):
                return False

        self.db = MagicMock()
        self.db.tx = MagicMock(return_value=Tx())
        # Only the inactive material is found by id outside the active list.
        self.db.material.find_unique = AsyncMock(side_effect=lambda where: OLD if where["id"] == OLD.id else None)
        self.db.customer.create = AsyncMock(return_value=SimpleNamespace(id="44444444-4444-4444-4444-444444444444"))
        self.db.customer.find_unique = AsyncMock(return_value=None)
        self.db.customer.find_first = AsyncMock(return_value=None)

    def tearDown(self):
        app.dependency_overrides.pop(get_current_user, None)

    async def post(self, body):
        with patch("app.api.routes.quotes.db", self.db), \
             patch("app.api.routes.quotes.get_active_materials", AsyncMock(return_value=[PLA, PETG]), create=True), \
             patch("app.api.routes.quotes._serialize_line_item", side_effect=lambda i, **k: {"id": i.id}):
            async with AsyncClient(transport=ASGITransport(app=app), base_url="http://t") as c:
                return await c.post("/api/quotes/", json=body)


class CreateLinksMaterialTests(_Base):
    async def test_a_material_name_links_the_material_it_names(self):
        r = await self.post([part(materialId="PLA", configJson={"fileName": "gear.stl"}),
                             part(materialId="petg")])
        self.assertEqual(r.status_code, 201, r.text)
        self.assertEqual(self.created[0].get("material"), {"connect": {"id": PLA.id}})
        self.assertEqual(self.created[1].get("material"), {"connect": {"id": PETG.id}}, "matched like pricing: any case")

    async def test_a_material_id_links(self):
        r = await self.post([part(materialId=PETG.id)])
        self.assertEqual(r.status_code, 201, r.text)
        self.assertEqual(self.created[0].get("material"), {"connect": {"id": PETG.id}})

    async def test_an_inactive_materials_id_still_links(self):
        r = await self.post([part(materialId=OLD.id)])
        self.assertEqual(r.status_code, 201, r.text)
        self.assertEqual(self.created[0].get("material"), {"connect": {"id": OLD.id}})

    async def test_an_unknown_material_refuses_the_whole_quote(self):
        contact = {"name": "Ravi", "email": "ravi@example.com"}
        r = await self.post([part(materialId="PLA", customerContact=contact),
                             part(materialId="Unobtainium", configJson={"fileName": "bracket.stl"}, customerContact=contact)])
        self.assertEqual(r.status_code, 422, r.text)
        self.assertEqual(r.json()["detail"], "Material 'Unobtainium' doesn't exist. Choose a material for bracket.stl.")
        self.assertEqual(self.created, [], "no part of the batch is saved")
        self.db.tx.assert_not_called()
        self.db.customer.create.assert_not_awaited()

    async def test_an_unknown_material_id_is_refused_too(self):
        r = await self.post([part(materialId="aaaaaaaa-0000-0000-0000-00000000dead")])
        self.assertEqual(r.status_code, 422, r.text)
        self.assertIn("Choose a material for this part.", r.json()["detail"])
        self.assertEqual(self.created, [])

    async def test_no_material_keeps_the_line_without_one(self):
        r = await self.post([part(), part(materialId=""), part(materialId=None)])
        self.assertEqual(r.status_code, 201, r.text)
        self.assertEqual(len(self.created), 3)
        for data in self.created:
            self.assertNotIn("material", data)


class PatchLinksMaterialTests(_Base):
    async def patch_(self, body):
        current = SimpleNamespace(id="q1", status="draft", orderId=None, order=None, configJson={"fileName": "gear.stl"})
        self.db.quotelineitem.find_unique = AsyncMock(return_value=current)
        self.db.quotelineitem.update = AsyncMock(return_value=SimpleNamespace(id="q1", orderId=None, status="draft"))
        with patch("app.api.routes.quotes.db", self.db), \
             patch("app.api.routes.quotes.get_active_materials", AsyncMock(return_value=[PLA, PETG]), create=True), \
             patch("app.api.routes.quotes._serialize_line_item", side_effect=lambda i, **k: {"id": i.id}):
            async with AsyncClient(transport=ASGITransport(app=app), base_url="http://t") as c:
                return await c.patch("/api/quotes/q1", json=body)

    async def test_a_material_name_links_on_edit(self):
        r = await self.patch_({"materialId": "PLA"})
        self.assertEqual(r.status_code, 200, r.text)
        data = self.db.quotelineitem.update.await_args.kwargs["data"]
        self.assertEqual(data["material"], {"connect": {"id": PLA.id}})

    async def test_an_unknown_material_on_edit_is_refused_not_dropped(self):
        r = await self.patch_({"materialId": "Unobtainium"})
        self.assertEqual(r.status_code, 422, r.text)
        self.assertEqual(r.json()["detail"], "Material 'Unobtainium' doesn't exist. Choose a material for gear.stl.")
        self.db.quotelineitem.update.assert_not_awaited()

    async def test_clearing_the_material_still_unlinks_it(self):
        r = await self.patch_({"materialId": None})
        self.assertEqual(r.status_code, 200, r.text)
        data = self.db.quotelineitem.update.await_args.kwargs["data"]
        self.assertEqual(data["material"], {"disconnect": True})


if __name__ == "__main__":
    unittest.main()
