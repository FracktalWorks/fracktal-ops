"""Courier rates staff set on the Pricing Engine page reach what customers pay.

Admins could change shipping_rate_per_kg / shipping_minimum /
shipping_weight_buffer, but only the per-part price preview read them:
checkout, quote totals and the order's delivery charge used the built-in
₹80/kg and ₹40 minimum. These tests pin the admin's rates to every path, and
a guard fails if new code computes delivery without them.
"""

import ast
import os
import pathlib
import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

os.environ.setdefault("JWT_SECRET_KEY", "local-test")

from app.services import shipping  # noqa: E402
from app.services.money import SHIPPING_MINIMUM  # noqa: E402

ADMIN_RATES = {"settings": {"shipping_minimum": 120.0, "shipping_rate_per_kg": 200.0, "shipping_weight_buffer": 1.5}}


def _config(cfg):
    return patch("app.services.config.get_config", AsyncMock(return_value=cfg))


class Rates(unittest.IsolatedAsyncioTestCase):
    async def test_admin_values_are_used(self):
        with _config(ADMIN_RATES):
            self.assertEqual(await shipping.shipping_rates(),
                             {"minimum": 120.0, "rate_per_kg": 200.0, "weight_buffer": 1.5})

    async def test_a_setting_with_no_row_uses_the_built_in_rate(self):
        with _config({"settings": {"shipping_minimum": 75.0}}):
            rates = await shipping.shipping_rates()
        self.assertEqual(rates["minimum"], 75.0)
        self.assertEqual(rates["rate_per_kg"], 80.0)
        self.assertEqual(rates["weight_buffer"], 1.2)


class WhatCustomersPay(unittest.IsolatedAsyncioTestCase):
    async def test_checkout_charges_the_admin_minimum(self):
        from app.api.routes import customer
        order = SimpleNamespace(items=[SimpleNamespace(quantity=1, quoteLine=SimpleNamespace(filamentGrams=10.0))])
        with _config(ADMIN_RATES):
            cost = await customer._resolve_checkout_shipping("courier", existing_order=order)
        self.assertEqual(cost, 120.0)
        self.assertNotEqual(cost, SHIPPING_MINIMUM)

    async def test_checkout_charges_the_admin_rate_per_kg(self):
        from app.api.routes import customer
        # 2 kg x 1.5 buffer x ₹200/kg = ₹600
        order = SimpleNamespace(items=[SimpleNamespace(quantity=2, quoteLine=SimpleNamespace(filamentGrams=1000.0))])
        with _config(ADMIN_RATES):
            self.assertEqual(await customer._resolve_checkout_shipping("courier", existing_order=order), 600.0)

    async def test_a_quote_with_no_order_shows_the_admin_courier_figure(self):
        from app.api.routes import quotes
        lines = [{"calculatedPrice": 500.0, "quantity": 1, "filamentGrams": 10.0}]
        with _config(ADMIN_RATES):
            tax, shipping_cost, if_delivered = await quotes._quote_charges(lines, 500.0)
        self.assertEqual(shipping_cost, 120.0)
        self.assertTrue(if_delivered)


class EveryDeliveryCalculationUsesTheAdminRates(unittest.TestCase):
    """New code that prices delivery must pass the admin's rates; without
    them money.py silently falls back to the built-in ₹80/kg and ₹40."""

    CHECKED = {"calculate_order_delivery_cost", "compute_shipping_price"}
    # money.py defines them; pricing_engine.py passes the same settings itself.
    EXEMPT = {"services/money.py", "services/pricing_engine.py"}

    def test_no_call_falls_back_to_the_built_in_rates(self):
        app_dir = pathlib.Path(__file__).parent / "app"
        offenders = []
        for path in sorted(app_dir.rglob("*.py")):
            rel = path.relative_to(app_dir).as_posix()
            if rel in self.EXEMPT:
                continue
            for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
                if not isinstance(node, ast.Call):
                    continue
                name = getattr(node.func, "id", getattr(node.func, "attr", None))
                if name in self.CHECKED and not any(k.arg is None or k.arg == "minimum" for k in node.keywords):
                    offenders.append(f"{rel}:{node.lineno} {name}")
                if name == "_quote_courier_cost" and len(node.args) + len(node.keywords) < 2:
                    offenders.append(f"{rel}:{node.lineno} {name}")
        self.assertEqual(offenders, [], "pass **await shipping_rates() (services/shipping.py)")


class SettingsPage(unittest.IsolatedAsyncioTestCase):
    def _db(self, rows):
        db = MagicMock()
        db.enginesetting.find_many = AsyncMock(return_value=rows)
        db.enginesetting.find_unique = AsyncMock(return_value=None)
        tx = MagicMock()
        tx.enginesetting.create = AsyncMock(side_effect=lambda data: SimpleNamespace(**data))
        tx.engineconfigaudit.create = AsyncMock()
        ctx = MagicMock()
        ctx.__aenter__ = AsyncMock(return_value=tx)
        ctx.__aexit__ = AsyncMock(return_value=False)
        db.tx = MagicMock(return_value=ctx)
        return db, tx

    async def test_shipping_settings_are_listed_even_with_no_row(self):
        from app.api.routes import engine_settings
        margin = {"id": "m", "key": "default_margin_percent", "value": 60.0, "unit": "%",
                  "minValue": 0.0, "maxValue": 500.0, "description": "Margin"}
        db, _ = self._db([SimpleNamespace(**margin, model_dump=lambda: margin)])
        with patch.object(engine_settings, "db", db):
            res = await engine_settings.list_settings()
        keys = [r["key"] for r in res["settings"]]
        self.assertEqual(keys, sorted(keys))
        for key in ("shipping_minimum", "shipping_rate_per_kg", "shipping_weight_buffer"):
            self.assertIn(key, keys)
        minimum = next(r for r in res["settings"] if r["key"] == "shipping_minimum")
        self.assertEqual(minimum["value"], SHIPPING_MINIMUM)

    async def test_the_first_change_creates_the_row_and_audits_it(self):
        from app.api.routes import engine_settings
        db, tx = self._db([])
        with patch.object(engine_settings, "db", db), patch.object(engine_settings.engine_config, "invalidate") as inv:
            res = await engine_settings.update_setting(
                "shipping_minimum", engine_settings.ValueUpdate(value=150.0), current_user={"id": "u1"})
        self.assertEqual(res["setting"].value, 150.0)
        audit = tx.engineconfigaudit.create.await_args.kwargs["data"]
        self.assertEqual(audit["action"], "create")
        self.assertEqual(audit["changes"].data[0]["newValue"], 150.0)
        inv.assert_called_once()

    async def test_out_of_range_and_unknown_keys_are_refused(self):
        from fastapi import HTTPException
        from app.api.routes import engine_settings
        db, tx = self._db([])
        with patch.object(engine_settings, "db", db):
            with self.assertRaises(HTTPException) as bad:
                await engine_settings.update_setting(
                    "shipping_minimum", engine_settings.ValueUpdate(value=-5.0), current_user={"id": "u1"})
            self.assertEqual(bad.exception.status_code, 422)
            with self.assertRaises(HTTPException) as unknown:
                await engine_settings.update_setting(
                    "not_a_setting", engine_settings.ValueUpdate(value=1.0), current_user={"id": "u1"})
            self.assertEqual(unknown.exception.status_code, 404)
        tx.enginesetting.create.assert_not_awaited()


if __name__ == "__main__":
    unittest.main()
