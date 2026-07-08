"""
Pricing Engine — Unit Tests
=============================
Tests for app/services/pricing_engine.py's calculate_price().

This is the one piece of the backend that's a pure function (no DB, no
network), so it's the highest-value place to have real tests — it's also
exactly the code where a real bug was found and fixed: per-material pricing
overrides (marginPercent, pricePerArea, startupCostBase, printerCostPerHour)
were being silently ignored because the Prisma Material model didn't have
those columns. These tests pin down the expected behavior so a regression
like that would show up as a failing test, not a silent no-op.
"""

import unittest

from app.services.pricing_engine import (
    calculate_price,
    DEFAULT_MARGIN_PERCENT,
    MINIMUM_UNIT_PRICE,
    PRECISION_FACTORS,
)


def make_payload(**overrides):
    """A baseline payload with reasonable geometry/slicer/config values."""
    payload = {
        "geometry": {"surfaceAreaMm2": 5000.0},
        "slicer": {
            "filamentGrams": 50.0,
            "printTimeSeconds": 7200.0,  # 2 hours
            "supportVolumeMm3": 1000.0,
        },
        "config": {"precisionId": "standard", "quantity": 1},
    }
    payload.update(overrides)
    return payload


class TestDefaults(unittest.TestCase):
    """When no resolvedMaterial is supplied, global defaults should apply."""

    def test_uses_default_margin_when_no_material(self):
        result = calculate_price(make_payload())
        self.assertEqual(result["marginPercent"], DEFAULT_MARGIN_PERCENT)

    def test_returns_all_expected_keys(self):
        result = calculate_price(make_payload())
        for key in (
            "total_price", "unit_price", "shipping_price", "break_down",
            "margin_price", "marginPercent", "calculatedPrice", "minimumApplied",
        ):
            self.assertIn(key, result)
        for key in ("material_cost", "machineTime_price", "support_cost", "labor_cost"):
            self.assertIn(key, result["break_down"])


class TestMaterialOverrides(unittest.TestCase):
    """
    The actual bug this pins down: per-material pricing overrides must be
    used when present on resolvedMaterial, not silently ignored.
    """

    def test_margin_percent_override_changes_price(self):
        low_margin = calculate_price(make_payload(resolvedMaterial={"marginPercent": 5.0}))
        high_margin = calculate_price(make_payload(resolvedMaterial={"marginPercent": 80.0}))
        self.assertLess(low_margin["calculatedPrice"], high_margin["calculatedPrice"])
        self.assertEqual(low_margin["marginPercent"], 5.0)
        self.assertEqual(high_margin["marginPercent"], 80.0)

    def test_price_per_area_override_changes_labor_cost(self):
        cheap = calculate_price(make_payload(resolvedMaterial={"pricePerArea": 0.001}))
        expensive = calculate_price(make_payload(resolvedMaterial={"pricePerArea": 1.0}))
        self.assertLess(
            cheap["break_down"]["labor_cost"],
            expensive["break_down"]["labor_cost"],
        )

    def test_printer_cost_per_hour_override_changes_machine_cost(self):
        cheap = calculate_price(make_payload(resolvedMaterial={"printerCostPerHour": 10.0}))
        expensive = calculate_price(make_payload(resolvedMaterial={"printerCostPerHour": 1000.0}))
        self.assertLess(
            cheap["break_down"]["machineTime_price"],
            expensive["break_down"]["machineTime_price"],
        )

    def test_rate_per_gram_override_changes_material_cost(self):
        cheap = calculate_price(make_payload(resolvedMaterial={"ratePerGram": 0.5}))
        expensive = calculate_price(make_payload(resolvedMaterial={"ratePerGram": 50.0}))
        self.assertLess(
            cheap["break_down"]["material_cost"],
            expensive["break_down"]["material_cost"],
        )

    def test_missing_override_fields_fall_back_to_defaults(self):
        """A material dict with only some fields set shouldn't crash or zero out the rest."""
        result = calculate_price(make_payload(resolvedMaterial={"marginPercent": 10.0}))
        self.assertEqual(result["marginPercent"], 10.0)
        self.assertGreater(result["break_down"]["machineTime_price"], 0)


class TestPrecisionMultiplier(unittest.TestCase):
    def test_high_precision_costs_more_than_draft(self):
        draft = calculate_price(make_payload(config={"precisionId": "draft", "quantity": 1}))
        high = calculate_price(make_payload(config={"precisionId": "high", "quantity": 1}))
        self.assertLess(draft["break_down"]["machineTime_price"], high["break_down"]["machineTime_price"])

    def test_unknown_precision_id_defaults_to_multiplier_one(self):
        result = calculate_price(make_payload(config={"precisionId": "nonexistent", "quantity": 1}))
        standard = calculate_price(make_payload(config={"precisionId": "standard", "quantity": 1}))
        self.assertEqual(result["break_down"]["machineTime_price"], standard["break_down"]["machineTime_price"])
        self.assertEqual(PRECISION_FACTORS["standard"], 1.0)


class TestMinimumPriceFloor(unittest.TestCase):
    def test_tiny_job_gets_floored_to_minimum(self):
        tiny_payload = make_payload(
            geometry={"surfaceAreaMm2": 1.0},
            slicer={"filamentGrams": 0.1, "printTimeSeconds": 10.0, "supportVolumeMm3": 0.0},
        )
        result = calculate_price(tiny_payload)
        self.assertTrue(result["minimumApplied"])
        self.assertEqual(result["unit_price"], MINIMUM_UNIT_PRICE)

    def test_large_job_is_not_floored(self):
        big_payload = make_payload(
            slicer={"filamentGrams": 5000.0, "printTimeSeconds": 360000.0, "supportVolumeMm3": 50000.0},
        )
        result = calculate_price(big_payload)
        self.assertFalse(result["minimumApplied"])
        self.assertGreater(result["unit_price"], MINIMUM_UNIT_PRICE)


class TestQuantityScaling(unittest.TestCase):
    def test_total_price_increases_with_quantity(self):
        one = calculate_price(make_payload(config={"precisionId": "standard", "quantity": 1}))
        five = calculate_price(make_payload(config={"precisionId": "standard", "quantity": 5}))
        self.assertGreater(five["total_price"], one["total_price"])

    def test_unit_price_benefits_from_startup_cost_amortization(self):
        """The per-job startup cost is divided by quantity, so higher quantity
        should mean a lower (or equal) per-unit price, not a constant one."""
        one = calculate_price(make_payload(config={"precisionId": "standard", "quantity": 1}))
        five = calculate_price(make_payload(config={"precisionId": "standard", "quantity": 5}))
        self.assertLessEqual(five["unit_price"], one["unit_price"])

    def test_quantity_below_one_is_clamped(self):
        result = calculate_price(make_payload(config={"precisionId": "standard", "quantity": 0}))
        one = calculate_price(make_payload(config={"precisionId": "standard", "quantity": 1}))
        self.assertEqual(result["unit_price"], one["unit_price"])


class TestShipping(unittest.TestCase):
    def test_shipping_has_a_minimum(self):
        result = calculate_price(make_payload(slicer={"filamentGrams": 0.01, "printTimeSeconds": 10.0, "supportVolumeMm3": 0.0}))
        self.assertGreaterEqual(result["shipping_price"], 40.0)

    def test_heavier_job_ships_for_more(self):
        light = calculate_price(make_payload(slicer={"filamentGrams": 10.0, "printTimeSeconds": 600.0, "supportVolumeMm3": 0.0}))
        heavy = calculate_price(make_payload(slicer={"filamentGrams": 5000.0, "printTimeSeconds": 600.0, "supportVolumeMm3": 0.0}))
        self.assertLess(light["shipping_price"], heavy["shipping_price"])


if __name__ == "__main__":
    unittest.main()
