"""
Regression: one customer must never be shown ANOTHER customer's file name.

Bug shape (found in review of the content-addressed-storage branch):
customer.py's "my quotes" list built `{fileUrl basename: originalName}` from
ALL UploadedFile rows and looked each quote's folderPath basename up in it.
Before dedupe every upload had a unique uuid key so that was safe; with dedupe
identical bytes uploaded by different customers share ONE fileUrl/geometryHash,
so the last row in the table won and customer A was shown customer B's name.
(orders.py's `find_first(geometryHash)` for OrderItem.fileName and quotes.py's
`find_first(fileUrl endswith ...)` had the same shape.)

UploadedFile has no owner column, so the fix is: show the name snapshotted on
the quote line itself (configJson["fileName"]), else a name only when every row
for that fileUrl agrees, else nothing -- and query only the needed fileUrls.
"""

import unittest
from datetime import datetime, timezone
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

from httpx import ASGITransport, AsyncClient
from prisma.models import QuoteLineItem

from main import app
from app.api.routes.auth import get_current_user
from app.services.file_names import resolve_file_names
from app.services.orders import create_order_from_quote_lines

SHARED_URL = "https://api.example.com/api/files/quote/" + "ab" * 32 + ".stl"
HASH = "ab" * 32
A_NAME = "customer-A-bracket.stl"
B_NAME = "SECRET-customer-B-project.stl"


def _rows():
    """Two customers uploaded identical bytes: same fileUrl + geometryHash.
    B's row is LAST (the row a `{basename: name}` dict would keep)."""
    return [
        SimpleNamespace(id="uf-a", originalName=A_NAME, fileUrl=SHARED_URL, geometryHash=HASH),
        SimpleNamespace(id="uf-b", originalName=B_NAME, fileUrl=SHARED_URL, geometryHash=HASH),
    ]


def _fake_uploadedfile(rows):
    """Behaves like the DB for the `where`s the code may use, and records them."""
    client = MagicMock()
    client.wheres = []

    async def find_many(where=None, **kw):
        client.wheres.append(where)
        if where and "fileUrl" in where and isinstance(where["fileUrl"], dict) and "in" in where["fileUrl"]:
            return [r for r in rows if r.fileUrl in where["fileUrl"]["in"]]
        if where and "geometryHash" in where:
            return [r for r in rows if r.geometryHash == where["geometryHash"]]
        return list(rows)  # unbounded -- what the old code did

    async def find_first(where=None, **kw):
        found = await find_many(where=where)
        return found[0] if found else None

    client.find_many = find_many
    client.find_first = find_first
    return client


def _quote(id_, config=None):
    # model_construct: skip validation (Json columns are validated from a JSON
    # string by prisma's model; the DB client hands back parsed dicts).
    return QuoteLineItem.model_construct(
        id=id_, quantity=1, supportType="none", calculatedPrice=100.0, taxAmount=0.0, shippingPrice=0.0,
        createdAt=datetime.now(timezone.utc), status="sent",
        folderPath=SHARED_URL, geometryHash=HASH, configJson=config,
    )


class TestResolveFileNames(unittest.IsolatedAsyncioTestCase):

    async def test_ambiguous_shared_url_never_yields_either_customers_name(self):
        db = SimpleNamespace(uploadedfile=_fake_uploadedfile(_rows()))
        names = await resolve_file_names(db, [_quote("q1")])
        self.assertIsNone(names["q1"])

    async def test_snapshot_on_the_quote_wins_and_needs_no_query(self):
        fake = _fake_uploadedfile(_rows())
        db = SimpleNamespace(uploadedfile=fake)
        names = await resolve_file_names(db, [_quote("q1", {"fileName": A_NAME})])
        self.assertEqual(names["q1"], A_NAME)
        self.assertEqual(fake.wheres, [])

    async def test_single_legacy_row_and_agreeing_rows_are_shown(self):
        legacy = [SimpleNamespace(id="u1", originalName="old.stl", fileUrl=SHARED_URL, geometryHash=HASH)]
        self.assertEqual((await resolve_file_names(SimpleNamespace(uploadedfile=_fake_uploadedfile(legacy)), [_quote("q")]))["q"], "old.stl")
        same = legacy + [SimpleNamespace(id="u2", originalName="old.stl", fileUrl=SHARED_URL, geometryHash=HASH)]
        self.assertEqual((await resolve_file_names(SimpleNamespace(uploadedfile=_fake_uploadedfile(same)), [_quote("q")]))["q"], "old.stl")

    async def test_lookup_is_bounded_to_the_items_urls(self):
        fake = _fake_uploadedfile(_rows())
        await resolve_file_names(SimpleNamespace(uploadedfile=fake), [_quote("q1"), _quote("q2")])
        self.assertEqual(fake.wheres, [{"fileUrl": {"in": [SHARED_URL]}}])  # one query, no full-table scan


class TestCustomerQuoteListDoesNotLeakOtherCustomersNames(unittest.IsolatedAsyncioTestCase):

    async def asyncSetUp(self):
        self.transport = ASGITransport(app=app)
        app.dependency_overrides[get_current_user] = lambda: {"role": "customer", "id": "cust-a", "email": "a@example.com"}
        self.addCleanup(app.dependency_overrides.clear)

    async def _list(self, quotes, rows):
        fake = _fake_uploadedfile(rows)
        with patch("app.api.routes.customer.db") as mock_db:
            mock_db.quotelineitem.find_many = AsyncMock(return_value=quotes)
            mock_db.uploadedfile = fake
            async with AsyncClient(transport=self.transport, base_url="http://testserver") as client:
                res = await client.get("/api/customers/quotes")
        self.assertEqual(res.status_code, 200, res.text)
        return res.json()["quotes"], fake

    async def test_customer_a_never_sees_customer_bs_name(self):
        # A's line has no snapshot (e.g. created before this fix).
        quotes, fake = await self._list([_quote("q-a")], _rows())
        self.assertNotIn(B_NAME, str(quotes))
        self.assertNotEqual(quotes[0].get("fileName"), B_NAME)
        # ...and the old unbounded find_many() over every row is gone.
        self.assertTrue(all(w for w in fake.wheres), f"unbounded UploadedFile query: {fake.wheres}")

    async def test_customer_a_sees_their_own_snapshotted_name(self):
        quotes, _ = await self._list([_quote("q-a", {"fileName": A_NAME})], _rows())
        self.assertEqual(quotes[0]["fileName"], A_NAME)
        self.assertNotIn(B_NAME, str(quotes))


class TestOrderItemNameDoesNotComeFromAnotherCustomer(unittest.IsolatedAsyncioTestCase):
    """orders.py persisted `find_first(geometryHash).originalName` on the OrderItem."""

    async def _create(self, config):
        quote = MagicMock(
            id="q-a", expiresAt=None, dfmScore=None, quantity=1,
            calculatedPrice=100.0, calculatedPricePaise=10000,
            geometryHash=HASH, folderPath=SHARED_URL, configJson=config, color=None,
            material=None, process=None,
        )
        with patch("app.services.orders.db") as mock_db, \
             patch("app.services.orders.storage_service"):
            mock_db.quotelineitem.find_unique = AsyncMock(return_value=quote)
            mock_db.uploadedfile.find_unique = AsyncMock(return_value=None)
            mock_db.quotelineitem.find_first = AsyncMock(return_value=None)
            mock_db.orderitem.find_first = AsyncMock(return_value=None)
            mock_db.order.create = AsyncMock(return_value=MagicMock(id="o1"))
            mock_db.order.update = AsyncMock(return_value=MagicMock(id="o1", orderNumber="FW-1"))
            mock_db.quotelineitem.update = AsyncMock()
            mock_db.uploadedfile = _fake_uploadedfile(_rows())
            await create_order_from_quote_lines(["q-a"])
        return mock_db.order.update.call_args.kwargs["data"]["items"]["create"][0]["fileName"]

    async def test_no_snapshot_and_ambiguous_url_falls_back_to_hash_not_bs_name(self):
        name = await self._create({})
        self.assertNotIn(name, (A_NAME, B_NAME))
        self.assertEqual(name, HASH)  # the pre-existing neutral fallback

    async def test_snapshot_name_is_used(self):
        self.assertEqual(await self._create({"fileName": A_NAME}), A_NAME)


if __name__ == "__main__":
    unittest.main()
