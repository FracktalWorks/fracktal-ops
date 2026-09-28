"""
Result cache (contract §3.1) and the non-FDM volume path (§4.2).
"""

from __future__ import annotations

import json
import time
import unittest

from fastapi.testclient import TestClient
from unittest.mock import patch

import corpus
import main
from cache import ResultCache, cache_key
from volume_model import estimate_volume_path


def _key(**overrides) -> str:
    base = dict(
        geometry_hash="sha256:abc",
        scale={"unit": "mm", "factor": 1.0},
        orientation={"rotationXDeg": 0, "rotationYDeg": 0, "rotationZDeg": 0},
        parameters={"layerHeightMm": 0.2, "infillPercent": 20},
        machine={"speeds": {"wall": 34}},
        material_key="pla",
        process="fdm",
        mode="fast",
        backend="estimator",
        engine_version="estimator-1.0.0",
        calibration=None,
    )
    base.update(overrides)
    return cache_key(**base)


class CacheKey(unittest.TestCase):
    def test_identical_inputs_share_a_key(self):
        self.assertEqual(_key(), _key())

    def test_key_order_within_a_block_does_not_matter(self):
        a = _key(parameters={"layerHeightMm": 0.2, "infillPercent": 20})
        b = _key(parameters={"infillPercent": 20, "layerHeightMm": 0.2})
        self.assertEqual(a, b)

    def test_every_part_of_the_tuple_changes_the_key(self):
        """§3.1 lists nine components; each one must actually key."""
        variants = {
            "geometry": _key(geometry_hash="sha256:def"),
            "scale": _key(scale={"unit": "in", "factor": 1.0}),
            "orientation": _key(orientation={"rotationXDeg": 90, "rotationYDeg": 0,
                                             "rotationZDeg": 0}),
            "parameters": _key(parameters={"layerHeightMm": 0.2, "infillPercent": 80}),
            "machine": _key(machine={"speeds": {"wall": 45}}),
            "material": _key(material_key="cf-nylon"),
            "process": _key(process="sls"),
            "mode": _key(mode="exact"),
            "backend": _key(backend="slicer"),
            "engineVersion": _key(engine_version="estimator-1.0.1"),
            # Not in §3.1's list; see cache.py's module docstring for why it
            # has to be there anyway.
            "calibration": _key(calibration={"timeA": 1.1, "timeB": 0.0,
                                             "massA": 1.0, "samples": 40}),
        }
        base = _key()
        for name, k in variants.items():
            self.assertNotEqual(base, k, msg=f"{name} did not change the cache key")
        self.assertEqual(len(set(variants.values())), len(variants))

    def test_engine_version_bump_invalidates(self):
        """"A fixed bug must never keep serving its old answer from cache."""
        cache = ResultCache()
        cache.put(_key(engine_version="estimator-1.0.0"), "old answer")
        self.assertIsNone(cache.get(_key(engine_version="estimator-1.0.1")))


class CacheBehaviour(unittest.TestCase):
    def test_hit_and_miss_counters(self):
        cache = ResultCache()
        self.assertIsNone(cache.get("k"))
        cache.put("k", 1)
        self.assertEqual(cache.get("k"), 1)
        self.assertEqual(cache.stats()["hits"], 1)
        self.assertEqual(cache.stats()["misses"], 1)

    def test_ttl_expiry(self):
        cache = ResultCache(ttl_seconds=1)
        cache.put("k", 1)
        self.assertEqual(cache.get("k"), 1)
        time.sleep(1.1)
        self.assertIsNone(cache.get("k"))

    def test_lru_eviction(self):
        cache = ResultCache(max_entries=3)
        for i in range(3):
            cache.put(f"k{i}", i)
        cache.get("k0")          # k0 becomes most-recent
        cache.put("k3", 3)       # evicts k1, the least-recent
        self.assertIsNotNone(cache.get("k0"))
        self.assertIsNone(cache.get("k1"))
        self.assertIsNotNone(cache.get("k3"))
        self.assertEqual(cache.stats()["entries"], 3)


class VolumePath(unittest.TestCase):
    GEOMETRY = {
        "volumeMm3": 12_000.0,
        "boundingBoxVolumeMm3": 74_000.0,
        "heightMm": 22.0,
        "surfaceAreaMm2": 9_800.0,
    }

    def test_layer_count(self):
        r = estimate_volume_path("sls", self.GEOMETRY, {"layerHeightMm": 0.1}, {})
        self.assertEqual(r.layers, 220)

    def test_no_rates_means_no_invented_time(self):
        r = estimate_volume_path("sls", self.GEOMETRY, {"layerHeightMm": 0.1}, {})
        self.assertIsNone(r.estimated_machine_time_s)

    def test_derived_time_uses_the_supplied_rates(self):
        r = estimate_volume_path(
            "sls", self.GEOMETRY, {"layerHeightMm": 0.1},
            {"timePerLayerSeconds": 9.0, "timePerCcSeconds": 2.0, "setupTimeSeconds": 3600},
        )
        self.assertAlmostEqual(r.estimated_machine_time_s, 220 * 9.0 + 12.0 * 2.0 + 3600, places=3)

    def test_dlp_is_height_driven_only(self):
        """§4.2.3: `timePerCcSeconds = 0` expresses 'height-driven only' with
        no special-casing in code."""
        r = estimate_volume_path(
            "dlp", self.GEOMETRY, {"layerHeightMm": 0.05},
            {"timePerLayerSeconds": 6.0, "timePerCcSeconds": 0.0},
        )
        self.assertAlmostEqual(r.estimated_machine_time_s, 440 * 6.0, places=3)

    def test_parts_per_build_from_packing_efficiency(self):
        r = estimate_volume_path(
            "mjf", self.GEOMETRY, {"layerHeightMm": 0.08},
            {"buildVolumeMm": [380, 284, 380], "packingEfficiency": 0.1},
        )
        build_cc = 380 * 284 * 380 / 1000.0
        self.assertEqual(r.parts_per_build, int(build_cc * 0.1 / 74.0))
        self.assertAlmostEqual(r.build_share_percent, 100.0 / r.parts_per_build, places=6)

    def test_no_packing_efficiency_refuses_to_guess(self):
        r = estimate_volume_path(
            "sls", self.GEOMETRY, {"layerHeightMm": 0.1}, {"buildVolumeMm": [380, 284, 380]}
        )
        self.assertIsNone(r.parts_per_build)
        self.assertTrue(any("packingEfficiency" in w for w in r.warnings))

    def test_powder_bed_says_it_models_no_support(self):
        for process in ("sls", "mjf"):
            r = estimate_volume_path(process, self.GEOMETRY, {"layerHeightMm": 0.1}, {})
            self.assertTrue(any("powder-bed" in w for w in r.warnings), process)

    def test_dmls_is_quote_on_request(self):
        r = estimate_volume_path("dmls", self.GEOMETRY, {"layerHeightMm": 0.03}, {})
        self.assertTrue(any("quote-on-request" in w for w in r.warnings))


class CalibrationEndpoints(unittest.TestCase):
    """FC-7's store, driven over HTTP."""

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
        self.client = TestClient(main.app)

    def tearDown(self):
        self.patcher_post.stop()
        self.patcher_get.stop()

    def _sample(self, i: int, model: float, actual: float, pair: str = "pla") -> dict:
        return {
            "machineKey": "julia_250",
            "materialKey": pair,
            "modelTimeSeconds": model,
            "actualTimeSeconds": actual,
            "modelMassGrams": 10.0 + i,
            "actualMassGrams": (10.0 + i) * 1.03,
            "heightMm": 20.0 + i,
            "volumeMm3": 1000.0 * (i + 1),
            "geometryHash": f"sha256:{i}",
        }

    def test_fit_is_not_applied_below_twenty_samples(self):
        # Its own (machine, material) pair — the store is process-wide and
        # shared across tests.
        for i in range(5):
            r = self.client.post(
                "/calibration/samples",
                json=self._sample(i, 900 + 100 * i, 1000 + 110 * i, pair="petg-few"),
            )
            self.assertEqual(r.status_code, 200, r.text)
        body = self.client.get("/calibration/julia_250/petg-few").json()
        self.assertEqual(body["samples"], 5)
        self.assertFalse(body["applied"])

    def test_twenty_samples_produce_an_applied_fit_with_an_envelope(self):
        for i in range(22):
            self.client.post(
                "/calibration/samples",
                json=self._sample(100 + i, (1000 + 137 * i) / 1.08, 1000 + 137 * i,
                                  pair="pla-fitted"),
            )
        body = self.client.get("/calibration/julia_250/pla-fitted").json()
        self.assertGreaterEqual(body["samples"], 20)
        self.assertTrue(body["applied"])
        self.assertAlmostEqual(body["timeA"], 1.08, places=3)
        self.assertIsNotNone(body["envelope"]["maxHeightMm"])
        # The raw model reads low, so the bias must be negative.
        self.assertLess(body["rawModelBiasPercent"], 0)

    def test_bad_sample_is_400(self):
        r = self.client.post("/calibration/samples", json={"machineKey": "x"})
        self.assertEqual(r.status_code, 400)

    def test_unknown_pair_returns_an_identity_fit(self):
        body = self.client.get("/calibration/nosuch/nosuch").json()
        self.assertEqual(body["samples"], 0)
        self.assertEqual(body["timeA"], 1.0)
        self.assertEqual(body["timeB"], 0.0)
        self.assertFalse(body["applied"])


class CalibrationAppliedToAnEstimate(unittest.TestCase):
    """The contract passes coefficients IN; `/estimate` must honour them."""

    @classmethod
    def setUpClass(cls):
        cls.client = TestClient(main.app)
        cls.stl = corpus.build("cube_20").export(file_type="stl")

    def setUp(self):
        main.result_cache.clear()

    def _post(self, body):
        import io
        return self.client.post(
            "/estimate",
            files={"file": ("part.stl", io.BytesIO(self.stl), "model/stl")},
            data={"payload": json.dumps(body)},
        ).json()

    def _body(self, calibration=None):
        from test_contract import valid_body
        body = valid_body()
        if calibration is not None:
            body["calibration"] = calibration
        return body

    def test_uncalibrated_matches_no_calibration_block_exactly(self):
        plain = self._post(self._body())
        identity = self._post(self._body({"timeA": 1.0, "timeB": 0.0, "massA": 1.0,
                                          "samples": 0}))
        self.assertEqual(plain["estimate"]["printTimeSeconds"],
                         identity["estimate"]["printTimeSeconds"])
        self.assertEqual(plain["estimate"]["massGrams"], identity["estimate"]["massGrams"])

    def test_a_trusted_fit_moves_the_number(self):
        plain = self._post(self._body())
        fitted = self._post(self._body({
            "timeA": 1.2, "timeB": 60.0, "massA": 1.05, "samples": 40,
            "envelope": {"maxHeightMm": 200, "maxVolumeMm3": 1_000_000},
            "residualPercent": 6.1,
        }))
        self.assertAlmostEqual(
            fitted["estimate"]["printTimeSeconds"],
            plain["estimate"]["printTimeSeconds"] * 1.2 + 60.0, places=3,
        )
        self.assertAlmostEqual(
            fitted["estimate"]["massGrams"], plain["estimate"]["massGrams"] * 1.05, places=6
        )
        self.assertEqual(fitted["confidence"]["level"], "calibrated")
        self.assertAlmostEqual(fitted["confidence"]["expectedErrorPercent"], 6.1)

    def test_time_by_feature_still_sums_to_the_calibrated_total(self):
        fitted = self._post(self._body({
            "timeA": 1.2, "timeB": 60.0, "massA": 1.0, "samples": 40,
            "envelope": {"maxHeightMm": 200, "maxVolumeMm3": 1_000_000},
        }))
        e = fitted["estimate"]
        self.assertAlmostEqual(sum(e["timeByFeature"].values()),
                               e["printTimeSeconds"], delta=61.0)

    def test_outside_the_envelope_is_extrapolating(self):
        r = self._post(self._body({
            "timeA": 1.1, "timeB": 0.0, "massA": 1.0, "samples": 40,
            "envelope": {"maxHeightMm": 5.0, "maxVolumeMm3": 100.0},
        }))
        self.assertEqual(r["confidence"]["level"], "extrapolating")
        self.assertTrue(r["confidence"]["warnings"])


if __name__ == "__main__":
    unittest.main()
