"""
`POST /estimate` wire-contract tests — `docs/contracts/estimate.md`.

The §2.1 rules get a test each, by name, because each one exists to stop a
specific bug that has actually happened in this codebase.
"""

from __future__ import annotations

import io
import json
import os
import unittest

import trimesh
from fastapi.testclient import TestClient

import corpus
import main
from models import EstimateRequest
from slicer_backend import SlicerBackend


def _stl_bytes(mesh: "trimesh.Trimesh") -> bytes:
    return mesh.export(file_type="stl")


def valid_body(**overrides) -> dict:
    body = {
        "fileFormat": "stl",
        "scale": {"unit": "mm", "factor": 1.0},
        "orientation": {"rotationXDeg": 0, "rotationYDeg": 0, "rotationZDeg": 0},
        "process": "fdm",
        "quantity": 1,
        "parameters": {
            "layerHeightMm": 0.2,
            "initialLayerHeightMm": 0.3,
            "lineWidthMm": 0.4,
            "wallCount": 2,
            "topLayers": 4,
            "bottomLayers": 4,
            "infillPercent": 20,
            "infillPattern": "grid",
            "supportEnabled": False,
            "supportAngleDeg": 50,
            "adhesionType": "brim",
        },
        "machine": {
            "nozzleDiameterMm": 0.4,
            "speeds": {"wall": 34, "innerWall": 45, "skin": 48, "infill": 60,
                       "support": 48, "travel": 120},
            "accelerationMmS2": 1000,
            "jerkMmS": 20,
            "minLayerTimeS": 6,
        },
        "material": {
            "slicerMaterialKey": "pla",
            "densityGCm3": 1.24,
            "wasteFactor": 0.0,
        },
        "mode": "fast",
        "backend": "estimator",
    }
    body.update(overrides)
    return body


class RequiredFieldRules(unittest.TestCase):
    """§2.1 — the four rules that make a bad call fail loudly."""

    def test_scale_is_mandatory(self):
        body = valid_body()
        del body["scale"]
        with self.assertRaises(Exception) as ctx:
            EstimateRequest.model_validate(body)
        self.assertIn("scale", str(ctx.exception))

    def test_orientation_is_mandatory(self):
        body = valid_body()
        del body["orientation"]
        with self.assertRaises(Exception) as ctx:
            EstimateRequest.model_validate(body)
        self.assertIn("orientation", str(ctx.exception))

    def test_missing_slicer_material_key_is_rejected_for_fdm(self):
        """"Omitting it is a 400, not a silent PLA default."""
        body = valid_body()
        del body["material"]["slicerMaterialKey"]
        with self.assertRaises(Exception) as ctx:
            EstimateRequest.model_validate(body)
        self.assertIn("slicerMaterialKey", str(ctx.exception))

    def test_unknown_parameter_key_is_rejected(self):
        """"Silent-ignore is the failure mode that hid the materialKey bug."""
        body = valid_body()
        body["parameters"]["infilPercent"] = 20  # typo
        with self.assertRaises(Exception) as ctx:
            EstimateRequest.model_validate(body)
        self.assertIn("infilPercent", str(ctx.exception))

    def test_unknown_machine_key_is_rejected(self):
        body = valid_body()
        body["machine"]["acceleration"] = 1000  # not accelerationMmS2
        with self.assertRaises(Exception):
            EstimateRequest.model_validate(body)

    def test_unknown_top_level_key_is_rejected(self):
        body = valid_body()
        body["backendd"] = "estimator"
        with self.assertRaises(Exception):
            EstimateRequest.model_validate(body)

    def test_a_valid_body_validates(self):
        req = EstimateRequest.model_validate(valid_body())
        self.assertEqual(req.process, "fdm")
        self.assertEqual(req.scale.unit, "mm")


class ProcessGating(unittest.TestCase):
    """§3.0 — FDM keys on a volume-path request are a 400."""

    def test_fdm_parameters_rejected_on_sls(self):
        body = valid_body(process="sls")
        body["material"].pop("slicerMaterialKey", None)
        with self.assertRaises(Exception) as ctx:
            EstimateRequest.model_validate(body)
        self.assertIn("wallCount", str(ctx.exception))

    def test_volume_path_accepts_layer_height_only(self):
        body = valid_body(process="sls")
        body["parameters"] = {"layerHeightMm": 0.1}
        body["material"] = {"densityGCm3": 1.2}
        req = EstimateRequest.model_validate(body)
        self.assertEqual(req.process, "sls")

    def test_slicer_backend_rejected_for_non_fdm(self):
        body = valid_body(process="sla", backend="slicer")
        body["parameters"] = {"layerHeightMm": 0.05}
        body["material"] = {"densityGCm3": 1.1}
        with self.assertRaises(Exception) as ctx:
            EstimateRequest.model_validate(body)
        self.assertIn("FDM only", str(ctx.exception))


class EndToEnd(unittest.TestCase):
    """Drive the real HTTP surface."""

    @classmethod
    def setUpClass(cls):
        cls.client = TestClient(main.app)
        cls.cube = _stl_bytes(corpus.build("cube_20"))

    def setUp(self):
        main.result_cache.clear()
        # No Tier 2 configured, explicitly — SLICER_SERVICE_URL now defaults
        # to localhost:8002, and these tests must not depend on whether a dev
        # happens to be running a slicer there. Tier 2 behaviour is covered
        # by test_slicer_backend.py.
        self._saved_slicer = main.slicer
        main.slicer = SlicerBackend(None)

    def tearDown(self):
        main.slicer = self._saved_slicer

    def _post(self, body: dict, stl: bytes | None = None):
        return self.client.post(
            "/estimate",
            files={"file": ("part.stl", io.BytesIO(stl or self.cube), "model/stl")},
            data={"payload": json.dumps(body)},
        )

    def test_health(self):
        r = self.client.get("/health")
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.json()["engineVersion"], main.ENGINE_VERSION)

    def test_profiles_endpoint_lists_real_keys(self):
        r = self.client.get("/estimator/profiles")
        self.assertEqual(r.status_code, 200)
        body = r.json()
        # FC-1 seeded julia_250; if the resources tree is missing entirely the
        # endpoint must still answer with empty lists rather than 500.
        self.assertIsInstance(body["slicerPrinterIds"], list)
        self.assertIsInstance(body["materialKeys"], list)
        self.assertFalse(body["slicerHealthy"])  # no SLICER_SERVICE_URL in tests

    def test_geometry_failure_returns_422(self):
        # A completely corrupted mesh that cannot be loaded by trimesh
        b = valid_body()
        r = self.client.post(
            "/estimate",
            files={"file": ("bad.stl", b"not a real stl", "model/stl")},
            data={"payload": json.dumps(b)},
        )
        self.assertEqual(r.status_code, 422, f"Expected 422 but got {r.status_code}. Response: {r.json()}")
        self.assertIn("geometry (empty or corrupted", r.json()["detail"])

    def test_missing_scale_returns_400_not_422(self):
        body = valid_body()
        del body["scale"]
        r = self._post(body)
        self.assertEqual(r.status_code, 400, r.text)

    def test_unknown_parameter_returns_400(self):
        body = valid_body()
        body["parameters"]["nozzleTemp"] = 210
        r = self._post(body)
        self.assertEqual(r.status_code, 400, r.text)
        self.assertIn("nozzleTemp", r.text)

    def test_missing_material_key_returns_400(self):
        body = valid_body()
        del body["material"]["slicerMaterialKey"]
        r = self._post(body)
        self.assertEqual(r.status_code, 400, r.text)

    def test_fdm_estimate_response_shape(self):
        r = self._post(valid_body())
        self.assertEqual(r.status_code, 200, r.text)
        body = r.json()

        g = body["geometry"]
        for field in (
            "volumeMm3", "surfaceAreaMm2", "boundingBoxMm", "boundingBoxVolumeMm3",
            "orientedBoundingBoxMm", "orientedBoundingBoxVolumeMm3", "heightMm",
            "packingRatio", "triangleCount", "isWatertight", "geometryHash",
        ):
            self.assertIn(field, g)
        self.assertTrue(g["geometryHash"].startswith("sha256:"))
        self.assertAlmostEqual(g["volumeMm3"], 8000.0, delta=1.0)
        self.assertAlmostEqual(g["heightMm"], 20.0, delta=0.01)

        e = body["estimate"]
        self.assertGreater(e["printTimeSeconds"], 0)
        self.assertGreater(e["massGrams"], 0)
        self.assertEqual(e["layers"], 100)
        # §3.0: powder-bed fields stay null on FDM.
        self.assertIsNone(e["buildSharePercent"])
        self.assertIsNone(e["partsPerBuild"])
        self.assertIsNotNone(e["timeByFeature"])
        self.assertIsNotNone(e["volumeByFeature"])

        self.assertEqual(body["source"], "estimator")
        self.assertIsNone(body["fallback"])
        self.assertEqual(body["confidence"]["level"], "uncalibrated")
        self.assertEqual(body["engineVersion"], main.ENGINE_VERSION)
        self.assertFalse(body["cacheHit"])

    def test_volume_path_response_shape(self):
        body = valid_body(process="sls")
        body["parameters"] = {"layerHeightMm": 0.1}
        body["material"] = {"densityGCm3": 1.2}
        body["machine"] = {"buildVolumeMm": [380, 284, 380], "packingEfficiency": 0.1,
                           "timePerLayerSeconds": 9.0, "timePerCcSeconds": 0.0,
                           "setupTimeSeconds": 3600}
        r = self._post(body)
        self.assertEqual(r.status_code, 200, r.text)
        e = r.json()["estimate"]
        # §3.0: the volume path populates geometry/layers/partsPerBuild and
        # leaves the FDM-only fields null.
        self.assertEqual(e["layers"], 200)
        self.assertIsNone(e["printTimeSeconds"])
        self.assertIsNone(e["massGrams"])
        self.assertIsNone(e["timeByFeature"])
        self.assertIsNone(e["volumeByFeature"])
        self.assertIsNotNone(e["partsPerBuild"])
        self.assertAlmostEqual(e["estimatedMachineTimeSeconds"], 200 * 9.0 + 3600, delta=1)

    def test_auto_backend_falls_back_with_a_fallback_block(self):
        """§4 — Tier 2 unavailable must produce source=estimator PLUS a
        populated `fallback`, never a silent Tier 1 number."""
        r = self._post(valid_body(backend="auto"))
        self.assertEqual(r.status_code, 200, r.text)
        body = r.json()
        self.assertEqual(body["source"], "estimator")
        self.assertIsNotNone(body["fallback"])
        self.assertEqual(body["fallback"]["attemptedBackend"], "slicer")
        self.assertIn(body["fallback"]["reason"],
                      ("timeout", "unavailable", "error", "invalid_output"))

    def test_backend_slicer_demanded_but_unavailable_is_503(self):
        r = self._post(valid_body(backend="slicer"))
        self.assertEqual(r.status_code, 503, r.text)

    def test_cache_hit_on_identical_request(self):
        body = valid_body()
        first = self._post(body).json()
        second = self._post(body).json()
        self.assertFalse(first["cacheHit"])
        self.assertTrue(second["cacheHit"])
        self.assertEqual(first["estimate"]["printTimeSeconds"],
                         second["estimate"]["printTimeSeconds"])

    def test_cache_key_includes_parameters_not_just_geometry(self):
        """G-20: caching on geometryHash alone serves a 20 % answer to an
        80 % request."""
        low = valid_body()
        self._post(low)
        high = valid_body()
        high["parameters"]["infillPercent"] = 80
        r = self._post(high).json()
        self.assertFalse(r["cacheHit"])
        self.assertGreater(r["estimate"]["massGrams"],
                           self._post(low).json()["estimate"]["massGrams"])

    def test_cache_key_includes_material_density_and_waste(self):
        """Mass = volume x density x waste: requests differing only in those must
        not share an entry (a density-8 part was served the density-1.24 mass)."""
        base = valid_body()
        first = self._post(base).json()
        dense = valid_body()
        dense["material"]["densityGCm3"] = base["material"]["densityGCm3"] * 6
        r = self._post(dense).json()
        self.assertFalse(r["cacheHit"])
        self.assertGreater(r["estimate"]["massGrams"], first["estimate"]["massGrams"] * 5)
        wasteful = valid_body()
        wasteful["material"]["wasteFactor"] = 0.5
        r2 = self._post(wasteful).json()
        self.assertFalse(r2["cacheHit"])
        self.assertGreater(r2["estimate"]["massGrams"], first["estimate"]["massGrams"])

    def test_scale_unit_is_applied(self):
        """A 20 mm cube declared in inches is 25.4x bigger in every axis."""
        mm = self._post(valid_body()).json()
        inch_body = valid_body()
        inch_body["scale"] = {"unit": "in", "factor": 1.0}
        inch = self._post(inch_body).json()
        self.assertAlmostEqual(
            inch["geometry"]["heightMm"] / mm["geometry"]["heightMm"], 25.4, delta=0.01
        )
        self.assertNotEqual(inch["geometry"]["geometryHash"], mm["geometry"]["geometryHash"])

    def test_implausible_units_raise_a_unit_warning(self):
        body = valid_body()
        body["scale"] = {"unit": "mm", "factor": 0.001}
        r = self._post(body).json()
        self.assertIsNotNone(r["geometry"]["unitWarning"])

    def test_no_mesh_supplied_is_400(self):
        r = self.client.post("/estimate", json=valid_body())
        self.assertEqual(r.status_code, 400, r.text)


if __name__ == "__main__":
    unittest.main()
