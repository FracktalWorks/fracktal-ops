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

    async def test_differentiated_costs_selects_cheapest_compatible_machine(self):
        # Synthetic named test rates
        SYNTHETIC_CHEAP = 110.0
        SYNTHETIC_MID = 210.0
        SYNTHETIC_EXPENSIVE = 310.0

        db = MagicMock()
        db.machine.find_many = AsyncMock(return_value=[
            make_machine("Machine Alpha", 250, 250, 300, cost=SYNTHETIC_CHEAP),
            make_machine("Machine Beta", 300, 300, 400, cost=SYNTHETIC_MID),
            make_machine("Machine Gamma", 700, 600, 400, cost=SYNTHETIC_EXPENSIVE),
        ])
        result = await select_machine(db, [50, 50, 50], "fdm", material_print_temp_c=190.0)
        self.assertIsNotNone(result)
        self.assertEqual(result["name"], "Machine Alpha")
        self.assertEqual(result["costPerHour"], SYNTHETIC_CHEAP)

    async def test_larger_part_selects_larger_machine_when_cheaper_cannot_fit(self):
        SYNTHETIC_CHEAP = 110.0
        SYNTHETIC_MID = 210.0
        SYNTHETIC_EXPENSIVE = 310.0

        db = MagicMock()
        db.machine.find_many = AsyncMock(return_value=[
            make_machine("Machine Alpha", 250, 250, 300, cost=SYNTHETIC_CHEAP),
            make_machine("Machine Beta", 300, 300, 400, cost=SYNTHETIC_MID),
            make_machine("Machine Gamma", 700, 600, 400, cost=SYNTHETIC_EXPENSIVE),
        ])
        # Part [280, 280, 280] cannot fit 250x250x300 (Alpha), but fits 300x300x400 (Beta)
        result = await select_machine(db, [280, 280, 280], "fdm", material_print_temp_c=190.0)
        self.assertIsNotNone(result)
        self.assertEqual(result["name"], "Machine Beta")
        self.assertEqual(result["costPerHour"], SYNTHETIC_MID)

    async def test_high_temp_material_selects_heated_machine_even_when_more_expensive(self):
        SYNTHETIC_CHEAP = 110.0
        SYNTHETIC_EXPENSIVE = 310.0

        db = MagicMock()
        db.machine.find_many = AsyncMock(return_value=[
            make_machine("Standard Printer", 250, 250, 300, cost=SYNTHETIC_CHEAP, max_temp=None),  # stock 250C ceiling
            make_machine("HighTemp Chamber", 300, 300, 400, cost=SYNTHETIC_EXPENSIVE, max_temp=450.0),
        ])
        # 260C requires HighTemp Chamber
        result = await select_machine(db, [50, 50, 50], "fdm", material_print_temp_c=260.0)
        self.assertIsNotNone(result)
        self.assertEqual(result["name"], "HighTemp Chamber")
        self.assertEqual(result["costPerHour"], SYNTHETIC_EXPENSIVE)

    async def test_cost_ordering_change_dynamically_changes_selection(self):
        RATE_OPTION_A = 125.0
        RATE_OPTION_B = 175.0

        # Scenario 1: Alpha cheaper than Beta
        db = MagicMock()
        db.machine.find_many = AsyncMock(return_value=[
            make_machine("Machine Alpha", 300, 300, 300, cost=RATE_OPTION_A),
            make_machine("Machine Beta", 300, 300, 300, cost=RATE_OPTION_B),
        ])
        res1 = await select_machine(db, [50, 50, 50], "fdm")
        self.assertEqual(res1["name"], "Machine Alpha")

        # Scenario 2: Inverted costs (Beta cheaper than Alpha)
        db.machine.find_many = AsyncMock(return_value=[
            make_machine("Machine Alpha", 300, 300, 300, cost=RATE_OPTION_B),
            make_machine("Machine Beta", 300, 300, 300, cost=RATE_OPTION_A),
        ])
        res2 = await select_machine(db, [50, 50, 50], "fdm")
        self.assertEqual(res2["name"], "Machine Beta")

    async def test_equal_cost_candidates_use_smallest_build_volume_tie_breaker(self):
        SHARED_RATE = 150.0

        db = MagicMock()
        # Machine Small: 250x250x300 = 18,750,000 mm3
        # Machine Big:   700x600x400 = 168,000,000 mm3
        db.machine.find_many = AsyncMock(return_value=[
            make_machine("Machine Big", 700, 600, 400, cost=SHARED_RATE),
            make_machine("Machine Small", 250, 250, 300, cost=SHARED_RATE),
        ])
        result = await select_machine(db, [50, 50, 50], "fdm")
        self.assertIsNotNone(result)
        self.assertEqual(result["name"], "Machine Small")

    async def test_unavailable_or_wrong_family_machines_are_ignored(self):
        db = MagicMock()
        db.machine.find_many = AsyncMock(return_value=[])
        await select_machine(db, [50, 50, 50], "sla", material_print_temp_c=None)
        db.machine.find_many.assert_awaited_once_with(where={"isAvailable": True, "family": "sla"})

    async def test_returned_result_contains_cost_per_hour_and_build_volume(self):
        TEST_RATE = 145.0
        db = MagicMock()
        db.machine.find_many = AsyncMock(return_value=[
            make_machine("Julia 250", 250, 250, 300, cost=TEST_RATE, machine_id="m-uuid-1"),
        ])
        result = await select_machine(db, [50, 50, 50], "fdm", material_print_temp_c=190.0)
        self.assertEqual(result["id"], "m-uuid-1")
        self.assertEqual(result["name"], "Julia 250")
        self.assertEqual(result["costPerHour"], TEST_RATE)
        self.assertEqual(result["buildVolumeMm"], [250, 250, 300])

    async def test_material_cost_per_hour_override_alters_selection(self):
        # Base: Alpha (120/hr) is cheaper than Beta (150/hr).
        # Material Override: For material "mat-cf", Beta has an override of 90/hr.
        # With material_id="mat-cf", Beta should win because its effective rate is 90 < 120.
        db = MagicMock()
        m_alpha = make_machine("Machine Alpha", 300, 300, 300, cost=120.0, machine_id="mach-alpha")
        m_beta = make_machine("Machine Beta", 300, 300, 300, cost=150.0, machine_id="mach-beta")
        db.machine.find_many = AsyncMock(return_value=[m_alpha, m_beta])

        override_mock = MagicMock()
        override_mock.machineId = "mach-beta"
        override_mock.materialId = "mat-cf"
        override_mock.costPerHourOverride = 90.0
        override_mock.isActive = True

        db.machinematerial = MagicMock()
        db.machinematerial.find_many = AsyncMock(return_value=[override_mock])

        result = await select_machine(db, [50, 50, 50], "fdm", material_id="mat-cf")
        self.assertIsNotNone(result)
        self.assertEqual(result["name"], "Machine Beta")
        self.assertEqual(result["costPerHour"], 90.0)

    async def test_rotation_changes_machine_selection(self):
        # A 50x50x500 rod fits both machines, but A is cheaper.
        # If rotated 45 degrees, the conservative AABB becomes ~50 x 389 x 389.
        # This rotated AABB no longer fits Machine A (250x250 footprint means at most one dimension can be > 250),
        # forcing selection of the wider, more expensive Machine B.
        db = MagicMock()
        db.machine.find_many = AsyncMock(return_value=[
            make_machine("Machine A", 250, 250, 600, cost=100.0),
            make_machine("Machine B", 400, 400, 400, cost=150.0),
        ])
        
        part = [50, 50, 500]
        
        # Unrotated: Machine A wins on cost
        res1 = await select_machine(db, part, "fdm")
        self.assertIsNotNone(res1)
        self.assertEqual(res1["name"], "Machine A")
        
        # Rotated 45 degrees around X:
        res2 = await select_machine(db, part, "fdm", rotation_x_deg=45.0)
        self.assertIsNotNone(res2)
        self.assertEqual(res2["name"], "Machine B")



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
