"""
Tier 2 wiring (E11): the real HTTP client, the contract §4 fallback block,
the §6 status codes, the §5 409, and the calibration data path.

Failure paths are driven by REAL failure conditions wherever one can be
produced locally:

  - connection refused: a port that was just bound and released;
  - timeout: a real TCP server that accepts and never answers;
  - HTTP 5xx: a real `http.server` answering 500.

Status classes that would need a misbehaving slicer-service (its own 504,
422, a 200 with garbage) go through `httpx.MockTransport`, which still runs
the real client code path in `SlicerBackend.slice`. The canned 200 body is a
real `/analyze` response captured from the slicer-service container for
this exact request (corpus `cube_20`, julia_advanced, PLA, 0.2 mm, 20 %).
"""

from __future__ import annotations

import http.server
import io
import json
import socket
import threading
import unittest
from unittest.mock import patch
import time
import unittest

import httpx
import trimesh
from fastapi.testclient import TestClient

import corpus
import main
from calibration import SampleStore
from slicer_backend import SlicerBackend, SlicerUnavailable

# Captured from the real slicer-service (see module docstring).
REAL_CUBE20_ANALYZE = {
    "geometry": {"volumeMm3": 8000.0, "surfaceAreaMm2": 2400.0,
                 "boundingBox": [20.0, 20.0, 20.0], "triangleCount": 12, "isManifold": True},
    "slicer": {"printTimeSeconds": 1142.0, "filamentGrams": 4.247,
               "filamentMeters": 1.4239495316629984, "filamentVolumeMm3": 3425.0,
               "massGrams": 4.247, "layers": 99, "supportVolumeMm3": 0.0,
               "infillVolumeMm3": 1528.5451105194943, "shellVolumeMm3": 1897.3237213995596,
               "wallTimeS": 625.6489077053176, "infillTimeS": 376.4820921241134,
               "supportTimeS": 0.0, "skirtTimeS": 22.21877217119432},
}


def body(**over) -> dict:
    b = {
        "scale": {"unit": "mm", "factor": 1.0},
        "orientation": {"rotationXDeg": 0, "rotationYDeg": 0, "rotationZDeg": 0},
        "process": "fdm",
        "parameters": {"layerHeightMm": 0.2, "infillPercent": 20, "supportEnabled": False},
        "machine": {"slicerPrinterId": "julia_advanced", "estimatorProfileKey": "julia_advanced"},
        "material": {"slicerMaterialKey": "pla", "densityGCm3": 1.24},
        "backend": "auto",
        "timeoutMs": 30000,
    }
    for k, v in over.items():
        section, _, field = k.partition("__")
        if field:
            b[section][field] = v
        else:
            b[k] = v
    return b


def _free_port() -> int:
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    port = s.getsockname()[1]
    s.close()
    return port


class _Recorder:
    """MockTransport handler that records calls and replies as configured."""

    def __init__(self, status=200, payload=None, raw: bytes | None = None):
        self.status, self.payload, self.raw = status, payload, raw
        self.calls: list[httpx.Request] = []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.calls.append(request)
        if request.url.path == "/health":
            return httpx.Response(200, json={"status": "ok"})
        if self.raw is not None:
            return httpx.Response(self.status, content=self.raw)
        return httpx.Response(self.status, json=self.payload)


class _Base(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.client = TestClient(main.app)
        cls.cube = corpus.build("cube_20").export(file_type="stl")

    def setUp(self):
        self._saved = (main.slicer, main.sample_store)
        main.result_cache.clear()
        main.sample_store = SampleStore(":memory:")
        main.sample_store._conn = None # Skip sqlite close

        self.mock_db = {}
        def mock_post(url, json, timeout=10.0):
            if "calibration/alerts" in url:
                class Resp: status_code = 200
                return Resp()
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
        main.slicer, main.sample_store = self._saved
        self.patcher_post.stop()
        self.patcher_get.stop()

    def use(self, backend: SlicerBackend):
        main.slicer = backend

    def mock(self, **kw) -> _Recorder:
        rec = _Recorder(**kw)
        self.use(SlicerBackend("http://slicer.test", transport=httpx.MockTransport(rec)))
        return rec

    def post(self, b: dict):
        return self.client.post(
            "/estimate",
            files={"file": ("part.stl", io.BytesIO(self.cube), "model/stl")},
            data={"payload": json.dumps(b)},
        )


class RealFailureConditions(_Base):
    """auto falls back with the §4 block; slicer returns the §6 status."""

    def test_connection_refused_falls_back_unavailable(self):
        self.use(SlicerBackend(f"http://127.0.0.1:{_free_port()}"))
        r = self.post(body())
        self.assertEqual(r.status_code, 200, r.text)
        j = r.json()
        self.assertEqual(j["source"], "estimator")
        fb = j["fallback"]
        self.assertEqual(fb["attemptedBackend"], "slicer")
        self.assertEqual(fb["reason"], "unavailable")
        self.assertTrue(fb["retryable"])
        self.assertEqual(fb["retryAfterS"], 60)
        self.assertIn("ConnectError", fb["detail"])
        self.assertGreater(j["estimate"]["printTimeSeconds"], 0)  # real Tier 1 number

    def test_connection_refused_with_backend_slicer_is_503(self):
        self.use(SlicerBackend(f"http://127.0.0.1:{_free_port()}"))
        r = self.post(body(backend="slicer"))
        self.assertEqual(r.status_code, 503, r.text)

    def _hanging_server(self):
        srv = socket.socket()
        srv.bind(("127.0.0.1", 0))
        srv.listen(8)
        conns = []
        stop = threading.Event()

        def run():
            srv.settimeout(0.2)
            while not stop.is_set():
                try:
                    c, _ = srv.accept()
                    conns.append(c)  # accept, read nothing, answer nothing
                except OSError:
                    pass

        t = threading.Thread(target=run, daemon=True)
        t.start()

        def close():
            stop.set()
            t.join(2)
            for c in conns:
                c.close()
            srv.close()

        self.addCleanup(close)
        return srv.getsockname()[1]

    def test_real_timeout_falls_back_timeout(self):
        port = self._hanging_server()
        self.use(SlicerBackend(f"http://127.0.0.1:{port}"))
        t0 = time.perf_counter()
        r = self.post(body(timeoutMs=800))
        self.assertEqual(r.status_code, 200, r.text)
        fb = r.json()["fallback"]
        self.assertEqual(fb["reason"], "timeout")
        self.assertTrue(fb["retryable"])
        self.assertEqual(fb["retryAfterS"], 300)
        self.assertIn("800 ms", fb["detail"])
        self.assertLess(time.perf_counter() - t0, 30)

    def test_real_timeout_with_backend_slicer_is_504(self):
        port = self._hanging_server()
        self.use(SlicerBackend(f"http://127.0.0.1:{port}"))
        r = self.post(body(backend="slicer", timeoutMs=800))
        self.assertEqual(r.status_code, 504, r.text)

    def test_real_http_500_falls_back_error(self):
        class H(http.server.BaseHTTPRequestHandler):
            def do_POST(self):  # noqa: N802
                n = int(self.headers.get("Content-Length", 0))
                self.rfile.read(n)
                data = b'{"detail": "CuraEngine error: boom"}'
                self.send_response(500)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

            def log_message(self, *a):
                pass

        srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), H)
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        self.addCleanup(srv.server_close)
        self.addCleanup(srv.shutdown)
        self.use(SlicerBackend(f"http://127.0.0.1:{srv.server_address[1]}"))
        fb = self.post(body()).json()["fallback"]
        self.assertEqual((fb["reason"], fb["retryable"], fb["retryAfterS"]), ("error", True, 120))
        self.assertIn("boom", fb["detail"])

    def test_no_url_configured(self):
        self.use(SlicerBackend(None))
        fb = self.post(body()).json()["fallback"]
        self.assertEqual((fb["reason"], fb["retryable"], fb["retryAfterS"]), ("unavailable", False, None))

    def test_fallback_is_not_cached(self):
        """§4 obliges the caller to retry a fallback; that retry must reach
        Tier 2 again, not a cached fallback."""
        self.use(SlicerBackend(f"http://127.0.0.1:{_free_port()}"))
        self.assertIsNotNone(self.post(body()).json()["fallback"])
        rec = self.mock(payload=REAL_CUBE20_ANALYZE)
        j = self.post(body()).json()
        self.assertEqual(j["source"], "slicer")
        self.assertFalse(j["cacheHit"])
        self.assertEqual(len([c for c in rec.calls if c.url.path == "/analyze"]), 1)


class FallbackModelsTier2Plan(_Base):
    """An `auto` fallback prices the job Tier 2 would have run, not the raw
    (legally sparse) request — see main._fallback_request. apps/backend
    sends no wallCount/topLayers/speeds because it has no admin-owned source
    for them; Tier 1 on that raw request models 0 walls and 0 skin."""

    def test_fallback_uses_the_plan_settings_not_the_sparse_request(self):
        self.use(SlicerBackend(f"http://127.0.0.1:{_free_port()}"))
        r = self.post(body())
        self.assertEqual(r.status_code, 200, r.text)
        j = r.json()
        self.assertEqual(j["source"], "estimator")
        vbf = j["estimate"]["volumeByFeature"]
        self.assertGreater(vbf["wall"], 0.0)
        self.assertGreater(vbf["skin"], 0.0)
        self.assertTrue(any("machine-class record" in w for w in j["confidence"]["warnings"]))

        # Same numbers as an explicit Tier 1 run at the plan's settings.
        import tier2_settings as t2
        from models import EstimateRequest

        req = EstimateRequest.model_validate(body())
        explicit = main._request_at_plan(req, t2.resolve(req), keep_calibration=True).model_dump(exclude_none=True)
        explicit["backend"] = "estimator"
        e = self.post(explicit).json()["estimate"]
        self.assertAlmostEqual(j["estimate"]["printTimeSeconds"], e["printTimeSeconds"], places=3)
        self.assertAlmostEqual(j["estimate"]["partVolumeMm3"], e["partVolumeMm3"], places=3)

        # And materially different from Tier 1 on the raw sparse request.
        raw = self.post(body(backend="estimator")).json()["estimate"]
        self.assertEqual(raw["volumeByFeature"]["wall"], 0.0)
        self.assertGreater(j["estimate"]["partVolumeMm3"], raw["partVolumeMm3"] * 1.2)

    def test_unresolvable_plan_falls_back_on_the_raw_request_with_a_warning(self):
        self.use(SlicerBackend(f"http://127.0.0.1:{_free_port()}"))
        r = self.post(body(machine__slicerPrinterId="prusa_mk4"))
        self.assertEqual(r.status_code, 200, r.text)
        j = r.json()
        self.assertEqual(j["fallback"]["reason"], "error")
        self.assertTrue(any("did not resolve" in w for w in j["confidence"]["warnings"]))


class StatusClassification(_Base):
    """Slicer-side statuses, through the real client via MockTransport."""

    def cls_of(self, **kw):
        self.mock(**kw)
        return self.post(body()).json()["fallback"]

    def test_slicer_504_is_timeout_not_retryable(self):
        fb = self.cls_of(status=504, payload={"detail": "CuraEngine did not finish within 60s"})
        self.assertEqual((fb["reason"], fb["retryable"], fb["retryAfterS"]), ("timeout", False, None))

    def test_slicer_503_is_unavailable(self):
        self.assertEqual(self.cls_of(status=503, payload={"detail": "x"})["reason"], "unavailable")

    def test_slicer_422_is_invalid_output(self):
        fb = self.cls_of(status=422, payload={"detail": "near-zero output"})
        self.assertEqual((fb["reason"], fb["retryable"]), ("invalid_output", False))

    def test_slicer_400_is_error_not_retryable(self):
        fb = self.cls_of(status=400, payload={"detail": "Invalid material id"})
        self.assertEqual((fb["reason"], fb["retryable"]), ("error", False))

    def test_200_not_json_is_invalid_output(self):
        self.assertEqual(self.cls_of(raw=b"<html>oops</html>")["reason"], "invalid_output")

    def test_200_missing_fields_is_invalid_output(self):
        broken = json.loads(json.dumps(REAL_CUBE20_ANALYZE))
        del broken["slicer"]["filamentVolumeMm3"]
        fb = self.cls_of(payload=broken)
        self.assertEqual(fb["reason"], "invalid_output")
        self.assertIn("filamentVolumeMm3", fb["detail"])

    def test_200_zero_slice_is_invalid_output(self):
        zero = json.loads(json.dumps(REAL_CUBE20_ANALYZE))
        zero["slicer"].update(printTimeSeconds=0, filamentVolumeMm3=0.0)
        self.assertEqual(self.cls_of(payload=zero)["reason"], "invalid_output")

    def test_slicer_demanded_invalid_output_is_503(self):
        self.mock(raw=b"nope")
        self.assertEqual(self.post(body(backend="slicer")).status_code, 503)


class HealthyTier2(_Base):
    def test_healthy_slice_does_not_fall_back(self):
        rec = self.mock(payload=REAL_CUBE20_ANALYZE)
        r = self.post(body())
        self.assertEqual(r.status_code, 200, r.text)
        j = r.json()
        self.assertEqual(j["source"], "slicer")
        self.assertIsNone(j["fallback"])
        self.assertEqual(j["confidence"]["level"], "measured")
        self.assertEqual(j["settingsEcho"], {"verified": True, "divergences": []})
        e = j["estimate"]
        s = REAL_CUBE20_ANALYZE["slicer"]
        self.assertEqual(e["printTimeSeconds"], s["printTimeSeconds"])
        self.assertEqual(e["layers"], 99)
        self.assertAlmostEqual(e["partVolumeMm3"], s["filamentVolumeMm3"])
        self.assertAlmostEqual(e["massGrams"], s["filamentVolumeMm3"] * 1.24 / 1000)
        self.assertAlmostEqual(sum(e["timeByFeature"].values()), s["printTimeSeconds"], places=3)

        # What was actually sent: the bare material key, grounded mesh, no rotation.
        call = [c for c in rec.calls if c.url.path == "/analyze"][0]
        raw = call.content.decode("latin-1")
        for field, value in (("printerId", "julia_advanced"), ("materialKey", "pla"),
                             ("layerHeight", "0.2"), ("infillPercent", "20"),
                             ("qualityType", "normal"), ("supportEnabled", "false"),
                             ("rotationXDeg", "0")):
            self.assertIn(f'name="{field}"\r\n\r\n{value}\r\n', raw)

    def test_startup_time_added_like_tier1(self):
        self.mock(payload=REAL_CUBE20_ANALYZE)
        j = self.post(body(machine__startupTimeS=240)).json()
        self.assertEqual(j["estimate"]["printTimeSeconds"], 1142.0 + 240)

    def test_inch_part_is_sent_scaled(self):
        """scale is applied here; the slicer gets millimetres."""
        rec = self.mock(payload=REAL_CUBE20_ANALYZE)
        b = body(scale={"unit": "in", "factor": 1.0})
        inch = corpus.build("cube_20").copy()  # corpus.build caches: never mutate it
        inch.apply_scale(1 / 25.4)
        self.client.post("/estimate", files={"file": ("p.stl", io.BytesIO(
            inch.export(file_type="stl")))}, data={"payload": json.dumps(b)})
        call = [c for c in rec.calls if c.url.path == "/analyze"][0]
        boundary = call.headers["content-type"].split("boundary=")[1].encode()
        part = next(p for p in call.content.split(b"--" + boundary) if b'name="file"' in p)
        stl = part.split(b"\r\n\r\n", 1)[1][:-2]
        m = trimesh.load(io.BytesIO(stl), file_type="stl")
        self.assertAlmostEqual(float(m.extents[2]), 20.0, places=3)
        self.assertAlmostEqual(float(m.bounds[0][2]), 0.0, places=6)  # grounded

    def test_calibration_sample_logged_from_real_slice(self):
        self.mock(payload=REAL_CUBE20_ANALYZE)
        self.post(body())
        samples = main.sample_store.samples("julia_advanced", "pla")
        self.assertEqual(len(samples), 1)
        s = samples[0]
        self.assertEqual(s.source, "tier2")
        self.assertEqual(s.actual_time_s, 1142.0)
        self.assertAlmostEqual(s.actual_mass_g, 3425.0 * 1.24 / 1000)
        self.assertTrue(s.geometry_hash.startswith("sha256:"))
        self.assertTrue(s.settings_hash.startswith("sha256:"))
        # Tier 1 at the applied settings, uncalibrated: in the research band.
        self.assertLess(abs(s.model_time_s - s.actual_time_s) / s.actual_time_s, 0.25)
        self.assertLess(abs(s.model_mass_g - s.actual_mass_g) / s.actual_mass_g, 0.10)
        fit = self.client.get("/calibration/julia_advanced/pla").json()
        self.assertEqual(fit["samples"], 1)

    def test_different_settings_are_different_samples(self):
        self.mock(payload=REAL_CUBE20_ANALYZE)
        self.post(body())
        main.result_cache.clear()
        # Same mesh, 25 % infill: its own sample (the observed infill is
        # still the canned 20 % number, inside the verification band).
        self.post(body(parameters__infillPercent=25))
        self.assertEqual(len(main.sample_store.samples("julia_advanced", "pla")), 2)

    def test_no_sample_on_fallback(self):
        self.use(SlicerBackend(f"http://127.0.0.1:{_free_port()}"))
        self.post(body())
        self.assertEqual(main.sample_store.samples("julia_advanced", "pla"), [])


class SettingsVerification409(_Base):
    def test_request_divergence_is_409_and_never_slices(self):
        rec = self.mock(payload=REAL_CUBE20_ANALYZE)
        for backend in ("auto", "slicer"):
            r = self.post(body(backend=backend, parameters__wallCount=3))
            self.assertEqual(r.status_code, 409, r.text)
            echo = r.json()["settingsEcho"]
            self.assertFalse(echo["verified"])
            self.assertEqual([(d["key"], d["requested"], d["applied"]) for d in echo["divergences"]],
                             [("wall_line_count", 3, 2)])
        self.assertEqual([c for c in rec.calls if c.url.path == "/analyze"], [])

    def test_injected_output_divergence_ignored_layer_height(self):
        """The slicer answers as if layer height were 0.3 (the 2026-07-16 bug:
        every layer height produced the same output)."""
        bad = json.loads(json.dumps(REAL_CUBE20_ANALYZE))
        bad["slicer"]["layers"] = 66
        self.mock(payload=bad)
        r = self.post(body())
        self.assertEqual(r.status_code, 409, r.text)
        d = r.json()["settingsEcho"]["divergences"]
        self.assertEqual([x["key"] for x in d], ["layer_count"])
        self.assertEqual(main.sample_store.samples("julia_advanced", "pla"), [])

    def test_injected_infill_disagreement_is_unverified_not_409(self):
        """B0-shaped output (80 %-worth of infill for a 20 % request) is
        reported — `verified: false` with the divergence — but not a 409:
        the only reference is Tier 1, which measured 0.01x on a thin-walled
        part the slicer handled correctly (tier2_settings.INFILL_RATIO_BAND)."""
        bad = json.loads(json.dumps(REAL_CUBE20_ANALYZE))
        bad["slicer"]["infillVolumeMm3"] *= 4
        self.mock(payload=bad)
        r = self.post(body())
        self.assertEqual(r.status_code, 200, r.text)
        echo = r.json()["settingsEcho"]
        self.assertFalse(echo["verified"])
        self.assertEqual([x["key"] for x in echo["divergences"]], ["infill_sparse_density"])

    def test_injected_output_divergence_infill_at_zero_percent(self):
        bad = json.loads(json.dumps(REAL_CUBE20_ANALYZE))
        self.mock(payload=bad)  # 1528 mm³ of infill for a 0 % request
        r = self.post(body(parameters__infillPercent=0))
        self.assertEqual(r.status_code, 409, r.text)
        self.assertEqual(r.json()["settingsEcho"]["divergences"][0]["key"], "infill_sparse_density")

    def test_injected_output_divergence_unrequested_support(self):
        bad = json.loads(json.dumps(REAL_CUBE20_ANALYZE))
        bad["slicer"]["supportVolumeMm3"] = 300.0
        self.mock(payload=bad)
        r = self.post(body())
        self.assertEqual(r.status_code, 409, r.text)
        self.assertEqual(r.json()["settingsEcho"]["divergences"][0]["key"], "support_enable")

    def test_non_blocking_divergence_is_200_unverified(self):
        self.mock(payload=REAL_CUBE20_ANALYZE)
        r = self.post(body(parameters__supportPattern="grid"))  # support off: skipped
        self.assertTrue(r.json()["settingsEcho"]["verified"])

    def test_invalid_tier2_request(self):
        self.mock(payload=REAL_CUBE20_ANALYZE)
        r = self.post(body(backend="slicer", machine__slicerPrinterId="prusa_mk4"))
        self.assertEqual(r.status_code, 400, r.text)
        main.result_cache.clear()
        fb = self.post(body(machine__slicerPrinterId="prusa_mk4")).json()["fallback"]
        self.assertEqual((fb["reason"], fb["retryable"]), ("error", False))
        self.assertIn("prusa_mk4", fb["detail"])


class Unit(unittest.TestCase):
    def test_http_status(self):
        self.assertEqual(SlicerUnavailable("x", reason="timeout").http_status, 504)
        for reason in ("unavailable", "error", "invalid_output"):
            self.assertEqual(SlicerUnavailable("x", reason=reason).http_status, 503)

    def test_non_retryable_has_no_retry_after(self):
        self.assertIsNone(SlicerUnavailable("x", retryable=False, retry_after_s=300).as_fallback().retryAfterS)


if __name__ == "__main__":
    unittest.main()
