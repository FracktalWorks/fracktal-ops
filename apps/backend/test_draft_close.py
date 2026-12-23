"""#574 item 5: drafts close when their prices expire, customers can discard
one, and a closed draft stays out of the order lists.

Owner decisions: 2026-12-12 (close at the 30-day price expiry: cancelled,
reason logged, no email; a Discard button) and 2026-12-14 (closed drafts are
left out of the default lists; staff find them under Cancelled). Mocked DB,
no network.
"""
import os
import unittest
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

os.environ.setdefault("JWT_SECRET_KEY", "ci-test-secret-not-for-production-use")

from httpx import ASGITransport, AsyncClient  # noqa: E402

from app.api.routes.auth import get_current_user_optional  # noqa: E402
from app.services import order_drafts  # noqa: E402
from app.services.order_drafts import (  # noqa: E402
    DRAFT_CLOSED_ACTION, REASON_DISCARDED, REASON_EXPIRED, DraftNotOpen,
    close_draft, close_expired_drafts, closed_draft_ids, draft_expired_at,
)
from main import app  # noqa: E402

NOW = datetime(2026, 12, 14, 12, 0, tzinfo=timezone.utc)
DRAFT_ID = "11111111-1111-1111-1111-111111111111"
CUSTOMER = {"id": "33333333-3333-3333-3333-333333333333", "email": "owner@example.com", "role": "customer"}
OTHER = {"id": "44444444-4444-4444-4444-444444444444", "email": "other@example.com", "role": "customer"}
STAFF = {"id": "55555555-5555-5555-5555-555555555555", "email": "staff@example.com", "role": "internal"}


def qline(i, expires, order_id=DRAFT_ID):
    return SimpleNamespace(id=f"q{i}", orderId=order_id, expiresAt=expires)


class ExpiryRuleTests(unittest.TestCase):
    def test_an_expired_price_closes_the_draft(self):
        order = SimpleNamespace(createdAt=NOW - timedelta(days=31))
        expired = NOW - timedelta(days=1)
        self.assertEqual(draft_expired_at(order, [qline(1, expired), qline(2, NOW + timedelta(days=3))], NOW), expired)

    def test_live_prices_keep_it_open(self):
        order = SimpleNamespace(createdAt=NOW - timedelta(days=60))
        self.assertIsNone(draft_expired_at(order, [qline(1, NOW + timedelta(days=1))], NOW))

    def test_with_no_expiry_it_closes_30_days_after_it_was_made(self):
        self.assertIsNone(draft_expired_at(SimpleNamespace(createdAt=NOW - timedelta(days=29)), [], NOW))
        old = SimpleNamespace(createdAt=NOW - timedelta(days=31))
        self.assertEqual(draft_expired_at(old, [qline(1, None)], NOW), old.createdAt + timedelta(days=30))


class _Tx:
    def __init__(self, tx):
        self.tx = tx

    async def __aenter__(self):
        return self.tx

    async def __aexit__(self, *a):
        return False


def _db(order):
    tx = MagicMock()
    tx.query_raw = AsyncMock()
    tx.order.find_unique = AsyncMock(return_value=order)
    tx.order.update = AsyncMock()
    tx.orderitem.update = AsyncMock()
    tx.quotelineitem.find_many = AsyncMock(return_value=[qline(1, None), qline(2, None)])
    tx.quotelineitem.update = AsyncMock()
    tx.activitylog.create = AsyncMock()
    db = MagicMock()
    db.tx = MagicMock(return_value=_Tx(tx))
    return db, tx


def _draft(status="model_confirmed"):
    items = [SimpleNamespace(id="i1", quoteLineId="q1"), SimpleNamespace(id="i2", quoteLineId="q2")]
    return SimpleNamespace(id=DRAFT_ID, status=status, items=items)


class CloseDraftTests(unittest.IsolatedAsyncioTestCase):
    async def test_closing_cancels_frees_the_parts_and_logs_the_reason(self):
        db, tx = _db(_draft())
        with patch("app.services.email.send_email_async", AsyncMock()) as send:
            await close_draft(DRAFT_ID, reason=REASON_EXPIRED, details={"pricesExpiredAt": "x"}, client=db)
        tx.query_raw.assert_awaited_once()  # row lock
        tx.order.update.assert_awaited_once_with(where={"id": DRAFT_ID}, data={"status": "cancelled"})
        # Each item lets go of its quote line: OrderItem.quoteLineId is unique.
        self.assertEqual([c.kwargs["data"] for c in tx.orderitem.update.await_args_list],
                         [{"quoteLine": {"disconnect": True}}] * 2)
        self.assertEqual([c.kwargs["data"] for c in tx.quotelineitem.update.await_args_list],
                         [{"status": "draft", "order": {"disconnect": True}}] * 2)
        log = tx.activitylog.create.await_args.kwargs["data"]
        self.assertEqual(log["action"], DRAFT_CLOSED_ACTION)
        self.assertEqual(log["orderId"], DRAFT_ID)
        self.assertEqual(log["details"].data["reason"], REASON_EXPIRED)
        self.assertEqual(log["details"].data["releasedQuoteLines"], ["q1", "q2"])
        send.assert_not_awaited()  # never an order, so no cancellation email

    async def test_a_checked_out_order_is_not_a_draft(self):
        for status in ("placed", "pending_payment", "cancelled"):
            with self.subTest(status=status):
                db, tx = _db(_draft(status))
                with self.assertRaises(DraftNotOpen):
                    await close_draft(DRAFT_ID, reason=REASON_DISCARDED, client=db)
                tx.order.update.assert_not_awaited()
                tx.activitylog.create.assert_not_awaited()


class CloseExpiredTests(unittest.IsolatedAsyncioTestCase):
    def _db(self):
        fresh = SimpleNamespace(id="d-fresh", createdAt=NOW - timedelta(days=2))
        stale = SimpleNamespace(id="d-stale", createdAt=NOW - timedelta(days=40))
        db = MagicMock()
        db.order.find_many = AsyncMock(return_value=[fresh, stale])
        db.quotelineitem.find_many = AsyncMock(return_value=[
            qline(1, NOW + timedelta(days=28), "d-fresh"), qline(2, NOW - timedelta(days=10), "d-stale"),
        ])
        return db

    async def test_only_expired_drafts_close(self):
        db = self._db()
        with patch.object(order_drafts, "close_draft", AsyncMock()) as close:
            closed = await close_expired_drafts(now=NOW, client=db)
        self.assertEqual(closed, ["d-stale"])
        self.assertEqual(close.await_args.args[0], "d-stale")
        self.assertEqual(close.await_args.kwargs["reason"], REASON_EXPIRED)
        self.assertEqual(db.order.find_many.await_args.kwargs["where"], {"status": "model_confirmed"})

    async def test_a_dry_run_closes_nothing(self):
        with patch.object(order_drafts, "close_draft", AsyncMock()) as close:
            self.assertEqual(await close_expired_drafts(now=NOW, dry_run=True, client=self._db()), ["d-stale"])
        close.assert_not_awaited()

    async def test_one_failure_does_not_stop_the_rest(self):
        db = self._db()
        db.quotelineitem.find_many = AsyncMock(return_value=[
            qline(1, NOW - timedelta(days=1), "d-fresh"), qline(2, NOW - timedelta(days=10), "d-stale"),
        ])
        with patch.object(order_drafts, "close_draft", AsyncMock(side_effect=[RuntimeError("boom"), None])):
            self.assertEqual(await close_expired_drafts(now=NOW, client=db), ["d-stale"])

    async def test_closed_ids_come_from_the_log(self):
        db = MagicMock()
        db.activitylog.find_many = AsyncMock(return_value=[SimpleNamespace(orderId="a"), SimpleNamespace(orderId="a")])
        self.assertEqual(await closed_draft_ids(db), ["a"])
        self.assertEqual(db.activitylog.find_many.await_args.kwargs["where"], {"action": DRAFT_CLOSED_ACTION})


class RetentionJobTests(unittest.IsolatedAsyncioTestCase):
    async def test_the_cleanup_run_closes_expired_drafts_first_and_counts_them(self):
        from app.services.retention_service import retention_service
        for dry_run in (False, True):
            with self.subTest(dry_run=dry_run), \
                 patch("app.services.order_drafts.close_expired_drafts", AsyncMock(return_value=["a", "b"])) as close, \
                 patch("app.services.retention_service.db") as db, \
                 patch.object(retention_service, "get_quote_retention_days", AsyncMock(return_value=35)), \
                 patch.object(retention_service, "get_delivered_order_retention_days", AsyncMock(return_value=21)):
                db.uploadedfile.find_many = AsyncMock(return_value=[])
                stats = await retention_service.cleanup_unreferenced_files(dry_run=dry_run)
            self.assertEqual(stats["drafts_closed"], 2)
            self.assertEqual(close.await_args.kwargs["dry_run"], dry_run)

    async def test_a_failure_closing_drafts_does_not_stop_file_cleanup(self):
        from app.services.retention_service import retention_service
        with patch("app.services.order_drafts.close_expired_drafts", AsyncMock(side_effect=RuntimeError("db"))), \
             patch("app.services.retention_service.db") as db, \
             patch.object(retention_service, "get_quote_retention_days", AsyncMock(return_value=35)), \
             patch.object(retention_service, "get_delivered_order_retention_days", AsyncMock(return_value=21)):
            db.uploadedfile.find_many = AsyncMock(return_value=[])
            stats = await retention_service.cleanup_unreferenced_files()
        self.assertEqual(stats["drafts_closed"], 0)
        db.uploadedfile.find_many.assert_awaited()


class _Http(unittest.IsolatedAsyncioTestCase):
    def tearDown(self):
        app.dependency_overrides.pop(get_current_user_optional, None)

    async def call(self, user, method, url, db):
        app.dependency_overrides[get_current_user_optional] = lambda: user
        with patch("app.api.routes.customer.db", db):
            async with AsyncClient(transport=ASGITransport(app=app), base_url="http://t") as c:
                return await c.request(method, url)


def _list_db(orders=(), closed=()):
    db = MagicMock()
    db.order.find_many = AsyncMock(return_value=list(orders))
    db.order.count = AsyncMock(return_value=len(orders))
    db.activitylog.find_many = AsyncMock(return_value=[SimpleNamespace(orderId=i) for i in closed])
    db.quotelineitem.find_many = AsyncMock(return_value=[])
    return db


class ListHidingTests(_Http):
    async def test_closed_drafts_are_left_out_of_the_default_lists(self):
        for user, query in ((CUSTOMER, ""), (STAFF, ""), (CUSTOMER, "?status_filter=cancelled"),
                            (CUSTOMER, "?status_filter=cancelled,refunded")):
            with self.subTest(role=user["role"], query=query):
                db = _list_db(closed=["c1"])
                r = await self.call(user, "GET", f"/api/customers/orders/all{query}", db)
                self.assertEqual(r.status_code, 200, r.text)
                for call in (db.order.find_many, db.order.count):
                    self.assertIn({"id": {"not_in": ["c1"]}}, call.await_args.kwargs["where"]["AND"])

    async def test_staff_find_them_under_cancelled(self):
        for query in ("cancelled", "cancelled,refunded"):
            with self.subTest(query=query):
                db = _list_db(closed=["c1"])
                r = await self.call(STAFF, "GET", f"/api/customers/orders/all?status_filter={query}", db)
                self.assertEqual(r.status_code, 200, r.text)
                self.assertNotIn("AND", db.order.find_many.await_args.kwargs["where"])
                db.activitylog.find_many.assert_not_awaited()

    async def test_other_status_filters_skip_the_lookup(self):
        db = _list_db()
        await self.call(STAFF, "GET", "/api/customers/orders/all?status_filter=in_production", db)
        db.activitylog.find_many.assert_not_awaited()


def _draft_row(order_id, **kw):
    base = dict(id=order_id, orderNumber=f"FW-{order_id[:4]}", status="model_confirmed", userId=CUSTOMER["id"],
                createdAt=NOW - timedelta(days=40), items=[SimpleNamespace(id="i")], customer=None,
                reviewBeforePayment=False, projectName=None, project=None, totalAmount=100.0)
    base.update(kw)
    row = MagicMock(**base)
    row.model_dump = MagicMock(return_value={**base, "items": [{"id": "i"}]})
    return row


class AwaitingCheckoutListTests(_Http):
    async def _awaiting(self, close_result):
        stale = _draft_row("aaaaaaaa-0000-0000-0000-000000000000")
        fresh = _draft_row("bbbbbbbb-0000-0000-0000-000000000000", createdAt=datetime.now(timezone.utc))
        db = _list_db([stale, fresh])
        db.quotelineitem.find_many = AsyncMock(return_value=[
            qline(1, datetime.now(timezone.utc) - timedelta(days=5), stale.id),
            qline(2, datetime.now(timezone.utc) + timedelta(days=20), fresh.id),
        ])
        with patch("app.api.routes.customer.close_expired_drafts", close_result) as close:
            r = await self.call(CUSTOMER, "GET", "/api/customers/orders/all?status_filter=model_confirmed", db)
        self.assertEqual(r.status_code, 200, r.text)
        return r.json(), close, stale, fresh

    async def test_an_expired_draft_closes_and_leaves_the_list(self):
        body, close, stale, fresh = await self._awaiting(AsyncMock(return_value=["aaaaaaaa-0000-0000-0000-000000000000"]))
        self.assertEqual(close.await_args.kwargs["order_ids"], [stale.id])
        self.assertEqual([o["id"] for o in body["orders"]], [fresh.id])
        self.assertEqual(body["total"], 1)

    async def test_if_closing_fails_it_stays_listed_with_its_label(self):
        body, _, stale, _ = await self._awaiting(AsyncMock(side_effect=RuntimeError("db")))
        listed = {o["id"]: o for o in body["orders"]}
        self.assertIn(stale.id, listed)
        self.assertIsNotNone(listed[stale.id]["pricesExpiredAt"])


class DiscardTests(_Http):
    def _db(self, order):
        db = MagicMock()
        db.order.find_unique = AsyncMock(return_value=order)
        return db

    async def test_the_owner_discards_their_draft(self):
        order = SimpleNamespace(id=DRAFT_ID, orderNumber="FW-1", status="model_confirmed", userId=CUSTOMER["id"])
        with patch("app.api.routes.customer.close_draft", AsyncMock()) as close:
            r = await self.call(CUSTOMER, "POST", f"/api/customers/orders/{DRAFT_ID}/discard", self._db(order))
        self.assertEqual(r.status_code, 200, r.text)
        self.assertEqual(r.json()["status"], "cancelled")
        self.assertEqual(close.await_args.kwargs["reason"], REASON_DISCARDED)
        self.assertEqual(close.await_args.kwargs["actor_id"], CUSTOMER["id"])

    async def test_a_guest_discards_a_guest_draft_by_its_id(self):
        order = SimpleNamespace(id=DRAFT_ID, orderNumber="FW-1", status="model_confirmed", userId=None)
        with patch("app.api.routes.customer.close_draft", AsyncMock()) as close:
            r = await self.call(None, "POST", f"/api/customers/orders/{DRAFT_ID}/discard", self._db(order))
        self.assertEqual(r.status_code, 200, r.text)
        self.assertIsNone(close.await_args.kwargs["actor_id"])

    async def test_someone_elses_draft_is_refused(self):
        order = SimpleNamespace(id=DRAFT_ID, orderNumber="FW-1", status="model_confirmed", userId=CUSTOMER["id"])
        for user in (OTHER, None):
            with self.subTest(user=user and user["id"]), \
                 patch("app.api.routes.customer.close_draft", AsyncMock()) as close:
                r = await self.call(user, "POST", f"/api/customers/orders/{DRAFT_ID}/discard", self._db(order))
                self.assertEqual(r.status_code, 403, r.text)
                close.assert_not_awaited()

    async def test_a_checked_out_order_cannot_be_discarded(self):
        order = SimpleNamespace(id=DRAFT_ID, orderNumber="FW-1", status="placed", userId=CUSTOMER["id"])
        with patch("app.api.routes.customer.close_draft", AsyncMock()) as close:
            r = await self.call(CUSTOMER, "POST", f"/api/customers/orders/{DRAFT_ID}/discard", self._db(order))
        self.assertEqual(r.status_code, 409, r.text)
        close.assert_not_awaited()

    async def test_checkout_winning_the_race_is_a_conflict(self):
        order = SimpleNamespace(id=DRAFT_ID, orderNumber="FW-1", status="model_confirmed", userId=CUSTOMER["id"])
        with patch("app.api.routes.customer.close_draft", AsyncMock(side_effect=DraftNotOpen(DRAFT_ID))):
            r = await self.call(CUSTOMER, "POST", f"/api/customers/orders/{DRAFT_ID}/discard", self._db(order))
        self.assertEqual(r.status_code, 409, r.text)

    async def test_an_unknown_or_malformed_id_is_not_found(self):
        r = await self.call(CUSTOMER, "POST", "/api/customers/orders/not-a-uuid/discard", self._db(None))
        self.assertEqual(r.status_code, 404)
        r = await self.call(CUSTOMER, "POST", f"/api/customers/orders/{DRAFT_ID}/discard", self._db(None))
        self.assertEqual(r.status_code, 404)


class DiscardIdempotentTests(_Http):
    def _db(self, status, logged):
        order = SimpleNamespace(id=DRAFT_ID, orderNumber="FW-1", status=status, userId=CUSTOMER["id"])
        db = MagicMock()
        db.order.find_unique = AsyncMock(return_value=order)
        db.activitylog.find_first = AsyncMock(return_value=SimpleNamespace(id="log") if logged else None)
        return db

    async def test_discarding_a_draft_that_already_closed_succeeds(self):
        db = self._db("cancelled", logged=True)
        with patch("app.api.routes.customer.close_draft", AsyncMock()) as close:
            r = await self.call(CUSTOMER, "POST", f"/api/customers/orders/{DRAFT_ID}/discard", db)
        self.assertEqual(r.status_code, 200, r.text)
        close.assert_not_awaited()
        self.assertEqual(db.activitylog.find_first.await_args.kwargs["where"],
                         {"orderId": DRAFT_ID, "action": DRAFT_CLOSED_ACTION})

    async def test_a_real_cancelled_order_is_still_refused(self):
        r = await self.call(CUSTOMER, "POST", f"/api/customers/orders/{DRAFT_ID}/discard", self._db("cancelled", logged=False))
        self.assertEqual(r.status_code, 409, r.text)

    async def test_closed_by_the_job_in_between_succeeds(self):
        db = self._db("model_confirmed", logged=True)
        db.order.find_unique = AsyncMock(side_effect=[
            SimpleNamespace(id=DRAFT_ID, orderNumber="FW-1", status="model_confirmed", userId=CUSTOMER["id"]),
            SimpleNamespace(id=DRAFT_ID, orderNumber="FW-1", status="cancelled", userId=CUSTOMER["id"]),
        ])
        with patch("app.api.routes.customer.close_draft", AsyncMock(side_effect=DraftNotOpen(DRAFT_ID))):
            r = await self.call(CUSTOMER, "POST", f"/api/customers/orders/{DRAFT_ID}/discard", db)
        self.assertEqual(r.status_code, 200, r.text)


class CheckoutGuardTests(unittest.IsolatedAsyncioTestCase):
    """Review of #574: checkout never checked the order's status. A closed
    draft has no quote lines left, so its price expiry no longer stopped it,
    and it could be revived and charged at expired prices."""

    def tearDown(self):
        app.dependency_overrides.pop(get_current_user_optional, None)

    async def _checkout(self, read_status, locked_status=None):
        app.dependency_overrides[get_current_user_optional] = lambda: None
        order = SimpleNamespace(id=DRAFT_ID, orderNumber="FW-1", userId=None, subtotal=100.0, projectId=None,
                                reviewBeforePayment=False, status=read_status,
                                items=[SimpleNamespace(id="i1", quantity=1, quoteLine=None)])
        db = MagicMock()
        db.order.find_unique = AsyncMock(return_value=order)
        db.customer.find_first = AsyncMock(return_value=None)
        db.customer.find_unique = AsyncMock(return_value=None)
        db.customer.create = AsyncMock(return_value=MagicMock(id="c1", name="Jane", email="jane@example.com"))
        db.order.update = AsyncMock(return_value=MagicMock(id=DRAFT_ID, orderNumber="FW-1", projectId=None))
        tx = MagicMock()
        tx.query_raw = AsyncMock()
        tx.order.find_unique = AsyncMock(return_value=SimpleNamespace(status=locked_status or read_status))
        tx.order.update = AsyncMock(return_value=MagicMock(id=DRAFT_ID, orderNumber="FW-1", projectId=None))
        db.tx = MagicMock(return_value=_Tx(tx))
        body = {"orderId": DRAFT_ID, "cart": [], "delivery": {"method": "pickup"}, "payment": {"method": "bank_transfer"},
                "customer": {"fullName": "Jane", "email": "jane@example.com", "phone": "9990001111"}}
        with patch("app.api.routes.customer.db", db), \
             patch("app.api.routes.customer.review_before_payment", AsyncMock(return_value=False)):
            async with AsyncClient(transport=ASGITransport(app=app), base_url="http://t") as c:
                r = await c.post("/api/customers/checkout", json=body)
        return r, db, tx

    async def test_a_closed_draft_cannot_be_checked_out(self):
        r, db, tx = await self._checkout("cancelled")
        self.assertEqual(r.status_code, 409, r.text)
        self.assertIn("closed before checkout", r.json()["detail"])
        db.customer.create.assert_not_awaited()  # refused before anything is written
        tx.order.update.assert_not_awaited()
        db.order.update.assert_not_awaited()

    async def test_a_placed_order_cannot_be_checked_out_again(self):
        r, db, tx = await self._checkout("placed")
        self.assertEqual(r.status_code, 409, r.text)
        self.assertIn("already been placed", r.json()["detail"])
        tx.order.update.assert_not_awaited()

    async def test_a_draft_closed_while_checking_out_is_not_revived(self):
        r, db, tx = await self._checkout("model_confirmed", locked_status="cancelled")
        self.assertEqual(r.status_code, 409, r.text)
        tx.query_raw.assert_awaited_once()  # the order row lock
        tx.order.update.assert_not_awaited()

    async def test_an_open_draft_is_checked_out_under_the_lock(self):
        r, db, tx = await self._checkout("model_confirmed")
        self.assertEqual(r.status_code, 201, r.text)
        tx.query_raw.assert_awaited_once()
        self.assertEqual(tx.order.update.await_args.kwargs["data"]["status"], "placed")


if __name__ == "__main__":
    unittest.main()
