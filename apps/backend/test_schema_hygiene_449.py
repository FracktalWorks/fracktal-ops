"""
#449 schema hygiene: the app side of the new unique keys.

- M1: process_parameters / dfm_rules unique keys are NULLS NOT DISTINCT in
  the database. Two saves racing past the duplicate check now hit the
  constraint; that must come back as the same 409, not a 500.
- M1 (bug found while fixing it): the DFM-rule duplicate check left
  processId out, so a per-process rule was refused as a "duplicate" of the
  family-wide rule for the same check.
- M5: payments is unique on (gateway, intentId). Recording a bank/UPI
  reference that is already on another order is a 409 naming that order;
  cash has no real reference, so its intentId is scoped to the order.

Mocked database: no Postgres needed.
"""

import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

from fastapi import HTTPException
from prisma.enums import ProcessFamily
from prisma.errors import UniqueViolationError
from tx_stub import same_client_tx


def _unique_violation():
    return UniqueViolationError({"user_facing_error": {"message": "Unique constraint failed", "error_code": "P2002"}})


class TestConfigUniqueKeys(unittest.IsolatedAsyncioTestCase):
    async def test_dfm_rule_duplicate_check_includes_process_id(self):
        from app.api.routes.engine_pricing_rules import _assert_no_duplicate_rule

        with patch("app.api.routes.engine_pricing_rules.db") as mock_db:
            mock_db.tx = same_client_tx(mock_db)
            mock_db.dfmrule.find_many = AsyncMock(return_value=[])
            await _assert_no_duplicate_rule(ProcessFamily.sla, "proc-1", "thin_wall", None)

        _, kwargs = mock_db.dfmrule.find_many.call_args
        self.assertEqual(kwargs["where"], {
            "processFamily": ProcessFamily.sla, "processId": "proc-1", "check": "thin_wall", "materialId": None,
        })

    async def test_racing_parameter_insert_is_409_not_500(self):
        from app.api.routes.engine_pricing_rules import create_process_parameter, ProcessParameterCreate

        body = ProcessParameterCreate(processFamily=ProcessFamily.sla, key="recoat_s", value=2.0, description="Recoat time")
        with patch("app.api.routes.engine_pricing_rules.db") as mock_db, \
             patch("app.api.routes.engine_pricing_rules.resolve_process_family", AsyncMock(return_value=ProcessFamily.sla)), \
             patch("app.api.routes.engine_pricing_rules.write_audit", AsyncMock()):
            mock_db.tx = same_client_tx(mock_db)
            mock_db.processparameter.find_many = AsyncMock(return_value=[])  # passed the check...
            mock_db.processparameter.create = AsyncMock(side_effect=_unique_violation())  # ...then lost the race
            with self.assertRaises(HTTPException) as ctx:
                await create_process_parameter(body, current_user={"id": "u1", "role": "admin"})

        self.assertEqual(ctx.exception.status_code, 409)
        self.assertIn("already exists", ctx.exception.detail)

    async def test_racing_dfm_rule_insert_is_409_not_500(self):
        from app.api.routes.engine_pricing_rules import create_dfm_rule, DfmRuleCreate

        body = DfmRuleCreate(processFamily=ProcessFamily.sla, check="thin_wall", threshold=0.8,
                             severity="warning", action="warn")
        with patch("app.api.routes.engine_pricing_rules.db") as mock_db, \
             patch("app.api.routes.engine_pricing_rules.resolve_process_family", AsyncMock(return_value=ProcessFamily.sla)), \
             patch("app.api.routes.engine_pricing_rules.write_audit", AsyncMock()):
            mock_db.tx = same_client_tx(mock_db)
            mock_db.dfmrule.find_many = AsyncMock(return_value=[])
            mock_db.dfmrule.create = AsyncMock(side_effect=_unique_violation())
            with self.assertRaises(HTTPException) as ctx:
                await create_dfm_rule(body, current_user={"id": "u1", "role": "admin"})

        self.assertEqual(ctx.exception.status_code, 409)


class _Tx:
    """db.tx() stand-in: an async context manager yielding the mock client."""

    def __init__(self, client):
        self.client = client

    async def __aenter__(self):
        return self.client

    async def __aexit__(self, *exc):
        return False


def _order(**kw):
    base = dict(id="o-2", orderNumber="FW-2", status="quote_approved", totalAmount=618.94)
    base.update(kw)
    return SimpleNamespace(**base)


class TestManualPaymentReference(unittest.IsolatedAsyncioTestCase):
    def _mock_db(self, mock_db, existing=None, create_side_effect=None):
        mock_db.order.find_unique = AsyncMock(return_value=_order())
        mock_db.payment.find_first = AsyncMock(return_value=existing)
        tx = MagicMock()
        tx.payment.create = AsyncMock(return_value=SimpleNamespace(id="p-new"), side_effect=create_side_effect)
        tx.order.update = AsyncMock()
        tx.activitylog.create = AsyncMock()
        tx.notificationevent.find_unique = AsyncMock(return_value=None)
        tx.notificationevent.create = AsyncMock(return_value=SimpleNamespace(id="ev-1"))
        # The order lock and re-read inside the transaction (#549).
        tx.query_raw = AsyncMock(return_value=[])
        tx.order.find_unique = AsyncMock(return_value=_order())
        mock_db.tx = MagicMock(return_value=_Tx(tx))
        return tx

    async def test_reference_already_on_another_order_is_409_naming_it(self):
        from app.api.routes.customer import record_manual_payment, ManualPayment

        existing = SimpleNamespace(id="p-1", order=SimpleNamespace(orderNumber="FW-1"))
        with patch("app.api.routes.customer.db") as mock_db:
            tx = self._mock_db(mock_db, existing=existing)
            with self.assertRaises(HTTPException) as ctx:
                await record_manual_payment(
                    "o-2", ManualPayment(method="bank_transfer", reference=" UTR123456 ", amount=618.94),
                    current_user={"id": "s1", "email": "s@x.in"})

        self.assertEqual(ctx.exception.status_code, 409)
        self.assertIn("UTR123456", ctx.exception.detail)
        self.assertIn("FW-1", ctx.exception.detail)
        tx.payment.create.assert_not_awaited()
        # The check spans every manual method except cash, ignoring case: the
        # same UTR typed as "upi" or in lower case is the same money.
        _, kwargs = mock_db.payment.find_first.call_args
        self.assertEqual(kwargs["where"], {
            "AND": [{"gateway": {"startswith": "manual:"}}, {"gateway": {"not": "manual:cash"}}],
            "intentId": {"equals": "UTR123456", "mode": "insensitive"},
        })

    async def test_message_names_the_method_the_reference_is_recorded_under(self):
        from app.api.routes.customer import record_manual_payment, ManualPayment

        # Recorded as a bank transfer on FW-1, now typed as UPI on FW-2.
        existing = SimpleNamespace(id="p-1", gateway="manual:bank_transfer", order=SimpleNamespace(orderNumber="FW-1"))
        with patch("app.api.routes.customer.db") as mock_db:
            self._mock_db(mock_db, existing=existing)
            with self.assertRaises(HTTPException) as ctx:
                await record_manual_payment(
                    "o-2", ManualPayment(method="upi", reference="utr123456", amount=618.94),
                    current_user={"id": "s1", "email": "s@x.in"})

        self.assertIn("as a bank transfer payment on order FW-1", ctx.exception.detail)

    async def test_cash_is_never_refused_as_a_duplicate(self):
        from app.api.routes.customer import record_manual_payment, ManualPayment

        with patch("app.api.routes.customer.db") as mock_db:
            self._mock_db(mock_db)
            await record_manual_payment(
                "o-2", ManualPayment(method="cash", reference="cash", amount=618.94),
                current_user={"id": "s1", "email": "s@x.in"})
        mock_db.payment.find_first.assert_not_awaited()

    async def test_race_on_the_unique_index_is_409(self):
        from app.api.routes.customer import record_manual_payment, ManualPayment

        with patch("app.api.routes.customer.db") as mock_db:
            self._mock_db(mock_db, existing=None, create_side_effect=_unique_violation())
            with self.assertRaises(HTTPException) as ctx:
                await record_manual_payment(
                    "o-2", ManualPayment(method="upi", reference="UPI-778899", amount=618.94),
                    current_user={"id": "s1", "email": "s@x.in"})

        self.assertEqual(ctx.exception.status_code, 409)
        self.assertIn("another order", ctx.exception.detail)

    async def test_bank_reference_is_stored_as_typed(self):
        from app.api.routes.customer import record_manual_payment, ManualPayment

        with patch("app.api.routes.customer.db") as mock_db:
            tx = self._mock_db(mock_db)
            result = await record_manual_payment(
                "o-2", ManualPayment(method="bank_transfer", reference="UTR123456", amount=618.94),
                current_user={"id": "s1", "email": "s@x.in"})

        self.assertEqual(result["status"], "paid")
        data = tx.payment.create.call_args.kwargs["data"]
        self.assertEqual((data["gateway"], data["intentId"]), ("manual:bank_transfer", "UTR123456"))

    async def test_cash_reference_is_scoped_to_the_order(self):
        from app.api.routes.customer import record_manual_payment, ManualPayment

        with patch("app.api.routes.customer.db") as mock_db:
            tx = self._mock_db(mock_db)
            await record_manual_payment(
                "o-2", ManualPayment(method="cash", reference="cash", amount=618.94),
                current_user={"id": "s1", "email": "s@x.in"})

        data = tx.payment.create.call_args.kwargs["data"]
        self.assertEqual(data["intentId"], "cash:o-2:cash")
        # The order page shows the reference as typed (from the activity log).
        details = tx.activitylog.create.call_args.kwargs["data"]["details"]
        self.assertEqual(details.data["reference"] if hasattr(details, "data") else details["reference"], "cash")


if __name__ == "__main__":
    unittest.main()
