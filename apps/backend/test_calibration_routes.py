"""
FC-7 calibration routes (app/api/routes/calibration.py): the service-to-service
auth on the estimator-facing endpoints, the OLS fit, and its cache. The fit and
sample-store tests used to live in apps/estimator (test_calibration.py,
test_cache_and_volume.py) before persistence moved to the backend; these are
their backend equivalents. Pure/mocked: no DB, no network.
"""

import os
import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

os.environ.setdefault("JWT_SECRET_KEY", "ci-test-secret-not-for-production-use")

import httpx  # noqa: E402

from app.api.routes import calibration  # noqa: E402
from main import app  # noqa: E402

KEY = "test-internal-key"


def _sample(model_t, actual_t, model_g=10.0, actual_g=10.0, h=20.0, v=1000.0):
    return SimpleNamespace(
        modelTimeSeconds=model_t, actualTimeSeconds=actual_t,
        modelMassGrams=model_g, actualMassGrams=actual_g, heightMm=h, volumeMm3=v,
    )


def _sample_body(**over):
    body = {
        "machine_key": "julia_250", "material_key": "pla",
        "model_time_s": 100.0, "actual_time_s": 110.0,
        "model_mass_g": 10.0, "actual_mass_g": 10.5,
        "height_mm": 20.0, "volume_mm3": 1000.0,
        "geometry_hash": "sha256:abc", "settings_hash": "sha256:def",
    }
    body.update(over)
    return body


class _Base(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        calibration._calibration_cache.clear()
        calibration._calibration_cache_expiry.clear()
        self.transport = httpx.ASGITransport(app=app)

    async def post(self, path, json, headers=None):
        async with httpx.AsyncClient(transport=self.transport, base_url="http://t") as c:
            return await c.post(path, json=json, headers=headers or {})


class TestInternalKey(_Base):
    """The estimator-facing endpoints feed prices (the fit is applied to Tier 1
    quotes), so they must never be writable by anyone else."""

    async def test_missing_wrong_and_unconfigured_key_are_refused(self):
        with patch.object(calibration, "db") as db:
            db.calibrationsample.upsert = AsyncMock()
            with patch.dict(os.environ, {"ESTIMATOR_INTERNAL_KEY": KEY}):
                self.assertEqual((await self.post("/api/internal/calibration/samples", _sample_body())).status_code, 401)
                r = await self.post("/api/internal/calibration/samples", _sample_body(), {"X-Internal-Key": "nope"})
                self.assertEqual(r.status_code, 403)
            with patch.dict(os.environ, {}, clear=False):
                os.environ.pop("ESTIMATOR_INTERNAL_KEY", None)
                r = await self.post("/api/internal/calibration/samples", _sample_body(), {"X-Internal-Key": KEY})
                self.assertEqual(r.status_code, 500)  # fail closed, never open
            db.calibrationsample.upsert.assert_not_awaited()

    async def test_right_key_stores_the_sample_keyed_for_reslice_replacement(self):
        with patch.object(calibration, "db") as db, patch.dict(os.environ, {"ESTIMATOR_INTERNAL_KEY": KEY}):
            db.calibrationsample.upsert = AsyncMock()
            r = await self.post("/api/internal/calibration/samples", _sample_body(), {"X-Internal-Key": KEY})
            self.assertEqual(r.status_code, 200, r.text)
            where = db.calibrationsample.upsert.await_args.kwargs["where"]
            # A re-sliced geometry+settings replaces its sample, never duplicates it.
            self.assertEqual(where, {"machineKey_materialKey_geometryHash_settingsHash": {
                "machineKey": "julia_250", "materialKey": "pla",
                "geometryHash": "sha256:abc", "settingsHash": "sha256:def"}})

    async def test_bad_sample_is_422_and_hashes_are_required(self):
        with patch.object(calibration, "db") as db, patch.dict(os.environ, {"ESTIMATOR_INTERNAL_KEY": KEY}):
            db.calibrationsample.upsert = AsyncMock()
            body = _sample_body()
            del body["geometry_hash"]
            r = await self.post("/api/internal/calibration/samples", body, {"X-Internal-Key": KEY})
            self.assertEqual(r.status_code, 422)
            db.calibrationsample.upsert.assert_not_awaited()

    async def test_a_db_error_is_a_500_that_does_not_leak_the_error(self):
        with patch.object(calibration, "db") as db, patch.dict(os.environ, {"ESTIMATOR_INTERNAL_KEY": KEY}):
            db.calibrationsample.upsert = AsyncMock(side_effect=RuntimeError("password=hunter2"))
            r = await self.post("/api/internal/calibration/samples", _sample_body(), {"X-Internal-Key": KEY})
            self.assertEqual(r.status_code, 500)
            self.assertNotIn("hunter2", r.text)


class TestFit(_Base):
    async def _fit(self, samples, machine="julia_250", material="pla"):
        with patch.object(calibration, "db") as db:
            db.calibrationsample.find_many = AsyncMock(return_value=samples)
            out = await calibration.get_calibration_fit(machine, material)
            return out, db

    async def test_unknown_pair_returns_an_identity_fit(self):
        out, _ = await self._fit([])
        self.assertEqual((out["timeA"], out["timeB"], out["massA"], out["samples"], out["applied"]), (1.0, 0.0, 1.0, 0, False))

    async def test_fit_is_not_applied_below_twenty_samples(self):
        out, _ = await self._fit([_sample(100 + i, 110 + i * 1.1) for i in range(19)])
        self.assertEqual(out["samples"], 19)
        self.assertFalse(out["applied"])

    async def test_twenty_samples_recover_the_line_and_the_envelope(self):
        # actual = 1.2 * model + 30, mass actual = 1.05 * model.
        samples = [_sample(100.0 + 10 * i, 1.2 * (100.0 + 10 * i) + 30.0, 10.0 + i, 1.05 * (10.0 + i), h=10.0 + i, v=500.0 + 50 * i)
                   for i in range(20)]
        out, _ = await self._fit(samples)
        self.assertTrue(out["applied"])
        self.assertAlmostEqual(out["timeA"], 1.2, places=6)
        self.assertAlmostEqual(out["timeB"], 30.0, places=4)
        self.assertAlmostEqual(out["massA"], 1.05, places=6)
        self.assertAlmostEqual(out["residualPercent"], 0.0, places=6)
        self.assertEqual(out["envelope"], {"maxHeightMm": 29.0, "maxVolumeMm3": 1450.0})

    async def test_pairs_are_isolated(self):
        _, db = await self._fit([_sample(100, 110)], machine="volterra_300_alf", material="peek")
        self.assertEqual(db.calibrationsample.find_many.await_args.kwargs["where"],
                         {"machineKey": "volterra_300_alf", "materialKey": "peek"})

    async def test_fit_is_cached_and_a_new_sample_invalidates_it(self):
        with patch.object(calibration, "db") as db, patch.dict(os.environ, {"ESTIMATOR_INTERNAL_KEY": KEY}):
            db.calibrationsample.find_many = AsyncMock(return_value=[_sample(100, 110)])
            db.calibrationsample.upsert = AsyncMock()
            await calibration.get_calibration_fit("julia_250", "pla")
            await calibration.get_calibration_fit("julia_250", "pla")
            self.assertEqual(db.calibrationsample.find_many.await_count, 1)  # second read from cache
            r = await self.post("/api/internal/calibration/samples", _sample_body(), {"X-Internal-Key": KEY})
            self.assertEqual(r.status_code, 200, r.text)
            await calibration.get_calibration_fit("julia_250", "pla")
            self.assertEqual(db.calibrationsample.find_many.await_count, 2)  # invalidated


if __name__ == "__main__":
    unittest.main()
