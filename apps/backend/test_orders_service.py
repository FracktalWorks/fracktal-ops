"""
Targeted regression test for the lost-update race fixed in
app/services/orders.py::create_order_from_quote_lines's "reuse an existing
open project order" branch (2026-08-20).

Before the fix: `new_subtotal = existing_order.subtotal + subtotal` computed
the new total from a value read at the START of the function, then wrote it
back in a separate `.update()` call -- classic read-modify-write with no
lock. Two concurrent confirms against the same project order could both
read the same stale `existing_order.subtotal`, and the second write would
silently clobber the first (one customer's added part vanishing from the
order total with no error).

After the fix: the addition itself is a single atomic
`UPDATE ... SET subtotal = subtotal + $1` (Prisma's `increment`) issued
inside a `db.tx()` transaction, and tax/total are derived from the
POST-increment value read back from that same update -- never from the
function's own stale local read.

This test proves the *mechanism* changed (an atomic increment is issued,
and the returned values come from the transaction's own result, not from
`existing_order.subtotal + subtotal`) by mocking `db.tx()`'s transaction to
return a subtotal a concurrent writer could plausibly have already bumped
to, and asserting the function's output reflects that DB-side value rather
than the value a stale local computation would have produced.

What this does NOT verify: real concurrent Postgres transactions actually
serializing correctly under load -- that needs a live DB with two truly
concurrent connections, which this environment doesn't have (no way to
safely fire concurrent writes at the shared dev Supabase instance from an
automated test). The atomic-increment + same-transaction-readback pattern
this test verifies is the same one already shipped and trusted for
projects.py's item-replace race (db.tx(max_wait=...)), which is the
strongest available evidence short of a live concurrency test.
"""

import unittest
import uuid
from unittest.mock import AsyncMock, MagicMock, patch

from app.services.orders import create_order_from_quote_lines, DfmState, get_dfm_state


class _FakeTx:
    """Minimal async context manager standing in for `db.tx(...)`."""

    def __init__(self, transaction):
        self._transaction = transaction

    async def __aenter__(self):
        return self._transaction

    async def __aexit__(self, *exc_info):
        return False


class TestCreateOrderFromQuoteLinesRaceFix(unittest.IsolatedAsyncioTestCase):
    async def test_reuse_path_uses_atomic_increment_and_post_increment_readback(self):
        quote_id = str(uuid.uuid4())
        project_id = str(uuid.uuid4())

        quote = MagicMock(
            id=quote_id, expiresAt=None, dfmScore=None, quantity=1,
            calculatedPrice=100.0, calculatedPricePaise=10000,
            geometryHash=None, configJson={}, color=None,
            material=None, process=None,
        )

        # This function's own local read of the project's open order --
        # deliberately stale (500.0) to prove the final result does NOT
        # come from `existing_order.subtotal + subtotal` (which would be
        # 500 + 100 = 600).
        existing_order = MagicMock(id="existing-order-id", subtotal=500.0, deliveryCost=0.0)

        # What the transaction's atomic increment call itself returns --
        # simulating that another concurrent request already landed its
        # own +50 addition in the DB between our stale read and our write
        # (550), on top of which our own +100 lands (650). A stale
        # read-modify-write would have produced 600, silently dropping the
        # other request's addition.
        bumped_order = MagicMock(id="existing-order-id", subtotal=650.0, deliveryCost=0.0)
        after_tax_order = MagicMock(id="existing-order-id")

        transaction = MagicMock()
        transaction.order.update = AsyncMock(side_effect=[bumped_order, after_tax_order])

        items_order_result = MagicMock(id="existing-order-id", orderNumber="FW-EXIST")

        with patch("app.services.orders.db") as mock_db:
            mock_db.quotelineitem.find_unique = AsyncMock(return_value=quote)
            mock_db.orderitem.find_first = AsyncMock(return_value=None)
            mock_db.order.find_first = AsyncMock(return_value=existing_order)
            mock_db.tx = MagicMock(return_value=_FakeTx(transaction))
            mock_db.order.update = AsyncMock(return_value=items_order_result)
            mock_db.quotelineitem.update = AsyncMock()
            mock_db.uploadedfile.find_unique = AsyncMock(return_value=None)
            mock_db.quotelineitem.find_first = AsyncMock(return_value=None)

            result = await create_order_from_quote_lines([quote_id], project_id=project_id)

        # The addition must be issued as an atomic increment, not a
        # precomputed sum -- this is the actual fix.
        self.assertEqual(transaction.order.update.await_count, 2)
        first_call = transaction.order.update.call_args_list[0]
        self.assertEqual(first_call.kwargs["where"], {"id": existing_order.id})
        self.assertEqual(first_call.kwargs["data"], {"subtotal": {"increment": 100.0}})

        # tax/total must be derived from the transaction's own
        # post-increment read (650.0), not from existing_order.subtotal
        # (500.0) -- this is the assertion a stale read-modify-write would
        # fail (it would compute tax/total off 600.0, not 650.0).
        second_call = transaction.order.update.call_args_list[1]
        self.assertAlmostEqual(second_call.kwargs["data"]["taxAmount"], round(650.0 * 0.18, 2))
        self.assertAlmostEqual(second_call.kwargs["data"]["totalAmount"], round(650.0 + round(650.0 * 0.18, 2), 2))

        self.assertEqual(result["subtotal"], 650.0)
        self.assertNotEqual(result["subtotal"], existing_order.subtotal + 100.0)

        # The DB-level increment amount matches this call's own line total
        # (single quote, price 100.0 x qty 1) -- not touched by whatever
        # the "existing" stale value said.
        self.assertEqual(first_call.kwargs["data"]["subtotal"]["increment"], 100.0)


class TestDfmStateClassification(unittest.TestCase):
    def test_dfm_not_attempted(self):
        """Staff-created or manual quotes with no DFM analysis have None for score and verdict."""
        quote = MagicMock(dfmScore=None, dfmVerdict=None, dfmAnalysisJson=None)
        self.assertEqual(get_dfm_state(quote, 30.0), DfmState.NOT_ATTEMPTED)

    def test_dfm_failed_or_timed_out_with_consult_verdict(self):
        """When DFM failed or timed out, dfmScore is None and dfmVerdict is 'consult'."""
        quote = MagicMock(dfmScore=None, dfmVerdict="consult", dfmAnalysisJson=None)
        self.assertEqual(get_dfm_state(quote, 30.0), DfmState.FAILED_OR_TIMED_OUT)

    def test_dfm_failed_or_timed_out_with_analysis_json(self):
        """When DFM analysis record is present with an error even without verdict."""
        quote = MagicMock(dfmScore=None, dfmVerdict=None, dfmAnalysisJson={"status": "failed"})
        self.assertEqual(get_dfm_state(quote, 30.0), DfmState.FAILED_OR_TIMED_OUT)

    def test_dfm_below_threshold(self):
        """When DFM score is below minimum threshold."""
        quote = MagicMock(dfmScore=25, dfmVerdict="block", dfmAnalysisJson={})
        self.assertEqual(get_dfm_state(quote, 30.0), DfmState.BELOW_THRESHOLD)

    def test_dfm_blocked_by_verdict_despite_high_score(self):
        """When DFM score clears threshold but a rule (e.g. non-manifold or oversize) forces 'block'."""
        quote = MagicMock(dfmScore=80, dfmVerdict="block", dfmAnalysisJson={})
        self.assertEqual(get_dfm_state(quote, 30.0), DfmState.BELOW_THRESHOLD)

    def test_dfm_passed(self):
        """When DFM score meets threshold and verdict is not block."""
        quote = MagicMock(dfmScore=85, dfmVerdict="pass", dfmAnalysisJson={})
        self.assertEqual(get_dfm_state(quote, 30.0), DfmState.PASSED)


class TestStaleProjectIdIsNotWritten(unittest.IsolatedAsyncioTestCase):
    """confirm-order and checkout pass the client's projectId straight here
    (PR #701): this function's own project check is what keeps a stale id
    from failing orders_projectId_fkey with a 500."""

    async def _create(self, reuse):
        from types import SimpleNamespace
        quote = MagicMock(
            id=str(uuid.uuid4()), expiresAt=None, dfmScore=None, dfmVerdict=None, quantity=1,
            calculatedPrice=100.0, calculatedPricePaise=10000,
            geometryHash=None, configJson={}, color=None, material=None, process=None,
        )
        with patch("app.services.orders.db") as mock_db, \
             patch("app.services.config.get_config", AsyncMock(return_value={"settings": {}})), \
             patch("app.services.orders.resolve_file_names", AsyncMock(return_value={})), \
             patch("app.services.orders._promote_quote_files", AsyncMock()):
            mock_db.quotelineitem.find_unique = AsyncMock(return_value=quote)
            mock_db.quotelineitem.update = AsyncMock()
            mock_db.orderitem.find_first = AsyncMock(return_value=None)
            mock_db.order.find_first = AsyncMock(return_value=None)  # no open order to reuse
            mock_db.project.find_unique = AsyncMock(return_value=None)  # the stale id
            mock_db.order.create = AsyncMock(side_effect=lambda data: SimpleNamespace(id="ord-new", **data))
            mock_db.order.update = AsyncMock(return_value=SimpleNamespace(id="ord-new", orderNumber="FW-1", items=[]))
            await create_order_from_quote_lines(
                [quote.id], project_id="stale", reuse_confirmed_order_for_project=reuse,
            )
            return mock_db.order.create.call_args.kwargs["data"], mock_db.project.find_unique

    async def test_reusing_an_open_order(self):
        data, lookup = await self._create(reuse=True)
        self.assertNotIn("projectId", data)
        lookup.assert_awaited_with(where={"id": "stale"})

    async def test_always_a_new_order(self):
        data, lookup = await self._create(reuse=False)
        self.assertNotIn("projectId", data)
        lookup.assert_awaited_with(where={"id": "stale"})


if __name__ == "__main__":
    unittest.main()
