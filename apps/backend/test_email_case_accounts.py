"""Account emails ignore letter case.

users.email's unique index is case-sensitive and EmailStr keeps the case of
the part before the @, so `VICTIM@corp.com` could register next to an
existing `victim@corp.com`. Every email-ownership check (My Quotes, checkout's
Customer update) ignores case, so the second account was treated as owning
the first one's address. These tests go through the real routes; only the
database and the rate limiter are mocked. The fake user table below keeps
Postgres's behaviour: find_unique is exact, `mode: insensitive` is not.
"""

import os
import unittest
import uuid
from datetime import datetime, timezone
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

os.environ.setdefault("JWT_SECRET_KEY", "local-test")

from httpx import ASGITransport, AsyncClient  # noqa: E402

from app.api.routes import customer  # noqa: E402
from app.api.routes.auth import get_password_hash, issue_access_token  # noqa: E402
from main import app  # noqa: E402

PASSWORD = "a-long-password"
PASSWORD_HASH = get_password_hash(PASSWORD)
ACCOUNT_CREATED = datetime(2026, 1, 1, tzinfo=timezone.utc)


def _user(email, role="customer"):
    return SimpleNamespace(
        id=str(uuid.uuid4()), name="Someone", email=email, phone=None, company=None, role=role,
        passwordHash=PASSWORD_HASH, createdAt=ACCOUNT_CREATED, totpEnabledAt=None,
    )


def _email_matches(stored, flt):
    if isinstance(flt, str):
        return stored == flt
    if flt.get("mode") == "insensitive":
        return (stored or "").lower() == flt["equals"].lower()
    return stored == flt["equals"]


class FakeUsers:
    """The users table, with Postgres's case-sensitive unique email."""

    def __init__(self, *users):
        self.rows = list(users)
        self.created = []
        self.find_unique = AsyncMock(side_effect=self._find_unique)
        self.find_first = AsyncMock(side_effect=self._find_first)
        self.find_many = AsyncMock(side_effect=self._find_many)
        self.create = AsyncMock(side_effect=self._create)

    def _match(self, where):
        if "id" in where:
            return [u for u in self.rows if u.id == where["id"]]
        return [u for u in self.rows if _email_matches(u.email, where["email"])]

    async def _find_unique(self, where, **_):
        found = self._match(where)
        return found[0] if found else None

    async def _find_first(self, where, **_):
        found = self._match(where)
        return found[0] if found else None

    async def _find_many(self, where, take=None, **_):
        found = self._match(where)
        return found[:take] if take else found

    async def _create(self, data):
        if any(u.email == data["email"] for u in self.rows):
            raise AssertionError("unique violation")
        user = _user(data["email"], data["role"])
        user.name = data["name"]
        self.rows.append(user)
        self.created.append(data)
        return user


def _db_with(users):
    db = MagicMock()
    db.user = users
    return db


REGISTER = {"name": "Mallory", "password": PASSWORD, "confirm_password": PASSWORD}


class Register(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.client = AsyncClient(transport=ASGITransport(app=app), base_url="http://testserver")
        self.limit = patch("app.api.routes.auth.enforce_login_rate_limit", AsyncMock())
        self.limit.start()

    async def asyncTearDown(self):
        self.limit.stop()
        await self.client.aclose()

    async def test_a_case_variant_of_a_registered_email_is_refused(self):
        users = FakeUsers(_user("victim@corp.com"))
        with patch("app.api.routes.auth.db", _db_with(users)):
            res = await self.client.post("/api/auth/register", json={**REGISTER, "email": "VICTIM@Corp.COM"})
        self.assertEqual(res.status_code, 400, res.text)
        self.assertEqual(res.json()["detail"], "Email is already registered.")
        self.assertEqual(users.created, [])

    async def test_the_email_is_stored_lower_case(self):
        users = FakeUsers()
        with patch("app.api.routes.auth.db", _db_with(users)):
            res = await self.client.post("/api/auth/register", json={**REGISTER, "email": "New.User@Example.COM"})
        self.assertEqual(res.status_code, 201, res.text)
        self.assertEqual(users.created[0]["email"], "new.user@example.com")
        self.assertEqual(res.json()["user"]["email"], "new.user@example.com")

    async def test_staff_register_refuses_a_case_variant_and_stores_lower_case(self):
        from app.api.routes.auth import get_current_user
        app.dependency_overrides[get_current_user] = lambda: {"id": "admin-1", "role": "admin"}
        try:
            users = FakeUsers(_user("victim@corp.com"))
            body = {**REGISTER, "role": "internal"}
            with patch("app.api.routes.auth.db", _db_with(users)):
                dup = await self.client.post("/api/auth/staff/register", json={**body, "email": "Victim@corp.com"})
                new = await self.client.post("/api/auth/staff/register", json={**body, "email": "Teammate@corp.com"})
        finally:
            app.dependency_overrides.pop(get_current_user, None)
        self.assertEqual(dup.status_code, 400, dup.text)
        self.assertEqual(dup.json()["detail"], "Email is already registered.")
        self.assertEqual(new.status_code, 201, new.text)
        self.assertEqual([d["email"] for d in users.created], ["teammate@corp.com"])


class Login(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.client = AsyncClient(transport=ASGITransport(app=app), base_url="http://testserver")
        self.limit = patch("app.api.routes.auth.enforce_login_rate_limit", AsyncMock())
        self.limit.start()

    async def asyncTearDown(self):
        self.limit.stop()
        await self.client.aclose()

    async def test_any_letter_case_signs_in_to_the_account(self):
        account = _user("victim@corp.com")
        with patch("app.api.routes.auth.db", _db_with(FakeUsers(account))):
            res = await self.client.post("/api/auth/login", json={"email": "Victim@Corp.com", "password": PASSWORD})
        self.assertEqual(res.status_code, 200, res.text)
        self.assertEqual(res.json()["user"]["id"], account.id)

    async def test_an_older_mixed_case_account_still_signs_in(self):
        account = _user("Jane.Doe@corp.com")
        with patch("app.api.routes.auth.db", _db_with(FakeUsers(account))):
            res = await self.client.post("/api/auth/login", json={"email": "jane.doe@corp.com", "password": PASSWORD})
        self.assertEqual(res.status_code, 200, res.text)
        self.assertEqual(res.json()["user"]["id"], account.id)

    async def test_two_accounts_differing_only_by_case_both_fail_closed(self):
        a, b = _user("victim@corp.com"), _user("VICTIM@corp.com")
        with patch("app.api.routes.auth.db", _db_with(FakeUsers(a, b))), \
             self.assertLogs("uvicorn", level="WARNING") as logs:
            res = await self.client.post("/api/auth/login", json={"email": "victim@corp.com", "password": PASSWORD})
        self.assertEqual(res.status_code, 401, res.text)
        self.assertEqual(res.json()["detail"], "Invalid email or password")
        logged = "\n".join(logs.output)
        self.assertIn(a.id, logged)
        self.assertIn(b.id, logged)
        self.assertNotIn("corp.com", logged.lower())


# ── My Quotes ────────────────────────────────────────────────────────────────

def _matches(record, where):
    """Evaluate the subset of Prisma's where language list_my_quotes uses."""
    for key, cond in where.items():
        if key == "OR":
            if not any(_matches(record, c) for c in cond):
                return False
        elif key == "AND":
            if not all(_matches(record, c) for c in cond):
                return False
        elif isinstance(cond, dict) and "is" in cond:
            related = record.get(key)
            if related is None or not _matches(related, cond["is"]):
                return False
        elif isinstance(cond, dict) and "gte" in cond:
            if record.get(key) is None or record[key] < cond["gte"]:
                return False
        elif isinstance(cond, dict) and "not" in cond:
            if record.get(key) == cond["not"]:
                return False
        elif isinstance(cond, dict) and "equals" in cond:
            if not _email_matches(record.get(key), cond):
                return False
        elif record.get(key) != cond:
            return False
    return True


def _quote(*, customer_email=None, order=None, project=None):
    return {
        "sentAt": datetime(2026, 6, 2, tzinfo=timezone.utc),
        "createdAt": datetime(2026, 6, 1, tzinfo=timezone.utc),
        "customer": {"email": customer_email} if customer_email else None,
        "orderId": order and "o1", "order": order,
        "projectId": project and "p1", "project": project,
    }


class MyQuotes(unittest.IsolatedAsyncioTestCase):
    async def _where(self, caller):
        db = MagicMock()
        db.quotelineitem.find_many = AsyncMock(return_value=[])
        with patch.object(customer, "db", db):
            await customer.list_my_quotes(current_user=caller)
        return db.quotelineitem.find_many.await_args.kwargs["where"]

    async def test_every_email_condition_excludes_records_linked_to_an_account(self):
        where = await self._where({"id": "u-other", "email": "VICTIM@corp.com", "createdAt": ACCOUNT_CREATED})
        email_conditions = [c for c in where["OR"] if "email" in str(c).lower()]
        self.assertEqual(len(email_conditions), 3)
        for cond in email_conditions:
            self.assertIn("'userId': None", str(cond), cond)

    async def test_an_email_match_cannot_reach_quotes_on_another_accounts_order_or_project(self):
        where = await self._where({"id": "u-other", "email": "VICTIM@corp.com", "createdAt": ACCOUNT_CREATED})
        victim_order = {"userId": "u-victim", "customer": {"email": "victim@corp.com"}}
        victim_project = {"userId": "u-victim", "customerEmail": "victim@corp.com"}
        for quote in (
            _quote(customer_email="victim@corp.com", order=victim_order),
            _quote(customer_email="victim@corp.com", project=victim_project),
            _quote(order=victim_order),
            _quote(project=victim_project),
            _quote(project={"userId": None, "customerEmail": "victim@corp.com"}, order=victim_order),
        ):
            self.assertFalse(_matches(quote, where), quote)

    async def test_guest_quotes_still_match_by_email_and_own_records_by_id(self):
        where = await self._where({"id": "u-me", "email": "me@corp.com", "createdAt": ACCOUNT_CREATED})
        guest_order = {"userId": None, "customer": {"email": "Me@Corp.com"}}
        for quote in (
            _quote(customer_email="me@corp.com"),
            _quote(customer_email="me@corp.com", order=guest_order),
            _quote(order=guest_order),
            _quote(project={"userId": None, "customerEmail": "ME@corp.com"}),
            _quote(order={"userId": "u-me", "customer": {"email": "other@corp.com"}}),
            _quote(project={"userId": "u-me", "customerEmail": None}),
        ):
            self.assertTrue(_matches(quote, where), quote)


# ── Checkout ─────────────────────────────────────────────────────────────────

def _checkout_body(email, password=None):
    body = {
        "customer": {"fullName": "Mallory", "email": email, "phone": "1111111111"},
        "delivery": {"method": "pickup", "address": {"line1": "Other St", "city": "X", "state": "Y", "postalCode": "1"}},
        "payment": {"method": "bank_transfer"},
        "cart": [{"quoteLineId": str(uuid.uuid4()), "quantity": 1}],
    }
    if password:
        body["password"] = password
    return body


class Checkout(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.client = AsyncClient(transport=ASGITransport(app=app), base_url="http://testserver")
        self.victim_customer = SimpleNamespace(
            id=str(uuid.uuid4()), name="Victoria", email="victim@corp.com", phone="9876543210",
            company="Victim Pvt", address="12 Lane", city="B", state="KA", pincode="560001",
        )

    async def asyncTearDown(self):
        await self.client.aclose()

    async def _checkout(self, users, body, caller=None):
        order = MagicMock(id="o1", orderNumber="FW-1", projectId=None)
        db = _db_with(users)
        db.customer.find_first = AsyncMock(return_value=self.victim_customer)
        db.customer.update = AsyncMock(return_value=self.victim_customer)
        db.order.find_unique = AsyncMock(return_value=order)
        db.order.update = AsyncMock(return_value=order)
        headers = {}
        if caller:
            headers["Authorization"] = f"Bearer {issue_access_token(caller.id, caller.role, caller.passwordHash)}"
        with patch("app.api.routes.auth.db", _db_with(users)), \
             patch("app.api.routes.customer.db", db), \
             patch("app.api.routes.customer.review_before_payment", AsyncMock(return_value=False)), \
             patch("app.api.routes.customer.alert_team", AsyncMock()), \
             patch("app.services.email.send_email_async", AsyncMock()), \
             patch("app.services.orders.create_order_from_quote_lines", new_callable=AsyncMock) as create:
            create.return_value = {"order": order, "orderId": "o1", "orderNumber": "FW-1",
                                   "subtotal": 100.0, "taxAmount": 18.0, "totalAmount": 118.0}
            res = await self.client.post("/api/customers/checkout", json=body, headers=headers)
        return res, db

    async def test_a_case_variant_account_does_not_overwrite_the_customer_profile(self):
        lookalike = _user("VICTIM@corp.com")
        users = FakeUsers(_user("victim@corp.com"), lookalike)
        res, db = await self._checkout(users, _checkout_body("victim@corp.com"), caller=lookalike)
        self.assertEqual(res.status_code, 201, res.text)
        db.customer.update.assert_not_awaited()

    async def test_the_only_account_for_the_email_still_updates_its_profile(self):
        owner = _user("Victim@corp.com")
        res, db = await self._checkout(FakeUsers(owner), _checkout_body("victim@corp.com"), caller=owner)
        self.assertEqual(res.status_code, 201, res.text)
        db.customer.update.assert_awaited_once()

    async def test_a_guest_checkout_is_unchanged(self):
        users = FakeUsers(_user("victim@corp.com"))
        res, db = await self._checkout(users, _checkout_body("victim@corp.com"))
        self.assertEqual(res.status_code, 201, res.text)
        db.customer.update.assert_not_awaited()
        users.find_many.assert_not_awaited()

    async def test_creating_an_account_at_checkout_sees_a_case_variant(self):
        users = FakeUsers(_user("Victim@Corp.com"))
        res, _ = await self._checkout(users, _checkout_body("victim@corp.com", password=PASSWORD))
        self.assertEqual(res.status_code, 201, res.text)
        self.assertTrue(res.json().get("accountExists"), res.json())
        self.assertEqual(users.created, [])


if __name__ == "__main__":
    unittest.main()
