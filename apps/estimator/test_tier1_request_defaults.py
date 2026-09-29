"""
Tier 1 on the request the backend actually sends (#285), and invalid
section geometry (#286).

#285: `apps/backend`'s `build_estimate_request` sends only layer height,
infill and supports. Tier 1 used to read wallCount/topLayers/bottomLayers
from the request alone (default 0), so a `backend=estimator` call priced a
part with no walls and no skin: -50 % time / -54 % material vs the
production slicer on 20 real parts. Unset settings now come from the FC-1
machine-class record; explicit request values still win.

#286: a GEOS TopologyException in a wall offset or support intersection
used to escape as a bare 500.
"""

from __future__ import annotations

import json
import unittest
from unittest.mock import patch

import shapely
import trimesh
from fastapi.testclient import TestClient

import main
from fdm_model import estimate_fdm as real_estimate_fdm


def _cube_stl(size: float = 20.0) -> bytes:
    return trimesh.creation.box(extents=(size, size, size)).export(file_type="stl")


def backend_shaped_body(**parameters) -> dict:
    """Exactly the blocks `estimator_client.build_estimate_request` sends."""
    params = {"layerHeightMm": 0.2, "infillPercent": 20.0, "supportEnabled": False}
    params.update(parameters)
    return {
        "fileFormat": "stl",
        "scale": {"unit": "mm", "factor": 1.0},
        "orientation": {"rotationXDeg": 0, "rotationYDeg": 0, "rotationZDeg": 0},
        "process": "fdm",
        "quantity": 1,
        "backend": "estimator",
        "timeoutMs": 120000,
        "parameters": params,
        "machine": {
            "slicerPrinterId": "julia_250",
            "estimatorProfileKey": "julia_250",
            "qualityProfileKey": "normal",
            "nozzleDiameterMm": 0.4,
            "buildVolumeMm": [250.0, 250.0, 300.0],
        },
        "material": {"densityGCm3": 1.24, "wasteFactor": 0.0, "slicerMaterialKey": "pla"},
    }


class Tier1UsesMachineClassRecord(unittest.TestCase):
    def setUp(self):
        self.client = TestClient(main.app)
        main.result_cache.clear() if hasattr(main.result_cache, "clear") else None

    def _estimate(self, body: dict) -> dict:
        r = self.client.post(
            "/estimate",
            files={"file": ("cube.stl", _cube_stl(), "application/octet-stream")},
            data={"payload": json.dumps(body)},
        )
        self.assertEqual(r.status_code, 200, r.text)
        return r.json()

    def test_backend_request_gets_walls_and_skin_from_the_record(self):
        j = self._estimate(backend_shaped_body())
        vol = j["estimate"]["volumeByFeature"]
        self.assertGreater(vol["wall"], 0.0, "walls must come from the machine-class record, not default to 0")
        self.assertGreater(vol["skin"], 0.0, "top/bottom skin must come from the machine-class record")
        self.assertTrue(any("machine-class record" in w for w in j["confidence"]["warnings"]))

    def test_explicit_request_values_still_win(self):
        default = self._estimate(backend_shaped_body())["estimate"]["volumeByFeature"]["wall"]
        more = self._estimate(backend_shaped_body(wallCount=4))["estimate"]["volumeByFeature"]["wall"]
        self.assertGreater(more, default * 1.5)

    def test_unresolvable_record_says_so(self):
        body = backend_shaped_body()
        body["material"]["slicerMaterialKey"] = "no-such-material"
        j = self._estimate(body)
        self.assertTrue(any("no machine-class record resolved" in w for w in j["confidence"]["warnings"]))


class InvalidSectionGeometry(unittest.TestCase):
    def setUp(self):
        self.client = TestClient(main.app)
        main.result_cache.clear() if hasattr(main.result_cache, "clear") else None

    def _post(self):
        return self.client.post(
            "/estimate",
            files={"file": ("cube.stl", _cube_stl(21.0), "application/octet-stream")},
            data={"payload": json.dumps(backend_shaped_body())},
        )

    def test_geos_error_is_repaired_and_retried(self):
        calls = {"n": 0}

        def flaky(*args, **kwargs):
            calls["n"] += 1
            if calls["n"] == 1:
                raise shapely.errors.GEOSException("TopologyException: unable to assign free hole to a shell")
            return real_estimate_fdm(*args, **kwargs)

        with patch("main.estimate_fdm", side_effect=flaky):
            r = self._post()
        self.assertEqual(r.status_code, 200, r.text)
        self.assertEqual(calls["n"], 2)
        self.assertTrue(any("repaired" in w for w in r.json()["confidence"]["warnings"]))

    def test_unrepairable_geometry_is_a_422_not_a_500(self):
        with patch("main.estimate_fdm", side_effect=shapely.errors.GEOSException("TopologyException: side location conflict")):
            r = self._post()
        self.assertEqual(r.status_code, 422, r.text)
        self.assertIn("topologically invalid", r.json()["detail"])


if __name__ == "__main__":
    unittest.main()
