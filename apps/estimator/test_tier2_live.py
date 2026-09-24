"""
Tier 2 against a REAL apps/slicer-service (CuraEngine) — opt-in.

    ESTIMATOR_LIVE_SLICER_URL=http://localhost:8002 \
        uv run python -m unittest test_tier2_live

Skipped unless that variable is set: it needs the slicer-service container
(or a local run with its CuraEngine binary). Everything here goes over the
wire to the real service; nothing is mocked.
"""

from __future__ import annotations

import io
import json
import os
import unittest

import httpx
import trimesh
from fastapi.testclient import TestClient

import corpus
import main
import tier2_settings as t2
from calibration import SampleStore
from slicer_backend import SlicerBackend

LIVE = os.environ.get("ESTIMATOR_LIVE_SLICER_URL")


def body(**over) -> dict:
    b = {
        "scale": {"unit": "mm", "factor": 1.0},
        "orientation": {"rotationXDeg": 0, "rotationYDeg": 0, "rotationZDeg": 0},
        "process": "fdm",
        "parameters": {"layerHeightMm": 0.2, "infillPercent": 20, "supportEnabled": False},
        "machine": {"slicerPrinterId": "julia_advanced", "estimatorProfileKey": "julia_advanced"},
        "material": {"slicerMaterialKey": "pla", "densityGCm3": 1.24},
        "backend": "slicer",
        "timeoutMs": 180000,
    }
    for k, v in over.items():
        section, _, field = k.partition("__")
        if field:
            b[section][field] = v
        else:
            b[k] = v
    return b


@unittest.skipUnless(LIVE, "set ESTIMATOR_LIVE_SLICER_URL to run against a real slicer-service")
class LiveTier2(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.client = TestClient(main.app)
        cls.saved = (main.slicer, main.sample_store)
        main.slicer = SlicerBackend(LIVE)
        cls.cube = corpus.build("cube_20").export(file_type="stl")
        # A part with a real overhang, so supports have something to do.
        cls.bracket = corpus.build("l_bracket_overhang").export(file_type="stl")

    @classmethod
    def tearDownClass(cls):
        main.slicer, main.sample_store = cls.saved

    def setUp(self):
        main.result_cache.clear()
        main.sample_store = SampleStore(":memory:")

    def post(self, b: dict, stl: bytes | None = None):
        return self.client.post(
            "/estimate",
            files={"file": ("part.stl", io.BytesIO(stl or self.cube), "model/stl")},
            data={"payload": json.dumps(b)},
        )

    def test_healthy_slice_is_measured_verified_and_logged(self):
        r = self.post(body())
        self.assertEqual(r.status_code, 200, r.text)
        j = r.json()
        self.assertEqual(j["source"], "slicer")
        self.assertIsNone(j["fallback"])
        self.assertEqual(j["confidence"]["level"], "measured")
        self.assertEqual(j["settingsEcho"], {"verified": True, "divergences": []})
        e = j["estimate"]
        self.assertGreater(e["printTimeSeconds"], 0)
        self.assertGreater(e["massGrams"], 0)
        self.assertEqual(e["layers"], t2.expected_layers(20.0, 0.2, 0.3) - 1)  # CuraEngine: 99
        samples = main.sample_store.samples("julia_advanced", "pla")
        self.assertEqual(len(samples), 1)
        s = samples[0]
        self.assertEqual(s.source, "tier2")
        self.assertAlmostEqual(s.actual_time_s, e["printTimeSeconds"])
        self.assertGreater(s.model_time_s, 0)
        print(f"\n[live] cube_20 pla: Tier2 {s.actual_time_s:.0f}s/{s.actual_mass_g:.2f}g "
              f"vs Tier1 {s.model_time_s:.0f}s/{s.model_mass_g:.2f}g")

    def test_auto_healthy_does_not_fall_back(self):
        r = self.post(body(backend="auto"))
        self.assertEqual(r.status_code, 200, r.text)
        self.assertEqual(r.json()["source"], "slicer")
        self.assertIsNone(r.json()["fallback"])

    def test_half_prefixed_material_key_is_repaired(self):
        """Issue #248's `fracktal_cf-nylon` 400s on slicer-service directly;
        through /estimate it resolves."""
        direct = httpx.post(
            f"{LIVE}/analyze",
            files={"file": ("p.stl", io.BytesIO(self.cube))},
            data={"printerId": "julia_advanced", "layerHeight": "0.2",
                  "infillPercent": "20", "materialKey": "fracktal_cf-nylon"},
            timeout=180,
        )
        self.assertEqual(direct.status_code, 400)
        r = self.post(body(material__slicerMaterialKey="fracktal_cf-nylon", material__densityGCm3=1.14))
        self.assertEqual(r.status_code, 200, r.text)
        self.assertEqual(r.json()["source"], "slicer")

    def test_material_really_changes_the_slice(self):
        """PEEK's speed_print=10 reaches CuraEngine: same part, much slower."""
        pla = self.post(body()).json()["estimate"]["printTimeSeconds"]
        main.result_cache.clear()
        peek = self.post(body(material__slicerMaterialKey="peek", material__densityGCm3=1.3)).json()
        self.assertEqual(peek["settingsEcho"]["verified"], True)
        self.assertGreater(peek["estimate"]["printTimeSeconds"], 1.8 * pla)

    def test_infill_really_changes_the_slice(self):
        low = self.post(body(parameters__infillPercent=10)).json()["estimate"]
        main.result_cache.clear()
        high = self.post(body(parameters__infillPercent=60)).json()["estimate"]
        self.assertGreater(high["volumeByFeature"]["infill"], 3.0 * low["volumeByFeature"]["infill"])

    def test_zero_infill_really_extrudes_none(self):
        r = self.post(body(parameters__infillPercent=0))
        self.assertEqual(r.status_code, 200, r.text)
        j = r.json()
        self.assertTrue(j["settingsEcho"]["verified"], j["settingsEcho"])
        self.assertLess(j["estimate"]["volumeByFeature"]["infill"], 1.0)

    def test_thin_walled_part_is_priced_not_blocked(self):
        """Tier 1 over-models infill in 2 mm walls (ratio ~0.01 vs the real
        slice); the advisory check must report it, not 409 a correct slice."""
        stl = corpus.build("hollow_box_80x60x40_w2").export(file_type="stl")
        r = self.post(body(), stl)
        self.assertEqual(r.status_code, 200, r.text)
        j = r.json()
        self.assertEqual(j["source"], "slicer")
        self.assertFalse(j["settingsEcho"]["verified"])
        self.assertEqual([d["key"] for d in j["settingsEcho"]["divergences"]], ["infill_sparse_density"])
        self.assertFalse(j["settingsEcho"]["divergences"][0]["pricingRelevant"])

    def test_supports_on(self):
        r = self.post(body(parameters__supportEnabled=True), self.bracket)
        self.assertEqual(r.status_code, 200, r.text)
        j = r.json()
        self.assertTrue(j["settingsEcho"]["verified"], j["settingsEcho"])
        self.assertGreater(j["estimate"]["supportVolumeMm3"], 0)

    def test_injected_request_divergence_is_409_before_slicing(self):
        r = self.post(body(parameters__wallCount=3))
        self.assertEqual(r.status_code, 409, r.text)
        d = r.json()["settingsEcho"]["divergences"]
        self.assertEqual([(x["key"], x["requested"], x["applied"]) for x in d],
                         [("wall_line_count", 3, 2)])

    def test_real_output_divergence_is_caught(self):
        """A REAL divergence from the real slicer: an un-grounded mesh (a
        cube centred on the origin) is sliced only above z = 0. The
        observation check sees the layer count and refuses it."""
        centred = trimesh.creation.box(extents=(20, 20, 20))  # z in [-10, 10]
        path = os.path.join(os.path.dirname(__file__), "_live_centred.stl")
        centred.export(path)
        try:
            req = main.EstimateRequest.model_validate(body())
            plan = t2.resolve(req)
            res = main.slicer.slice(path, plan.form, timeout_s=180)
        finally:
            os.unlink(path)
        found = t2.observe(plan, res.slicer, 20.0, None)
        print(f"\n[live] centred cube: slicer reported {res.slicer['layers']} layers")
        self.assertEqual([x["key"] for x in found], ["layer_count"])

    def test_profiles_all_resolve_live(self):
        j = self.client.get("/estimator/profiles").json()
        self.assertTrue(j["slicerHealthy"])
        self.assertIn("julia_advanced", j["slicerPrinterIds"])
        self.assertIn("cf-nylon", j["materialKeys"])
