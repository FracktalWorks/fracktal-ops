"""#574 item 2: accepting a quote must never empty the order.

_drop_excluded_order_items takes off the order the parts an accepted quote
leaves out. It must still do that, but if it would remove every part (the
quote's lines no longer match the order's files), it refuses the accept with
a 409 and removes nothing. Its callers run in a transaction, so the refusal
also rolls back the accept and re-pricing. Mocked DB, no network.
"""
import os
import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

from fastapi import HTTPException

os.environ.setdefault("JWT_SECRET_KEY", "ci-test-secret-not-for-production-use")

from app.api.routes.quotes import _drop_excluded_order_items  # noqa: E402

A = "https://h/api/files/quote/a.stl"
B = "https://h/api/files/quote/b.stl"
C = "https://h/api/files/quote/c.stl"


def item(i, path):
    return SimpleNamespace(id=f"oi-{i}", orderId="ord-1", folderPath=path, fileName=f"{i}.stl")


def line(path, excluded=()):
    return SimpleNamespace(
        folderPath=path,
        configJson={"excludedParts": [{"folderPath": p, "fileName": "x.stl", "reason": "Too thin"} for p in excluded]},
    )


class DropExcludedParts(unittest.IsolatedAsyncioTestCase):
    async def test_an_excluded_part_is_still_taken_off(self):
        client = MagicMock()
        client.orderitem.delete = AsyncMock()
        a, b = item("a", A), item("b", B)
        remaining = await _drop_excluded_order_items([a, b], [line(A, excluded=[B])], client)
        self.assertEqual(remaining, [a])
        client.orderitem.delete.assert_awaited_once_with(where={"id": "oi-b"})

    async def test_a_quote_that_would_drop_every_part_is_refused(self):
        client = MagicMock()
        client.orderitem.delete = AsyncMock()
        a, b = item("a", A), item("b", B)
        # The accepted line is for a file not on the order, and it excludes both parts.
        with self.assertRaises(HTTPException) as ctx:
            await _drop_excluded_order_items([a, b], [line(C, excluded=[A, B])], client)
        self.assertEqual(ctx.exception.status_code, 409)
        client.orderitem.delete.assert_not_awaited()

    async def test_nothing_excluded_changes_nothing(self):
        client = MagicMock()
        client.orderitem.delete = AsyncMock()
        a = item("a", A)
        self.assertEqual(await _drop_excluded_order_items([a], [line(A)], client), [a])
        client.orderitem.delete.assert_not_awaited()


if __name__ == "__main__":
    unittest.main()
