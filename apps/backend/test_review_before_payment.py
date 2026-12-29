"""Review before payment (decided 2026-10-14).

Every order goes to our engineers before the customer pays: Continue submits
ready AND flagged parts as one order, staff quote it, the customer accepts
and pays, and only a paid order goes to production. Instant payment at
checkout is an admin setting, off by default. Mocked DB, no network.
"""
import os
import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

os.environ.setdefault("JWT_SECRET_KEY", "ci-test-secret-not-for-production-use")

from fastapi import HTTPException  # noqa: E402
from httpx import ASGITransport, AsyncClient  # noqa: E402

from app.services import orders as orders_mod  # noqa: E402
from app.services import checkout_mode  # noqa: E402

QID = "11111111-1111-1111-1111-111111111111"


def flagged_quote(**kw):
    base = dict(
        id=QID, expiresAt=None, internalNotes=None, dfmVerdict="block", dfmScore=12,
        engineSnapshotJson=None, quantity=2, calculatedPrice=150.0, calculatedPricePaise=15000,
        material=SimpleNamespace(name="PLA"), process=None, color="Black", folderPath="https://h/api/files/quote/a.stl",
        configJson={"infillPercent": 20}, geometryHash="ab", uploadedFileId=None, orderId=None,
    )
    base.update(kw)
    return SimpleNamespace(**base)


def mock_db(quote):
    db = MagicMock()
    db.quotelineitem.find_unique = AsyncMock(return_value=quote)
    db.quotelineitem.update = AsyncMock()
    db.orderitem.find_first = AsyncMock(return_value=None)
    db.order.find_first = AsyncMock(return_value=None)
    db.project.find_unique = AsyncMock(return_value=None)
    db.order.create = AsyncMock(side_effect=lambda data, **k: SimpleNamespace(id="o1", **{
        k2: v for k2, v in data.items() if k2 not in ("items",)}))
    db.order.update = AsyncMock(side_effect=lambda where, data, **k: SimpleNamespace(
        id="o1", orderNumber="FW-1", items=data["items"]["create"], user=None))
    return db


class ReviewOrderCreation(unittest.IsolatedAsyncioTestCase):
    async def _create(self, quote, **kw):
        db = mock_db(quote)
        with patch.object(orders_mod, "db", db), \
             patch("app.services.config.get_config", AsyncMock(return_value={"settings": {"DFM_MIN_SCORE": 30}})), \
             patch.object(orders_mod, "resolve_file_names", AsyncMock(return_value={QID: "gear.stl"})), \
             patch.object(orders_mod, "_promote_quote_files", AsyncMock()):
            result = await orders_mod.create_order_from_quote_lines([QID] if quote else [], **kw)
        return db, result

    async def test_a_flagged_part_is_refused_for_direct_payment(self):
        with self.assertRaises(HTTPException) as e:
            await self._create(flagged_quote())
        self.assertEqual(e.exception.status_code, 400)

    async def test_for_review_a_flagged_part_joins_the_order_with_its_reason(self):
        db, result = await self._create(flagged_quote(), for_review=True)
        item = result["order"].items[0]
        self.assertIn("DFM block", item["reviewReason"])
        self.assertTrue(db.order.create.await_args.kwargs["data"]["reviewBeforePayment"])

    async def test_the_customers_question_comes_first_in_the_reason(self):
        # "Ask an engineer about this part" (#379) reaches staff on the order.
        db, result = await self._create(flagged_quote(), for_review=True,
                                        customer_notes={QID: "Can this be printed in nylon?"})
        self.assertEqual(result["order"].items[0]["reviewReason"],
                         "Customer asked: Can this be printed in nylon?; DFM block (score 12)")

    async def test_the_order_item_shows_the_precision_the_quote_was_priced_at(self):
        from test_precision import OPTIONS
        with patch.object(orders_mod, "get_active_precision_options", AsyncMock(return_value=OPTIONS)):
            db, result = await self._create(flagged_quote(configJson={"infillPercent": 20, "precisionId": "2"}), for_review=True)
        self.assertEqual(result["order"].items[0]["precisionLabel"], "Standard")

    async def test_parts_without_a_price_join_the_same_order(self):
        unpriced = {"fileUrl": "https://h/api/files/quote/croc.stl", "fileName": "croc.stl", "quantity": 1,
                    "materialName": "PLA", "color": "Red", "infillPercent": 20,
                    "reason": "Mesh too complex to price automatically"}
        db, result = await self._create(flagged_quote(), for_review=True, review_items=[unpriced])
        items = result["order"].items
        self.assertEqual(len(items), 2)
        croc = items[1]
        self.assertEqual((croc["fileName"], croc["unitPrice"], croc["totalPrice"]), ("croc.stl", 0.0, 0.0))
        self.assertEqual(croc["reviewReason"], "Mesh too complex to price automatically")

    async def test_blocked_dfm_part_is_unpriced_on_order_and_preserves_quote_price(self):
        quote = flagged_quote(
            dfmVerdict="block",
            dfmScore=12,
            quantity=2,
            calculatedPrice=554.305,
            calculatedPricePaise=55431,
            engineSnapshotJson={"total_price": 1108.61},
        )
        db, result = await self._create(quote, for_review=True, delivery_cost=40.0)
        item = result["order"].items[0]
        self.assertEqual(item["unitPrice"], 0.0)
        self.assertEqual(item["unitPricePaise"], 0)
        self.assertEqual(item["totalPrice"], 0.0)
        self.assertEqual(item["totalPricePaise"], 0)
        self.assertEqual(item["quoteLineId"], QID)
        self.assertIn("DFM block (score 12)", item["reviewReason"])
        self.assertEqual(result["subtotal"], 0.0)
        self.assertEqual(result["taxAmount"], 0.0)
        self.assertEqual(result["totalAmount"], 40.0)
        created = db.order.create.await_args.kwargs["data"]
        self.assertEqual(created["subtotalPaise"], 0)
        self.assertEqual(created["taxAmountPaise"], 0)
        self.assertEqual(created["totalAmountPaise"], 4000)
        # Staff starting price on the QuoteLineItem stays untouched.
        self.assertEqual(quote.calculatedPrice, 554.305)
        self.assertEqual(quote.calculatedPricePaise, 55431)
        self.assertEqual(quote.engineSnapshotJson, {"total_price": 1108.61})

    async def test_failed_or_timed_out_dfm_is_unpriced_for_review_and_rejected_direct(self):
        quote = flagged_quote(dfmScore=None, dfmVerdict="consult", dfmAnalysisJson={"status": "failed"})
        _, result = await self._create(quote, for_review=True)
        item = result["order"].items[0]
        self.assertEqual((item["unitPrice"], item["unitPricePaise"], item["totalPrice"], item["totalPricePaise"]), (0.0, 0, 0.0, 0))
        self.assertEqual((result["subtotal"], result["taxAmount"], result["totalAmount"]), (0.0, 0.0, 0.0))
        self.assertIn("Automatic DFM check unavailable", item["reviewReason"])
        with self.assertRaises(HTTPException) as e:
            await self._create(quote, for_review=False)
        self.assertEqual(e.exception.status_code, 400)

    async def test_passing_dfm_with_customer_question_keeps_its_price(self):
        passing = flagged_quote(dfmVerdict="pass", dfmScore=85, quantity=2, calculatedPrice=150.0, calculatedPricePaise=15000)
        _, result = await self._create(passing, for_review=True, customer_notes={QID: "Matte finish please?"})
        item = result["order"].items[0]
        self.assertEqual(item["reviewReason"], "Customer asked: Matte finish please?")
        self.assertEqual((item["unitPrice"], item["unitPricePaise"], item["totalPrice"], item["totalPricePaise"]), (150.0, 15000, 300.0, 30000))
        self.assertEqual((result["subtotal"], result["taxAmount"], result["totalAmount"]), (300.0, 54.0, 354.0))

    async def test_mixed_project_charges_only_passing_part(self):
        qid_pass = "22222222-2222-2222-2222-222222222222"
        passing = flagged_quote(id=qid_pass, dfmVerdict="pass", dfmScore=80, quantity=2, calculatedPrice=250.0, calculatedPricePaise=25000)
        blocked = flagged_quote(id=QID, dfmVerdict="block", dfmScore=12, quantity=2, calculatedPrice=554.305, calculatedPricePaise=55431, engineSnapshotJson={"total_price": 1108.61})
        db = mock_db(None)
        db.quotelineitem.find_unique = AsyncMock(side_effect=lambda where, **k: passing if where["id"] == qid_pass else blocked)
        with patch.object(orders_mod, "db", db), \
             patch("app.services.config.get_config", AsyncMock(return_value={"settings": {"DFM_MIN_SCORE": 30}})), \
             patch.object(orders_mod, "resolve_file_names", AsyncMock(return_value={qid_pass: "ok.stl", QID: "bad.stl"})), \
             patch.object(orders_mod, "_promote_quote_files", AsyncMock()):
            result = await orders_mod.create_order_from_quote_lines([qid_pass, QID], for_review=True, delivery_cost=40.0)
        items = result["order"].items
        self.assertEqual((items[0]["unitPrice"], items[0]["totalPrice"], items[0]["totalPricePaise"]), (250.0, 500.0, 50000))
        self.assertEqual((items[1]["unitPrice"], items[1]["totalPrice"], items[1]["totalPricePaise"]), (0.0, 0.0, 0))
        self.assertEqual((result["subtotal"], result["taxAmount"], result["totalAmount"]), (500.0, 90.0, 630.0))
        created = db.order.create.await_args.kwargs["data"]
        self.assertEqual((created["subtotalPaise"], created["taxAmountPaise"], created["totalAmountPaise"]), (50000, 9000, 63000))

    async def test_a_submission_of_only_unpriced_parts_is_allowed_for_review(self):
        unpriced = {"fileUrl": "https://h/api/files/quote/croc.stl", "fileName": "croc.stl", "quantity": 1}
        db, result = await self._create(None, for_review=True, review_items=[unpriced])
        self.assertEqual(result["order"].items[0]["reviewReason"], "Needs a manual review and quote")


class Resubmission(unittest.IsolatedAsyncioTestCase):
    """Submit for review, go back from checkout, submit again (found live
    2026-10-14: the second submit was a 400 'already been consumed')."""

    def _db(self, draft_user):
        state = {"items": [SimpleNamespace(id="i1", quoteLineId=QID, orderId="o1")]}
        draft = SimpleNamespace(id="o1", userId=draft_user, deliveryCost=0.0, status="model_confirmed")
        db = mock_db(flagged_quote())
        db.order.find_first = AsyncMock(return_value=draft)
        db.orderitem.find_first = AsyncMock(side_effect=lambda where: next(
            (i for i in state["items"] if i.quoteLineId == where["quoteLineId"]
             and i.orderId != (where.get("NOT") or {}).get("orderId")), None))

        tx = MagicMock()
        tx.query_raw = AsyncMock(return_value=[])  # the order row lock (#574)
        tx.order.find_unique = AsyncMock(return_value=draft)
        tx.orderitem.delete_many = AsyncMock(side_effect=lambda where: state["items"].clear())
        tx.quotelineitem.find_many = AsyncMock(return_value=[SimpleNamespace(id=QID)])
        tx.quotelineitem.update = AsyncMock()
        subtotal = {"v": 999.0}

        async def tx_update(where, data):
            if "subtotal" in data and isinstance(data["subtotal"], dict):
                subtotal["v"] += data["subtotal"]["increment"]
            elif "subtotal" in data:
                subtotal["v"] = data["subtotal"]
            return SimpleNamespace(id="o1", subtotal=subtotal["v"])
        tx.order.update = AsyncMock(side_effect=tx_update)
        ctx = MagicMock()
        ctx.__aenter__ = AsyncMock(return_value=tx)
        ctx.__aexit__ = AsyncMock(return_value=False)
        db.tx = MagicMock(return_value=ctx)
        return db, tx, subtotal

    async def _resubmit(self, db, **kw):
        with patch.object(orders_mod, "db", db), \
             patch("app.services.config.get_config", AsyncMock(return_value={"settings": {"DFM_MIN_SCORE": 30}})), \
             patch.object(orders_mod, "resolve_file_names", AsyncMock(return_value={QID: "gear.stl"})), \
             patch.object(orders_mod, "_promote_quote_files", AsyncMock()):
            return await orders_mod.create_order_from_quote_lines([QID], project_id="p1", user_id="u1", **kw)

    async def test_submitting_again_rebuilds_the_same_draft_order(self):
        db, tx, subtotal = self._db(draft_user="u1")
        result = await self._resubmit(db, for_review=True)
        self.assertEqual(result["orderId"], "o1")
        tx.orderitem.delete_many.assert_awaited_once_with(where={"orderId": "o1"})
        tx.quotelineitem.update.assert_awaited_once()
        # Flagged DFM part contributes 0.0, clearing any stale 999.0 subtotal.
        self.assertEqual(subtotal["v"], 0.0)
        db.order.create.assert_not_awaited()

    async def test_resubmitting_passing_quote_counts_it_once(self):
        db, tx, subtotal = self._db(draft_user="u1")
        db.quotelineitem.find_unique = AsyncMock(
            return_value=flagged_quote(dfmVerdict="pass", dfmScore=80, quantity=2, calculatedPrice=150.0, calculatedPricePaise=15000)
        )
        result = await self._resubmit(db, for_review=True)
        self.assertEqual(result["orderId"], "o1")
        self.assertEqual(subtotal["v"], 300.0)
        db.order.create.assert_not_awaited()

    async def test_another_users_draft_is_left_alone(self):
        db, tx, _ = self._db(draft_user="someone-else")
        with self.assertRaises(HTTPException) as e:
            await self._resubmit(db, for_review=True)
        self.assertIn("already been consumed", e.exception.detail)
        tx.orderitem.delete_many.assert_not_awaited()

    async def test_a_failed_resubmission_leaves_the_draft_as_it_was_574(self):
        """#574: the draft was emptied before the parts were checked, so a
        part that failed (here: expired) left the customer with an empty
        draft. Now nothing is released unless every part passes."""
        from datetime import datetime, timedelta, timezone
        db, tx, _ = self._db(draft_user="u1")
        db.quotelineitem.find_unique = AsyncMock(
            return_value=flagged_quote(expiresAt=datetime.now(timezone.utc) - timedelta(days=1)))
        with self.assertRaises(HTTPException) as e:
            await self._resubmit(db, for_review=True)
        self.assertIn("expired", e.exception.detail)
        tx.orderitem.delete_many.assert_not_awaited()
        tx.order.update.assert_not_awaited()

    async def test_the_release_locks_the_order_and_refuses_a_checked_out_draft_574(self):
        db, tx, _ = self._db(draft_user="u1")
        tx.order.find_unique = AsyncMock(return_value=SimpleNamespace(id="o1", status="placed"))
        with self.assertRaises(HTTPException) as e:
            await self._resubmit(db, for_review=True)
        self.assertEqual(e.exception.status_code, 409)
        self.assertIn("FOR UPDATE", tx.query_raw.await_args.args[0])
        tx.orderitem.delete_many.assert_not_awaited()

    async def test_instant_mode_still_refuses_a_consumed_quote(self):
        db, tx, _ = self._db(draft_user="u1")
        with self.assertRaises(HTTPException) as e:
            await self._resubmit(db)
        self.assertIn("already been consumed", e.exception.detail)


class Setting(unittest.IsolatedAsyncioTestCase):
    async def test_review_before_payment_is_the_default(self):
        with patch.object(checkout_mode, "get_app_setting", AsyncMock(return_value="false")):
            self.assertTrue(await checkout_mode.review_before_payment())
        with patch.object(checkout_mode, "get_app_setting", AsyncMock(return_value="true")):
            self.assertFalse(await checkout_mode.review_before_payment())

    async def test_the_customer_page_can_read_the_mode(self):
        from main import app
        with patch("app.api.routes.customer.review_before_payment", AsyncMock(return_value=True)), \
             patch("app.api.routes.customer.online_payments_enabled", AsyncMock(return_value=False)):
            async with AsyncClient(transport=ASGITransport(app=app), base_url="http://t") as c:
                r = await c.get("/api/customers/checkout-mode")
        self.assertEqual(r.json(), {"reviewBeforePayment": True, "onlinePaymentsEnabled": False})


class ReviewEmail(unittest.IsolatedAsyncioTestCase):
    """Found live 2026-10-14: a review submission emailed 'Order confirmed --
    has been placed' with a total and an invoice PDF, before any quote."""

    async def test_submitting_for_review_emails_receipt_without_totals_or_invoice(self):
        from main import app
        customer = SimpleNamespace(id="c1", name="Jane", email="jane@example.com", phone="1", company=None)
        order = SimpleNamespace(id="o1", orderNumber="FW-R1", projectId=None, items=None)
        db = MagicMock()
        db.customer.find_unique = AsyncMock(return_value=None)
        db.customer.create = AsyncMock(return_value=customer)
        db.orderitem.count = AsyncMock(return_value=4)
        send = AsyncMock(return_value=False)
        invoice = MagicMock()
        with patch("app.api.routes.customer.db", db), \
             patch("app.api.routes.customer.review_before_payment", AsyncMock(return_value=True)), \
             patch("app.services.orders.create_order_from_quote_lines", AsyncMock(return_value={
                 "order": order, "orderId": "o1", "orderNumber": "FW-R1",
                 "subtotal": 5732.98, "taxAmount": 1031.94, "totalAmount": 6764.92})), \
             patch("app.services.email.send_email_async", send), \
             patch("app.services.email_identity.support_identity", AsyncMock(return_value=("s@f.in", "F", None))), \
             patch("app.services.invoice.generate_invoice_pdf", invoice):
            async with AsyncClient(transport=ASGITransport(app=app), base_url="http://t") as c:
                r = await c.post("/api/customers/checkout", json={
                    "customer": {"fullName": "Jane", "email": "jane@example.com", "phone": "9990001111"},
                    "delivery": {"method": "pickup"}, "payment": {"method": "card"},
                    "cart": [{"quoteLineId": QID, "quantity": 1}]})
        self.assertEqual(r.status_code, 201, r.text)
        kw = send.await_args.kwargs
        self.assertEqual(kw["subject"], "Received for review — FW-R1")
        self.assertIn("received your 4 parts for review", kw["body"])
        self.assertIn("Nothing is charged now", kw["body"])
        # No price in the review email (live bug 2026-10-14): neither format.
        self.assertNotIn("₹", kw["body"])
        self.assertNotIn("Rs.", kw["body"])
        self.assertIsNone(kw["attachments"])
        invoice.assert_not_called()

    async def test_existing_order_checkout_recomputes_totals_from_items_not_stale_subtotal(self):
        from main import app
        customer = SimpleNamespace(
            id="c1", name="Jane", email="jane@example.com", phone="9990001111",
            company=None, address=None, city=None, state=None, pincode=None,
        )
        review_item = SimpleNamespace(id="oi1", totalPrice=0.0, quoteLine=SimpleNamespace(filamentGrams=25.0), quantity=1)
        existing_order = SimpleNamespace(
            id="o1", orderNumber="FW-R2", status="model_confirmed", userId=None,
            projectId=None, reviewBeforePayment=True, subtotal=1108.61, items=[review_item],
        )
        db = MagicMock()
        db.order.find_unique = AsyncMock(return_value=existing_order)
        db.customer.find_first = AsyncMock(return_value=customer)
        db.customer.update = AsyncMock(return_value=customer)
        db.orderitem.count = AsyncMock(return_value=1)

        tx = MagicMock()
        tx.query_raw = AsyncMock(return_value=[])
        tx.order.find_unique = AsyncMock(return_value=existing_order)

        async def tx_update(where, data, **k):
            return SimpleNamespace(id="o1", orderNumber="FW-R2", projectId=None, items=[review_item], **data)

        tx.order.update = AsyncMock(side_effect=tx_update)
        ctx = MagicMock()
        ctx.__aenter__ = AsyncMock(return_value=tx)
        ctx.__aexit__ = AsyncMock(return_value=False)
        db.tx = MagicMock(return_value=ctx)

        with patch("app.api.routes.customer.db", db), \
             patch("app.api.routes.customer.review_before_payment", AsyncMock(return_value=True)), \
             patch("app.services.email.send_email_async", AsyncMock(return_value=False)), \
             patch("app.services.email_identity.support_identity", AsyncMock(return_value=("s@f.in", "F", None))):
            async with AsyncClient(transport=ASGITransport(app=app), base_url="http://t") as c:
                r = await c.post("/api/customers/checkout", json={
                    "orderId": "o1",
                    "customer": {"fullName": "Jane", "email": "jane@example.com", "phone": "9990001111"},
                    "delivery": {"method": "pickup"}, "payment": {"method": "card"},
                    "cart": [],
                })
        self.assertEqual(r.status_code, 201, r.text)
        body = r.json()
        self.assertEqual((body["subtotal"], body["tax"], body["shipping"], body["total"]), (0.0, 0.0, 0.0, 0.0))
        saved = tx.order.update.await_args.kwargs["data"]
        self.assertEqual((saved["subtotal"], saved["subtotalPaise"], saved["taxAmount"], saved["taxAmountPaise"], saved["totalAmount"], saved["totalAmountPaise"]), (0.0, 0, 0.0, 0, 0.0, 0))


class Production(unittest.IsolatedAsyncioTestCase):
    async def test_a_review_order_goes_to_production_only_after_payment(self):
        from main import app
        from app.api.routes.auth import get_current_user
        app.dependency_overrides[get_current_user] = lambda: {"id": "s1", "role": "internal"}
        self.addCleanup(app.dependency_overrides.pop, get_current_user, None)
        order = SimpleNamespace(id="o1", orderNumber="FW-1", status="placed", paymentMethod="pay_later",
                                reviewBeforePayment=True, items=[SimpleNamespace()], customer=None,
                                sentToProductionAt=None, paidAt=None)
        db = MagicMock()
        db.order.find_unique = AsyncMock(return_value=order)
        with patch("app.api.routes.customer.db", db):
            async with AsyncClient(transport=ASGITransport(app=app), base_url="http://t") as c:
                r = await c.post("/api/customers/orders/o1/send-to-production")
        self.assertEqual(r.status_code, 400)
        self.assertIn("submitted for review", r.json()["detail"])


if __name__ == "__main__":
    unittest.main()
