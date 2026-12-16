"""Test helper: a db.tx() stand-in that yields the mock it was built from.

Config routes write the row and its audit record inside one db.tx() (#611).
Mock-based route tests patch a module's `db` with a MagicMock; this keeps
their existing `mock_db.<model>.<op>` setups and assertions working by
running the transaction on that same mock.
"""
from unittest.mock import MagicMock


def same_client_tx(client):
    class _Tx:
        async def __aenter__(self):
            return client

        async def __aexit__(self, *exc):
            return False

    return MagicMock(side_effect=lambda *a, **k: _Tx())
