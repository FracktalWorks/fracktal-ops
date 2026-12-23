"""Which hourly machine rate a quote pays (2026-12-17).

Three places set it: the machine's cost per hour (Machines page), the
material's own "Machine cost (₹/hr)" (Materials page, any machine), and a
Material × machine rate for one pair. The most specific must win. Until now
the material's own rate came first, so a Material × machine rate set for the
same material was silently ignored, and printer choice ranked machines by a
rate the quote would not pay.
"""
import os
import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

os.environ.setdefault("JWT_SECRET_KEY", "ci-test-secret-not-for-production-use")

from app.services.machine_selection import material_rate_on_machine, select_machine  # noqa: E402
from app.services.pricing_engine import calculate_price  # noqa: E402
from test_pricing_slice_cache import PricingApp  # noqa: E402


def _machine_hours_price(material=None, machine=None):
    payload = {
        "geometry": {"surfaceAreaMm2": 5000.0},
        "slicer": {"filamentGrams": 50.0, "printTimeSeconds": 3600.0, "supportVolumeMm3": 0.0},
        "config": {"precisionId": "standard", "quantity": 1},
        "resolvedMaterial": material or {},
        "resolvedMachine": machine or {},
    }
    return calculate_price(payload)["break_down"]["machineTime_price"]


def _pair(machine_id, material_id, rate, active=True):
    return SimpleNamespace(machineId=machine_id, materialId=material_id, costPerHourOverride=rate, isActive=active)


class EngineOrder(unittest.TestCase):
    """One hour of printing, so the machine-time price is the rate."""

    def test_a_material_x_machine_rate_beats_the_materials_own_rate(self):
        price = _machine_hours_price(
            material={"machineCostPerHour": 200.0},
            machine={"costPerHour": 150.0, "materialRateOverride": True},
        )
        self.assertEqual(price, 150.0)

    def test_the_materials_own_rate_beats_the_machines(self):
        self.assertEqual(_machine_hours_price(material={"machineCostPerHour": 200.0}, machine={"costPerHour": 100.0}), 200.0)

    def test_the_machines_rate_when_nothing_more_specific_is_set(self):
        self.assertEqual(_machine_hours_price(machine={"costPerHour": 100.0}), 100.0)


class PairLookup(unittest.TestCase):
    def test_finds_the_active_rate_for_the_pair(self):
        rows = [_pair("m1", "pla", 90.0), _pair("m1", "nylon", 180.0), _pair("m2", "nylon", 120.0)]
        self.assertEqual(material_rate_on_machine(rows, "m1", "nylon"), 180.0)

    def test_ignores_inactive_and_empty_rows(self):
        rows = [_pair("m1", "nylon", 180.0, active=False), _pair("m2", "nylon", None)]
        self.assertIsNone(material_rate_on_machine(rows, "m1", "nylon"))
        self.assertIsNone(material_rate_on_machine(rows, "m2", "nylon"))
        self.assertIsNone(material_rate_on_machine(rows, None, "nylon"))


class PrinterChoice(unittest.IsolatedAsyncioTestCase):
    async def test_ranks_by_the_rate_the_quote_will_pay(self):
        # Nylon costs ₹200/hr on any machine, except ₹80/hr on the Volterra.
        # The Julia's own ₹50 is never paid for nylon, so the Volterra is
        # the cheaper print.
        julia = MagicMock(id="julia", costPerHour=50.0, buildVolumeX=250, buildVolumeY=250, buildVolumeZ=300,
                          maxNozzleTempC=300.0, slicerPrinterId="julia_250")
        volterra = MagicMock(id="volterra", costPerHour=100.0, buildVolumeX=300, buildVolumeY=300, buildVolumeZ=400,
                             maxNozzleTempC=450.0, slicerPrinterId="volterra_300_alf")
        db = MagicMock()
        db.machine.find_many = AsyncMock(return_value=[julia, volterra])
        chosen = await select_machine(
            db, bounding_box=[50, 50, 50], process_family="fdm", material_id="nylon",
            machine_materials=[_pair("volterra", "nylon", 80.0)], material_cost_per_hour=200.0,
        )
        self.assertEqual(chosen["id"], "volterra")
        self.assertEqual(chosen["costPerHour"], 80.0)

    async def test_without_a_material_rate_the_cheapest_machine_still_wins(self):
        julia = MagicMock(id="julia", costPerHour=50.0, buildVolumeX=250, buildVolumeY=250, buildVolumeZ=300,
                          maxNozzleTempC=300.0, slicerPrinterId="julia_250")
        volterra = MagicMock(id="volterra", costPerHour=100.0, buildVolumeX=300, buildVolumeY=300, buildVolumeZ=400,
                             maxNozzleTempC=450.0, slicerPrinterId="volterra_300_alf")
        db = MagicMock()
        db.machine.find_many = AsyncMock(return_value=[julia, volterra])
        chosen = await select_machine(
            db, bounding_box=[50, 50, 50], process_family="fdm", material_id="nylon",
            machine_materials=[_pair("volterra", "nylon", 80.0)],
        )
        self.assertEqual(chosen["id"], "julia")


class QuoteThroughTheApi(PricingApp):
    """The real /pricing/calculate: PLA's own rate ₹200/hr, and a Material ×
    machine rate of ₹150/hr for PLA on the Julia 250. The slice is 0.5 h."""
    material_rate = 200.0
    pair_rates = [_pair("m-julia", "mat-pla", 150.0)]

    async def test_the_quote_charges_the_material_x_machine_rate(self):
        res = await self._calculate()
        self.assertEqual(res.status_code, 200, res.text)
        body = res.json()
        self.assertEqual(body["break_down"]["machineTime_price"], 75.0)


class QuoteWithOnlyTheMaterialsRate(PricingApp):
    material_rate = 200.0
    pair_rates = []

    async def test_the_quote_charges_the_materials_own_rate(self):
        res = await self._calculate()
        self.assertEqual(res.status_code, 200, res.text)
        self.assertEqual(res.json()["break_down"]["machineTime_price"], 100.0)


class StaffBacktest(unittest.IsolatedAsyncioTestCase):
    """Staff "what would this order cost today" uses the same rate as a new
    quote; it never looked at Material × machine rates before."""

    async def test_the_backtest_charges_the_material_x_machine_rate(self):
        from unittest.mock import patch
        from httpx import ASGITransport, AsyncClient
        from main import app
        from app.api.routes.auth import get_current_user

        material = SimpleNamespace(id="pla", name="PLA", pricePerGram=8.0, density=1.24, marginPercent=None,
                                   pricePerArea=None, startupCostBase=None, machineCostPerHour=200.0)
        machine = SimpleNamespace(id="julia", name="Julia 250", costPerHour=100.0)
        process = SimpleNamespace(id="fdm", name="FDM", model_dump=lambda: {"id": "fdm", "name": "FDM"})
        qli = SimpleNamespace(folderPath="part.stl", process=process, material=material, machine=machine,
                              printTimeSeconds=3600.0, filamentGrams=0.0, layers=0, supportVolumeMm3=0.0,
                              infillVolumeMm3=0.0, shellVolumeMm3=0.0)
        item = SimpleNamespace(totalPrice=1.0, folderPath="part.stl", quantity=1, precisionLabel="standard",
                               processName="FDM", materialName="PLA", order=SimpleNamespace(quoteLineItems=[qli]))
        db = MagicMock()
        db.orderitem.find_unique = AsyncMock(return_value=item)
        db.uploadedfile.find_first = AsyncMock(return_value=None)
        app.dependency_overrides[get_current_user] = lambda: {"id": "s1", "role": "internal"}
        self.addCleanup(app.dependency_overrides.pop, get_current_user, None)
        with patch("app.api.routes.engine_ops.db", db), \
             patch("app.services.reference_cache.get_active_machine_materials",
                   AsyncMock(return_value=[_pair("julia", "pla", 150.0)])), \
             patch("app.services.config.get_config", AsyncMock(return_value={"settings": {}})):
            async with AsyncClient(transport=ASGITransport(app=app), base_url="http://t") as c:
                res = await c.post("/api/internal/engine/backtest", json={"orderItemId": "oi1"})
        self.assertEqual(res.status_code, 200, res.text)
        self.assertEqual(res.json()["breakdown"]["machineTime_price"], 150.0)


if __name__ == "__main__":
    unittest.main()
