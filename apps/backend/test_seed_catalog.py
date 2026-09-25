"""
seed_catalog.py — unit tests for catalog validation, seeding, and backfill
========================================================================
Tests seed_catalog.py directly against mock Prisma db clients and catalog
definitions without requiring real database credentials.
"""

import math
import os
import unittest
from unittest.mock import AsyncMock, MagicMock, patch

from seed_catalog import (
    MACHINES,
    PLACEHOLDER_COST_PER_HOUR,
    PLACEHOLDER_RATE_PER_GRAM,
    validate_machine_rates,
)


class TestValidateMachineRates(unittest.TestCase):
    def test_default_machines_catalog_is_valid_and_differentiated(self):
        """The repository's default MACHINES definitions must pass validation."""
        rates = validate_machine_rates(MACHINES)
        self.assertEqual(len(rates), len(MACHINES))
        for m in MACHINES:
            model = m["model"]
            self.assertIn(model, rates)
            rate = rates[model]
            self.assertTrue(math.isfinite(rate))
            self.assertGreater(rate, 0.0)
            self.assertFalse(math.isclose(rate, PLACEHOLDER_COST_PER_HOUR, rel_tol=1e-5))

        # Must have differentiated rates across all machine classes
        unique_rates = set(rates.values())
        self.assertGreater(len(unique_rates), 1)

    def test_rejects_missing_rate(self):
        bad_catalog = [
            {"name": "M1", "model": "m1", "default_cost_per_hour": None},
        ]
        with self.assertRaises(ValueError) as ctx:
            validate_machine_rates(bad_catalog)
        self.assertIn("Missing costPerHour", str(ctx.exception))
        self.assertIn("M1", str(ctx.exception))

    def test_rejects_non_positive_rate(self):
        for bad_rate in [0.0, -10.0, -0.001]:
            bad_catalog = [
                {"name": "M1", "model": "m1", "default_cost_per_hour": bad_rate},
            ]
            with self.assertRaises(ValueError) as ctx:
                validate_machine_rates(bad_catalog)
            self.assertIn("Non-positive costPerHour", str(ctx.exception))
            self.assertIn("M1", str(ctx.exception))

    def test_rejects_non_finite_rate(self):
        for bad_rate in [float("inf"), float("-inf"), float("nan")]:
            bad_catalog = [
                {"name": "M1", "model": "m1", "default_cost_per_hour": bad_rate},
            ]
            with self.assertRaises(ValueError) as ctx:
                validate_machine_rates(bad_catalog)
            self.assertIn("Invalid non-finite costPerHour", str(ctx.exception))
            self.assertIn("M1", str(ctx.exception))

    def test_rejects_placeholder_rate(self):
        bad_catalog = [
            {"name": "Julia 250", "model": "julia_250", "default_cost_per_hour": PLACEHOLDER_COST_PER_HOUR},
            {"name": "Volterra 300", "model": "volterra_300_alf", "default_cost_per_hour": 220.0},
        ]
        with self.assertRaises(ValueError) as ctx:
            validate_machine_rates(bad_catalog)
        self.assertIn("placeholder rate", str(ctx.exception))
        self.assertIn("Julia 250", str(ctx.exception))

    def test_rejects_identical_rates_across_machines(self):
        flat_catalog = [
            {"name": "Machine 1", "model": "m1", "default_cost_per_hour": 150.0},
            {"name": "Machine 2", "model": "m2", "default_cost_per_hour": 150.0},
            {"name": "Machine 3", "model": "m3", "default_cost_per_hour": 150.0},
        ]
        with self.assertRaises(ValueError) as ctx:
            validate_machine_rates(flat_catalog)
        self.assertIn("identical", str(ctx.exception))

    def test_environment_variable_override_applies(self):
        test_catalog = [
            {"name": "Julia 250", "model": "julia_250", "default_cost_per_hour": 120.0},
            {"name": "Volterra 300 ALF", "model": "volterra_300_alf", "default_cost_per_hour": 220.0},
        ]
        with patch.dict(os.environ, {"MACHINE_RATE_JULIA_250": "185.5"}):
            rates = validate_machine_rates(test_catalog)
            self.assertEqual(rates["julia_250"], 185.5)
            self.assertEqual(rates["volterra_300_alf"], 220.0)

    def test_invalid_environment_variable_fails_with_actionable_error(self):
        test_catalog = [
            {"name": "Julia 250", "model": "julia_250", "default_cost_per_hour": 120.0},
        ]
        with patch.dict(os.environ, {"MACHINE_RATE_JULIA_250": "not-a-number"}):
            with self.assertRaises(ValueError) as ctx:
                validate_machine_rates(test_catalog)
            self.assertIn("Invalid rate for machine 'Julia 250'", str(ctx.exception))


def make_mock_db():
    db = MagicMock()
    db.connect = AsyncMock()
    db.disconnect = AsyncMock()
    db.process.find_first = AsyncMock(return_value=MagicMock(id="p-fdm-1"))
    db.machine.find_first = AsyncMock(return_value=None)
    db.machine.create = AsyncMock()
    db.machine.update = AsyncMock()
    db.material.find_unique = AsyncMock(return_value=MagicMock())
    db.enginesetting.find_many = AsyncMock(return_value=[])
    db.precisionoption.find_unique = AsyncMock(return_value=MagicMock())
    db.infilloption.find_unique = AsyncMock(return_value=MagicMock())
    db.process.count = AsyncMock(return_value=1)
    db.machine.count = AsyncMock(return_value=3)
    db.material.count = AsyncMock(return_value=13)
    db.precisionoption.count = AsyncMock(return_value=3)
    db.infilloption.count = AsyncMock(return_value=4)
    return db


class TestCatalogSeedingAndBackfill(unittest.IsolatedAsyncioTestCase):
    async def test_seed_inserts_new_machine_with_configured_rate(self):
        import seed_catalog

        db = make_mock_db()


        test_machines = [
            {
                "name": "Test Machine",
                "model": "test_machine",
                "build_volume": (200.0, 200.0, 200.0),
                "nozzle_size_mm": 0.4,
                "slicer_printer_id": "test_machine",
                "quality_dir_name": "base_fracktal_printer",
                "heated_chamber": False,
                "max_nozzle_temp_c": None,
                "default_cost_per_hour": 135.0,
            },
            {
                "name": "Test Big Machine",
                "model": "test_big_machine",
                "build_volume": (400.0, 400.0, 400.0),
                "nozzle_size_mm": 0.4,
                "slicer_printer_id": "test_big_machine",
                "quality_dir_name": "base_fracktal_printer",
                "heated_chamber": True,
                "max_nozzle_temp_c": 350.0,
                "default_cost_per_hour": 245.0,
            },
        ]

        with patch("seed_catalog.MACHINES", test_machines), \
             patch("seed_catalog.Prisma", return_value=db), \
             patch("argparse.ArgumentParser.parse_args", return_value=MagicMock(check_placeholders=False, backfill_placeholders=False)):
            await seed_catalog.main()

        # Check that machine.create was called with the configured rate 135.0
        create_calls = db.machine.create.call_args_list
        self.assertEqual(len(create_calls), 2)
        first_call_data = create_calls[0].kwargs["data"]
        self.assertEqual(first_call_data["name"], "Test Machine")
        self.assertEqual(first_call_data["costPerHour"], 135.0)

    async def test_seed_without_backfill_flag_preserves_existing_placeholder_rows(self):
        import seed_catalog

        db = make_mock_db()
        existing_machine = MagicMock()
        existing_machine.id = "m-exist-1"
        existing_machine.name = "Julia 250"
        existing_machine.costPerHour = PLACEHOLDER_COST_PER_HOUR  # 100.0
        db.machine.find_first = AsyncMock(return_value=existing_machine)

        with patch("seed_catalog.Prisma", return_value=db), \
             patch("argparse.ArgumentParser.parse_args", return_value=MagicMock(check_placeholders=False, backfill_placeholders=False)):
            await seed_catalog.main()

        # Neither create nor update should have been called for existing rows
        db.machine.create.assert_not_called()
        db.machine.update.assert_not_called()

    async def test_backfill_updates_placeholder_rows_to_configured_rates(self):
        import seed_catalog

        db = make_mock_db()
        existing_machine = MagicMock()
        existing_machine.id = "m-julia-1"
        existing_machine.name = "Julia 250"
        existing_machine.costPerHour = 100.0  # PLACEHOLDER_COST_PER_HOUR
        db.machine.find_first = AsyncMock(return_value=existing_machine)

        test_machines = [
            {
                "name": "Julia 250",
                "model": "julia_250",
                "build_volume": (250.0, 250.0, 300.0),
                "nozzle_size_mm": 0.4,
                "slicer_printer_id": "julia_250",
                "quality_dir_name": "base_fracktal_printer",
                "heated_chamber": False,
                "max_nozzle_temp_c": None,
                "default_cost_per_hour": 120.0,
            },
            {
                "name": "Volterra 300 ALF",
                "model": "volterra_300_alf",
                "build_volume": (300.0, 300.0, 400.0),
                "nozzle_size_mm": 0.4,
                "slicer_printer_id": "volterra_300_alf",
                "quality_dir_name": "base_fracktal_printer",
                "heated_chamber": True,
                "max_nozzle_temp_c": 450.0,
                "default_cost_per_hour": 220.0,
            },
        ]

        with patch("seed_catalog.MACHINES", test_machines), \
             patch("seed_catalog.Prisma", return_value=db), \
             patch("argparse.ArgumentParser.parse_args", return_value=MagicMock(check_placeholders=False, backfill_placeholders=True)):
            await seed_catalog.main()

        # Update should be called on the placeholder row with the new rate (120.0)
        db.machine.update.assert_any_call(
            where={"id": "m-julia-1"},
            data={"costPerHour": 120.0},
        )

    async def test_backfill_strictly_preserves_admin_configured_non_placeholder_rates(self):
        import seed_catalog

        db = make_mock_db()
        # Admin set Julia 250 to 500.0/hr
        admin_machine = MagicMock()
        admin_machine.id = "m-julia-admin"
        admin_machine.name = "Julia 250"
        admin_machine.costPerHour = 500.0  # NOT 100.0
        db.machine.find_first = AsyncMock(return_value=admin_machine)

        with patch("seed_catalog.Prisma", return_value=db), \
             patch("argparse.ArgumentParser.parse_args", return_value=MagicMock(check_placeholders=False, backfill_placeholders=True)):
            await seed_catalog.main()

        # Update should NEVER be called on admin machine with 500.0 rate
        db.machine.update.assert_not_called()

    async def test_repeated_backfill_is_idempotent(self):
        import seed_catalog

        db = make_mock_db()
        # Already backfilled machine sitting at 120.0
        backfilled_machine = MagicMock()
        backfilled_machine.id = "m-julia-done"
        backfilled_machine.name = "Julia 250"
        backfilled_machine.costPerHour = 120.0  # already differentiated
        db.machine.find_first = AsyncMock(return_value=backfilled_machine)

        with patch("seed_catalog.Prisma", return_value=db), \
             patch("argparse.ArgumentParser.parse_args", return_value=MagicMock(check_placeholders=False, backfill_placeholders=True)):
            await seed_catalog.main()

        # Idempotent: 0 updates performed on subsequent run
        db.machine.update.assert_not_called()



if __name__ == "__main__":
    unittest.main()
