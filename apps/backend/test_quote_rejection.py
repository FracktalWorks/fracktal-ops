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
        mock_publish = AsyncMock()
        with patch.object(quote_rejection, "db", db), \
             patch("app.services.notifications.publish_quote_event", mock_publish):
            await quote_rejection.record_rejection(items, reason_code="price_too_high", label="Price too high",
                                                   text="cheaper elsewhere", actor_id="u1", by_customer=True, group_id="g1")
        notes = [c.kwargs["data"]["internalNotes"] for c in db.quotelineitem.update.await_args_list]
        self.assertEqual(notes, ["priced by Asha\nRejected by customer — Price too high: cheaper elsewhere",
                                 "Rejected by customer — Price too high: cheaper elsewhere"])
        log = db.activitylog.create.await_args.kwargs["data"]
        self.assertEqual((log["action"], log["orderId"], log["userId"]), ("quote_rejected", "o1", "u1"))
        self.assertEqual(log["details"].data["reasonCode"], "price_too_high")
        mock_publish.assert_called_once()
        self.assertEqual(mock_publish.call_args.kwargs["event_type"], "quote.rejected")
        # Keyed by group and by this rejection, so a re-sent quote rejected
        # again is a new event rather than a deduplicated repeat.
        self.assertEqual(mock_publish.call_args.kwargs["group_id"], "g1")
        self.assertTrue(mock_publish.call_args.kwargs["transition_id"])
        self.assertEqual(mock_publish.call_args.kwargs["payload"]["reasonCode"], "price_too_high")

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

    async def test_a_group_rejection_sends_staff_one_alert_with_the_reason(self):
        # #466 review: record_rejection and the block after it both published
        # quote.rejected under different keys, so staff got two alerts.
        from app.api.routes import quotes
        db = MagicMock()
        db.quotelineitem.find_many = AsyncMock(side_effect=[self._items(), []])
        tx = MagicMock()
        tx.quotelineitem.update = AsyncMock()
        ctx = MagicMock()
        ctx.__aenter__ = AsyncMock(return_value=tx)
        ctx.__aexit__ = AsyncMock(return_value=False)
        db.tx = MagicMock(return_value=ctx)
        rec_db = MagicMock()
        rec_db.quotelineitem.update = AsyncMock()
        rec_db.activitylog.create = AsyncMock()
        publish = AsyncMock(return_value=SimpleNamespace(id="ev1"))
        with patch.object(quotes, "db", db), patch.object(quotes, "_assert_quote_owner", AsyncMock()), \
             patch.object(quote_rejection, "db", rec_db), \
             patch("app.services.notifications.publish_quote_event", publish), \
             patch("app.services.notifications.process_event", AsyncMock()):
            await quotes.update_quote_group_status(
                "g1", quotes.QuoteLineItemStatusUpdate(status="rejected", reasonCode="price_too_high"),
                current_user={"id": "c1", "role": "customer"})
        rejected = [c.kwargs for c in publish.await_args_list if c.kwargs["event_type"] == "quote.rejected"]
        self.assertEqual(len(rejected), 1, publish.await_args_list)
        self.assertEqual(rejected[0]["payload"]["reasonCode"], "price_too_high")
        self.assertEqual(rejected[0]["group_id"], "g1")
        self.assertTrue(rejected[0]["transition_id"])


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
        db.payment.find_first = AsyncMock(return_value=None)
        db.payment.find_many = AsyncMock(return_value=[])
        with patch.object(customer, "db", db), patch("app.services.production_gate.db", db):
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
        db.payment.find_first = AsyncMock(return_value=None)
        db.payment.find_many = AsyncMock(return_value=[])
        db.quotelineitem.find_many = AsyncMock(return_value=self._items())
        tx = MagicMock()
        tx.payment.find_first = AsyncMock(return_value=None)
        tx.order.find_unique = AsyncMock(return_value=SimpleNamespace(paidAt=None, status="placed"))
        tx.payment.update_many = AsyncMock(return_value=0)
        tx.order.update_many = AsyncMock(return_value=1)
        tx.quotelineitem.update = AsyncMock()
        tx.activitylog.create = AsyncMock()
        ctx = MagicMock()
        ctx.__aenter__ = AsyncMock(return_value=tx)
        ctx.__aexit__ = AsyncMock(return_value=False)
        db.tx = MagicMock(return_value=ctx)
        record = AsyncMock()
        with patch.object(customer, "db", db), \
             patch("app.services.production_gate.db", db), \
             patch("app.services.quote_rejection.record_rejection", record):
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


class PendingPaymentQuoteDeclineTests(unittest.IsolatedAsyncioTestCase):
    """#489: Dismissing checkout leaves a quote-backed order in pending_payment;
    it must stay declineable while unpaid, block non-quote orders, and check
    provider capture state before accepting a decline."""

    def _quote_line(self, status="accepted", sent_at="2026-11-01T00:00:00Z"):
        return SimpleNamespace(
            id="q1", status=status, sentAt=sent_at, orderId="o1", quoteGroupId="g1", internalNotes=None
        )

    def _tx_mock(self, update_many_return=1, tx_order=None):
        tx = MagicMock()
        tx.payment.find_first = AsyncMock(return_value=None)
        # The decline re-reads the order in its transaction (paid = paidAt).
        tx.order.find_unique = AsyncMock(return_value=tx_order or SimpleNamespace(paidAt=None, status="pending_payment"))
        tx.payment.update_many = AsyncMock(return_value=1)
        tx.order.update_many = AsyncMock(return_value=update_many_return)
        tx.quotelineitem.update = AsyncMock()
        tx.activitylog.create = AsyncMock()
        ctx = MagicMock()
        ctx.__aenter__ = AsyncMock(return_value=tx)
        ctx.__aexit__ = AsyncMock(return_value=False)
        return tx, ctx

    def _base_db(self, mock_order, lines, tx_ctx):
        db = MagicMock()
        db.order.find_unique = AsyncMock(return_value=mock_order)
        db.payment.find_first = AsyncMock(return_value=None)
        db.payment.find_many = AsyncMock(return_value=[])
        db.quotelineitem.find_many = AsyncMock(return_value=lines)
        db.tx = MagicMock(return_value=tx_ctx)
        return db

    async def test_unpaid_review_quote_pending_payment_can_be_declined_and_reverts_to_placed(self):
        from app.api.routes import customer
        mock_order = SimpleNamespace(
            id="o1", orderNumber="FW-100", status="pending_payment",
            reviewBeforePayment=True, userId="c1", customer=None,
        )
        tx, ctx = self._tx_mock(update_many_return=1)
        db = self._base_db(mock_order, [self._quote_line(status="accepted")], ctx)
        db.payment.find_many = AsyncMock(return_value=[SimpleNamespace(id="p1", gateway="razorpay", intentId="rzp_1", status="pending")])
        record = AsyncMock()

        with patch.object(customer, "db", db), \
             patch("app.services.production_gate.db", db), \
             patch("app.services.payments.verify_no_captured_payment", AsyncMock()) as verify_mock, \
             patch("app.services.quote_rejection.record_rejection", record):
            res = await customer.reject_order_quote(
                "o1",
                customer.RejectOrderQuotePayload(reasonCode="price_too_high", reason="too steep"),
                current_user={"id": "c1", "role": "customer"},
            )

        self.assertTrue(res["success"])
        self.assertEqual(res["status"], "placed")
        self.assertEqual(res["reviewStage"], "quote_rejected")
        verify_mock.assert_awaited_once()
        tx.order.update_many.assert_awaited_once()
        self.assertEqual(tx.order.update_many.await_args.kwargs["data"]["status"], "placed")
        self.assertEqual(tx.quotelineitem.update.await_args.kwargs["data"]["status"], "rejected")
        tx.payment.update_many.assert_awaited_once_with(
            where={"orderId": "o1", "status": "pending"}, data={"status": "failed"}
        )

    async def test_a_refund_flagged_capture_does_not_block_declining_the_current_quote(self):
        """#489: an old checkout captured after a re-quote is flagged for a refund
        (succeeded row, paidAt unset). The customer must still be able to
        decline the re-sent quote: the in-transaction check reads paidAt,
        not 'any succeeded payment'."""
        from app.api.routes import customer
        mock_order = SimpleNamespace(
            id="o1", orderNumber="FW-102", status="placed",
            reviewBeforePayment=True, userId="c1", customer=None, paidAt=None,
        )
        tx, ctx = self._tx_mock(update_many_return=1, tx_order=mock_order)
        tx.payment.find_first = AsyncMock(return_value=SimpleNamespace(id="pay-old", status="succeeded"))
        db = self._base_db(mock_order, [self._quote_line(status="sent")], ctx)
        db.payment.find_first = AsyncMock(return_value=SimpleNamespace(id="pay-old", status="succeeded"))

        with patch.object(customer, "db", db), \
             patch("app.services.production_gate.db", db), \
             patch("app.services.payments.verify_no_captured_payment", AsyncMock()), \
             patch("app.services.quote_rejection.record_rejection", AsyncMock()):
            res = await customer.reject_order_quote(
                "o1",
                customer.RejectOrderQuotePayload(reasonCode="price_too_high", reason=""),
                current_user={"id": "c1", "role": "customer"},
            )
        self.assertTrue(res["success"])
        self.assertEqual(res["reviewStage"], "quote_rejected")

    async def test_an_order_paid_by_the_time_the_decline_commits_is_refused(self):
        """A capture that marked the order paid between the early checks and the
        decline transaction stops the decline."""
        from datetime import datetime, timezone
        from app.api.routes import customer
        mock_order = SimpleNamespace(
            id="o1", orderNumber="FW-103", status="pending_payment",
            reviewBeforePayment=True, userId="c1", customer=None, paidAt=None,
        )
        paid_now = SimpleNamespace(paidAt=datetime(2026, 12, 4, tzinfo=timezone.utc), status="paid")
        tx, ctx = self._tx_mock(update_many_return=1, tx_order=paid_now)
        db = self._base_db(mock_order, [self._quote_line(status="accepted")], ctx)

        with patch.object(customer, "db", db), \
             patch("app.services.production_gate.db", db), \
             patch("app.services.payments.verify_no_captured_payment", AsyncMock()), \
             patch("app.services.quote_rejection.record_rejection", AsyncMock()), \
             self.assertRaises(customer.HTTPException) as ctx_err:
            await customer.reject_order_quote(
                "o1",
                customer.RejectOrderQuotePayload(reasonCode="price_too_high", reason=""),
                current_user={"id": "c1", "role": "customer"},
            )
        self.assertEqual(ctx_err.exception.status_code, 409)
        tx.order.update_many.assert_not_awaited()

    async def test_unpaid_standalone_quote_pending_payment_declines_to_cancelled(self):
        from app.api.routes import customer
        mock_order = SimpleNamespace(
            id="o1", orderNumber="FW-101", status="pending_payment",
            reviewBeforePayment=False, userId="c1", customer=None,
        )
        tx, ctx = self._tx_mock(update_many_return=1)
        db = self._base_db(mock_order, [self._quote_line(status="accepted")], ctx)
        record = AsyncMock()

        with patch.object(customer, "db", db), \
             patch("app.services.production_gate.db", db), \
             patch("app.services.payments.verify_no_captured_payment", AsyncMock()), \
             patch("app.services.quote_rejection.record_rejection", record):
            res = await customer.reject_order_quote(
                "o1",
                customer.RejectOrderQuotePayload(reasonCode="ordered_elsewhere"),
                current_user={"id": "c1", "role": "customer"},
            )

        self.assertTrue(res["success"])
        self.assertEqual(res["status"], "cancelled")
        self.assertIsNone(res["reviewStage"])
        self.assertEqual(tx.order.update_many.await_args.kwargs["data"]["status"], "cancelled")

    async def test_non_quote_pending_payment_order_cannot_be_declined(self):
        from app.api.routes import customer
        mock_order = SimpleNamespace(
            id="o-ordinary", orderNumber="FW-ORD", status="pending_payment",
            reviewBeforePayment=False, userId="c1", customer=None,
        )
        _, ctx = self._tx_mock()
        db = self._base_db(mock_order, [self._quote_line(status="accepted", sent_at=None)], ctx)
        db.tx = MagicMock()

        with patch.object(customer, "db", db), \
             patch("app.services.production_gate.db", db), \
             patch("app.services.payments.verify_no_captured_payment", AsyncMock()):
            with self.assertRaises(HTTPException) as ctx_err:
                await customer.reject_order_quote(
                    "o-ordinary",
                    customer.RejectOrderQuotePayload(reasonCode="price_too_high"),
                    current_user={"id": "c1", "role": "customer"},
                )
        self.assertEqual(ctx_err.exception.status_code, 400)
        db.tx.assert_not_called()

    async def test_decline_blocked_when_gateway_captured_payment_before_webhook(self):
        from app.api.routes import customer
        mock_order = SimpleNamespace(
            id="o1", orderNumber="FW-102", status="pending_payment",
            reviewBeforePayment=True, userId="c1", customer=None,
        )
        _, ctx = self._tx_mock()
        db = self._base_db(mock_order, [], ctx)
        db.tx = MagicMock()

        captured_err = HTTPException(status_code=409, detail="Cannot decline quote: payment has already been captured for this order.")
        with patch.object(customer, "db", db), \
             patch("app.services.production_gate.db", db), \
             patch("app.services.payments.verify_no_captured_payment", AsyncMock(side_effect=captured_err)):
            with self.assertRaises(HTTPException) as ctx_err:
                await customer.reject_order_quote(
                    "o1",
                    customer.RejectOrderQuotePayload(reasonCode="price_too_high"),
                    current_user={"id": "c1", "role": "customer"},
                )
        self.assertEqual(ctx_err.exception.status_code, 409)
        db.tx.assert_not_called()

    async def test_decline_aborts_on_concurrent_webhook_race(self):
        from app.api.routes import customer
        mock_order = SimpleNamespace(
            id="o1", orderNumber="FW-103", status="pending_payment",
            reviewBeforePayment=True, userId="c1", customer=None,
        )
        # Concurrent webhook already moved order away from pending_payment -> 0 rows updated
        tx, ctx = self._tx_mock(update_many_return=0)
        db = self._base_db(mock_order, [self._quote_line(status="accepted")], ctx)
        record = AsyncMock()

        with patch.object(customer, "db", db), \
             patch("app.services.production_gate.db", db), \
             patch("app.services.payments.verify_no_captured_payment", AsyncMock()), \
             patch("app.services.quote_rejection.record_rejection", record):
            with self.assertRaises(HTTPException) as exc:
                await customer.reject_order_quote(
                    "o1",
                    customer.RejectOrderQuotePayload(reasonCode="price_too_high"),
                    current_user={"id": "c1", "role": "customer"},
                )
        self.assertEqual(exc.exception.status_code, 409)
        tx.quotelineitem.update.assert_not_awaited()
        record.assert_not_awaited()

    async def test_integration_decline_route_gateway_check_and_payment_update(self):
        """Exercise reject_order_quote + real verify_no_captured_payment + RazorpayProvider
        without mocking verify_no_captured_payment away."""
        from datetime import datetime, timedelta, timezone
        from app.api.routes import customer

        mock_order = SimpleNamespace(
            id="o-int", orderNumber="FW-INT", status="pending_payment",
            reviewBeforePayment=True, userId="c1", customer=None,
        )
        # 1) Fresh Razorpay intent (< lock window) cannot be closed -> 409 conflict
        fresh_pending = SimpleNamespace(
            id="pay-int", orderId="o-int", gateway="razorpay", intentId="order_rzp_1",
            status="pending", createdAt=datetime.now(timezone.utc) - timedelta(seconds=20),
        )
        tx, ctx = self._tx_mock(update_many_return=1)
        db = self._base_db(mock_order, [self._quote_line(status="accepted")], ctx)
        db.payment.find_many = AsyncMock(return_value=[fresh_pending])

        mock_rzp_client = MagicMock()
        mock_rzp_client.order.payments = MagicMock(return_value={"items": []})
        mock_rzp_client.order.fetch = MagicMock(return_value={"id": "order_rzp_1", "status": "created"})

        with patch.object(customer, "db", db), \
             patch("app.services.production_gate.db", db), \
             patch.dict("os.environ", {"RAZORPAY_KEY_ID": "rzp_test", "RAZORPAY_KEY_SECRET": "secret"}), \
             patch("app.services.payments.razorpay_provider.razorpay.Client", return_value=mock_rzp_client):
            with self.assertRaises(HTTPException) as fresh_err:
                await customer.reject_order_quote(
                    "o-int",
                    customer.RejectOrderQuotePayload(reasonCode="price_too_high"),
                    current_user={"id": "c1", "role": "customer"},
                )
            self.assertEqual(fresh_err.exception.status_code, 409)
            self.assertIn("checkout session is still open", fresh_err.exception.detail.lower())

            # 2) Stale unpaid intent (> lock window) verifies against Razorpay, declines,
            # marks local pending payment failed, and logs quoteLineIds in quote_declined.
            stale_pending = SimpleNamespace(
                id="pay-int", orderId="o-int", gateway="razorpay", intentId="order_rzp_1",
                status="pending", createdAt=datetime.now(timezone.utc) - timedelta(minutes=30),
            )
            db.payment.find_many = AsyncMock(return_value=[stale_pending])
            record = AsyncMock()
            with patch("app.services.quote_rejection.record_rejection", record):
                res = await customer.reject_order_quote(
                    "o-int",
                    customer.RejectOrderQuotePayload(reasonCode="price_too_high"),
                    current_user={"id": "c1", "role": "customer"},
                )

        self.assertEqual(res["status"], "placed")
        self.assertEqual(res["reviewStage"], "quote_rejected")
        tx.payment.update_many.assert_awaited_once_with(
            where={"orderId": "o-int", "status": "pending"}, data={"status": "failed"}
        )
        tx.activitylog.create.assert_awaited_once()
        log_data = tx.activitylog.create.await_args.kwargs["data"]
        self.assertEqual(log_data["action"], "quote_declined")
        self.assertEqual(log_data["details"].data["quoteLineIds"], ["q1"])

    async def test_db_error_in_has_succeeded_payment_propagates_instead_of_failing_open(self):
        from app.api.routes import customer
        mock_order = SimpleNamespace(
            id="o-err", orderNumber="FW-ERR", status="pending_payment",
            reviewBeforePayment=True, userId="c1", customer=None,
        )
        db = MagicMock()
        db.order.find_unique = AsyncMock(return_value=mock_order)
        db.payment.find_first = AsyncMock(side_effect=RuntimeError("db unreachable"))

        with patch.object(customer, "db", db), \
             patch("app.services.production_gate.db", db):
            with self.assertRaises(HTTPException) as ctx_err:
                await customer.reject_order_quote(
                    "o-err",
                    customer.RejectOrderQuotePayload(reasonCode="price_too_high"),
                    current_user={"id": "c1", "role": "customer"},
                )
        self.assertEqual(ctx_err.exception.status_code, 500)

    async def test_get_order_exposes_quote_provenance_only_for_quote_backed_orders(self):
        from app.api.routes import customer
        from datetime import datetime, timezone

        def _make_order(order_id, status, review, quote_lines, paid_at=None):
            # Paid is orders.paidAt (#503).
            m = MagicMock(
                id=order_id, orderNumber=f"FW-{order_id}", status=status,
                reviewBeforePayment=review, userId="c1", customerId=None,
                customer=None, items=[], quoteLineItems=quote_lines, paidAt=paid_at,
                sentToProductionAt=None, createdAt=datetime(2026, 11, 1, tzinfo=timezone.utc),
            )
            m.model_dump.return_value = {
                "id": order_id, "orderNumber": f"FW-{order_id}", "status": status,
                "reviewBeforePayment": review, "items": [],
                "quoteLineItems": [{"id": getattr(q, "id", "q"), "status": q.status, "sentAt": q.sentAt} for q in quote_lines],
            }
            return m

        quoted_pending = _make_order("q-pend", "pending_payment", True, [self._quote_line(status="accepted")])
        ordinary_pending = _make_order("ord-pend", "pending_payment", False, [self._quote_line(status="accepted", sent_at=None)])
        quoted_paid = _make_order(
            "q-paid", "pending_payment", True, [self._quote_line(status="accepted")],
            paid_at=datetime(2026, 12, 3, tzinfo=timezone.utc),
        )

        db = MagicMock()
        db.activitylog.find_first = AsyncMock(return_value=None)

        with patch.object(customer, "db", db), \
             patch.object(customer, "order_display_name", return_value="Part"):
            db.order.find_unique = AsyncMock(return_value=quoted_pending)
            res_quoted = await customer.get_order("q-pend", current_user={"id": "c1", "role": "customer"})

            db.order.find_unique = AsyncMock(return_value=ordinary_pending)
            res_ordinary = await customer.get_order("ord-pend", current_user={"id": "c1", "role": "customer"})

            db.order.find_unique = AsyncMock(return_value=quoted_paid)
            res_paid = await customer.get_order("q-paid", current_user={"id": "c1", "role": "customer"})

        self.assertTrue(res_quoted["quoteBacked"])
        self.assertTrue(res_quoted["canDeclineQuote"])
        self.assertFalse(res_quoted["hasSucceededPayment"])

        self.assertFalse(res_ordinary["quoteBacked"])
        self.assertFalse(res_ordinary["canDeclineQuote"])

        # Paid (paidAt set): no decline once the money is in.
        self.assertTrue(res_paid["hasSucceededPayment"])
        self.assertFalse(res_paid["canDeclineQuote"])


if __name__ == "__main__":
    unittest.main()
