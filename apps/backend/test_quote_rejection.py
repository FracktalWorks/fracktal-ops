"""#376: rejecting a quote needs a reason, keeps it for audit, and tells the
team; the order the quote was for stays open for a revised quote."""
import os
import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

os.environ.setdefault("JWT_SECRET_KEY", "ci-test-secret-not-for-production-use")

from fastapi import HTTPException  # noqa: E402

from app.services import quote_rejection  # noqa: E402
from app.services.quote_rejection import validate_rejection, rejection_note  # noqa: E402


class Validation(unittest.TestCase):
    def test_a_reason_is_required(self):
        for code in (None, "", "too_expensive"):
            with self.assertRaises(HTTPException) as e:
                validate_rejection(code, None)
            self.assertEqual(e.exception.status_code, 400)

    def test_other_needs_an_explanation(self):
        with self.assertRaises(HTTPException):
            validate_rejection("other", "   ")
        self.assertEqual(validate_rejection("other", " need it in nylon "), ("other", "Other", "need it in nylon"))

    def test_known_reason_with_optional_text(self):
        self.assertEqual(validate_rejection("price_too_high", None), ("price_too_high", "Price too high", ""))
        self.assertEqual(rejection_note("Price too high", "", True), "Rejected by customer — Price too high")
        self.assertEqual(rejection_note("Lead time too long", "need it Friday", False),
                         "Rejected by staff — Lead time too long: need it Friday")


class Recording(unittest.IsolatedAsyncioTestCase):
    async def test_notes_audit_row_and_team_email(self):
        items = [SimpleNamespace(id="q1", orderId="o1", projectId="p1", internalNotes="priced by Asha"),
                 SimpleNamespace(id="q2", orderId="o1", projectId="p1", internalNotes=None)]
        db = MagicMock()
        db.quotelineitem.update = AsyncMock()
        db.activitylog.create = AsyncMock()
        send = AsyncMock()
        with patch.object(quote_rejection, "db", db), \
             patch("app.services.email.send_email_async", send), \
             patch("app.services.email_identity.support_identity", AsyncMock(return_value=("support@x.in", "Support", "support@x.in"))):
            await quote_rejection.record_rejection(items, reason_code="price_too_high", label="Price too high",
                                                   text="cheaper elsewhere", actor_id="u1", by_customer=True, group_id="g1")
        notes = [c.kwargs["data"]["internalNotes"] for c in db.quotelineitem.update.await_args_list]
        self.assertEqual(notes, ["priced by Asha\nRejected by customer — Price too high: cheaper elsewhere",
                                 "Rejected by customer — Price too high: cheaper elsewhere"])
        log = db.activitylog.create.await_args.kwargs["data"]
        self.assertEqual((log["action"], log["orderId"], log["userId"]), ("quote_rejected", "o1", "u1"))
        self.assertEqual(log["details"].data["reasonCode"], "price_too_high")
        self.assertEqual(send.await_args.kwargs["to"], "support@x.in")
        self.assertIn("Price too high", send.await_args.kwargs["subject"])

    async def test_a_recording_failure_never_raises(self):
        db = MagicMock()
        db.quotelineitem.update = AsyncMock(side_effect=RuntimeError("db down"))
        with patch.object(quote_rejection, "db", db), \
             patch("app.services.email_identity.support_identity", AsyncMock(return_value=(None, None, None))):
            await quote_rejection.record_rejection([SimpleNamespace(id="q1", orderId=None, projectId=None)],
                                                   reason_code="other", label="Other", text="x",
                                                   actor_id=None, by_customer=True)


class GroupEndpoint(unittest.IsolatedAsyncioTestCase):
    def _items(self):
        return [SimpleNamespace(id="q1", status="sent", orderId="o1", projectId="p1", quoteGroupId="g1", internalNotes=None)]

    async def test_customer_rejection_without_a_reason_is_refused_and_nothing_changes(self):
        from app.api.routes import quotes
        db = MagicMock()
        db.quotelineitem.find_many = AsyncMock(return_value=self._items())
        db.tx = MagicMock()
        with patch.object(quotes, "db", db), patch.object(quotes, "_assert_quote_owner", AsyncMock()):
            with self.assertRaises(HTTPException) as e:
                await quotes.update_quote_group_status(
                    "g1", quotes.QuoteLineItemStatusUpdate(status="rejected"), current_user={"id": "c1", "role": "customer"})
        self.assertEqual(e.exception.status_code, 400)
        db.tx.assert_not_called()

    async def test_customer_rejection_with_a_reason_is_recorded(self):
        from app.api.routes import quotes
        db = MagicMock()
        db.quotelineitem.find_many = AsyncMock(side_effect=[self._items(), []])
        tx = MagicMock()
        tx.quotelineitem.update = AsyncMock()
        ctx = MagicMock()
        ctx.__aenter__ = AsyncMock(return_value=tx)
        ctx.__aexit__ = AsyncMock(return_value=False)
        db.tx = MagicMock(return_value=ctx)
        record = AsyncMock()
        with patch.object(quotes, "db", db), patch.object(quotes, "_assert_quote_owner", AsyncMock()), \
             patch.object(quotes, "record_rejection", record):
            await quotes.update_quote_group_status(
                "g1", quotes.QuoteLineItemStatusUpdate(status="rejected", reasonCode="lead_time_too_long", reason="need it Friday"),
                current_user={"id": "c1", "role": "customer"})
        self.assertEqual(tx.quotelineitem.update.await_args.kwargs["data"]["status"], "rejected")
        kw = record.await_args.kwargs
        self.assertEqual((kw["reason_code"], kw["text"], kw["by_customer"], kw["group_id"]),
                         ("lead_time_too_long", "need it Friday", True, "g1"))


class OrderEndpoint(unittest.IsolatedAsyncioTestCase):
    def _no_payment_by_default(self):
        # The payment lookup reads its own db handle: no payment unless a test
        # says so (an error there now stops the request instead of passing).
        p = patch("app.api.routes.customer.has_succeeded_payment", AsyncMock(return_value=False))
        p.start()
        self.addCleanup(p.stop)

    def setUp(self):
        self._no_payment_by_default()

    def _items(self):
        return [SimpleNamespace(id="q1", status="sent", orderId="o1", quoteGroupId="g1", internalNotes=None)]

    async def test_order_rejection_without_reason_is_refused(self):
        from app.api.routes import customer
        db = MagicMock()
        mock_order = SimpleNamespace(id="o1", orderNumber="FW-1", status="placed", userId="c1", customer=None)
        db.order.find_unique = AsyncMock(return_value=mock_order)
        with patch.object(customer, "db", db):
            with self.assertRaises(HTTPException) as e:
                await customer.reject_order_quote(
                    "o1",
                    customer.RejectOrderQuotePayload(reasonCode=""),
                    current_user={"id": "c1", "role": "customer"},
                )
        self.assertEqual(e.exception.status_code, 400)

    async def test_order_rejection_by_unauthorized_user_is_forbidden(self):
        from app.api.routes import customer
        db = MagicMock()
        mock_order = SimpleNamespace(id="o1", orderNumber="FW-1", status="placed", userId="c1", customer=None)
        db.order.find_unique = AsyncMock(return_value=mock_order)
        with patch.object(customer, "db", db):
            with self.assertRaises(HTTPException) as e:
                await customer.reject_order_quote(
                    "o1",
                    customer.RejectOrderQuotePayload(reasonCode="price_too_high"),
                    current_user={"id": "different-user", "role": "customer"},
                )
        self.assertEqual(e.exception.status_code, 403)

    async def test_order_rejection_for_already_paid_order_is_conflict(self):
        from app.api.routes import customer
        db = MagicMock()
        mock_order = SimpleNamespace(id="o1", orderNumber="FW-1", status="paid", userId="c1", customer=None)
        db.order.find_unique = AsyncMock(return_value=mock_order)
        with patch.object(customer, "db", db):
            with self.assertRaises(HTTPException) as e:
                await customer.reject_order_quote(
                    "o1",
                    customer.RejectOrderQuotePayload(reasonCode="price_too_high"),
                    current_user={"id": "c1", "role": "customer"},
                )
        self.assertEqual(e.exception.status_code, 409)

    async def test_order_rejection_succeeds_and_records_rejection(self):
        from app.api.routes import customer
        db = MagicMock()
        mock_order = SimpleNamespace(id="o1", orderNumber="FW-100", status="placed", userId="c1", customer=None)
        db.order.find_unique = AsyncMock(return_value=mock_order)
        db.quotelineitem.find_many = AsyncMock(return_value=self._items())
        tx = MagicMock()
        tx.quotelineitem.update = AsyncMock()
        ctx = MagicMock()
        ctx.__aenter__ = AsyncMock(return_value=tx)
        ctx.__aexit__ = AsyncMock(return_value=False)
        db.tx = MagicMock(return_value=ctx)
        record = AsyncMock()
        with patch.object(customer, "db", db), patch("app.services.quote_rejection.record_rejection", record):
            res = await customer.reject_order_quote(
                "o1",
                customer.RejectOrderQuotePayload(reasonCode="price_too_high", reason="budget exceeded"),
                current_user={"id": "c1", "role": "customer"},
            )
        self.assertTrue(res["success"])
        self.assertEqual(res["reviewStage"], "quote_rejected")
        self.assertEqual(tx.quotelineitem.update.await_args.kwargs["data"]["status"], "rejected")
        kw = record.await_args.kwargs
        self.assertEqual(kw["reason_code"], "price_too_high")
        self.assertEqual(kw["text"], "budget exceeded")
        self.assertEqual(kw["by_customer"], True)


if __name__ == "__main__":
    unittest.main()
