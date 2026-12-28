"""test_nullability_policy.py — Tests for Issue #320 Nullable-vs-Required Data Policy.

Validates:
1. workflow_service invariant validators (Upload, Quote, Order, Payment).
2. PATCH nullability and omission semantics (Materials, Machines, Processes, Precision, Infill).
3. Route integration of state invariants (Order status update, Quote send).
"""

import unittest
from datetime import datetime, timezone
from unittest.mock import AsyncMock, MagicMock, patch
from httpx import ASGITransport, AsyncClient

from main import app
from app.api.routes.auth import get_current_user
from app.services.workflow_service import (
    validate_upload_invariants,
    validate_quote_invariants,
    validate_order_invariants,
    validate_payment_invariants,
)
from prisma.enums import QuoteStatus, ProcessFamily
from tx_stub import same_client_tx


class TestWorkflowServiceInvariants(unittest.TestCase):
    """Unit tests for workflow_service lifecycle invariant checks."""

    def test_upload_invariants_ready_success(self):
        valid_geometry = {
            "volumeMm3": 12500.0,
            "surfaceAreaMm2": 3500.0,
            "boundingBoxX": 50.0,
            "boundingBoxY": 50.0,
            "boundingBoxZ": 5.0,
            "triangleCount": 1200,
            "isManifold": True,
        }
        # Should not raise
        validate_upload_invariants(valid_geometry, "ready")

    def test_upload_invariants_ready_missing_geometry_raises(self):
        incomplete_geometry = {
            "volumeMm3": 12500.0,
            # surfaceAreaMm2 missing
            "boundingBoxX": 50.0,
            "boundingBoxY": 50.0,
            "boundingBoxZ": None,  # null
            "triangleCount": 1200,
            "isManifold": True,
        }
        with self.assertRaises(ValueError) as ctx:
            validate_upload_invariants(incomplete_geometry, "ready")
        self.assertIn("surfaceAreaMm2", str(ctx.exception))
        self.assertIn("boundingBoxZ", str(ctx.exception))

    def test_upload_invariants_non_ready_allows_empty(self):
        # Pending or failed analysis does not require complete geometry
        validate_upload_invariants({}, "pending")
        validate_upload_invariants({}, "failed")

    def test_quote_invariants_sent_success(self):
        data = {
            "sentAt": datetime.now(timezone.utc),
            "sentById": "staff-uuid-123",
            "calculatedPrice": 450.0,
        }
        validate_quote_invariants(data, QuoteStatus.sent)

    def test_quote_invariants_sent_missing_sent_at_raises(self):
        data = {
            "sentById": "staff-uuid-123",
            "calculatedPrice": 450.0,
        }
        with self.assertRaises(ValueError) as ctx:
            validate_quote_invariants(data, QuoteStatus.sent)
        self.assertIn("sentAt", str(ctx.exception))

    def test_quote_invariants_sent_missing_sent_by_id_raises(self):
        data = {
            "sentAt": datetime.now(timezone.utc),
            "calculatedPrice": 450.0,
        }
        with self.assertRaises(ValueError) as ctx:
            validate_quote_invariants(data, QuoteStatus.sent)
        self.assertIn("sentById", str(ctx.exception))

    def test_quote_invariants_sent_negative_price_raises(self):
        data = {
            "sentAt": datetime.now(timezone.utc),
            "sentById": "staff-uuid-123",
            "calculatedPrice": -10.0,
        }
        with self.assertRaises(ValueError) as ctx:
            validate_quote_invariants(data, QuoteStatus.sent)
        self.assertIn("calculatedPrice", str(ctx.exception))

    def test_quote_invariants_accepted_success(self):
        data = {"calculatedPrice": 120.0}
        validate_quote_invariants(data, QuoteStatus.accepted)

    def test_quote_invariants_accepted_negative_price_raises(self):
        data = {"calculatedPrice": -5.0}
        with self.assertRaises(ValueError) as ctx:
            validate_quote_invariants(data, QuoteStatus.accepted)
        self.assertIn("calculatedPrice", str(ctx.exception))

    def test_order_invariants_committed_without_customer_raises(self):
        with self.assertRaises(ValueError) as ctx:
            validate_order_invariants({}, "placed")
        self.assertIn("without an attached customerId or customer record", str(ctx.exception))

    def test_order_invariants_committed_with_customer_data_success(self):
        order_data = {"customerId": "cust-1", "deliveryMethod": "pickup"}
        customer_data = {
            "name": "Acme Corp",
            "email": "ops@acme.com",
            "phone": "+919876543210",
        }
        validate_order_invariants(order_data, "placed", customer_data=customer_data)

    def test_order_invariants_committed_customer_missing_phone_raises(self):
        order_data = {"customerId": "cust-1"}
        customer_data = {
            "name": "Acme Corp",
            "email": "ops@acme.com",
            "phone": "  ",
        }
        with self.assertRaises(ValueError) as ctx:
            validate_order_invariants(order_data, "placed", customer_data=customer_data)
        self.assertIn("customer phone is required", str(ctx.exception))

    def test_order_invariants_courier_delivery_missing_address_raises(self):
        order_data = {"customerId": "cust-1", "deliveryMethod": "courier"}
        customer_data = {
            "name": "Acme Corp",
            "email": "ops@acme.com",
            "phone": "+919876543210",
            "address": "",  # missing
            "city": "Bengaluru",
            "state": "KA",
            "pincode": "560001",
        }
        with self.assertRaises(ValueError) as ctx:
            validate_order_invariants(order_data, "placed", customer_data=customer_data)
        self.assertIn("customer 'address' is required", str(ctx.exception))

    def test_order_invariants_shipped_requires_tracking_unless_pickup(self):
        order_courier = {"customerId": "cust-1", "deliveryMethod": "courier", "trackingNumber": None}
        with self.assertRaises(ValueError) as ctx:
            validate_order_invariants(order_courier, "shipped")
        self.assertIn("trackingNumber", str(ctx.exception))

        order_pickup = {"customerId": "cust-1", "deliveryMethod": "pickup", "trackingNumber": None}
        # Pickup order does not require tracking number
        validate_order_invariants(order_pickup, "shipped")

    def test_order_invariants_delivered_requires_delivered_at(self):
        order_data = {"customerId": "cust-1", "deliveredAt": None}
        with self.assertRaises(ValueError) as ctx:
            validate_order_invariants(order_data, "delivered")
        self.assertIn("deliveredAt", str(ctx.exception))

        order_valid = {"customerId": "cust-1", "deliveredAt": datetime.now(timezone.utc)}
        validate_order_invariants(order_valid, "delivered")

    def test_payment_invariants_succeeded_success(self):
        payment_data = {
            "gateway": "razorpay",
            "intentId": "pay_test_123",
            "orderId": "order-uuid-456",
            "amount": 599.0,
        }
        validate_payment_invariants(payment_data, "succeeded")

    def test_payment_invariants_succeeded_missing_fields_raises(self):
        payment_data = {
            "gateway": "",
            "intentId": "pay_test_123",
            "orderId": "order-uuid-456",
            "amount": 599.0,
        }
        with self.assertRaises(ValueError) as ctx:
            validate_payment_invariants(payment_data, "succeeded")
        self.assertIn("gateway", str(ctx.exception))

    def test_payment_invariants_succeeded_non_positive_amount_raises(self):
        payment_data = {
            "gateway": "razorpay",
            "intentId": "pay_test_123",
            "orderId": "order-uuid-456",
            "amount": 0.0,
        }
        with self.assertRaises(ValueError) as ctx:
            validate_payment_invariants(payment_data, "succeeded")
        self.assertIn("non-positive amount", str(ctx.exception))


class TestPatchNullabilitySemantics(unittest.IsolatedAsyncioTestCase):
    """Integration unit tests verifying PATCH rejection of null on required fields

    and acceptance of null on Category C optional/override fields.
    """

    async def asyncSetUp(self):
        self.transport = ASGITransport(app=app)
        self.base_url = "http://testserver"

    async def test_material_patch_rejects_null_required_fields(self):
        async with AsyncClient(transport=self.transport, base_url=self.base_url) as client:
            app.dependency_overrides[get_current_user] = lambda: {"role": "admin", "id": "admin-1"}
            try:
                # 1. Reject explicit null on name
                res = await client.patch("/api/internal/materials/mat-1", json={"name": None})
                self.assertEqual(res.status_code, 422)
                self.assertIn("cannot be explicitly set to null", res.json()["detail"])

                # 2. Reject blank name
                res = await client.patch("/api/internal/materials/mat-1", json={"name": "   "})
                self.assertEqual(res.status_code, 422)
                self.assertIn("empty", str(res.json()["detail"]).lower())

                # 3. Reject explicit null on pricePerGram
                res = await client.patch("/api/internal/materials/mat-1", json={"pricePerGram": None})
                self.assertEqual(res.status_code, 422)
                self.assertIn("cannot be explicitly set to null", res.json()["detail"])

                # 4. Reject explicit null on family
                res = await client.patch("/api/internal/materials/mat-1", json={"family": None})
                self.assertEqual(res.status_code, 422)
                self.assertIn("cannot be explicitly set to null", res.json()["detail"])
            finally:
                app.dependency_overrides.clear()

    async def test_material_patch_allows_null_category_c_fields(self):
        fake_mat = MagicMock(id="mat-1", name="PLA", pricePerGram=2.5, colors=["White"])
        with patch("app.api.routes.materials.db") as mock_db, \
             patch("app.api.routes.materials.reference_cache") as mock_cache, \
             patch("app.api.routes.materials.write_audit", new_callable=AsyncMock):
            mock_db.tx = same_client_tx(mock_db)
            mock_db.material.find_unique = AsyncMock(return_value=fake_mat)
            mock_db.material.update = AsyncMock(return_value=fake_mat)

            async with AsyncClient(transport=self.transport, base_url=self.base_url) as client:
                app.dependency_overrides[get_current_user] = lambda: {"role": "admin", "id": "admin-1"}
                try:
                    res = await client.patch(
                        "/api/internal/materials/mat-1",
                        json={
                            "marginPercent": None,
                            "density": None,
                            "slicerMaterialKey": None,
                        },
                    )
                    self.assertEqual(res.status_code, 200)
                    update_data = mock_db.material.update.call_args.kwargs["data"]
                    self.assertIn("marginPercent", update_data)
                    self.assertIsNone(update_data["marginPercent"])
                    self.assertIn("density", update_data)
                    self.assertIsNone(update_data["density"])
                finally:
                    app.dependency_overrides.clear()

    async def test_machine_patch_rejects_null_required_fields(self):
        async with AsyncClient(transport=self.transport, base_url=self.base_url) as client:
            app.dependency_overrides[get_current_user] = lambda: {"role": "admin", "id": "admin-1"}
            try:
                res = await client.patch("/api/internal/machines/mac-1", json={"name": None})
                self.assertEqual(res.status_code, 422)
                self.assertIn("cannot be explicitly set to null", res.json()["detail"])

                res = await client.patch("/api/internal/machines/mac-1", json={"costPerHour": None})
                self.assertEqual(res.status_code, 422)
                self.assertIn("cannot be explicitly set to null", res.json()["detail"])

                res = await client.patch("/api/internal/machines/mac-1", json={"buildVolumeX": None})
                self.assertEqual(res.status_code, 422)
                self.assertIn("cannot be explicitly set to null", res.json()["detail"])
            finally:
                app.dependency_overrides.clear()

    async def test_machine_patch_allows_null_category_c_fields(self):
        fake_mac = MagicMock(id="mac-1", name="Julia Pro", costPerHour=150.0)
        with patch("app.api.routes.machines.db") as mock_db, \
             patch("app.api.routes.machines.reference_cache") as mock_cache, \
             patch("app.api.routes.machines.write_audit", new_callable=AsyncMock):
            mock_db.tx = same_client_tx(mock_db)
            mock_db.machine.find_unique = AsyncMock(return_value=fake_mac)
            mock_db.machine.update = AsyncMock(return_value=fake_mac)

            async with AsyncClient(transport=self.transport, base_url=self.base_url) as client:
                app.dependency_overrides[get_current_user] = lambda: {"role": "admin", "id": "admin-1"}
                try:
                    res = await client.patch(
                        "/api/internal/machines/mac-1",
                        json={
                            "slicerPrinterId": None,
                            "qualityDirName": None,
                            "maxNozzleTempC": None,
                        },
                    )
                    self.assertEqual(res.status_code, 200)
                    update_data = mock_db.machine.update.call_args.kwargs["data"]
                    self.assertIn("slicerPrinterId", update_data)
                    self.assertIsNone(update_data["slicerPrinterId"])
                    self.assertIn("maxNozzleTempC", update_data)
                    self.assertIsNone(update_data["maxNozzleTempC"])
                finally:
                    app.dependency_overrides.clear()

    async def test_process_patch_rejects_null_required_and_allows_null_description(self):
        fake_proc = MagicMock(id="proc-1", name="FDM", multiplier=1.0)
        with patch("app.api.routes.processes.db") as mock_db, \
             patch("app.api.routes.processes.reference_cache") as mock_cache, \
             patch("app.api.routes.processes.write_audit", new_callable=AsyncMock):
            mock_db.tx = same_client_tx(mock_db)
            mock_db.process.find_unique = AsyncMock(return_value=fake_proc)
            mock_db.process.update = AsyncMock(return_value=fake_proc)

            async with AsyncClient(transport=self.transport, base_url=self.base_url) as client:
                app.dependency_overrides[get_current_user] = lambda: {"role": "admin", "id": "admin-1"}
                try:
                    # Rejects null name
                    res = await client.patch("/api/internal/processes/proc-1", json={"name": None})
                    self.assertEqual(res.status_code, 422)
                    self.assertIn("cannot be explicitly set to null", res.json()["detail"])

                    # Rejects null multiplier
                    res = await client.patch("/api/internal/processes/proc-1", json={"multiplier": None})
                    self.assertEqual(res.status_code, 422)
                    self.assertIn("cannot be explicitly set to null", res.json()["detail"])

                    # Allows null description
                    res = await client.patch("/api/internal/processes/proc-1", json={"description": None})
                    self.assertEqual(res.status_code, 200)
                    update_data = mock_db.process.update.call_args.kwargs["data"]
                    self.assertIn("description", update_data)
                    self.assertIsNone(update_data["description"])
                finally:
                    app.dependency_overrides.clear()

    async def test_precision_patch_rejects_null_required_and_allows_null_description(self):
        fake_prec = MagicMock(id="prec-1", label="0.2mm Standard", sizeInMm=0.2, multiplier=1.0)
        with patch("app.api.routes.precision.db") as mock_db, \
             patch("app.api.routes.precision.reference_cache") as mock_cache, \
             patch("app.api.routes.precision.write_audit", new_callable=AsyncMock):
            mock_db.tx = same_client_tx(mock_db)
            mock_db.precisionoption.find_unique = AsyncMock(return_value=fake_prec)
            mock_db.precisionoption.update = AsyncMock(return_value=fake_prec)

            async with AsyncClient(transport=self.transport, base_url=self.base_url) as client:
                app.dependency_overrides[get_current_user] = lambda: {"role": "admin", "id": "admin-1"}
                try:
                    res = await client.patch("/api/internal/precision/prec-1", json={"sizeInMm": None})
                    self.assertEqual(res.status_code, 422)
                    self.assertIn("cannot be explicitly set to null", res.json()["detail"])

                    res = await client.patch("/api/internal/precision/prec-1", json={"description": None})
                    self.assertEqual(res.status_code, 200)
                    update_data = mock_db.precisionoption.update.call_args.kwargs["data"]
                    self.assertIn("description", update_data)
                    self.assertIsNone(update_data["description"])
                finally:
                    app.dependency_overrides.clear()

    async def test_infill_patch_rejects_null_required_and_allows_null_description(self):
        fake_inf = MagicMock(id="inf-1", label="20%", percent=20, isActive=True)
        with patch("app.api.routes.infill.db") as mock_db, \
             patch("app.api.routes.infill.reference_cache") as mock_cache, \
             patch("app.api.routes.infill.write_audit", new_callable=AsyncMock):
            mock_db.tx = same_client_tx(mock_db)
            mock_db.infilloption.find_unique = AsyncMock(return_value=fake_inf)
            mock_db.infilloption.update = AsyncMock(return_value=fake_inf)

            async with AsyncClient(transport=self.transport, base_url=self.base_url) as client:
                app.dependency_overrides[get_current_user] = lambda: {"role": "admin", "id": "admin-1"}
                try:
                    res = await client.patch("/api/internal/infill/inf-1", json={"percent": None})
                    self.assertEqual(res.status_code, 422)
                    self.assertIn("cannot be explicitly set to null", res.json()["detail"])

                    res = await client.patch("/api/internal/infill/inf-1", json={"description": None})
                    self.assertEqual(res.status_code, 200)
                    update_data = mock_db.infilloption.update.call_args.kwargs["data"]
                    self.assertIn("description", update_data)
                    self.assertIsNone(update_data["description"])
                finally:
                    app.dependency_overrides.clear()


class TestRouteInvariantEnforcement(unittest.IsolatedAsyncioTestCase):
    """Integration unit tests verifying route-level lifecycle invariant enforcement."""

    async def asyncSetUp(self):
        self.transport = ASGITransport(app=app)
        self.base_url = "http://testserver"

    async def test_customer_update_order_status_rejects_unattached_customer(self):
        fake_order = MagicMock(
            id="order-1",
            status="placed",
            orderNumber="FW-1",
            customerId=None,
            customer=None,
        )
        with patch("app.api.routes.customer.db") as mock_db:
            mock_db.order.find_unique = AsyncMock(return_value=fake_order)

            async with AsyncClient(transport=self.transport, base_url=self.base_url) as client:
                app.dependency_overrides[get_current_user] = lambda: {"role": "internal", "id": "staff-1"}
                try:
                    res = await client.patch(
                        "/api/customers/orders/order-1/status",
                        # confirmed, not in_production: from placed that one is
                        # Send to Production's only, refused (409) before this check.
                        json={"status": "confirmed"},
                    )
                    self.assertEqual(res.status_code, 400)
                    self.assertIn("without an attached customerId or customer record", res.json()["detail"])
                finally:
                    app.dependency_overrides.clear()

    async def test_customer_update_order_status_rejects_shipped_without_tracking(self):
        fake_order = MagicMock(
            id="order-1",
            status="ready",
            orderNumber="FW-1",
            customerId="cust-1",
            deliveryMethod="courier",
            trackingNumber=None,
            customer=MagicMock(email="test@example.com"),
        )
        with patch("app.api.routes.customer.db") as mock_db:
            mock_db.order.find_unique = AsyncMock(return_value=fake_order)

            async with AsyncClient(transport=self.transport, base_url=self.base_url) as client:
                app.dependency_overrides[get_current_user] = lambda: {"role": "internal", "id": "staff-1"}
                try:
                    res = await client.patch(
                        "/api/customers/orders/order-1/status",
                        json={"status": "shipped"},
                    )
                    self.assertEqual(res.status_code, 400)
                    self.assertIn("without a non-empty trackingNumber", res.json()["detail"])
                finally:
                    app.dependency_overrides.clear()

    async def test_quote_send_rejects_negative_or_missing_price(self):
        fake_quote = MagicMock(
            id="quote-1",
            status="draft",
            calculatedPrice=None,  # uncalculated price
            orderId=None,
            quoteGroupId=None,
        )
        with patch("app.api.routes.quotes.db") as mock_db:
            mock_db.quotelineitem.find_unique = AsyncMock(return_value=fake_quote)

            async with AsyncClient(transport=self.transport, base_url=self.base_url) as client:
                app.dependency_overrides[get_current_user] = lambda: {"role": "internal", "id": "staff-1"}
                try:
                    res = await client.post("/api/quotes/quote-1/send")
                    self.assertEqual(res.status_code, 400)
                    self.assertIn("calculatedPrice", res.json()["detail"])
                finally:
                    app.dependency_overrides.clear()


if __name__ == "__main__":
    unittest.main()
