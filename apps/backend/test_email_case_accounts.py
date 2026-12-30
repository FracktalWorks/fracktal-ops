"""Account emails ignore letter case.

users.email's unique index is case-sensitive and EmailStr keeps the case of
the part before the @, so `VICTIM@corp.com` could register next to an
existing `victim@corp.com`. Every email-ownership check (My Quotes, checkout's
Customer update) ignores case, so the second account was treated as owning
the first one's address. These tests go through the real routes; only the
database and the rate limiter are mocked. The fake user table below keeps
Postgres's behaviour: find_unique is exact, and `mode: insensitive` is ILIKE,
as Prisma renders it: `%` and `_` are wildcards unless escaped with `\\`.
"""

import os
import re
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


def _ilike(stored, pattern):
    """Postgres ILIKE with its default escape character, backslash."""
    out, i = [], 0
    while i < len(pattern):
        ch = pattern[i]
        if ch == "\\" and i + 1 < len(pattern):
            out.append(re.escape(pattern[i + 1]))
            i += 2
            continue
        out.append(".*" if ch == "%" else "." if ch == "_" else re.escape(ch))
        i += 1
    return re.fullmatch("".join(out), stored or "", re.IGNORECASE | re.DOTALL) is not None


def _email_matches(stored, flt):
    if isinstance(flt, str):
        return stored == flt
    if flt.get("mode") == "insensitive":
        return _ilike(stored, flt["equals"])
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


def _only_account(caller):
    """A users table holding the caller alone: the only account with its
    address, which every email claim needs (#683)."""
    return FakeUsers(SimpleNamespace(id=caller["id"], email=caller["email"]))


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
        db.user = _only_account(caller)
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


# ── LIKE wildcards ───────────────────────────────────────────────────────────
# Prisma renders an insensitive `equals` as ILIKE on Postgres and escapes
# nothing; EmailStr allows `%` and `_` before the @. Unescaped, one spelling
# matched other accounts: a free rate-limit key per spelling, and a lockout
# for `john_doe@` once `johnxdoe@` registered.

class Wildcards(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.client = AsyncClient(transport=ASGITransport(app=app), base_url="http://testserver")
        self.limit = patch("app.api.routes.auth.enforce_login_rate_limit", AsyncMock())
        self.limit.start()

    async def asyncTearDown(self):
        self.limit.stop()
        await self.client.aclose()

    def test_the_filter_escapes_like_wildcards(self):
        from app.services.customer_snapshot import email_match_filter
        self.assertEqual(email_match_filter("A_b%c@x.com"), {"equals": "a\\_b\\%c@x.com", "mode": "insensitive"})
        self.assertEqual(email_match_filter("a\\b@x.com")["equals"], "a\\\\b@x.com")

    async def test_a_wildcard_spelling_does_not_reach_another_account(self):
        from app.api.routes import auth
        victim = _user("victim@corp.com")
        checked = MagicMock(side_effect=auth.verify_password)
        with patch("app.api.routes.auth.db", _db_with(FakeUsers(victim))), \
             patch("app.api.routes.auth.verify_password", checked):
            res = await self.client.post("/api/auth/login", json={"email": "v%@corp.com", "password": PASSWORD})
        self.assertEqual(res.status_code, 401, res.text)
        # One check, as for any unknown email (#700), and never on the
        # victim's hash: only the dummy one.
        checked.assert_called_once()
        self.assertEqual(checked.call_args.args[1], auth._DUMMY_PASSWORD_HASH)

    async def test_an_underscore_address_still_signs_in_next_to_its_look_alike(self):
        owner, other = _user("john_doe@x.com"), _user("johnxdoe@x.com")
        with patch("app.api.routes.auth.db", _db_with(FakeUsers(owner, other))):
            res = await self.client.post("/api/auth/login", json={"email": "john_doe@x.com", "password": PASSWORD})
        self.assertEqual(res.status_code, 200, res.text)
        self.assertEqual(res.json()["user"]["id"], owner.id)

    async def test_addresses_that_only_look_alike_to_like_can_both_register(self):
        users = FakeUsers(_user("john_doe@x.com"))
        with patch("app.api.routes.auth.db", _db_with(users)):
            res = await self.client.post("/api/auth/register", json={**REGISTER, "email": "johnxdoe@x.com"})
        self.assertEqual(res.status_code, 201, res.text)
        users = FakeUsers(_user("johnxdoe@x.com"))
        with patch("app.api.routes.auth.db", _db_with(users)):
            res = await self.client.post("/api/auth/register", json={**REGISTER, "email": "john_doe@x.com"})
        self.assertEqual(res.status_code, 201, res.text)
        self.assertEqual([d["email"] for d in users.created], ["john_doe@x.com"])

    async def test_a_percent_address_is_not_refused_over_another_account(self):
        users = FakeUsers(_user("victim@corp.com"))
        with patch("app.api.routes.auth.db", _db_with(users)):
            res = await self.client.post("/api/auth/register", json={**REGISTER, "email": "%@corp.com"})
        self.assertEqual(res.status_code, 201, res.text)
        self.assertEqual([d["email"] for d in users.created], ["%@corp.com"])

    async def test_a_percent_account_claims_no_one_elses_quotes(self):
        caller = {"id": "u-pct", "email": "%@corp.com", "createdAt": ACCOUNT_CREATED}
        db = MagicMock()
        db.user = _only_account(caller)
        db.quotelineitem.find_many = AsyncMock(return_value=[])
        with patch.object(customer, "db", db):
            await customer.list_my_quotes(current_user=caller)
        where = db.quotelineitem.find_many.await_args.kwargs["where"]
        guest_order = {"userId": None, "customer": {"email": "victim@corp.com"}}
        for quote in (
            _quote(customer_email="victim@corp.com"),
            _quote(order=guest_order),
            _quote(project={"userId": None, "customerEmail": "victim@corp.com"}),
        ):
            self.assertFalse(_matches(quote, where), quote)
        self.assertTrue(_matches(_quote(customer_email="%@corp.com"), where))

    async def test_my_quotes_filters_carry_the_escaped_address(self):
        caller = {"id": "u1", "email": "vi_tim@corp.com", "createdAt": ACCOUNT_CREATED}
        db = MagicMock()
        db.user = _only_account(caller)
        db.quotelineitem.find_many = AsyncMock(return_value=[])
        with patch.object(customer, "db", db):
            await customer.list_my_quotes(current_user=caller)
        values = re.findall(r"'equals': '([^']*)'", str(db.quotelineitem.find_many.await_args.kwargs["where"]))
        self.assertEqual(len(values), 3)
        self.assertEqual(set(values), {"vi\\\\_tim@corp.com"})  # str() of a dict doubles the backslash

    async def test_order_history_filters_carry_the_escaped_address(self):
        caller = {"id": "u1", "role": "customer", "email": "vi_tim@corp.com", "createdAt": ACCOUNT_CREATED}
        db = MagicMock()
        db.user = _only_account(caller)
        db.order.find_many = AsyncMock(return_value=[])
        db.order.count = AsyncMock(return_value=0)
        db.activitylog.find_many = AsyncMock(return_value=[])
        with patch.object(customer, "db", db):
            await customer.list_orders(status_filter=None, ids=None, limit=50, offset=0, current_user=caller)
        where = db.order.find_many.await_args.kwargs["where"]
        values = re.findall(r"'equals': '([^']*)'", str(where))
        self.assertEqual(len(values), 2)
        self.assertEqual(set(values), {"vi\\\\_tim@corp.com"})
        # and, evaluated as ILIKE, a look-alike's guest order is not matched
        lookalike = {"userId": None, "createdAt": datetime(2026, 6, 1, tzinfo=timezone.utc),
                     "status": "placed", "customer": {"email": "vixtim@corp.com"}, "contactEmail": "vixtim@corp.com"}
        self.assertFalse(_matches(lookalike, {"OR": where["OR"]}))

    async def test_checkout_account_check_ignores_a_wildcard_look_alike(self):
        ck = Checkout()
        ck.victim_customer = SimpleNamespace(
            id="c1", name="J", email="john_doe@x.com", phone=None, company=None,
            address=None, city=None, state=None, pincode=None,
        )
        ck.client = self.client
        users = FakeUsers(_user("johnxdoe@x.com"))
        res, _ = await ck._checkout(users, _checkout_body("john_doe@x.com", password=PASSWORD))
        self.assertEqual(res.status_code, 201, res.text)
        self.assertTrue(res.json().get("accountCreated"), res.json())
        self.assertEqual([d["email"] for d in users.created], ["john_doe@x.com"])


# ── Login after #700: one dummy-hash check unless exactly one account ───────

class LoginTakesTheSamePathUnlessExactlyOneAccount(unittest.IsolatedAsyncioTestCase):
    """#700 runs exactly one bcrypt check (in a thread) whatever is found, so
    an unknown email answers like a wrong password. An address that two
    case-duplicate accounts share is not one account: it must take the same
    dummy-hash path, answer and audit reason as an unknown email, not an
    early 401 that skips bcrypt (a timing tell that the address exists)."""

    async def asyncSetUp(self):
        from app.api.routes import auth
        self.auth = auth
        for store in (auth._login_attempts, auth._capped_attempts, auth._sign_in_limits):
            store.clear()
        self.client = AsyncClient(transport=ASGITransport(app=app), base_url="http://testserver")
        self.patches = [
            patch("app.api.routes.auth.enforce_login_rate_limit", AsyncMock()),
            patch("app.api.routes.auth._ip_login_cap_reached", AsyncMock(return_value=False)),
        ]
        for p in self.patches:
            p.start()

    async def asyncTearDown(self):
        for p in self.patches:
            p.stop()
        await self.client.aclose()

    async def _login(self, users, email):
        import threading
        loop_thread = threading.get_ident()
        real = self.auth.verify_password
        checks = []

        def recording(password, hashed):
            checks.append((hashed, threading.get_ident() != loop_thread))
            return real(password, hashed)

        failed = AsyncMock()
        with patch("app.api.routes.auth.db", _db_with(users)), \
             patch("app.api.routes.auth.verify_password", recording), \
             patch("app.api.routes.auth._log_login_failed", failed):
            res = await self.client.post("/api/auth/login", json={"email": email, "password": PASSWORD})
        reasons = [c.args[1] for c in failed.await_args_list]
        return res, checks, reasons

    async def test_an_unknown_email_and_a_case_duplicate_pair_both_take_the_dummy_check(self):
        # Both duplicates have the right password: a lookup that picked
        # either one would sign in, and an early 401 would check nothing.
        cases = {
            "unknown email": (FakeUsers(_user("someone@corp.com")), "nobody@corp.com"),
            "case-duplicate pair": (FakeUsers(_user("victim@corp.com"), _user("VICTIM@corp.com")), "victim@corp.com"),
        }
        answers = {}
        for name, (users, email) in cases.items():
            with self.subTest(case=name):
                res, checks, reasons = await self._login(users, email)
                self.assertEqual(res.status_code, 401, res.text)
                self.assertEqual(len(checks), 1, "exactly one bcrypt check")
                self.assertEqual(checks[0], (self.auth._DUMMY_PASSWORD_HASH, True),
                                 "on the dummy hash, off the event loop")
                self.assertEqual(reasons, ["no_account"])
                answers[name] = (res.status_code, res.content, res.headers.get("www-authenticate"))
        self.assertEqual(answers["unknown email"], answers["case-duplicate pair"])

    async def test_a_differently_cased_email_signs_in_to_its_one_account(self):
        account = _user("victim@corp.com")
        res, checks, reasons = await self._login(FakeUsers(account), "VICTIM@Corp.com")
        self.assertEqual(res.status_code, 200, res.text)
        self.assertEqual(res.json()["user"]["id"], account.id)
        self.assertEqual(checks, [(PASSWORD_HASH, True)])
        self.assertEqual(reasons, [])


# ── Forgot password finds what login finds ──────────────────────────────────

class ForgotPasswordFindsWhatLoginFinds(unittest.IsolatedAsyncioTestCase):
    """main's /forgot-password used login's old exact find_unique. With login
    on accounts_with_email, a reset must find the same accounts: any letter
    case, and only when exactly one account has the address."""

    async def asyncSetUp(self):
        self.client = AsyncClient(transport=ASGITransport(app=app), base_url="http://testserver")
        self.patches = [
            patch("app.api.routes.auth.FORGOT_MIN_RESPONSE_SECONDS", 0.01),
            patch("app.api.routes.auth.enforce_login_rate_limit", AsyncMock()),
            patch("app.api.routes.auth.cap_reached", AsyncMock(return_value=False)),
            patch.dict(os.environ, {"SMTP_HOST": ""}),
        ]
        for p in self.patches:
            p.start()

    async def asyncTearDown(self):
        for p in self.patches:
            p.stop()
        await self.client.aclose()

    async def _forgot(self, users, email):
        reset, ask_admin = AsyncMock(return_value=True), AsyncMock(return_value=True)
        with patch("app.api.routes.auth.db", _db_with(users)), \
             patch("app.services.account_mail.send_password_reset_email", reset), \
             patch("app.services.account_mail.send_ask_an_admin_email", ask_admin):
            res = await self.client.post("/api/auth/forgot-password", json={"email": email})
        return res, reset, ask_admin

    async def test_a_differently_cased_address_sends_one_email_to_the_account(self):
        account = _user("victim@corp.com")
        res, reset, ask_admin = await self._forgot(FakeUsers(account), "Victim@CORP.com")
        self.assertEqual(res.status_code, 200, res.text)
        self.assertEqual(reset.await_count, 1)
        self.assertIs(reset.await_args.args[0], account, "the link goes to the stored account")
        self.assertEqual(ask_admin.await_count, 0)

    async def test_two_case_duplicate_accounts_get_nothing_and_the_same_answer(self):
        a, b = _user("victim@corp.com"), _user("VICTIM@corp.com")
        res, reset, ask_admin = await self._forgot(FakeUsers(a, b), "victim@corp.com")
        unknown, _, _ = await self._forgot(FakeUsers(), "victim@corp.com")
        self.assertEqual(reset.await_count, 0)
        self.assertEqual(ask_admin.await_count, 0)
        self.assertEqual((res.status_code, res.json()), (unknown.status_code, unknown.json()))
        self.assertEqual(res.status_code, 200)


if __name__ == "__main__":
    unittest.main()
