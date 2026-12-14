"""#592: the staff follow-up list of everything waiting on the customer.

Owner decision 2026-12-14: list it for staff, flag it after 3 business days
without a reply (Mon-Fri, Indian time), never close anything automatically.
Mocked DB, no network.
"""
import os
import unittest
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

os.environ.setdefault("JWT_SECRET_KEY", "ci-test-secret-not-for-production-use")

from httpx import ASGITransport, AsyncClient  # noqa: E402

from app.api.routes.auth import get_current_user  # noqa: E402
from app.services import follow_ups  # noqa: E402
from app.services.follow_ups import (  # noqa: E402
    KIND_ACCEPTED_UNPAID, KIND_QUOTE_SENT, KIND_STANDALONE_QUOTE, business_days_between, waiting_on_customer,
)
from main import app  # noqa: E402

IST = timezone(timedelta(hours=5, minutes=30))


def ist(y, m, d, h=12):
    return datetime(y, m, d, h, tzinfo=IST)


# Mon 7 Dec 2026 ... Mon 14 Dec 2026
MON, TUE, WED, THU, FRI, SAT, SUN = (ist(2026, 12, d) for d in range(7, 14))
NEXT_MON = ist(2026, 12, 14)


class BusinessDayTests(unittest.TestCase):
    def test_counting(self):
        cases = [
            (MON, MON, 0), (MON, TUE, 1), (MON, THU, 3), (MON, FRI, 4),
            (FRI, SAT, 0), (FRI, SUN, 0), (FRI, NEXT_MON, 1), (THU, NEXT_MON, 2),
            (MON, NEXT_MON, 5), (SAT, NEXT_MON, 1), (TUE, TUE + timedelta(days=14), 10),
        ]
        for start, end, expected in cases:
            with self.subTest(start=start.strftime("%a"), end=end.strftime("%a %d")):
                self.assertEqual(business_days_between(start, end), expected)

    def test_days_follow_indian_time_not_utc(self):
        # 20:00 UTC Monday is already 01:30 Tuesday in India.
        late_monday_utc = datetime(2026, 12, 7, 20, 0, tzinfo=timezone.utc)
        self.assertEqual(business_days_between(late_monday_utc, ist(2026, 12, 10)), 2)  # Wed, Thu
        # A naive timestamp from the database is UTC.
        self.assertEqual(business_days_between(late_monday_utc.replace(tzinfo=None), ist(2026, 12, 10)), 2)


def _order(i, status, **kw):
    base = dict(id=f"o{i}", orderNumber=f"FW-{i}", status=status, reviewBeforePayment=True, totalAmount=1180.0,
                paidAt=None, sentToProductionAt=None, updatedAt=MON, customer=None,
                billingName=f"Customer {i}", billingCompany=None, contactEmail=f"c{i}@example.com", contactPhone="999")
    base.update(kw)
    return SimpleNamespace(**base)


def _line(i, order_id=None, **kw):
    base = dict(id=f"q{i}", orderId=order_id, status="sent", sentAt=MON, expiresAt=MON + timedelta(days=30),
                statusUpdatedAt=None, quoteGroupId=None, calculatedPrice=500.0, quantity=2, customer=None, project=None)
    base.update(kw)
    return SimpleNamespace(**base)


def _db(submitted=(), unpaid=(), order_lines=(), standalone=()):
    """A mock that applies the filters the service sends, so a wrong filter
    shows up as a wrong result."""
    db = MagicMock()

    async def orders(where=None, include=None, take=None, order=None):
        if where.get("status") == "placed":
            ids = set(where["id"]["in"])
            return [o for o in submitted if o.id in ids and o.status == "placed" and o.reviewBeforePayment]
        return [o for o in unpaid if o.status in where["status"]["in"] and o.paidAt is None
                and o.sentToProductionAt is None][: take or None]

    async def lines(where=None, include=None, take=None, order=None):
        if where.get("orderId") is None and "orderId" in where:
            rows = [q for q in standalone if q.status in where["status"]["in"] and q.sentAt is not None]
        elif where.get("orderId") == {"not": None}:
            rows = [q for q in order_lines if q.orderId and q.sentAt is not None and q.status in where["status"]["in"]]
        else:
            ids = set(where["orderId"]["in"])
            rows = [q for q in order_lines if q.orderId in ids and q.status == where["status"]]
        return rows[: take or None]

    db.order.find_many = AsyncMock(side_effect=orders)
    db.quotelineitem.find_many = AsyncMock(side_effect=lines)
    return db


async def _items(db, now, threshold=3):
    return (await waiting_on_customer(db, now=now, threshold=threshold))["items"]


class WaitingOnCustomerTests(unittest.IsolatedAsyncioTestCase):
    async def test_a_sent_quote_for_a_submitted_order_is_listed_with_its_wait(self):
        db = _db(submitted=[_order(1, "placed")], order_lines=[_line(1, "o1", sentAt=MON), _line(2, "o1", sentAt=TUE)])
        [e] = await _items(db, FRI)
        self.assertEqual(e["kind"], KIND_QUOTE_SENT)
        self.assertEqual(e["orderNumber"], "FW-1")
        self.assertEqual(e["waitingSince"], TUE.isoformat())
        self.assertEqual(e["businessDaysWaiting"], 3)  # Wed, Thu, Fri
        self.assertTrue(e["needsFollowUp"])
        self.assertEqual(e["total"], 2000.0)
        self.assertEqual(e["customer"]["email"], "c1@example.com")
        self.assertFalse(e["quoteExpired"])

    async def test_under_the_threshold_it_is_listed_but_not_flagged(self):
        db = _db(submitted=[_order(1, "placed")], order_lines=[_line(1, "o1", sentAt=WED)])
        [e] = await _items(db, FRI)
        self.assertEqual(e["businessDaysWaiting"], 2)
        self.assertFalse(e["needsFollowUp"])

    async def test_orders_waiting_on_us_are_not_listed(self):
        needs_quote = _order(1, "placed")  # nothing sent yet
        rejected = _order(2, "placed")
        db = _db(submitted=[needs_quote, rejected],
                 order_lines=[_line(1, "o1", sentAt=None, status="draft"), _line(2, "o2", status="rejected")])
        self.assertEqual(await _items(db, FRI), [])

    async def test_accepted_but_unpaid_waits_from_the_accept(self):
        order = _order(3, "quote_approved", updatedAt=FRI)
        db = _db(unpaid=[order], order_lines=[_line(5, "o3", status="accepted", statusUpdatedAt=MON)])
        [e] = await _items(db, THU + timedelta(days=7))
        self.assertEqual(e["kind"], KIND_ACCEPTED_UNPAID)
        self.assertEqual(e["waitingSince"], MON.isoformat())
        self.assertEqual(e["orderStatus"], "quote_approved")
        self.assertEqual(e["total"], 1180.0)
        self.assertTrue(e["needsFollowUp"])

    async def test_an_unpaid_checkout_without_quote_lines_waits_from_its_last_update(self):
        db = _db(unpaid=[_order(4, "pending_payment", reviewBeforePayment=False, updatedAt=THU)])
        [e] = await _items(db, NEXT_MON)
        self.assertEqual(e["waitingSince"], THU.isoformat())
        self.assertEqual(e["businessDaysWaiting"], 2)  # Fri, Mon

    async def test_the_queries_ask_for_exactly_what_is_listed(self):
        db = _db()
        await waiting_on_customer(db, now=FRI, threshold=3)
        sent, standalone = (c.kwargs for c in db.quotelineitem.find_many.await_args_list)
        self.assertEqual(sent["where"], {"orderId": {"not": None}, "sentAt": {"not": None},
                                         "status": {"in": ["sent", "viewed"]}})
        self.assertEqual(standalone["where"], {"orderId": None, "sentAt": {"not": None},
                                               "status": {"in": ["sent", "viewed"]}})
        unpaid = db.order.find_many.await_args.kwargs
        self.assertEqual(unpaid["where"], {"status": {"in": ["quote_approved", "pending_payment"]}, "paidAt": None,
                                           "sentToProductionAt": None})
        # Newest first, so a cap drops the oldest, never an arbitrary set.
        self.assertEqual((sent["order"], standalone["order"], unpaid["order"]),
                         ({"sentAt": "desc"}, {"sentAt": "desc"}, {"createdAt": "desc"}))

    async def test_a_resent_quote_restarts_the_wait(self):
        """Review of #592: a re-send keeps the first sentAt; it moves statusUpdatedAt."""
        db = _db(submitted=[_order(1, "placed")], order_lines=[_line(1, "o1", sentAt=MON, statusUpdatedAt=THU)])
        [e] = await _items(db, FRI)
        self.assertEqual(e["waitingSince"], THU.isoformat())
        self.assertEqual(e["businessDaysWaiting"], 1)
        self.assertFalse(e["needsFollowUp"])
        db = _db(standalone=[_line(7, quoteGroupId="g1", sentAt=MON, statusUpdatedAt=THU)])
        [e] = await _items(db, FRI)
        self.assertEqual(e["waitingSince"], THU.isoformat())

    async def test_an_accepted_order_shows_its_quote_expiry(self):
        order = _order(3, "quote_approved")
        db = _db(unpaid=[order], order_lines=[_line(5, "o3", status="accepted", statusUpdatedAt=MON,
                                                    expiresAt=TUE)])
        [e] = await _items(db, FRI)
        self.assertEqual(e["quoteExpiresAt"], TUE.isoformat())
        self.assertTrue(e["quoteExpired"])

    async def test_closed_paid_or_handed_over_orders_are_not_listed(self):
        db = _db(
            submitted=[_order(1, "cancelled")],
            unpaid=[_order(2, "refunded"), _order(3, "quote_approved", paidAt=MON),
                    _order(4, "pending_payment", sentToProductionAt=TUE)],
            order_lines=[_line(1, "o1")],
            standalone=[_line(9, quoteGroupId="g9", status="rejected"), _line(10, quoteGroupId="g10", status="cancelled")],
        )
        self.assertEqual(await _items(db, FRI), [])

    async def test_a_capped_query_says_the_list_is_incomplete(self):
        with patch.object(follow_ups, "LIMIT", 2):
            db = _db(standalone=[_line(i, quoteGroupId=f"g{i}") for i in range(3)])
            result = await waiting_on_customer(db, now=FRI, threshold=3)
        self.assertTrue(result["truncated"])
        db = _db(standalone=[_line(1, quoteGroupId="g1")])
        self.assertFalse((await waiting_on_customer(db, now=FRI, threshold=3))["truncated"])

    async def test_a_standalone_quote_is_one_entry_per_quote(self):
        customer = SimpleNamespace(name="Asha", company="Acme", email="asha@acme.in", phone="98")
        lines = [_line(7, quoteGroupId="g1", customer=customer, sentAt=MON),
                 _line(8, quoteGroupId="g1", sentAt=MON, expiresAt=MON - timedelta(days=1))]
        db = _db(standalone=lines)
        [e] = await _items(db, FRI)
        self.assertEqual(e["kind"], KIND_STANDALONE_QUOTE)
        self.assertEqual((e["quoteId"], e["parts"], e["total"]), ("g1", 2, 2000.0))
        self.assertEqual(e["customer"]["company"], "Acme")
        self.assertEqual(e["href"], "/dashboard/quote/q7")
        self.assertTrue(e["quoteExpired"])

    async def test_follow_ups_come_first_then_the_longest_wait(self):
        db = _db(
            submitted=[_order(1, "placed"), _order(2, "placed")],
            order_lines=[_line(1, "o1", sentAt=THU), _line(2, "o2", sentAt=MON)],
            standalone=[_line(9, quoteGroupId="g9", sentAt=TUE)],
        )
        got = await _items(db, FRI)
        self.assertEqual([(e.get("orderNumber") or e["quoteId"], e["needsFollowUp"]) for e in got],
                         [("FW-2", True), ("g9", True), ("FW-1", False)])


class ThresholdTests(unittest.IsolatedAsyncioTestCase):
    async def test_three_business_days_unless_set(self):
        for settings, expected in (({}, 3), ({"FOLLOW_UP_BUSINESS_DAYS": 5.0}, 5), ({"FOLLOW_UP_BUSINESS_DAYS": 0}, 3)):
            with self.subTest(settings=settings), \
                 patch("app.services.config.get_config", AsyncMock(return_value={"settings": settings})):
                self.assertEqual(await follow_ups.follow_up_threshold(), expected)

    async def test_a_config_failure_falls_back_to_three(self):
        with patch("app.services.config.get_config", AsyncMock(side_effect=RuntimeError("db"))):
            self.assertEqual(await follow_ups.follow_up_threshold(), 3)


class RouteTests(unittest.IsolatedAsyncioTestCase):
    def tearDown(self):
        app.dependency_overrides.pop(get_current_user, None)

    async def get(self, user):
        app.dependency_overrides[get_current_user] = lambda: user
        db = _db(submitted=[_order(1, "placed")], order_lines=[_line(1, "o1", sentAt=MON)])
        with patch("app.api.routes.follow_ups.db", db), \
             patch("app.api.routes.follow_ups.follow_up_threshold", AsyncMock(return_value=3)):
            async with AsyncClient(transport=ASGITransport(app=app), base_url="http://t") as c:
                return await c.get("/api/internal/follow-ups/")

    async def test_staff_get_the_list(self):
        for role in ("internal", "admin"):
            with self.subTest(role=role):
                r = await self.get({"id": "s1", "email": "s@example.com", "role": role})
                self.assertEqual(r.status_code, 200, r.text)
                body = r.json()
                self.assertEqual(body["thresholdBusinessDays"], 3)
                self.assertEqual(len(body["items"]), 1)
                self.assertEqual(body["needsFollowUp"], sum(i["needsFollowUp"] for i in body["items"]))
                self.assertFalse(body["truncated"])

    async def test_a_failure_is_a_500_not_an_empty_list(self):
        app.dependency_overrides[get_current_user] = lambda: {"id": "s1", "email": "s@example.com", "role": "internal"}
        with patch("app.api.routes.follow_ups.waiting_on_customer", AsyncMock(side_effect=RuntimeError("db"))), \
             patch("app.api.routes.follow_ups.follow_up_threshold", AsyncMock(return_value=3)):
            async with AsyncClient(transport=ASGITransport(app=app), base_url="http://t") as c:
                r = await c.get("/api/internal/follow-ups/")
        self.assertEqual(r.status_code, 500)

    async def test_customers_cannot_see_it(self):
        r = await self.get({"id": "c1", "email": "c@example.com", "role": "customer"})
        self.assertEqual(r.status_code, 403)


if __name__ == "__main__":
    unittest.main()
