"""
Auto machine selection — unit tests
====================================
Tests app/services/machine_selection.py directly against a mocked db
client — no real Postgres connection, matching this repo's established
mock-db test pattern (see test_slicer_cache.py).
"""

import unittest
from unittest.mock import AsyncMock, MagicMock

from app.services.machine_selection import select_machine, explain_no_fit, _fits_any_orientation, _is_temp_compatible


def make_machine(name, bx, by, bz, cost, max_temp=None, machine_id=None):
    m = MagicMock()
    m.id = machine_id or name
    m.name = name
    m.buildVolumeX, m.buildVolumeY, m.buildVolumeZ = bx, by, bz
    m.costPerHour = cost
    m.maxNozzleTempC = max_temp
    return m


class TestFitsAnyOrientation(unittest.TestCase):
    def test_fits_without_rotation(self):
        self.assertTrue(_fits_any_orientation([100, 100, 100], [250, 250, 300]))

    def test_fits_only_when_rotated(self):
        # Part is 280x100x100 — doesn't fit a 250x250x300 bed as-is, but
        # does once its long axis is mapped onto the bed's 300mm axis.
        self.assertTrue(_fits_any_orientation([280, 100, 100], [250, 250, 300]))

    def test_does_not_fit_any_orientation(self):
        self.assertFalse(_fits_any_orientation([800, 800, 800], [250, 250, 300]))

    def test_malformed_dims_returns_false(self):
        self.assertFalse(_fits_any_orientation([100, 100], [250, 250, 300]))


class TestTempCompatible(unittest.TestCase):
    def test_unknown_material_temp_always_compatible(self):
        self.assertTrue(_is_temp_compatible(None, None))
        self.assertTrue(_is_temp_compatible(None, 450.0))

    def test_within_assumed_stock_ceiling_when_machine_has_no_explicit_ceiling(self):
        self.assertTrue(_is_temp_compatible(190.0, None))  # PLA on a Julia-250-shaped machine

    def test_above_assumed_stock_ceiling_needs_an_explicit_machine_ceiling(self):
        self.assertFalse(_is_temp_compatible(260.0, None))  # CF-Nylon needs a real heated-chamber machine

    def test_explicit_machine_ceiling_honored(self):
        self.assertTrue(_is_temp_compatible(260.0, 450.0))
        self.assertFalse(_is_temp_compatible(500.0, 450.0))


class TestSelectMachine(unittest.IsolatedAsyncioTestCase):
    async def test_small_part_picks_cheapest_fitting_machine(self):
        db = MagicMock()
        db.machine.find_many = AsyncMock(return_value=[
            make_machine("Julia 250", 250, 250, 300, cost=100.0),
            make_machine("Twin Dragon 600", 700, 600, 400, cost=250.0),
        ])
        result = await select_machine(db, [50, 50, 50], "fdm", material_print_temp_c=190.0)
        self.assertEqual(result["name"], "Julia 250")

    async def test_oversized_part_falls_through_to_the_only_machine_that_fits(self):
        db = MagicMock()
        db.machine.find_many = AsyncMock(return_value=[
            make_machine("Julia 250", 250, 250, 300, cost=100.0),
            make_machine("Twin Dragon 600", 700, 600, 400, cost=250.0),
        ])
        result = await select_machine(db, [500, 500, 350], "fdm", material_print_temp_c=190.0)
        self.assertEqual(result["name"], "Twin Dragon 600")

    async def test_high_temp_material_requires_heated_chamber_machine(self):
        db = MagicMock()
        db.machine.find_many = AsyncMock(return_value=[
            make_machine("Julia 250", 250, 250, 300, cost=100.0),  # cheaper but no heated chamber
            make_machine("Volterra 300 ALF", 300, 300, 400, cost=180.0, max_temp=450.0),
        ])
        result = await select_machine(db, [50, 50, 50], "fdm", material_print_temp_c=260.0)
        self.assertEqual(result["name"], "Volterra 300 ALF")

    async def test_nothing_fits_returns_none_not_a_silent_fallback(self):
        db = MagicMock()
        db.machine.find_many = AsyncMock(return_value=[
            make_machine("Julia 250", 250, 250, 300, cost=100.0),
        ])
        result = await select_machine(db, [900, 900, 900], "fdm", material_print_temp_c=190.0)
        self.assertIsNone(result)

    async def test_selected_machine_includes_build_volume_for_display(self):
        db = MagicMock()
        db.machine.find_many = AsyncMock(return_value=[
            make_machine("Julia 250", 250, 250, 300, cost=100.0),
        ])
        result = await select_machine(db, [50, 50, 50], "fdm", material_print_temp_c=190.0)
        self.assertEqual(result["buildVolumeMm"], [250, 250, 300])

    async def test_only_available_machines_of_the_matching_family_are_queried(self):
        db = MagicMock()
        db.machine.find_many = AsyncMock(return_value=[])
        await select_machine(db, [50, 50, 50], "sla", material_print_temp_c=None)
        db.machine.find_many.assert_awaited_once_with(where={"isAvailable": True, "family": "sla"})


class TestExplainNoFit(unittest.IsolatedAsyncioTestCase):
    async def test_oversized_part_names_the_largest_available_machine(self):
        db = MagicMock()
        db.machine.find_many = AsyncMock(return_value=[
            make_machine("Julia 250", 250, 250, 300, cost=100.0),
            make_machine("Twin Dragon 600", 700, 600, 400, cost=250.0),
        ])
        reason = await explain_no_fit(db, [900, 900, 900], "fdm", material_print_temp_c=190.0)
        self.assertIn("Twin Dragon 600", reason)
        self.assertIn("doesn't fit", reason)

    async def test_high_temp_material_names_the_temperature_reason(self):
        db = MagicMock()
        db.machine.find_many = AsyncMock(return_value=[
            make_machine("Julia 250", 250, 250, 300, cost=100.0),
        ])
        reason = await explain_no_fit(db, [50, 50, 50], "fdm", material_print_temp_c=999.0)
        self.assertIn("999", reason)

    async def test_no_machines_at_all_names_the_family(self):
        db = MagicMock()
        db.machine.find_many = AsyncMock(return_value=[])
        reason = await explain_no_fit(db, [50, 50, 50], "fdm", material_print_temp_c=190.0)
        self.assertIn("No FDM machines", reason)


if __name__ == "__main__":
    unittest.main()
