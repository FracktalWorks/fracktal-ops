"""Values only the server owns are not taken from the client.

- Checkout delivery is 'pickup' or 'courier', the two the checkout offers. Any
  other value is a 422, so no order is made with an uncharged delivery method.
- /pricing/calculate honours an explicit machineId for staff only; anyone else
  is auto-selected (build volume, print temperature, material qualification).
- POST /projects/ stores the default status for a non-staff caller, as
  PATCH /projects/{id} already does.
Mocked DB, no network.
"""
import io
import os
import unittest
import uuid
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

os.environ.setdefault("JWT_SECRET_KEY", "ci-test-secret-not-for-production-use")

import trimesh  # noqa: E402
from httpx import ASGITransport, AsyncClient  # noqa: E402
from prisma.enums import ProcessFamily  # noqa: E402

from main import app  # noqa: E402
from app.api.routes.auth import get_current_user_optional  # noqa: E402
from app.services import reference_cache  # noqa: E402

STAFF = {"id": "staff-1", "role": "internal", "email": "staff@example.com"}
CUSTOMER = {"id": "cust-1", "role": "customer", "email": "me@example.com"}


class _AsUser:
    def _as(self, user):
        app.dependency_overrides[get_current_user_optional] = lambda: user

    def tearDown(self):
        app.dependency_overrides.pop(get_current_user_optional, None)


# ── B5: checkout delivery method ────────────────────────────────────────────

def _checkout_body(method):
    return {
        "customer": {"fullName": "A Customer", "email": "me@example.com", "phone": "1111111111"},
        "delivery": {"method": method, "address": {"line1": "x", "city": "y", "state": "z", "postalCode": "560001"}},
        "payment": {"method": "bank_transfer"},
        "cart": [{"quoteLineId": str(uuid.uuid4()), "quantity": 1}],
    }


class CheckoutDeliveryMethod(_AsUser, unittest.IsolatedAsyncioTestCase):
    async def _checkout(self, method):
        self._as(None)
        order = MagicMock(id="o1", orderNumber="FW-1", projectId=None)
        with patch("app.api.routes.customer.review_before_payment", AsyncMock(return_value=False)), \
             patch("app.api.routes.customer.db") as db, \
             patch("app.api.routes.customer.alert_team", AsyncMock()), \
             patch("app.services.email.send_email_async", AsyncMock()), \
             patch("app.services.orders.create_order_from_quote_lines", new_callable=AsyncMock) as create:
            db.customer.find_first = AsyncMock(return_value=None)
            db.customer.create = AsyncMock(return_value=MagicMock(id="c1", email="me@example.com"))
            db.quotelineitem.find_many = AsyncMock(return_value=[])
            db.order.find_unique = AsyncMock(return_value=order)
            create.return_value = {"order": order, "orderId": "o1", "orderNumber": "FW-1",
                                   "subtotal": 100.0, "taxAmount": 18.0, "totalAmount": 118.0}
            async with AsyncClient(transport=ASGITransport(app=app), base_url="http://t") as c:
                r = await c.post("/api/customers/checkout", json=_checkout_body(method))
        return r, create

    async def test_express_is_refused_before_anything_is_written(self):
        r, create = await self._checkout("express")
        self.assertEqual(r.status_code, 422, r.text)
        create.assert_not_awaited()

    async def test_pickup_still_checks_out(self):
        r, create = await self._checkout("pickup")
        self.assertEqual(r.status_code, 201, r.text)
        self.assertEqual(create.await_args.kwargs["delivery_method"], "pickup")


# ── B6: explicit machineId on /pricing/calculate ────────────────────────────

CHEAP = SimpleNamespace(id="m-cheap", name="Julia 250", family=ProcessFamily.fdm, costPerHour=1.0,
                        slicerPrinterId="julia_250", buildVolumeX=250, buildVolumeY=250, buildVolumeZ=250)
FITTED = {"id": "m-volterra", "name": "Volterra 300 ALF", "costPerHour": 220.0,
          "slicerPrinterId": "volterra_300_alf", "buildVolumeMm": [300, 300, 400]}
_CACHE_KEYS = ("materials", "processes", "precision_options", "parameter_sets", "machines", "machine_materials")


def _stl(extents) -> bytes:
    buf = io.BytesIO()
    trimesh.creation.box(extents=extents).export(buf, file_type="stl")
    return buf.getvalue()


class CalculateMachineChoice(_AsUser, unittest.IsolatedAsyncioTestCase):
    async def _calculate(self, user):
        self._as(user)
        uploaded_file = MagicMock(
            id=str(uuid.uuid4()), fileUrl="http://example.com/api/files/quote/x.stl", originalName="part.stl",
            boundingBoxX=50.0, boundingBoxY=40.0, boundingBoxZ=30.0, geometryHash="h",
        )
        process = MagicMock(id="proc-fdm", family=ProcessFamily.fdm, multiplier=1.0)
        pla = MagicMock(id="mat-pla", family=ProcessFamily.fdm, pricePerGram=2.0, density=1.24,
                        slicerMaterialKey="pla", marginPercent=None, pricePerArea=None, startupCostBase=None,
                        machineCostPerHour=None, printTemperatureC=210.0)
        pla.name = "PLA"
        sent = {}

        class FakeSlicer:
            async def __aenter__(self): return self
            async def __aexit__(self, *a): return False
            async def post(self, url, *a, **kw):
                sent.update(kw.get("data") or {})
                resp = MagicMock(status_code=200)
                resp.json.return_value = {"geometry": {"volumeMm3": 1000.0}, "slicer": {"printTimeSeconds": 600, "filamentGrams": 10.0}}
                return resp

        config = {"settings": {"DFM_MIN_SCORE": 30.0}, "dfmRules": {}, "processParams": {}, "charges": []}
        price = {"unit_price": 300.0, "total_price": 300.0, "shipping_price": 0.0, "calculatedPrice": 300.0,
                 "minimumApplied": False, "break_down": {"material_cost": 50.0, "machineTime_price": 80.0,
                                                         "support_cost": 0.0, "post_processing_cost": 150.0}}
        select = AsyncMock(return_value=dict(FITTED))
        priced = MagicMock(return_value=price)
        with patch("app.api.routes.pricing.db") as db, \
             patch("app.services.reference_cache.db") as ref_db, \
             patch("app.api.routes.pricing.storage_service.get_file_content", return_value=(_stl([50, 40, 30]), None, 200)), \
             patch("app.api.routes.pricing.httpx.AsyncClient", return_value=FakeSlicer()), \
             patch("app.api.routes.pricing.calculate_price", new=priced), \
             patch("app.api.routes.pricing.machine_selection.select_machine", new=select), \
             patch("app.services.dfm_engine.analyze_with_dfm_engine", new=AsyncMock(return_value={"printability_score": 0.9})), \
             patch("app.services.config.get_config", new=AsyncMock(return_value=config)):
            db.uploadedfile.find_unique = AsyncMock(return_value=uploaded_file)
            db.uploadedfile.update = AsyncMock()
            db.quotelineitem.create = AsyncMock(return_value=MagicMock(id=str(uuid.uuid4())))
            ref_db.process.find_many = AsyncMock(return_value=[process])
            ref_db.material.find_many = AsyncMock(return_value=[pla])
            ref_db.precisionoption.find_many = AsyncMock(return_value=[])
            ref_db.parameterset.find_many = AsyncMock(return_value=[])
            ref_db.machinematerial.find_many = AsyncMock(return_value=[])
            ref_db.machine.find_many = AsyncMock(return_value=[CHEAP])
            for key in _CACHE_KEYS:
                reference_cache.invalidate(key)
            try:
                async with AsyncClient(transport=ASGITransport(app=app), base_url="http://t") as client:
                    res = await client.post("/api/pricing/calculate", json={
                        "uploadedFileId": uploaded_file.id,
                        "config": {"processId": "proc-fdm", "materialId": "mat-pla", "machineId": CHEAP.id,
                                   "quantity": 1, "infillPercent": 20.0},
                    })
            finally:
                for key in _CACHE_KEYS:
                    reference_cache.invalidate(key)
        return res, select, sent, priced

    async def test_a_guests_machine_pick_is_ignored(self):
        res, select, sent, priced = await self._calculate(None)
        self.assertEqual(res.status_code, 200, res.text)
        select.assert_awaited_once()
        self.assertEqual(sent.get("printerId"), "volterra_300_alf")
        payload = priced.call_args.args[0]
        self.assertEqual(payload["resolvedMachine"]["id"], FITTED["id"])
        self.assertIsNone(payload["config"]["machineId"])

    async def test_a_customers_machine_pick_is_ignored(self):
        res, select, sent, priced = await self._calculate(CUSTOMER)
        self.assertEqual(res.status_code, 200, res.text)
        select.assert_awaited_once()
        self.assertEqual(priced.call_args.args[0]["resolvedMachine"]["id"], FITTED["id"])

    async def test_staff_still_get_the_machine_they_chose(self):
        res, select, sent, priced = await self._calculate(STAFF)
        self.assertEqual(res.status_code, 200, res.text)
        select.assert_not_awaited()
        self.assertEqual(sent.get("printerId"), "julia_250")
        self.assertEqual(priced.call_args.args[0]["resolvedMachine"]["id"], CHEAP.id)


# ── B7: status on POST /projects/ ───────────────────────────────────────────

class CreateProjectStatus(_AsUser, unittest.IsolatedAsyncioTestCase):
    async def _create(self, user, status):
        self._as(user)
        created = SimpleNamespace(id=str(uuid.uuid4()), userId=None, name="P", items=[])
        db = MagicMock()
        db.project.create = AsyncMock(return_value=created)
        with patch("app.api.routes.projects.db", db):
            async with AsyncClient(transport=ASGITransport(app=app), base_url="http://t") as c:
                r = await c.post("/api/projects/", json={"name": "P", "status": status, "items": []})
        return r, db.project.create.await_args.kwargs["data"]

    async def test_guest_cannot_create_an_accepted_project(self):
        r, data = await self._create(None, "quote_accepted")
        self.assertEqual(r.status_code, 201, r.text)
        self.assertEqual(data["status"], "configuring")

    async def test_customer_cannot_choose_the_status_either(self):
        r, data = await self._create(CUSTOMER, "needs_help")
        self.assertEqual(r.status_code, 201, r.text)
        self.assertEqual(data["status"], "configuring")

    async def test_staff_still_set_the_status(self):
        r, data = await self._create(STAFF, "quote_accepted")
        self.assertEqual(r.status_code, 201, r.text)
        self.assertEqual(data["status"], "quote_accepted")


if __name__ == "__main__":
    unittest.main()
