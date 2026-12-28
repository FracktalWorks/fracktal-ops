"""
Customers see quote lines only through quotes.py's customer serialiser.

GET /api/customers/orders/{id} and GET /api/support-requests/{id} used to
return the raw quote-line rows to the order's / project's own customer:
cost breakdown (materialCost...), staff internalNotes, engineSnapshotJson
(margin %, machine rates), configJson, slicerJson, and draft revisions that
were never sent. Staff responses are unchanged.

Also: a guest checkout whose email already has a stored Customer row got
that row's name/phone/company (and id) back in the response.

All DB access is mocked. No live database.
"""

import json
import os
import unittest
import uuid
from datetime import datetime, timezone
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

os.environ.setdefault("JWT_SECRET_KEY", "ci-test-secret-not-for-production-use")

from fastapi.encoders import jsonable_encoder
from httpx import ASGITransport, AsyncClient

from app.api.routes.auth import get_current_user, get_current_user_optional
from app.api.routes.projects import _issue_project_token, PROJECT_TOKEN_HEADER
from prisma.enums import ProjectStatus
from prisma.models import UploadedFile
from main import app


class _Row(SimpleNamespace):
    """A row that dict() can read, like a Prisma model."""
    def __iter__(self):
        return iter(vars(self).items())


NOW = datetime(2026, 12, 1, 10, 0, 0, tzinfo=timezone.utc)
OWNER_ID = "user-owner-1"
SENT_ID = "ql-sent-1"
DRAFT_ID = "ql-draft-1"

# What the DFM check measured on the draft's part (dfm_findings.summarize turns
# this into "Mesh is not watertight ..." for the staff order page).
DRAFT_DFM = {
    "manifold": {"is_watertight": False, "boundary_edge_count": 214, "hole_count": 3,
                 "non_manifold_edge_count": 0, "has_inverted_normals": False},
    "printability_score": 0.61,
}


def _uploaded_file():
    # A real Prisma row, as get_order's items.quoteLine.uploadedFile include returns it.
    return UploadedFile.model_construct(
        id="uf-1", originalName="part.stl", fileUrl="gs://private-bucket/models/abc.stl",
        fileSizeBytes=1024, fileType="stl", geometryHash="file-hash-secret",
        analysisStatus="done", uploadedAt=NOW, retentionCheckedAt=NOW,
    )


def _sent_line():
    return _Row(
        id=SENT_ID, status="sent", sentAt=NOW, createdAt=NOW, quantity=1,
        calculatedPrice=1500.0, taxAmount=270.0, shippingPrice=0.0,
        materialCost=111.0, machineTimeCost=222.0, supportCost=33.0, laborCost=44.0,
        internalNotes="sent-staff-note", statusActorId="staff-1",
        engineSnapshotJson={"marginPercent": 30, "machineRate": 450},
        configJson={"rotationXDeg": 0}, slicerJson={"printTimeSeconds": 3600},
        dfmAnalysisJson=None, geometryHash="hash-1",
        uploadedFileId="uf-1", uploadedFile=_uploaded_file(),
    )


def _draft_line():
    return _Row(
        id=DRAFT_ID, status="draft", sentAt=None, createdAt=NOW, quantity=1,
        calculatedPrice=999.0, taxAmount=0.0, shippingPrice=0.0,
        materialCost=77.0, machineTimeCost=88.0, supportCost=0.0, laborCost=0.0,
        internalNotes="secret-note", statusActorId="staff-1",
        engineSnapshotJson={"marginPercent": 40},
        configJson={"rotationXDeg": 90, "rotationYDeg": 45, "rotationZDeg": 15},
        slicerJson={}, dfmAnalysisJson=DRAFT_DFM, geometryHash="hash-2",
    )


def _dump(res) -> str:
    # What FastAPI sends: jsonable_encoder, as for the route's plain-dict return.
    return json.dumps(jsonable_encoder(res))


def _dumped(line):
    # Prisma's model_dump turns nested relations into dicts too.
    d = dict(line)
    if getattr(line, "uploadedFile", None) is not None:
        d["uploadedFile"] = line.uploadedFile.model_dump()
    return d


def _order():
    sent, draft = _sent_line(), _draft_line()
    item_sent = SimpleNamespace(id="item-1", quoteLine=sent)
    item_draft = SimpleNamespace(id="item-2", quoteLine=draft)

    def model_dump():
        return {
            "id": "order-1", "userId": OWNER_ID, "orderNumber": "FW-1", "status": "placed",
            "totalAmount": 1770.0, "subtotal": 1500.0, "deliveryCost": 0.0, "taxAmount": 270.0,
            "billingName": "Owner", "contactEmail": "owner@example.com",
            "customer": {"id": "cust-1", "name": "Owner", "email": "owner@example.com"},
            "items": [
                {"id": "item-1", "quantity": 1, "unitPrice": 1500.0, "totalPrice": 1500.0,
                 "quoteLineId": SENT_ID, "quoteLine": _dumped(_sent_line())},
                {"id": "item-2", "quantity": 1, "unitPrice": 999.0, "totalPrice": 999.0,
                 "quoteLineId": DRAFT_ID, "quoteLine": _dumped(_draft_line())},
            ],
            "quoteLineItems": [dict(_sent_line()), dict(_draft_line())],
        }

    return SimpleNamespace(
        id="order-1", userId=OWNER_ID, orderNumber="FW-1", status="placed",
        paymentMethod="bank_transfer", reviewBeforePayment=False,
        totalAmount=1770.0, subtotal=1500.0, deliveryCost=0.0, taxAmount=270.0,
        createdAt=NOW, updatedAt=NOW, placedAt=NOW, sentToProductionAt=None, paidAt=None,
        customerId="cust-1", contactEmail="owner@example.com",
        customer=SimpleNamespace(id="cust-1", name="Owner", email="owner@example.com", phone=None,
                                 company=None, address=None, city=None, state=None, pincode=None, country=None),
        items=[item_sent, item_draft],
        quoteLineItems=[sent, draft],
        adjustments=[],
        model_dump=model_dump,
    )


class GetOrderQuoteLinesTests(unittest.IsolatedAsyncioTestCase):
    async def _get(self, user):
        from app.api.routes import customer
        db_mock = MagicMock()
        db_mock.order.find_unique = AsyncMock(return_value=_order())
        db_mock.activitylog.find_first = AsyncMock(return_value=None)
        with patch.object(customer, "db", db_mock), \
             patch("app.api.routes.customer._latest_payment_record", AsyncMock(return_value=None)), \
             patch("app.services.payments.service.get_payment_reconciliation", AsyncMock(return_value=[])):
            return await customer.get_order("order-1", current_user=user)

    async def test_owner_gets_customer_safe_lines_and_no_draft(self):
        res = await self._get({"id": OWNER_ID, "role": "customer", "email": "owner@example.com"})
        text = _dump(res)
        for leaked in ("secret-note", "sent-staff-note", "marginPercent", "machineRate",
                       "materialCost", "machineTimeCost", "laborCost", "engineSnapshotJson",
                       "configJson", "slicerJson", "statusActorId", DRAFT_ID):
            self.assertNotIn(leaked, text, leaked)
        # The sent line is still there with what the customer order page reads.
        self.assertEqual([q["id"] for q in res["quoteLineItems"]], [SENT_ID])
        self.assertEqual(res["quoteLineItems"][0]["status"], "sent")
        self.assertTrue(res["quoteLineItems"][0]["sentAt"])
        self.assertEqual(res["quoteLineItems"][0]["calculatedPrice"], 1500.0)
        items = {i["id"]: i for i in res["items"]}
        self.assertEqual(items["item-1"]["quoteLine"]["id"], SENT_ID)
        self.assertIsNone(items["item-2"]["quoteLine"])

    async def test_owner_gets_no_uploaded_file_row(self):
        res = await self._get({"id": OWNER_ID, "role": "customer", "email": "owner@example.com"})
        text = _dump(res)
        for leaked in ("file-hash-secret", "gs://", "retentionCheckedAt"):
            self.assertNotIn(leaked, text, leaked)
        line = {i["id"]: i for i in res["items"]}["item-1"]["quoteLine"]
        self.assertNotIn("uploadedFile", line)

    async def test_item_linked_to_a_draft_shows_nothing_of_the_draft(self):
        res = await self._get({"id": OWNER_ID, "role": "customer", "email": "owner@example.com"})
        item = {i["id"]: i for i in jsonable_encoder(res)["items"]}["item-2"]
        # As if the item had no line: no rotation, no DFM summary, no line id.
        self.assertIsNone(item["quoteLine"])
        self.assertIsNone(item["quoteLineId"])
        self.assertIsNone(item["rotationXDeg"])
        self.assertIsNone(item["rotationYDeg"])
        self.assertIsNone(item["rotationZDeg"])
        self.assertNotIn("dfmFindings", item)
        self.assertNotIn("watertight", _dump(res))
        # The sent line's item still carries its own id.
        self.assertEqual({i["id"]: i for i in res["items"]}["item-1"]["quoteLineId"], SENT_ID)

    async def test_staff_still_see_everything(self):
        res = await self._get({"id": "staff-1", "role": "internal", "email": "staff@example.com"})
        text = _dump(res)
        for kept in ("secret-note", "sent-staff-note", "marginPercent", "materialCost", DRAFT_ID):
            self.assertIn(kept, text, kept)
        self.assertEqual({q["id"] for q in res["quoteLineItems"]}, {SENT_ID, DRAFT_ID})
        items = {i["id"]: i for i in res["items"]}
        self.assertEqual(items["item-2"]["quoteLine"]["internalNotes"], "secret-note")
        self.assertEqual(items["item-2"]["quoteLineId"], DRAFT_ID)
        self.assertEqual(items["item-2"]["rotationXDeg"], 90)
        self.assertTrue(items["item-2"]["dfmFindings"])
        self.assertIn("file-hash-secret", text)
        self.assertIn("uploadedFile", items["item-1"]["quoteLine"])


PID = "11111111-1111-1111-1111-111111111111"


def _project(user_id=None):
    return SimpleNamespace(
        id=PID, userId=user_id, name="Help project", status=ProjectStatus.needs_help,
        customerEmail="guest@example.com", notes=None, internalNotes="staff only",
        assignedToId=None, assignedTo=None, user=None, items=[],
        quoteLineItems=[_sent_line(), _draft_line()], activityLogs=[],
        createdAt=NOW, updatedAt=NOW, resumeTokenNonce="nonce-secret",
    )


class SupportRequestQuoteLinesTests(unittest.IsolatedAsyncioTestCase):
    def tearDown(self):
        app.dependency_overrides.pop(get_current_user, None)
        app.dependency_overrides.pop(get_current_user_optional, None)

    async def _get(self, user, headers=None):
        app.dependency_overrides[get_current_user_optional] = lambda: user
        db_mock = MagicMock()
        db_mock.project.find_unique = AsyncMock(return_value=_project())
        with patch("app.api.routes.support.db", db_mock):
            async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
                return await client.get(f"/api/support-requests/{PID}", headers=headers or {})

    async def test_project_token_holder_gets_customer_safe_lines_and_no_draft(self):
        r = await self._get(None, headers={PROJECT_TOKEN_HEADER: _issue_project_token(PID)})
        self.assertEqual(r.status_code, 200, r.text)
        for leaked in ("secret-note", "sent-staff-note", "marginPercent", "machineRate",
                       "materialCost", "machineTimeCost", "laborCost", "engineSnapshotJson",
                       "configJson", "slicerJson", DRAFT_ID):
            self.assertNotIn(leaked, r.text, leaked)
        lines = r.json()["quoteLineItems"]
        self.assertEqual([q["id"] for q in lines], [SENT_ID])
        self.assertEqual(lines[0]["calculatedPrice"], 1500.0)
        self.assertNotIn("resumeTokenNonce", r.json())
        self.assertNotIn("nonce-secret", r.text)

    async def test_staff_still_see_everything(self):
        r = await self._get({"id": "staff-1", "role": "internal", "email": "staff@example.com"})
        self.assertEqual(r.status_code, 200, r.text)
        for kept in ("secret-note", "sent-staff-note", "marginPercent", "materialCost", DRAFT_ID):
            self.assertIn(kept, r.text, kept)
        self.assertEqual({q["id"] for q in r.json()["quoteLineItems"]}, {SENT_ID, DRAFT_ID})
        self.assertEqual(r.json()["resumeTokenNonce"], "nonce-secret")


def _stored_customer():
    row = MagicMock(id="stored-cust-1", email="taken@example.com", phone="9000000000",
                    company="Stored Co", address="1 Stored St", city="Pune", state="MH", pincode="411001")
    row.name = "Stored Person"
    return row


def _checkout_body():
    return {
        "customer": {"fullName": "Submitted Name", "email": "taken@example.com", "phone": "1111111111"},
        "delivery": {"method": "pickup"},
        "payment": {"method": "bank_transfer"},
        "cart": [{"quoteLineId": str(uuid.uuid4()), "quantity": 1}],
    }


class GuestCheckoutEchoTests(unittest.IsolatedAsyncioTestCase):
    def tearDown(self):
        app.dependency_overrides.pop(get_current_user_optional, None)

    async def _checkout(self, user):
        app.dependency_overrides[get_current_user_optional] = lambda: user
        stored = _stored_customer()
        fake_order = MagicMock(id="order-1", orderNumber="FW-1", projectId=None)
        with patch("app.api.routes.customer.review_before_payment", AsyncMock(return_value=False)), \
             patch("app.api.routes.customer.alert_team", AsyncMock()), \
             patch("app.api.routes.customer.db") as mock_db, \
             patch("app.services.orders.create_order_from_quote_lines", new_callable=AsyncMock) as mock_create:
            mock_db.customer.find_first = AsyncMock(return_value=stored)
            updated = _stored_customer()
            updated.name = "Submitted Name"
            updated.phone = "1111111111"
            mock_db.customer.update = AsyncMock(return_value=updated)
            mock_db.project.update = AsyncMock()
            # The signed-in caller's own account is the only one with this
            # email. #683's checkout looks that up (db.user.find_many) before
            # it lets a profile update through; without #683 this is unused.
            mock_db.user.find_many = AsyncMock(
                return_value=[MagicMock(id="user-1", email="taken@example.com")],
            )
            mock_create.return_value = {
                "order": fake_order, "orderId": "order-1", "orderNumber": "FW-1",
                "subtotal": 100.0, "taxAmount": 18.0, "totalAmount": 118.0,
            }
            async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
                res = await client.post("/api/customers/checkout", json=_checkout_body())
            return res, mock_db

    async def test_guest_gets_back_what_they_submitted_not_the_stored_profile(self):
        res, mock_db = await self._checkout(None)
        self.assertEqual(res.status_code, 201, res.text)
        mock_db.customer.update.assert_not_awaited()
        data = res.json()
        self.assertEqual(data["customer"]["name"], "Submitted Name")
        self.assertEqual(data["customer"]["phone"], "1111111111")
        self.assertIsNone(data["customer"]["company"])
        self.assertIsNone(data["customer"]["id"])
        self.assertIsNone(data["customerId"])
        for leaked in ("Stored Person", "9000000000", "Stored Co", "stored-cust-1"):
            self.assertNotIn(leaked, res.text, leaked)

    async def test_logged_in_customer_still_gets_their_profile(self):
        res, mock_db = await self._checkout({"id": "user-1", "role": "customer", "email": "taken@example.com"})
        self.assertEqual(res.status_code, 201, res.text)
        mock_db.customer.update.assert_awaited_once()
        data = res.json()
        self.assertEqual(data["customerId"], "stored-cust-1")
        self.assertEqual(data["customer"]["id"], "stored-cust-1")
        self.assertEqual(data["customer"]["name"], "Submitted Name")
        self.assertEqual(data["customer"]["company"], "Stored Co")


if __name__ == "__main__":
    unittest.main()
