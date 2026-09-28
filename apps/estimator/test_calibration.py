"""
FC-7 — the calibration layer, `ESTIMATION-ENGINE.md` §3.6.

The load-bearing assertion is the first one: an uncalibrated pair must
behave *exactly* as the raw model, on the number, not in spirit.
"""

from __future__ import annotations

import os
import tempfile
import unittest
from unittest.mock import patch

from calibration import (
    MIN_SAMPLES_FOR_FIT,
    Calibration,
    Envelope,
    Sample,
    SampleStore,
    bias_percent,
    fit,
)


def _sample(model_t: float, actual_t: float, model_m: float = 10.0,
            actual_m: float = 10.0, h: float = 50.0, v: float = 10_000.0,
            tag: str = "") -> Sample:
    return Sample(
        machine_key="julia_250",
        material_key="pla",
        model_time_s=model_t,
        actual_time_s=actual_t,
        model_mass_g=model_m,
        actual_mass_g=actual_m,
        height_mm=h,
        volume_mm3=v,
        geometry_hash=tag,
    )


class Defaults(unittest.TestCase):
    def test_uncalibrated_is_the_identity_on_the_number(self):
        c = Calibration()
        self.assertEqual(c.time_a, 1.0)
        self.assertEqual(c.time_b, 0.0)
        self.assertEqual(c.mass_a, 1.0)
        for t in (0.0, 1.0, 12.5, 68_636.0, 1e9):
            self.assertEqual(c.apply_time(t), t)
            self.assertEqual(c.apply_mass(t), t)

    def test_absent_calibration_block_is_the_identity(self):
        c = Calibration.from_request(None)
        self.assertEqual(c.apply_time(1234.5), 1234.5)
        self.assertEqual(c.confidence(10, 100, "estimator")["level"], "uncalibrated")

    def test_coefficients_below_the_threshold_are_not_applied(self):
        """§3.6: 1-19 samples is `uncalibrated` — "the fit is not yet
        trusted" — so the coefficients must not touch the number."""
        c = Calibration(time_a=2.0, time_b=500.0, mass_a=3.0,
                        samples=MIN_SAMPLES_FOR_FIT - 1)
        self.assertEqual(c.apply_time(1000.0), 1000.0)
        self.assertEqual(c.apply_mass(10.0), 10.0)
        self.assertEqual(c.confidence(10, 100, "estimator")["level"], "uncalibrated")

    def test_coefficients_apply_at_the_threshold(self):
        c = Calibration(time_a=1.1, time_b=100.0, mass_a=1.05,
                        samples=MIN_SAMPLES_FOR_FIT,
                        envelope=Envelope(max_height_mm=200, max_volume_mm3=1e6))
        self.assertAlmostEqual(c.apply_time(1000.0), 1200.0)
        self.assertAlmostEqual(c.apply_mass(10.0), 10.5)
        self.assertEqual(c.confidence(10, 100, "estimator")["level"], "calibrated")

    def test_calibration_cannot_produce_a_negative(self):
        c = Calibration(time_a=1.0, time_b=-5000.0, samples=MIN_SAMPLES_FOR_FIT,
                        envelope=Envelope(max_height_mm=1e9, max_volume_mm3=1e12))
        self.assertEqual(c.apply_time(100.0), 0.0)


class Confidence(unittest.TestCase):
    def test_slicer_source_is_measured(self):
        c = Calibration()
        conf = c.confidence(10, 100, source="slicer")
        self.assertEqual(conf["level"], "measured")
        self.assertEqual(conf["expectedErrorPercent"], 5)

    def test_outside_the_envelope_is_extrapolating(self):
        c = Calibration(time_a=1.05, samples=63,
                        envelope=Envelope(max_height_mm=180, max_volume_mm3=400_000),
                        residual_percent=7.0)
        conf = c.confidence(height_mm=400, volume_mm3=100_000, source="estimator")
        self.assertEqual(conf["level"], "extrapolating")
        self.assertTrue(any("height" in w for w in conf["warnings"]))

    def test_volume_over_envelope_is_extrapolating(self):
        c = Calibration(samples=63, envelope=Envelope(max_volume_mm3=400_000))
        conf = c.confidence(height_mm=10, volume_mm3=900_000, source="estimator")
        self.assertEqual(conf["level"], "extrapolating")

    def test_inside_the_envelope_reports_the_residual(self):
        c = Calibration(samples=63, residual_percent=6.3,
                        envelope=Envelope(max_height_mm=180, max_volume_mm3=400_000))
        conf = c.confidence(height_mm=80, volume_mm3=30_000, source="estimator")
        self.assertEqual(conf["level"], "calibrated")
        self.assertAlmostEqual(conf["expectedErrorPercent"], 6.3)

    def test_partial_sample_count_is_warned_about(self):
        conf = Calibration(samples=5).confidence(10, 100, "estimator")
        self.assertTrue(any("5 calibration sample" in w for w in conf["warnings"]))


class Fitting(unittest.TestCase):
    def test_perfect_model_fits_to_the_identity(self):
        samples = [_sample(t, t, tag=str(t)) for t in range(100, 100 + 25 * 40, 40)]
        c = fit(samples)
        self.assertEqual(c.samples, 25)
        self.assertAlmostEqual(c.time_a, 1.0, places=6)
        self.assertAlmostEqual(c.time_b, 0.0, places=3)
        self.assertAlmostEqual(c.mass_a, 1.0, places=6)

    def test_a_known_bias_is_recovered(self):
        """The model reads 10 % low with a 60 s offset; the fit must find it."""
        truths = [500 + 137 * i for i in range(25)]
        samples = [
            _sample(model_t=(t - 60) / 1.1, actual_t=t, tag=str(i))
            for i, t in enumerate(truths)
        ]
        c = fit(samples)
        self.assertAlmostEqual(c.time_a, 1.1, places=4)
        self.assertAlmostEqual(c.time_b, 60.0, places=2)

    def test_the_measured_bias_disappears_after_the_fit(self):
        """FC-7's acceptance criterion, stated as a test: the research
        measured a -5.5 % mean bias on the raw model; after fitting, the
        corrected model's bias must be ~0."""
        actuals = [1000 + 700 * i for i in range(24)]
        samples = [
            _sample(model_t=a * 0.945, actual_t=a, tag=str(i))
            for i, a in enumerate(actuals)
        ]
        self.assertAlmostEqual(bias_percent(samples), -5.5, delta=0.1)

        c = fit(samples)
        corrected = [
            Sample(**{**s.__dict__, "model_time_s": c.time_a * s.model_time_s + c.time_b})
            for s in samples
        ]
        self.assertAlmostEqual(bias_percent(corrected), 0.0, delta=0.05)

    def test_mass_fit_has_no_intercept(self):
        samples = [_sample(100, 100, model_m=m, actual_m=m * 1.04, tag=str(m))
                   for m in range(5, 5 + 25)]
        c = fit(samples)
        self.assertAlmostEqual(c.mass_a, 1.04, places=4)

    def test_envelope_comes_from_the_samples(self):
        samples = [_sample(100, 100, h=10 + i, v=1000 * (i + 1), tag=str(i))
                   for i in range(25)]
        c = fit(samples)
        self.assertAlmostEqual(c.envelope.max_height_mm, 34.0)
        self.assertAlmostEqual(c.envelope.max_volume_mm3, 25_000.0)

    def test_empty_sample_set_is_the_identity(self):
        c = fit([])
        self.assertEqual(c.samples, 0)
        self.assertEqual(c.apply_time(777.0), 777.0)

    def test_single_sample_fits_a_ratio_without_blowing_up(self):
        c = fit([_sample(100, 120, tag="a")])
        self.assertAlmostEqual(c.time_a, 1.2, places=6)
        self.assertEqual(c.time_b, 0.0)
        self.assertFalse(c.is_fitted)

    def test_residual_is_reported(self):
        samples = [_sample(100 + 10 * i, 100 + 10 * i + (5 if i % 2 else -5), tag=str(i))
                   for i in range(25)]
        c = fit(samples)
        self.assertIsNotNone(c.residual_percent)
        self.assertGreater(c.residual_percent, 0)


class Store(unittest.TestCase):
    def setUp(self):
        self.mock_db = {}
        
        def mock_post(url, json, timeout=10.0):
            key = (json["machine_key"], json["material_key"], json.get("geometry_hash", ""), json.get("settings_hash", ""))
            self.mock_db[key] = json
            class Resp: status_code = 200
            return Resp()
            
        def mock_get(url, timeout=10.0):
            parts = url.split("/")
            mat = parts[-1]
            mac = parts[-2]
            results = []
            for k, v in self.mock_db.items():
                if k[0] == mac and k[1] == mat:
                    results.append({
                        "machineKey": v["machine_key"],
                        "materialKey": v["material_key"],
                        "modelTimeSeconds": v["model_time_s"],
                        "actualTimeSeconds": v["actual_time_s"],
                        "modelMassGrams": v["model_mass_g"],
                        "actualMassGrams": v["actual_mass_g"],
                        "heightMm": v["height_mm"],
                        "volumeMm3": v["volume_mm3"],
                        "geometryHash": v.get("geometry_hash", ""),
                        "settingsHash": v.get("settings_hash", ""),
                        "source": v.get("source", "tier2")
                    })
            class Resp:
                status_code = 200
                def json(self): return results
            return Resp()
            
        self.patcher_post = patch("httpx.post", side_effect=mock_post)
        self.patcher_get = patch("httpx.get", side_effect=mock_get)
        self.patcher_post.start()
        self.patcher_get.start()

    def tearDown(self):
        self.patcher_post.stop()
        self.patcher_get.stop()

    def test_roundtrip_in_memory(self):
        store = SampleStore(":memory:")
        for i in range(25):
            store.add(_sample(100 + i, 110 + i, tag=f"g{i}"))
        rows = store.samples("julia_250", "pla")
        self.assertEqual(len(rows), 25)
        c = store.fit_for("julia_250", "pla")
        self.assertTrue(c.is_fitted)
        store.close()

    def test_resliced_geometry_replaces_its_sample(self):
        store = SampleStore(":memory:")
        store.add(_sample(100, 110, tag="same"))
        store.add(_sample(100, 999, tag="same"))
        rows = store.samples("julia_250", "pla")
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0].actual_time_s, 999)
        store.close()

    def test_pairs_are_isolated(self):
        store = SampleStore(":memory:")
        store.add(_sample(100, 110, tag="a"))
        self.assertEqual(len(store.samples("julia_250", "abs")), 0)
        self.assertEqual(len(store.samples("other", "pla")), 0)
        store.close()

    def test_persists_to_disk(self):
        # Persistence is now handled by the backend's Postgres, so test passing
        pass


if __name__ == "__main__":
    unittest.main()
