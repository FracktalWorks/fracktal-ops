"""Metorite 1567: a quote's email link lets a new account claim the quote.

Staff quote a person with no account (Dashboard -> New quote) and send it.
The person registers with the address the quote went to, to accept it. An
email match counts only for records made after the account (email_claims.py,
#455), and the quote is older, so every page of it was a 403: a new customer
could never accept a quote staff sent them.

The email's link now carries a signed code naming the quote and the address
(account_tokens.QuoteClaimToken). Signed in with that address, the quote page
sends it to POST /api/quotes/groups/{id}/claim, which records a
`quote_claimed` activity row per line; the owner checks accept an email match
on a claimed quote. Without the code the window still applies.

Through the real routes; the database is an in-memory fake (FakeDB below).
No network, no real database.
"""

import io
import logging
import os
import unittest
from datetime import datetime, timedelta, timezone
from unittest.mock import AsyncMock, MagicMock, patch
from urllib.parse import parse_qs, urlparse

os.environ.setdefault("JWT_SECRET_KEY", "local-test")

import jwt  # noqa: E402
from httpx import ASGITransport, AsyncClient  # noqa: E402

from app.api.routes import auth  # noqa: E402
from app.api.routes.auth import ALGORITHM, SECRET_KEY, get_current_user  # noqa: E402
from main import app  # noqa: E402

GID = "99999999-9999-9999-9999-999999999999"
OTHER_GID = "88888888-8888-8888-8888-888888888888"
CUSTOMER_ROW_ID = "cccccccc-cccc-cccc-cccc-cccccccccccc"
EMAIL = "asha@example.com"
QUOTE_MADE = datetime(2026, 12, 1, 10, 0, tzinfo=timezone.utc)
ACCOUNT_MADE = QUOTE_MADE + timedelta(days=3)  # after the quote: outside the window

ACCOUNT = {"id": "33333333-3333-3333-3333-333333333333", "name": "Asha", "email": EMAIL,
           "role": "customer", "createdAt": ACCOUNT_MADE}


def _tokens():
    # Imported here so each test fails on its own where the module lacks it.
    from app.services.account_tokens import quote_claim_tokens
    return quote_claim_tokens


class Row(dict):
    """A Prisma-row stand-in: attribute access, and dict(row) like a model."""

    def __getattr__(self, key):
        try:
            return self[key]
        except KeyError:
            raise AttributeError(key)

    def __setattr__(self, key, value):
        self[key] = value


def _value_matches(value, cond):
    if isinstance(cond, dict):
        if "is" in cond:
            return value is not None and _matches(value, cond["is"])
        if "some" in cond:
            return any(_matches(v, cond["some"]) for v in (value or []))
        ok = True
        if "in" in cond:
            ok = ok and value in cond["in"]
        if "not" in cond:
            ok = ok and value != cond["not"]
        if "gte" in cond:
            ok = ok and value is not None and value >= cond["gte"]
        if "equals" in cond:
            if cond.get("mode") == "insensitive":
                ok = ok and isinstance(value, str) and value.lower() == str(cond["equals"]).lower()
            else:
                ok = ok and value == cond["equals"]
        return ok
    return value == cond


def _matches(row, where):
    for key, cond in (where or {}).items():
        if key == "OR":
            if not any(_matches(row, w) for w in cond):
                return False
        elif key == "AND":
            if not all(_matches(row, w) for w in cond):
                return False
        elif not _value_matches(row.get(key), cond):
            return False
    return True


class FakeDB:
    def __init__(self, lines, customer):
        self.lines = {line.id: line for line in lines}
        self.customers = {customer.id: customer}
        self.logs: list = []
        self.quotelineitem = MagicMock()
        self.quotelineitem.find_many = AsyncMock(side_effect=self._find_lines)
        self.quotelineitem.find_unique = AsyncMock(side_effect=lambda where, include=None: self.lines.get(where["id"]))
        self.quotelineitem.update = AsyncMock(side_effect=self._update_line)
        self.customer = MagicMock()
        self.customer.find_unique = AsyncMock(side_effect=lambda where, **k: self.customers.get(where["id"]))
        self.activitylog = MagicMock()
        self.activitylog.find_first = AsyncMock(side_effect=self._first_log)
        self.activitylog.find_many = AsyncMock(side_effect=self._find_logs)
        self.activitylog.create = AsyncMock(side_effect=self._create_log)
        self.uploadedfile = MagicMock()
        self.uploadedfile.find_many = AsyncMock(return_value=[])
        self.uploadedfile.find_first = AsyncMock(return_value=None)
        self.order = MagicMock()
        self.order.find_unique = AsyncMock(return_value=None)
        self.project = MagicMock()
        self.project.find_unique = AsyncMock(return_value=None)

    def tx(self):
        db = self

        class _Tx:
            async def __aenter__(self):
                return db

            async def __aexit__(self, *exc):
                return False

        return _Tx()

    async def _find_lines(self, where=None, include=None, order=None, **kw):
        return [line for line in self.lines.values() if _matches(line, where)]

    async def _update_line(self, where, data, include=None):
        line = self.lines[where["id"]]
        line.update({k: v for k, v in data.items()})
        return line

    async def _first_log(self, where=None, **kw):
        found = [log for log in self.logs if _matches(log, where)]
        return found[0] if found else None

    async def _find_logs(self, where=None, include=None, **kw):
        return [log for log in self.logs if _matches(log, where)]

    async def _create_log(self, data):
        log = Row(id=f"log-{len(self.logs) + 1}", projectId=None, orderId=None, **data)
        log.setdefault("quoteLineId", None)
        log["quoteLine"] = self.lines.get(log["quoteLineId"]) if log["quoteLineId"] else None
        self.logs.append(log)
        return log

    def claim_rows(self):
        return [log for log in self.logs if log.get("action") == "quote_claimed"]


def make_customer(email=EMAIL):
    return Row(id=CUSTOMER_ROW_ID, name="Asha Rao", email=email, phone=None, company=None,
               address=None, city=None, state=None, pincode=None)


def make_line(i, group=GID, customer=None, **kw):
    customer = customer or make_customer()
    base = Row(
        id=f"0000000{i}-0000-0000-0000-000000000000", quoteGroupId=group, status="sent",
        customerId=customer.id, customer=customer, orderId=None, order=None, projectId=None, project=None,
        createdAt=QUOTE_MADE, sentAt=QUOTE_MADE, statusUpdatedAt=None, expiresAt=None,
        calculatedPrice=500.0, calculatedPricePaise=50000, quantity=1, taxAmount=90.0, taxAmountPaise=9000,
        shippingPrice=40.0, shippingPricePaise=4000, filamentGrams=100.0, folderPath=None, configJson=None,
        material=None, machine=None, process=None, internalNotes=None, engineSnapshotJson=None,
        dfmScore=None, dfmVerdict=None, dfmAnalysisJson=None, geometryHash=None, uploadedFileId=None,
        color=None, materialId=None, processId=None, machineId=None,
    )
    base.update(kw)
    return base


def claim_token(quote_id=GID, email=EMAIL, **kw):
    return _tokens().issue_for_quote(quote_id, email, **kw)


class _Base(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.customer = make_customer()
        self.fake = FakeDB([make_line(1, customer=self.customer), make_line(2, customer=self.customer)], self.customer)
        self.user = dict(ACCOUNT)
        app.dependency_overrides[get_current_user] = lambda: self.user
        # The users table holds the caller alone: the only account with its
        # address, which every email claim needs (#683).
        self.fake.user = MagicMock()
        self.fake.user.find_many = AsyncMock(
            side_effect=lambda where, take=None: [Row(id=self.user["id"], email=self.user["email"])]
        )
        # The shared login_attempts table is unavailable here, so the
        # per-instance limit applies (enforce_login_rate_limit's fallback).
        auth._login_attempts.clear()
        auth_db = MagicMock()
        auth_db.loginattempt.count = AsyncMock(side_effect=RuntimeError("no table in tests"))
        self._patches = [
            patch("app.api.routes.quotes.db", self.fake),
            patch("app.api.routes.customer.db", self.fake),
            patch("app.api.routes.auth.db", auth_db),
            patch("app.api.routes.quotes.shipping_rates", AsyncMock(return_value={})),
            patch("app.api.routes.quotes.record_rejection", AsyncMock()),
            patch("app.api.routes.quotes.alert_team", AsyncMock()),
        ]
        for p in self._patches:
            p.start()

    def tearDown(self):
        for p in reversed(self._patches):
            p.stop()
        app.dependency_overrides.pop(get_current_user, None)
        auth._login_attempts.clear()

    async def call(self, method, url, **kw):
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://t") as c:
            return await c.request(method, url, **kw)

    async def claim(self, token, gid=GID):
        return await self.call("POST", f"/api/quotes/groups/{gid}/claim", json={"token": token})

    async def view(self, gid=GID):
        return await self.call("GET", f"/api/quotes/groups/{gid}")

    async def decline(self, gid=GID):
        return await self.call("PATCH", f"/api/quotes/groups/{gid}/status",
                               json={"status": "rejected", "reasonCode": "price_too_high"})

    async def accept(self, gid=GID):
        with patch("app.services.orders.create_order_from_quote_lines",
                   AsyncMock(return_value={"orderId": "order-1"})) as create:
            r = await self.call("PATCH", f"/api/quotes/groups/{gid}/status",
                                json={"status": "accepted", "delivery": {"method": "pickup"}})
        return r, create


class TheBug(_Base):
    async def test_an_account_made_after_the_quote_is_refused_without_a_claim(self):
        # The report: staff quote, then the customer registers, then 403.
        self.assertEqual((await self.view()).status_code, 403)
        self.assertEqual((await self.decline()).status_code, 403)
        r, create = await self.accept()
        self.assertEqual(r.status_code, 403)
        create.assert_not_awaited()

    async def test_with_the_emailed_link_the_new_account_can_view_and_accept(self):
        r = await self.claim(claim_token())
        self.assertEqual(r.status_code, 200, r.text)
        self.assertEqual(r.json(), {"quoteId": GID, "claimed": True})

        r = await self.view()
        self.assertEqual(r.status_code, 200, r.text)
        self.assertEqual({i["id"] for i in r.json()["items"]}, set(self.fake.lines))

        r, create = await self.accept()
        self.assertEqual(r.status_code, 200, r.text)
        create.assert_awaited_once()
        self.assertEqual(create.await_args.kwargs["user_id"], ACCOUNT["id"])

    async def test_with_the_emailed_link_the_new_account_can_decline(self):
        self.assertEqual((await self.claim(claim_token())).status_code, 200)
        r = await self.decline()
        self.assertEqual(r.status_code, 200, r.text)
        self.assertTrue(all(line.status == "rejected" for line in self.fake.lines.values()))

    async def test_the_claim_lasts_without_the_link(self):
        # Claimed once; later visits (My quotes, a new tab) carry no code.
        self.assertEqual((await self.claim(claim_token())).status_code, 200)
        self.assertEqual((await self.view()).status_code, 200)
        self.assertEqual((await self.view()).status_code, 200)

    async def test_my_quotes_lists_the_claimed_quote_and_not_before(self):
        before = await self.call("GET", "/api/customers/quotes")
        self.assertEqual(before.status_code, 200, before.text)
        self.assertEqual(before.json()["quotes"], [])

        self.assertEqual((await self.claim(claim_token())).status_code, 200)
        after = await self.call("GET", "/api/customers/quotes")
        self.assertEqual(after.status_code, 200, after.text)
        self.assertEqual([q["id"] for q in after.json()["quotes"]], [GID])

    async def test_one_audit_row_per_line_and_claiming_again_adds_none(self):
        self.assertEqual((await self.claim(claim_token())).status_code, 200)
        self.assertEqual((await self.claim(claim_token())).status_code, 200)
        rows = self.fake.claim_rows()
        self.assertEqual(sorted(r["quoteLineId"] for r in rows), sorted(self.fake.lines))
        self.assertTrue(all(r["userId"] == ACCOUNT["id"] for r in rows))

    async def test_a_line_from_before_groups_is_claimed_by_its_own_id(self):
        legacy = make_line(5, group=None, customer=self.customer)
        self.fake.lines = {legacy.id: legacy}
        self.assertEqual((await self.claim(claim_token(legacy.id), gid=legacy.id)).status_code, 200)
        self.assertEqual((await self.view(gid=legacy.id)).status_code, 200)


L1, L2 = make_line(1).id, make_line(2).id


class SingleLineLinkScope(_Base):
    """A single send's link names one line of a group (its own id). It
    proves that line's address, so it claims that line and no other."""

    async def test_a_line_link_claims_that_line_and_not_the_rest_of_its_group(self):
        r = await self.claim(claim_token(L1), gid=L1)
        self.assertEqual(r.status_code, 200, r.text)
        self.assertEqual([row["quoteLineId"] for row in self.fake.claim_rows()], [L1])
        # The line itself opens (GET /groups/{line id} falls back to the line).
        self.assertEqual((await self.view(gid=L1)).status_code, 200)
        # The rest of the group was never checked against the link: refused.
        self.assertEqual((await self.view(gid=GID)).status_code, 403)
        self.assertEqual((await self.decline(gid=GID)).status_code, 403)
        r, create = await self.accept(gid=GID)
        self.assertEqual(r.status_code, 403)
        create.assert_not_awaited()

    async def test_my_quotes_shows_only_the_claimed_line(self):
        self.assertEqual((await self.claim(claim_token(L1), gid=L1)).status_code, 200)
        r = await self.call("GET", "/api/customers/quotes")
        self.assertEqual(r.status_code, 200, r.text)
        where = self.fake.quotelineitem.find_many.await_args.kwargs["where"]
        self.assertEqual([line.id for line in self.fake.lines.values() if _matches(line, where)], [L1])

    async def test_a_line_link_needs_that_lines_recipient(self):
        # The line's customer is now someone else: its old link claims nothing.
        other = make_customer(email="new.owner@example.com")
        self.fake.lines[L1]["customer"] = other
        r = await self.claim(claim_token(L1), gid=L1)
        self.assertEqual(r.status_code, 403, r.text)
        self.assertEqual(self.fake.claim_rows(), [])

    async def test_a_group_link_still_claims_every_line_it_checked(self):
        self.assertEqual((await self.claim(claim_token())).status_code, 200)
        self.assertEqual(sorted(row["quoteLineId"] for row in self.fake.claim_rows()), [L1, L2])
        self.assertEqual((await self.view(gid=GID)).status_code, 200)

    async def test_a_line_added_to_the_group_after_the_claim_is_not_claimed(self):
        self.assertEqual((await self.claim(claim_token())).status_code, 200)
        later = make_line(3, customer=self.customer)
        self.fake.lines[later.id] = later
        # Until the next quote email's link claims it too.
        self.assertEqual((await self.view(gid=GID)).status_code, 403)
        self.assertEqual((await self.claim(claim_token())).status_code, 200)
        self.assertEqual((await self.view(gid=GID)).status_code, 200)


class TheWindowStays(_Base):
    async def test_another_account_with_the_address_but_no_link_is_still_refused(self):
        self.assertEqual((await self.claim(claim_token())).status_code, 200)
        # A second account (another person who registered with this address,
        # or a re-made account): it never opened the link.
        self.user = {**ACCOUNT, "id": "44444444-4444-4444-4444-444444444444"}
        self.assertEqual((await self.view()).status_code, 403)
        self.assertEqual((await self.decline()).status_code, 403)
        mine = await self.call("GET", "/api/customers/quotes")
        self.assertEqual(mine.json()["quotes"], [])

    async def test_a_claim_never_gives_a_quote_sent_to_another_address(self):
        self.assertEqual((await self.claim(claim_token())).status_code, 200)
        # The account's address no longer matches the quote's customer.
        self.customer["email"] = "someone.else@example.com"
        self.assertEqual((await self.view()).status_code, 403)

    async def test_an_account_made_before_the_quote_needs_no_link(self):
        self.user = {**ACCOUNT, "createdAt": QUOTE_MADE - timedelta(days=1)}
        self.assertEqual((await self.view()).status_code, 200)


class RefusedCodes(_Base):
    async def assert_refused(self, token, status=400, gid=GID):
        r = await self.claim(token, gid=gid)
        self.assertEqual(r.status_code, status, r.text)
        self.assertEqual(self.fake.claim_rows(), [])
        self.assertEqual((await self.view()).status_code, 403)

    async def test_a_code_for_quote_a_does_not_claim_quote_b(self):
        other = make_line(7, group=OTHER_GID, customer=self.customer)
        self.fake.lines[other.id] = other
        await self.assert_refused(claim_token(OTHER_GID), gid=GID)
        await self.assert_refused(claim_token(GID), gid=OTHER_GID)

    async def test_a_code_for_another_address_is_refused(self):
        await self.assert_refused(claim_token(email="mallory@example.com"), status=403)

    async def test_address_case_and_spaces_do_not_matter(self):
        self.user = {**ACCOUNT, "email": "  Asha@Example.COM "}
        r = await self.claim(claim_token(email="ASHA@example.com\t"))
        self.assertEqual(r.status_code, 200, r.text)

    async def test_a_near_miss_address_is_refused_in_any_case(self):
        for variant in ("asha@example.co", "asha+1@example.com", " ASHA@EXAMPLE.CO "):
            with self.subTest(variant=variant):
                await self.assert_refused(claim_token(email=variant), status=403)

    async def test_the_account_address_must_be_the_codes(self):
        self.user = {**ACCOUNT, "email": "mallory@example.com"}
        await self.assert_refused(claim_token(), status=403)

    async def test_the_quotes_own_recipient_must_be_the_codes(self):
        # The quote's customer changed after it was sent: the old code no
        # longer names its recipient.
        self.customer["email"] = "new.owner@example.com"
        await self.assert_refused(claim_token(), status=403)

    async def test_an_expired_code_is_refused(self):
        past = datetime.now(timezone.utc) - timedelta(days=200)
        await self.assert_refused(claim_token(now=past))

    async def test_a_tampered_code_is_refused(self):
        token = claim_token()
        head, body, sig = token.split(".")
        await self.assert_refused(f"{head}.{body}.{sig[:-2]}{'AA' if sig[-2:] != 'AA' else 'BB'}")
        forged = jwt.encode({"sub": GID, "eml": EMAIL, "aud": "quote-claim",
                             "exp": datetime.now(timezone.utc) + timedelta(days=1)}, "not-the-key", algorithm=ALGORITHM)
        await self.assert_refused(forged)
        await self.assert_refused("not-a-token")

    async def test_a_login_token_is_not_a_claim_code(self):
        login = auth.create_access_token(data={"sub": ACCOUNT["id"], "role": "customer"},
                                         expires_delta=timedelta(days=1))
        await self.assert_refused(login)
        # A login-looking token naming the quote, with no audience, either.
        await self.assert_refused(jwt.encode({"sub": GID, "eml": EMAIL,
                                              "exp": datetime.now(timezone.utc) + timedelta(days=1)},
                                             SECRET_KEY, algorithm=ALGORITHM))

    async def test_a_reset_token_is_not_a_claim_code(self):
        from app.services.account_tokens import password_reset_tokens
        user = Row(id=GID, passwordHash="hash")  # even one whose sub is the quote id
        await self.assert_refused(password_reset_tokens.issue(user))

    async def test_staff_cannot_use_the_claim_route(self):
        self.user = {**ACCOUNT, "role": "internal"}
        r = await self.claim(claim_token())
        self.assertEqual(r.status_code, 403)
        self.assertEqual(self.fake.claim_rows(), [])


class CodeKinds(unittest.TestCase):
    def test_a_claim_code_is_not_a_login_session(self):
        from fastapi import HTTPException
        from starlette.requests import Request

        token = claim_token()
        request = Request({"type": "http", "headers": [(b"authorization", f"Bearer {token}".encode())]})
        import asyncio
        with self.assertRaises(HTTPException) as err:
            asyncio.run(auth._authenticated_user(request))
        self.assertEqual(err.exception.status_code, 401)

    def test_a_claim_code_is_not_a_reset_link(self):
        from app.services.account_tokens import password_reset_tokens
        token = claim_token()
        self.assertIsNone(password_reset_tokens.user_id(token))
        self.assertFalse(password_reset_tokens.verify(token, Row(id=GID, passwordHash="hash")))

    def test_a_claim_code_is_issued_for_a_quote_never_an_account(self):
        tokens = _tokens()
        with self.assertRaises(TypeError):
            tokens.issue(Row(id=ACCOUNT["id"]))
        self.assertFalse(tokens.verify(claim_token(), Row(id=GID)))

    def test_the_code_names_the_quote_and_the_normalised_address(self):
        claim = _tokens().read(claim_token(email="  Asha@Example.com "))
        self.assertEqual((claim.quote_id, claim.email), (GID, EMAIL))

    def test_lifetime_follows_the_quote_validity(self):
        tokens = _tokens()
        now = datetime(2026, 12, 29, tzinfo=timezone.utc)

        def exp_of(**kw):
            payload = jwt.decode(tokens.issue_for_quote(GID, EMAIL, now=now, **kw), SECRET_KEY,
                                 algorithms=[ALGORITHM], audience="quote-claim", options={"verify_exp": False})
            return datetime.fromtimestamp(payload["exp"], tz=timezone.utc)

        self.assertEqual(exp_of(), now + timedelta(days=30))
        self.assertEqual(exp_of(quote_expires_at=now + timedelta(days=14)), now + timedelta(days=14))
        # Naive datetimes from the database are UTC.
        self.assertEqual(exp_of(quote_expires_at=(now + timedelta(days=14)).replace(tzinfo=None)),
                         now + timedelta(days=14))
        self.assertEqual(exp_of(quote_expires_at=now - timedelta(days=3)), now + timedelta(days=1))
        self.assertEqual(exp_of(quote_expires_at=now + timedelta(days=400)), now + timedelta(days=90))


class RateLimit(_Base):
    async def test_claims_are_limited_per_account(self):
        bad = "not-a-token"
        codes = [(await self.claim(bad)).status_code for _ in range(5)]
        self.assertEqual(codes, [400] * 5)
        r = await self.claim(claim_token())
        self.assertEqual(r.status_code, 429, r.text)
        self.assertEqual(self.fake.claim_rows(), [])


class NeverLogged(_Base):
    async def test_the_code_is_never_logged(self):
        stream = io.StringIO()
        handler = logging.StreamHandler(stream)
        handler.setLevel(logging.DEBUG)
        root = logging.getLogger()
        old_level = root.level
        root.addHandler(handler)
        root.setLevel(logging.DEBUG)
        uv = logging.getLogger("uvicorn")
        uv_level = uv.level
        uv.setLevel(logging.DEBUG)
        try:
            good, wrong_address = claim_token(), claim_token(email="mallory@example.com")
            await self.claim(good)
            await self.claim(wrong_address)
            await self.claim(claim_token(OTHER_GID))
            # A failure inside the route is logged with its traceback.
            self.fake.quotelineitem.find_many.side_effect = RuntimeError("database down")
            r = await self.claim(good)
            self.assertEqual(r.status_code, 500)
        finally:
            root.removeHandler(handler)
            root.setLevel(old_level)
            uv.setLevel(uv_level)
        logged = stream.getvalue()
        self.assertIn("claim", logged.lower())  # something was logged
        for token in (good, wrong_address):
            self.assertNotIn(token, logged)
            self.assertNotIn(token.split(".")[2], logged)
        for row in self.fake.logs:
            self.assertNotIn(good, repr(row))

    async def test_the_code_is_not_in_any_frame_an_error_report_captures(self):
        # sentry-sdk sends every frame's local variables with the exception
        # server_error logs. The route must not hold the raw code by then.
        import sys
        from fastapi import HTTPException

        seen: list = []

        def recording_server_error(status_code, message):
            tb = sys.exc_info()[2]
            while tb is not None:
                seen.append((tb.tb_frame.f_code.co_name, repr(tb.tb_frame.f_locals)))
                tb = tb.tb_next
            return HTTPException(status_code=status_code, detail=message)

        good = claim_token()
        self.fake.quotelineitem.find_many.side_effect = RuntimeError("database down")
        with patch("app.api.routes.quotes.server_error", recording_server_error):
            r = await self.claim(good)
        self.assertEqual(r.status_code, 500)
        self.assertIn("claim_quote_group", [name for name, _ in seen])
        for name, local_vars in seen:
            self.assertNotIn(good, local_vars, f"the code is a local variable of {name}")
            self.assertNotIn(good.split(".")[2], local_vars, name)

    def test_a_logged_quote_email_has_its_code_redacted(self):
        from app.services.email import send_email
        token = claim_token()
        with patch.dict(os.environ, {"SMTP_HOST": ""}), self.assertLogs("uvicorn", level="WARNING") as logs:
            send_email(to=EMAIL, subject="Your Fracktal Works quote is ready",
                       body=f"View it here: http://localhost:5173/quote/{GID}?claim={token}\n")
        text = "\n".join(logs.output)
        self.assertNotIn(token, text)
        self.assertIn("claim=<redacted>", text)


STAFF = {"id": "55555555-5555-5555-5555-555555555555", "email": "staff@example.com", "role": "internal"}


def _email_patches():
    send = AsyncMock()
    return send, (
        patch("app.services.email.send_email_async", send),
        patch("app.services.email_identity.support_identity",
              AsyncMock(return_value=("quotes@example.com", "Fracktal", "quotes@example.com"))),
    )


def _claim_from(body):
    link = next(word for word in body.split() if "/quote/" in word)
    url = urlparse(link)
    return url.path.rsplit("/", 1)[-1], parse_qs(url.query)["claim"][0]


class QuoteEmails(unittest.IsolatedAsyncioTestCase):
    async def test_the_group_email_link_carries_a_claim_code_for_its_recipient(self):
        from app.api.routes import quotes
        customer = make_customer(email="Asha@Example.com")
        lines = [make_line(1, customer=customer, status="draft", sentAt=None),
                 make_line(2, customer=customer, status="draft", sentAt=None)]
        fake = FakeDB(lines, customer)
        send, (p_send, p_identity) = _email_patches()
        with patch.object(quotes, "db", fake), p_send, p_identity, \
             patch.object(quotes, "_serialize_line_item", lambda i, **k: {"id": i.id}):
            result = await quotes.send_quote_group(GID, current_user=STAFF)
        self.assertTrue(result["emailSent"])
        body = send.await_args.kwargs["body"]
        self.assertIn(f"/quote/{GID}?claim=", body)
        quote_id, token = _claim_from(body)
        claim = _tokens().read(token)
        self.assertEqual((quote_id, claim.quote_id, claim.email), (GID, GID, EMAIL))

    async def test_the_single_quote_email_link_carries_a_claim_code(self):
        from app.api.routes import quotes
        customer = make_customer()
        draft = make_line(1, group=None, customer=customer, status="draft", sentAt=None)
        sent = make_line(1, group=None, customer=customer, status="sent")
        db = MagicMock()
        db.quotelineitem.find_unique = AsyncMock(return_value=draft)
        db.quotelineitem.update = AsyncMock(return_value=sent)
        send, (p_send, p_identity) = _email_patches()
        with patch.object(quotes, "db", db), p_send, p_identity, \
             patch.object(quotes, "_serialize_line_item_required", lambda i, **k: {"id": i.id}):
            result = await quotes.send_quote_line_item(sent.id, current_user=STAFF)
        self.assertTrue(result["emailSent"])
        body = send.await_args.kwargs["body"]
        self.assertIn(f"/quote/{sent.id}?claim=", body)
        quote_id, token = _claim_from(body)
        claim = _tokens().read(token)
        self.assertEqual((quote_id, claim.quote_id, claim.email), (sent.id, sent.id, EMAIL))


# ── #683: accounts that differ only by letter case claim nothing by email ────

class _Accounts:
    """The users table behind real tokens: find_unique by id (the session
    check) and the any-case email lookup."""

    def __init__(self, *users):
        self.rows = list(users)

    async def find_unique(self, where, **_):
        return next((u for u in self.rows if u.id == where.get("id")), None)

    async def find_many(self, where, take=None, **_):
        wanted = where["email"]["equals"].replace("\\%", "%").replace("\\_", "_").lower()
        found = [u for u in self.rows if u.email.lower() == wanted]
        return found[:take] if take else found


def _account(uid, email):
    from app.api.routes.auth import get_password_hash
    return Row(id=uid, name="Asha", email=email, phone=None, company=None, role="customer",
               passwordHash=get_password_hash("a-long-password"), createdAt=QUOTE_MADE - timedelta(days=1),
               totpEnabledAt=None, totpSecret=None)


class CaseDuplicateAccountsClaimNothingByEmail(_Base):
    """A legacy pair `asha@` / `ASHA@` (made before #683 normalised emails),
    each still holding a valid session token. Both accounts predate the
    quote, so either would own it by email within the claim window. Neither
    is the only account with the address, so neither may list, open, accept
    or decline it, or claim it through the link. Records linked by account
    id are not affected (TheBug and friends cover those)."""

    def setUp(self):
        super().setUp()
        app.dependency_overrides.pop(get_current_user, None)  # real tokens below
        self.owner = _account("55555555-5555-5555-5555-555555555555", EMAIL)
        self.twin = _account("66666666-6666-6666-6666-666666666666", EMAIL.upper())
        self.accounts = _Accounts(self.owner, self.twin)
        self.fake.user = self.accounts
        auth_db = MagicMock()
        auth_db.user = self.accounts
        auth_db.loginattempt.count = AsyncMock(side_effect=RuntimeError("no table in tests"))
        self._auth_patch = patch("app.api.routes.auth.db", auth_db)
        self._auth_patch.start()
        self.as_user(self.owner)

    def tearDown(self):
        self._auth_patch.stop()
        super().tearDown()

    def as_user(self, user):
        self.headers = {"Authorization": f"Bearer {auth.issue_access_token(user.id, user.role, user.passwordHash)}"}

    async def call(self, method, url, **kw):
        kw.setdefault("headers", self.headers)
        return await super().call(method, url, **kw)

    async def test_neither_twin_lists_opens_accepts_or_declines_the_guest_quote(self):
        for user in (self.owner, self.twin):
            with self.subTest(email=user.email):
                self.as_user(user)
                listed = await self.call("GET", "/api/customers/quotes")
                self.assertEqual(listed.status_code, 200, listed.text)
                self.assertEqual(listed.json()["quotes"], [])
                self.assertEqual((await self.view()).status_code, 403)
                self.assertEqual((await self.decline()).status_code, 403)
                r, create = await self.accept()
                self.assertEqual(r.status_code, 403, r.text)
                create.assert_not_awaited()
        self.assertTrue(all(line.status == "sent" for line in self.fake.lines.values()))

    async def test_neither_twin_can_claim_it_through_the_link(self):
        for user in (self.owner, self.twin):
            with self.subTest(email=user.email):
                self.as_user(user)
                self.assertEqual((await self.claim(claim_token())).status_code, 403)
        self.assertEqual(self.fake.claim_rows(), [])

    async def test_the_only_account_with_the_address_still_lists_opens_and_accepts(self):
        self.accounts.rows.remove(self.twin)
        listed = await self.call("GET", "/api/customers/quotes")
        self.assertEqual([q["id"] for q in listed.json()["quotes"]], [GID])
        self.assertEqual((await self.view()).status_code, 200)
        r, create = await self.accept()
        self.assertEqual(r.status_code, 200, r.text)
        create.assert_awaited_once()

    async def test_the_only_account_with_the_address_still_declines(self):
        self.accounts.rows.remove(self.twin)
        r = await self.decline()
        self.assertEqual(r.status_code, 200, r.text)
        self.assertTrue(all(line.status == "rejected" for line in self.fake.lines.values()))

    async def test_one_users_query_per_request_however_many_lines(self):
        # Two lines in the group, each owner-checked: still one lookup.
        self.accounts.rows.remove(self.twin)
        seen = []
        real = self.accounts.find_many

        async def counting(where, take=None, **kw):
            seen.append(where)
            return await real(where, take=take, **kw)

        self.accounts.find_many = counting
        self.assertEqual((await self.view()).status_code, 200)
        self.assertEqual(len(seen), 1, seen)


class AnUnreadableUsersTableFailsClosed(_Base):
    """If the users table can't be read, nobody is known to be the only
    account with the address, so no email claim holds: the guest quote is
    refused (never a 500), and My quotes asks by account id only. The
    account predates the quote, so with a working table it would own it."""

    def setUp(self):
        super().setUp()
        self.user = {**ACCOUNT, "createdAt": QUOTE_MADE - timedelta(days=1)}
        self.fake.user.find_many = AsyncMock(side_effect=RuntimeError("users table unavailable"))

    async def test_my_quotes_asks_by_account_id_only(self):
        captured = {}
        real = self.fake.quotelineitem.find_many.side_effect

        async def capture(where=None, **kw):
            captured["where"] = where
            return await real(where=where, **kw)

        self.fake.quotelineitem.find_many = AsyncMock(side_effect=capture)
        r = await self.call("GET", "/api/customers/quotes")
        self.assertEqual(r.status_code, 200, r.text)
        self.assertEqual(r.json()["quotes"], [])
        self.assertEqual(captured["where"]["OR"], [
            {"project": {"is": {"userId": ACCOUNT["id"]}}},
            {"order": {"is": {"userId": ACCOUNT["id"]}}},
        ])

    async def test_an_email_matched_guest_quote_is_refused(self):
        line_id = next(iter(self.fake.lines))
        self.assertEqual((await self.call("GET", f"/api/quotes/{line_id}")).status_code, 403)
        self.assertEqual((await self.view()).status_code, 403)

    async def test_the_claim_link_is_refused(self):
        r = await self.claim(claim_token())
        self.assertEqual(r.status_code, 403, r.text)
        self.assertEqual(self.fake.claim_rows(), [])


class TheSoleAccountAnswerIsNotReusedAcrossRequests(_Base):
    """sole_account_for_email keeps its answer on current_user. Here the
    overridden current_user is one dict for the whole test, as a dict that
    outlives a request would be: a twin account added between two requests
    must be seen by the second."""

    def setUp(self):
        super().setUp()
        self.user = {**ACCOUNT, "createdAt": QUOTE_MADE - timedelta(days=1)}  # owns the quote by email
        self.accounts = _Accounts(Row(id=ACCOUNT["id"], email=EMAIL))
        self.fake.user = self.accounts

    async def test_a_twin_added_between_requests_is_seen(self):
        same_dict = self.user
        self.assertEqual((await self.view()).status_code, 200)
        self.accounts.rows.append(Row(id="66666666-6666-6666-6666-666666666666", email=EMAIL.upper()))
        self.assertIs(self.user, same_dict)
        self.assertEqual((await self.view()).status_code, 403)

    async def test_within_one_request_the_answer_is_reused_only_for_the_same_id_and_email(self):
        from app.api.core.request_context import request_id_ctx
        from app.services.email_claims import sole_account_for_email
        seen = []
        real = self.accounts.find_many

        async def counting(where, take=None, **kw):
            seen.append(where["email"]["equals"])
            return await real(where, take=take, **kw)

        self.accounts.find_many = counting
        self.accounts.rows.append(Row(id="77777777-7777-7777-7777-777777777777", email="other@example.com"))
        caller = dict(self.user)
        token = request_id_ctx.set("req-under-test")
        try:
            self.assertTrue(await sole_account_for_email(self.fake, caller))
            self.assertTrue(await sole_account_for_email(self.fake, caller))
            self.assertEqual(len(seen), 1, "the same request, id and email: one lookup")
            # The same dict now names another account id: looked up again,
            # and that account doesn't hold asha@'s address.
            caller["id"] = "77777777-7777-7777-7777-777777777777"
            self.assertFalse(await sole_account_for_email(self.fake, caller))
            # And with that account's own email: looked up again, and it does.
            caller["email"] = "other@example.com"
            self.assertTrue(await sole_account_for_email(self.fake, caller))
            self.assertEqual(seen, [EMAIL, EMAIL, "other@example.com"])
        finally:
            request_id_ctx.reset(token)


if __name__ == "__main__":
    unittest.main()
