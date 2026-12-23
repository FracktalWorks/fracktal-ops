"""New-order alerts to the team inbox (order_alert_email).

Before this, nobody on the team was emailed when an order came in.
"""

import ast
import os
import pathlib
import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

os.environ.setdefault("JWT_SECRET_KEY", "local-test")

from app.services import team_alerts  # noqa: E402

ORDER = SimpleNamespace(
    id="o1", orderNumber="FW-1A0", billingName="Asha Rao", contactEmail="asha@acme.in",
    contactPhone="9800000000", deliveryMethod="standard", paymentMethod="bank_transfer",
    totalAmount=1314.4, customer=SimpleNamespace(company="Acme", email="asha@acme.in", phone=None, name="Asha"),
    items=[object(), object()],
)


def _patches(setting, order=ORDER, send=None):
    db = MagicMock()
    db.order.find_unique = AsyncMock(return_value=order)
    send = send or AsyncMock(return_value=True)
    return (
        patch.object(team_alerts, "db", db),
        patch("app.api.routes.app_settings.get_app_setting", AsyncMock(return_value=setting)),
        patch("app.services.email.send_email_async", send),
        patch("app.services.email_identity.support_identity",
              AsyncMock(return_value=("noreply@fracktal.in", "Fracktal Works", "sales@fracktal.in"))),
    ), send


class AlertTeam(unittest.IsolatedAsyncioTestCase):
    async def _run(self, setting, event="placed", **kw):
        ps, send = _patches(setting, **kw)
        with ps[0], ps[1], ps[2], ps[3]:
            sent = await team_alerts.alert_team("o1", event)
        return sent, send

    async def test_each_inbox_gets_the_order_and_who_to_call(self):
        sent, send = await self._run("sales@fracktal.in, factory@fracktal.in")
        self.assertTrue(sent)
        self.assertEqual([c.kwargs["to"] for c in send.await_args_list], ["sales@fracktal.in", "factory@fracktal.in"])
        mail = send.await_args.kwargs
        self.assertEqual(mail["subject"], "New order: FW-1A0 (Asha Rao)")
        for text in ("FW-1A0", "Asha Rao (Acme)", "asha@acme.in", "9800000000", "Parts: 2",
                     "Rs.1314.40", "/dashboard/orders/o1"):
            self.assertIn(text, mail["body"])
        self.assertEqual(mail["reply_to"], "asha@acme.in")  # a reply reaches the customer

    async def test_a_review_submission_has_no_price_yet_and_says_what_to_do(self):
        _, send = await self._run("sales@fracktal.in", event="review")
        body = send.await_args.kwargs["body"]
        self.assertIn("Total: to be quoted", body)
        self.assertIn("Build and send the quote", body)
        self.assertTrue(send.await_args.kwargs["subject"].startswith("New order for review"))

    async def test_an_accepted_quote_says_to_follow_up_for_payment(self):
        _, send = await self._run("sales@fracktal.in", event="accepted")
        self.assertTrue(send.await_args.kwargs["subject"].startswith("Quote accepted"))
        self.assertIn("Follow up for payment", send.await_args.kwargs["body"])

    async def test_staff_accepting_for_the_customer_says_so(self):
        ps, send = _patches("sales@fracktal.in")
        with ps[0], ps[1], ps[2], ps[3]:
            await team_alerts.alert_team("o1", "accepted", by_staff=True)
        self.assertIn("A staff member accepted the quote for the customer.", send.await_args.kwargs["body"])

    async def test_payment_method_reads_as_what_to_do(self):
        order = SimpleNamespace(**{**vars(ORDER), "paymentMethod": "pay_later"})
        _, send = await self._run("sales@fracktal.in", order=order)
        self.assertIn("Payment: not paid yet (record it on the order page when it arrives)",
                      send.await_args.kwargs["body"])

    async def test_no_inbox_set_sends_nothing(self):
        for setting in ("", "   ", "not-an-address"):
            with self.subTest(setting=setting):
                sent, send = await self._run(setting)
                self.assertFalse(sent)
                send.assert_not_awaited()

    async def test_a_mail_failure_never_raises(self):
        sent, _ = await self._run("sales@fracktal.in", send=AsyncMock(side_effect=RuntimeError("smtp down")))
        self.assertFalse(sent)


class EveryNewOrderAlertsTheTeam(unittest.TestCase):
    """Checkout and every quote-accept path call alert_team."""

    EXPECTED = {
        "api/routes/customer.py": {"place_order", "approve_order_quote"},
        "api/routes/quotes.py": {"update_quote_group_status", "update_quote_status"},
    }

    def test_each_entry_point_calls_alert_team(self):
        app_dir = pathlib.Path(__file__).parent / "app"
        for rel, names in self.EXPECTED.items():
            tree = ast.parse((app_dir / rel).read_text(encoding="utf-8"))
            calling = {
                fn.name for fn in ast.walk(tree)
                if isinstance(fn, ast.AsyncFunctionDef)
                and any(isinstance(n, ast.Call) and getattr(n.func, "id", None) == "alert_team" for n in ast.walk(fn))
            }
            with self.subTest(file=rel):
                self.assertEqual(names - calling, set())



class TeamInboxSetting(unittest.IsolatedAsyncioTestCase):
    """The Settings page can set the inbox before the first order exists."""

    def _db(self):
        db = MagicMock()
        db.appsetting.find_unique = AsyncMock(return_value=None)
        tx = MagicMock()
        tx.appsetting.create = AsyncMock(side_effect=lambda data: SimpleNamespace(**data))
        tx.engineconfigaudit.create = AsyncMock()
        ctx = MagicMock()
        ctx.__aenter__ = AsyncMock(return_value=tx)
        ctx.__aexit__ = AsyncMock(return_value=False)
        db.tx = MagicMock(return_value=ctx)
        return db, tx

    async def _save(self, key, value):
        from app.api.routes import app_settings
        db, tx = self._db()
        with patch.object(app_settings, "db", db):
            res = await app_settings.update_app_setting(
                key, app_settings.AppSettingValueUpdate(value=value), current_user={"id": "admin-1"})
        return res, tx

    async def test_the_first_save_creates_the_setting_and_audits_it(self):
        res, tx = await self._save("order_alert_email", "sales@fracktal.in, factory@fracktal.in")
        self.assertEqual(res["setting"].value, "sales@fracktal.in, factory@fracktal.in")
        audit = tx.engineconfigaudit.create.await_args.kwargs["data"]
        self.assertEqual((audit["action"], audit["changes"].data[0]["key"]), ("create", "order_alert_email"))

    async def test_a_bad_address_is_refused_and_nothing_is_saved(self):
        from fastapi import HTTPException
        for value in ("sales", "sales@fracktal.in, not an address", "@fracktal.in"):
            with self.subTest(value=value):
                with self.assertRaises(HTTPException) as e:
                    await self._save("order_alert_email", value)
                self.assertEqual(e.exception.status_code, 422)

    async def test_blank_turns_the_alert_off_and_unknown_keys_are_still_refused(self):
        from fastapi import HTTPException
        res, _ = await self._save("order_alert_email", "")
        self.assertEqual(res["setting"].value, "")
        with self.assertRaises(HTTPException) as e:
            await self._save("not_a_setting", "x")
        self.assertEqual(e.exception.status_code, 404)


if __name__ == "__main__":
    unittest.main()
