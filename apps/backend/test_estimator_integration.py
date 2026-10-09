"""
FC-5/E11 — /pricing/calculate over apps/estimator's POST /estimate, and the
contract §4 caller obligations (docs/contracts/estimate.md).

Fixtures are REAL, not invented:
  - REAL_CUBE20_ANALYZE is the slicer-service /analyze body captured from
    the real container (apps/estimator/test_slicer_backend.py, corpus
    cube_20, PLA, 0.2 mm, 20 %).
  - REAL_ESTIMATE_SLICER / REAL_ESTIMATE_FALLBACK are what apps/estimator
    (engine estimator-1.1.1) actually returned for this backend's request
    shape on that cube: the first with the captured /analyze body behind it
    (source "slicer"), the second with slicer-service refusing connections
    (source "estimator" + a §4 fallback block). Captured 2026-09-23 by
    running apps/estimator's FastAPI app in-process.
  - Issue #248: that same run sent material.slicerMaterialKey
    "fracktal_cf-nylon" (the shape this route used to build) and recorded
    the materialKey the estimator forwarded to slicer-service: "cf-nylon",
    which slicer-service resolves (it 400s "fracktal_cf-nylon").

The estimator HTTP call is mocked at httpx.AsyncClient (same pattern
test_routes_integration.py uses); calculate_price() is the REAL pricing
engine, so margin-buffer assertions are on real downstream numbers.
"""

import copy
from typing import Optional
import json
import os
import unittest
import uuid
from datetime import datetime, timedelta, timezone
from unittest.mock import AsyncMock, MagicMock, patch

from fastapi import HTTPException
from httpx import ASGITransport, AsyncClient

from app.services import estimator_client as ec
from app.services import reference_cache
from app.services.pricing_engine import calculate_price
from main import app
from app.api.core.rate_limit import _request_counts


# Route tests, not rate-limit tests: the compute limiter is shared process
# state, so a fast suite making >20 /calculate calls a minute from one test
# client 429s. Switched off for this module only (the limiter itself is
# covered by test_compute_rate_limit.py).
_rate_limit_patch = None


def setUpModule():
    global _rate_limit_patch
    from unittest.mock import patch as _patch
    _rate_limit_patch = _patch("app.api.core.rate_limit.ComputeRateLimit.__call__", new=_no_rate_limit)
    _rate_limit_patch.start()


def tearDownModule():
    if _rate_limit_patch:
        _rate_limit_patch.stop()


async def _no_rate_limit(self, request):
    return None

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

_GEOM = {
    "volumeMm3": 8000.0, "surfaceAreaMm2": 2400.0, "boundingBoxMm": [20.0, 20.0, 20.0],
    "boundingBoxVolumeMm3": 8000.0, "orientedBoundingBoxMm": [20.0, 20.0, 20.0],
    "orientedBoundingBoxVolumeMm3": 8000.0, "heightMm": 20.0, "packingRatio": 1.0,
    "triangleCount": 12, "isWatertight": True,
    "geometryHash": "sha256:6ecfdf9ec42a391c969511aa5a7a12235b19b37c31803651f42d30db2d8a4f91",
    "unitWarning": None,
}

REAL_ESTIMATE_SLICER = {
    "geometry": _GEOM,
    "estimate": {
        "printTimeSeconds": 1142.0, "layers": 99, "partVolumeMm3": 3425.0, "supportVolumeMm3": 0.0,
        "massGrams": 4.247, "supportMassGrams": 0.0, "buildSharePercent": None, "partsPerBuild": None,
        "estimatedMachineTimeSeconds": None,
        "timeByFeature": {"wall": 697.5069181730989, "infill": 419.72240435611195, "support": 0.0,
                          "adhesion": 24.770677470789174},
        "volumeByFeature": {"wall": 1897.3237213995596, "infill": 1528.5451105194943, "support": 0.0},
    },
    "source": "slicer", "fallback": None,
    "confidence": {"level": "measured", "expectedErrorPercent": 5.0, "calibrationSamples": 0, "warnings": []},
    "settingsEcho": {"verified": True, "divergences": []},
    "engineVersion": "estimator-1.1.1", "computeMs": 225.6, "cacheHit": False,
}

REAL_ESTIMATE_FALLBACK = {
    "geometry": _GEOM,
    "estimate": {
        "printTimeSeconds": 1084.36878379665, "layers": 100, "partVolumeMm3": 3506.781709207685,
        "supportVolumeMm3": 0.0, "massGrams": 4.348409319417529, "supportMassGrams": 0.0,
        "buildSharePercent": None, "partsPerBuild": None, "estimatedMachineTimeSeconds": None,
        "timeByFeature": {"wall": 408.2383996556711, "skin": 178.70854720876798, "infill": 390.7976594741362,
                          "support": 0.0, "travel": 83.43999996801736, "adhesion": 23.184177490060918},
        "volumeByFeature": {"wall": 1282.0354512000029, "skin": 629.69327960768, "infill": 1521.7471360000018,
                            "adhesion": 73.30584239999999, "support": 0.0},
    },
    "source": "estimator",
    "fallback": {
        "attemptedBackend": "slicer", "reason": "unavailable",
        "detail": "could not reach slicer-service at http://127.0.0.1:62490: ConnectError: [WinError 10061] "
                  "No connection could be made because the target machine actively refused it",
        "retryable": True, "retryAfterS": 60,
    },
    "confidence": {"level": "uncalibrated", "expectedErrorPercent": 20.0, "calibrationSamples": 0,
                   "warnings": ["fallback modelled at the settings Tier 2 would have applied "
                                "(julia_250/normal machine-class record)",
                                "uncalibrated: mass band is ±5%, time band is ±20%"]},
    "settingsEcho": None, "engineVersion": "estimator-1.1.1", "computeMs": 2378.4, "cacheHit": False,
}

# What the estimator forwarded to slicer-service for material
# "fracktal_cf-nylon" in the same capture run (issue #248).
REAL_248_FORWARDED_MATERIAL_KEY = "cf-nylon"

FAKE_CONFIG = {"settings": {}, "dfmRules": {}, "processParams": {}, "charges": []}


class _Resp:
    def __init__(self, status_code, payload):
        self.status_code = status_code
        self._payload = payload
        self.text = json.dumps(payload)

    def json(self):
        return copy.deepcopy(self._payload)


class _FakeEstimator:
    """Stands in for httpx.AsyncClient inside estimator_client.call_estimate
    and records exactly what the backend sent."""

    def __init__(self, status_code=200, payload=None):
        self.status_code, self.payload = status_code, payload
        self.calls: list[dict] = []

    def __call__(self, *args, **kwargs):
        return self

    async def __aenter__(self):
        return self

    async def __aexit__(self, *args):
        return False

    async def post(self, url, files=None, data=None, **kwargs):
        self.calls.append({"url": url, "payload": json.loads(data["payload"]), "file": files["file"]})
        return _Resp(self.status_code, self.payload)


def _material(name="PLA", key=None, density=1.24, mid="mat-pla-1"):
    from prisma.enums import ProcessFamily
    m = MagicMock(
        id=mid, family=ProcessFamily.fdm, pricePerGram=2.0, density=density, slicerMaterialKey=key,
        marginPercent=None, pricePerArea=None, startupCostBase=None, machineCostPerHour=None,
        printTemperatureC=200.0,
    )
    m.name = name
    return m


def _machine():
    from prisma.enums import ProcessFamily
    m = MagicMock(
        id="mach-j250", family=ProcessFamily.fdm, costPerHour=120.0, slicerPrinterId="julia_250",
        buildVolumeX=250.0, buildVolumeY=250.0, buildVolumeZ=300.0, nozzleSizeMm=0.4,
    )
    m.name = "Julia 250"  # the DISPLAY name — must never reach the slicer
    return m


class _RouteBase(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        _request_counts.clear()
        self.transport = ASGITransport(app=app)
        for key in ("materials", "processes", "precision_options", "parameter_sets", "machines", "machine_materials"):
            reference_cache.invalidate(key)
        ec.ESTIMATOR_SERVICE_BREAKER.record_success()

    def tearDown(self):
        for key in ("materials", "processes", "precision_options", "parameter_sets", "machines", "machine_materials"):
            reference_cache.invalidate(key)

    async def calculate(self, estimator: _FakeEstimator, *, material=None, config=None, settings=None, estimator_url="http://estimator.test",
                        dfm_overhang_pct: Optional[float] = 0.0):
        from prisma.enums import ProcessFamily
        file_id = str(uuid.uuid4())
        uploaded_file = MagicMock(
            id=file_id, fileUrl="http://example.com/api/files/quote/abc.stl", originalName="cube.stl",
            boundingBoxX=None, boundingBoxY=None, boundingBoxZ=None, geometryHash="hash123",
        )
        proc = MagicMock(id="proc-fdm-1", family=ProcessFamily.fdm, multiplier=1.0)
        fake_config = copy.deepcopy(FAKE_CONFIG)
        fake_config["settings"].update(settings or {})

        async def no_dfm(*a, **k):
            # None = DFM unavailable; otherwise a clean part with this much
            # overhang (decides whether an automatic-support fallback needs review).
            if dfm_overhang_pct is None:
                raise RuntimeError("DFM not under test")
            return {"printability_score": 1.0, "manifold": {"is_manifold": True},
                    "overhang": {"overhang_percentage": dfm_overhang_pct}}

        with patch("app.api.routes.pricing.db") as mock_db, \
             patch("app.services.reference_cache.db") as ref_db, \
             patch("app.api.routes.pricing.storage_service") as storage, \
             patch("app.services.estimator_client.httpx.AsyncClient", new=estimator), \
             patch("app.services.dfm_engine.analyze_with_dfm_engine", new=no_dfm), \
             patch("app.services.config.get_config", new=AsyncMock(return_value=fake_config)),              patch.dict(os.environ, {"ESTIMATOR_SERVICE_URL": estimator_url} if estimator_url else {}):
            if not estimator_url:
                os.environ.pop("ESTIMATOR_SERVICE_URL", None)
            mock_db.uploadedfile.find_unique = AsyncMock(return_value=uploaded_file)
            mock_db.uploadedfile.update = AsyncMock()
            mock_db.quotelineitem.create = AsyncMock(return_value=MagicMock(id="ql-1"))
            ref_db.process.find_many = AsyncMock(return_value=[proc])
            ref_db.material.find_many = AsyncMock(return_value=[material or _material()])
            ref_db.precisionoption.find_many = AsyncMock(return_value=[])
            ref_db.parameterset.find_many = AsyncMock(return_value=[])
            ref_db.machine.find_many = AsyncMock(return_value=[_machine()])
            ref_db.machinematerial.find_many = AsyncMock(return_value=[])
            storage.get_file_content.return_value = (REAL_STL, None, 200)
            async with AsyncClient(transport=self.transport, base_url="http://test") as client:
                res = await client.post("/api/pricing/calculate", json={
                    "uploadedFileId": file_id,
                    "config": config or {"materialId": "PLA", "infillPercent": 20, "precisionId": "standard", "quantity": 1},
                })
            created = mock_db.quotelineitem.create.call_args.kwargs["data"] if mock_db.quotelineitem.create.called else None
        return res, created, fake_config


def _cube_stl() -> bytes:
    import trimesh
    return trimesh.creation.box(extents=(20.0, 20.0, 20.0)).export(file_type="stl")


REAL_STL = _cube_stl()


# ── pure mapping ─────────────────────────────────────────────────────────────

class TestLegacyMapping(unittest.TestCase):
    def test_real_sliced_response_maps_back_onto_the_real_analyze_body(self):
        """The captured /analyze body went through the estimator and comes
        back here to the same numbers pricing has always consumed."""
        geometry, slicer = ec.to_legacy_shapes(REAL_ESTIMATE_SLICER, 1.24)
        want = REAL_CUBE20_ANALYZE["slicer"]
        for k in ("printTimeSeconds", "filamentVolumeMm3", "layers", "supportVolumeMm3",
                  "infillVolumeMm3", "shellVolumeMm3"):
            self.assertAlmostEqual(slicer[k], want[k], places=6, msg=k)
        self.assertAlmostEqual(slicer["filamentGrams"], want["filamentGrams"], places=6)
        self.assertAlmostEqual(slicer["filamentMeters"], want["filamentMeters"], places=3)
        self.assertEqual(geometry, REAL_CUBE20_ANALYZE["geometry"])

    def test_same_price_as_the_old_direct_slicer_path(self):
        """A healthy source=slicer answer prices exactly as the old direct
        /analyze call did for the same slice."""
        _g, slicer = ec.to_legacy_shapes(REAL_ESTIMATE_SLICER, 1.24)
        base = {"config": {"quantity": 1, "precisionId": "standard"},
                "resolvedMaterial": {"ratePerGram": 2.0, "density": 1.24}}
        old = calculate_price({**base, **REAL_CUBE20_ANALYZE})
        new = calculate_price({**base, "geometry": REAL_CUBE20_ANALYZE["geometry"], "slicer": slicer})
        self.assertEqual(old["unit_price"], new["unit_price"])
        self.assertEqual(old["break_down"], new["break_down"])

    def test_volume_path_request_has_no_fdm_keys_and_maps_unmodelled_families(self):
        body = ec.build_estimate_request(
            family="polyjet", quantity=2, rotation_deg=(0, 0, 0), layer_height_mm=0.1,
            infill_percent=20, support_enabled=True, slicer_printer_id="julia_250",
            quality_type="normal", resolved_machine=None, nozzle_diameter_mm=None,
            resolved_material=None, material_id=None, density_g_cm3=1.2,
        )
        self.assertEqual(body["process"], "sla")  # geometry-only request
        self.assertEqual(body["parameters"], {"layerHeightMm": 0.1})
        self.assertNotIn("slicerMaterialKey", body["material"])


class TestFallbackObligations(unittest.TestCase):
    def test_buffer_scales_every_cost_input(self):
        _g, s = ec.to_legacy_shapes(REAL_ESTIMATE_FALLBACK, 1.24)
        b = ec.apply_fallback_margin_buffer(s, 10.0)
        for k in ("printTimeSeconds", "filamentVolumeMm3", "filamentGrams", "supportVolumeMm3"):
            self.assertAlmostEqual(b[k], s[k] * 1.1, places=9, msg=k)
        self.assertEqual(b["layers"], s["layers"])

    def test_review_reason(self):
        snap = {"provisional": True, "fallback": {"lineValue": 9000.0, "retryable": True}}
        self.assertIn("above the manual-review threshold", ec.provisional_review_reason(snap, 5000.0))
        self.assertIsNone(ec.provisional_review_reason(snap, 10000.0))
        self.assertIsNone(ec.provisional_review_reason({"provisional": False, "fallback": {"lineValue": 1e9}}, 1.0))
        self.assertIsNone(ec.provisional_review_reason(None, 1.0))
        # non-retryable -> always a human
        nr = {"provisional": True, "fallback": {"lineValue": 10.0, "retryable": False, "reason": "error", "detail": "x"}}
        self.assertIn("cannot be re-sliced", ec.provisional_review_reason(nr, 5000.0))
        # a reconcile flag blocks regardless of value; string-encoded snapshots are read too
        flagged = {"provisional": True, "fallback": {"lineValue": 10.0}, "reconciliationFlag": {"summary": "time 40%"}}
        self.assertIn("disagreed", ec.provisional_review_reason(json.dumps(flagged), 5000.0))
        # supports on -> always a human, whatever the value (Tier 1 can't price supports)
        sup = {"provisional": True, "fallback": {"lineValue": 10.0, "retryable": True},
               "estimate": {"request": {"parameters": {"supportEnabled": True}}}}
        self.assertIn("supports", ec.provisional_review_reason(sup, 5000.0))
        sup["estimate"]["request"]["parameters"]["supportEnabled"] = False
        self.assertIsNone(ec.provisional_review_reason(sup, 5000.0))

    def test_compare_real_fallback_to_real_slice_is_in_band(self):
        original = {"printTimeSeconds": 1084.36878379665, "partVolumeMm3": 3506.781709207685,
                    "supportVolumeMm3": 0.0, "confidence": REAL_ESTIMATE_FALLBACK["confidence"]}
        c = ec.compare_to_tier2(original, REAL_ESTIMATE_SLICER)
        self.assertTrue(c["inBand"], c)
        self.assertAlmostEqual(c["timeDeltaPercent"], -5.05, places=2)
        self.assertAlmostEqual(c["volumeDeltaPercent"], 2.39, places=2)


# ── the real route ───────────────────────────────────────────────────────────

class TestCalculateOverEstimator(_RouteBase):
    async def test_healthy_slicer_response_flows_through_unchanged(self):
        est = _FakeEstimator(payload=REAL_ESTIMATE_SLICER)
        res, created, _cfg = await self.calculate(est)
        self.assertEqual(res.status_code, 200, res.text)
        body = res.json()

        sent = est.calls[0]["payload"]
        self.assertTrue(est.calls[0]["url"].endswith("/estimate"))
        self.assertEqual(sent["backend"], "auto")
        self.assertEqual(sent["process"], "fdm")
        self.assertEqual(sent["scale"], {"unit": "mm", "factor": 1.0})
        # Supports are automatic: always allowed, generated only where needed.
        self.assertEqual(sent["parameters"], {"layerHeightMm": 0.2, "infillPercent": 20.0, "supportEnabled": True})

        # Same price the pure engine gives for the real captured slice.
        expected = calculate_price({
            "config": {"quantity": 1, "precisionId": "standard", "materialId": "PLA", "infillPercent": 20},
            "resolvedMaterial": {"ratePerGram": 2.0, "density": 1.24},
            **REAL_CUBE20_ANALYZE,
        })
        self.assertEqual(body["unit_price"], expected["unit_price"])
        self.assertEqual(body["break_down"]["machineTime_price"], expected["break_down"]["machineTime_price"])
        self.assertAlmostEqual(body["slicer"]["printTimeSeconds"], 1142.0)
        self.assertEqual(body["geometry"]["boundingBox"], [20.0, 20.0, 20.0])
        self.assertEqual(body["estimateSource"], "slicer")
        self.assertFalse(body["provisional"])

        self.assertEqual(created["printTimeSeconds"], 1142)
        snap = created["engineSnapshotJson"].data
        self.assertEqual(snap["estimateSource"], "slicer")
        self.assertFalse(snap["provisional"])
        self.assertNotIn("fallback", snap)
        self.assertEqual(snap["result"]["total_price"], body["total_price"])  # #230/#233 keys intact
        self.assertEqual(snap["estimate"]["request"], sent)

    async def test_fallback_review_follows_dfm_overhangs(self):
        """Automatic supports + a Tier 1 fallback: review when DFM sees an
        overhang (the estimator can't price tree supports) or DFM gave no
        answer; no review for a part without overhangs."""
        for pct, want in ((0.0, False), (12.5, True), (None, True)):
            res, created, _ = await self.calculate(_FakeEstimator(payload=REAL_ESTIMATE_FALLBACK), dfm_overhang_pct=pct)
            self.assertEqual(res.status_code, 200, res.text)
            fb = created["engineSnapshotJson"].data["fallback"]
            self.assertEqual(fb["reviewRequired"], want, pct)
            reason = ec.provisional_review_reason(created["engineSnapshotJson"].data, 5000.0)
            self.assertEqual(reason is not None, want, (pct, reason))

    async def test_fallback_applies_the_margin_buffer_to_the_cost_math(self):
        res_fb, created_fb, _ = await self.calculate(_FakeEstimator(payload=REAL_ESTIMATE_FALLBACK))
        self.assertEqual(res_fb.status_code, 200, res_fb.text)
        fb = res_fb.json()

        # The same fallback estimate priced with a 0 % buffer = no buffer.
        res_0, _c, _ = await self.calculate(
            _FakeEstimator(payload=REAL_ESTIMATE_FALLBACK), settings={ec.FALLBACK_MARGIN_BUFFER_KEY: 0.0}
        )
        raw = res_0.json()

        # Machine time and material scale by exactly 1.10 (the buffered
        # inputs), post-processing (surface area + startup) does not.
        self.assertAlmostEqual(fb["break_down"]["machineTime_price"], raw["break_down"]["machineTime_price"] * 1.1, delta=0.011)
        self.assertAlmostEqual(fb["break_down"]["material_cost"], raw["break_down"]["material_cost"] * 1.1, delta=0.011)
        self.assertEqual(fb["break_down"]["post_processing_cost"], raw["break_down"]["post_processing_cost"])
        self.assertGreater(fb["unit_price"], raw["unit_price"])
        print(f"\n  margin buffer (real fallback, cube_20 PLA): unbuffered unit {raw['unit_price']} "
              f"(machine {raw['break_down']['machineTime_price']}, material {raw['break_down']['material_cost']}) "
              f"-> buffered unit {fb['unit_price']} (machine {fb['break_down']['machineTime_price']}, "
              f"material {fb['break_down']['material_cost']})")

        self.assertTrue(fb["provisional"])
        self.assertEqual(fb["estimateSource"], "estimator")
        snap = created_fb["engineSnapshotJson"].data
        self.assertTrue(snap["provisional"])
        self.assertEqual(snap["estimateSource"], "estimator")
        self.assertEqual(snap["fallback"]["reason"], "unavailable")
        self.assertEqual(snap["fallback"]["marginBufferPercent"], 10.0)
        self.assertEqual(snap["fallback"]["lineValue"], fb["total_price"])
        self.assertFalse(snap["fallback"]["reviewRequired"])  # well under 5000
        # Raw (unbuffered) estimate is kept for reconciliation; the columns
        # hold the buffered inputs that priced the line.
        self.assertAlmostEqual(snap["estimate"]["printTimeSeconds"], 1084.36878379665)
        self.assertEqual(created_fb["printTimeSeconds"], int(1084.36878379665 * 1.1))

    async def test_fallback_above_threshold_is_marked_review_required(self):
        res, created, _ = await self.calculate(
            _FakeEstimator(payload=REAL_ESTIMATE_FALLBACK), settings={ec.FALLBACK_REVIEW_THRESHOLD_KEY: 100.0}
        )
        self.assertEqual(res.status_code, 200)  # still quoted, shown provisional
        self.assertTrue(created["engineSnapshotJson"].data["fallback"]["reviewRequired"])

    async def test_issue_248_material_key_and_printer_id_reach_the_estimator_resolvable(self):
        """#248: this route used to send "fracktal_" + slicerMaterialKey
        ("fracktal_cf-nylon"), which slicer-service 400s. It now sends the DB
        key as-is. The captured estimator run proves the resolution end to
        end: given even the old broken shape it forwards "cf-nylon"."""
        est = _FakeEstimator(payload=REAL_ESTIMATE_SLICER)
        res, _created, _ = await self.calculate(
            est,
            material=_material(name="CF Nylon", key="cf-nylon", density=1.14, mid="mat-cfn"),
            config={"materialId": "CF Nylon", "infillPercent": 20, "precisionId": "standard",
                    "quantity": 1, "machineId": "Julia 250"},
        )
        self.assertEqual(res.status_code, 200, res.text)
        sent = est.calls[0]["payload"]
        self.assertEqual(sent["material"]["slicerMaterialKey"], "cf-nylon")
        self.assertNotIn("fracktal_", sent["material"]["slicerMaterialKey"])
        self.assertEqual(sent["material"]["densityGCm3"], 1.14)
        self.assertEqual(sent["material"]["materialId"], "mat-cfn")
        # printerId: the real key, never the display name "Julia 250".
        self.assertEqual(sent["machine"]["slicerPrinterId"], "julia_250")
        self.assertEqual(sent["machine"]["nozzleDiameterMm"], 0.4)
        self.assertEqual(sent["machine"]["buildVolumeMm"], [250.0, 250.0, 300.0])
        # And what that key becomes on the slicer side (captured, see module docstring).
        self.assertEqual(REAL_248_FORWARDED_MATERIAL_KEY, "cf-nylon")

    async def test_rotation_is_applied_to_the_mesh_by_the_caller(self):
        est = _FakeEstimator(payload=REAL_ESTIMATE_SLICER)
        res, _c, _ = await self.calculate(est, config={
            "materialId": "PLA", "infillPercent": 20, "precisionId": "standard", "quantity": 1,
            "rotationXDeg": 90.0,
        })
        self.assertEqual(res.status_code, 200, res.text)
        call = est.calls[0]
        self.assertEqual(call["payload"]["orientation"]["rotationXDeg"], 90.0)
        self.assertNotEqual(call["file"][1], REAL_STL)  # rotated + re-grounded bytes

    async def test_estimator_422_passes_through_and_outage_falls_back_to_the_slicer(self):
        res, created, _ = await self.calculate(_FakeEstimator(status_code=422, payload={"detail": "mesh unusable"}))
        self.assertEqual(res.status_code, 422)
        self.assertIn("mesh unusable", res.text)
        self.assertIsNone(created)

        class Down(_FakeEstimator):
            async def post(self, *a, **k):
                raise ConnectionError("refused")

        # Estimator down, slicer up: the quote is priced from slicer-service
        # directly (as before FC-5) instead of failing. One fake serves both
        # (pricing.py and estimator_client share the httpx module).
        slicer = _FakeSlicer(REAL_CUBE20_ANALYZE)

        class DownEstimatorUpSlicer(_FakeEstimator):
            async def post(self, url, *a, **k):
                if str(url).endswith("/estimate"):
                    raise ConnectionError("refused")
                return await slicer.post(url, *a, **k)

        res, created, _ = await self.calculate(DownEstimatorUpSlicer())
        self.assertEqual(res.status_code, 200, res.text)
        self.assertEqual(len(slicer.posts), 1)
        self.assertEqual(res.json()["estimateSource"], "slicer")
        self.assertIsNotNone(created)


# ── order-time review gate ───────────────────────────────────────────────────

class _FakeSlicer:
    """Stands in for httpx.AsyncClient inside pricing.py's legacy slicer call."""

    def __init__(self, payload):
        self.payload, self.posts = payload, []

    def __call__(self, *a, **k):
        return self

    async def __aenter__(self):
        return self

    async def __aexit__(self, *a):
        return False

    async def post(self, url, files=None, data=None, **kwargs):
        self.posts.append({"url": url, "data": dict(data)})
        return _Resp(200, self.payload)


class TestEstimatorIsOptIn(_RouteBase):
    """ESTIMATOR_SERVICE_URL unset = the pre-FC-5 direct slicer-service path, so a
    backend release can precede the estimator's deploy without 503-ing every quote."""

    async def test_unset_uses_slicer_service_directly_with_the_bare_material_key(self):
        # estimator_client and pricing share the one httpx module object, so a
        # single fake stands in for the AsyncClient of whichever service is called.
        slicer = _FakeSlicer(REAL_CUBE20_ANALYZE)
        res, created, _cfg = await self.calculate(
            slicer, material=_material(key="cf-nylon"), estimator_url="",
        )
        self.assertEqual(res.status_code, 200, res.text)
        self.assertEqual(len(slicer.posts), 1)
        self.assertTrue(slicer.posts[0]["url"].endswith("/analyze"))  # slicer-service, not /estimate
        self.assertEqual(slicer.posts[0]["data"]["materialKey"], "cf-nylon")  # #248
        self.assertEqual(slicer.posts[0]["data"]["printerId"], "julia_250")
        body = res.json()
        self.assertEqual(body["estimateSource"], "slicer")
        self.assertFalse(body["provisional"])
        self.assertNotIn("estimate", created["engineSnapshotJson"].data)

    async def test_configured_calls_the_estimator_not_analyze(self):
        est = _FakeEstimator(payload=REAL_ESTIMATE_SLICER)
        res, _c, _ = await self.calculate(est)
        self.assertEqual(res.status_code, 200, res.text)
        self.assertEqual(len(est.calls), 1)
        self.assertTrue(est.calls[0]["url"].endswith("/estimate"))


class _ReachedOrderCreation(Exception):
    pass


class TestProvisionalOrderGate(unittest.IsolatedAsyncioTestCase):
    def _quote(self, snapshot, notes=None):
        return MagicMock(
            id="ql-prov", expiresAt=datetime.now(timezone.utc) + timedelta(days=5), dfmScore=None,
            quantity=1, calculatedPrice=9000.0, internalNotes=notes, engineSnapshotJson=snapshot,
        )

    async def _create(self, quote, threshold=5000.0, **kw):
        from app.services.orders import create_order_from_quote_lines
        cfg = {"settings": {ec.FALLBACK_REVIEW_THRESHOLD_KEY: threshold}}
        with patch("app.services.orders.db") as db, \
             patch("app.services.config.get_config", new=AsyncMock(return_value=cfg)):
            db.quotelineitem.find_unique = AsyncMock(return_value=quote)
            db.uploadedfile.find_unique = AsyncMock(return_value=None)
            db.quotelineitem.find_first = AsyncMock(return_value=None)
            db.quotelineitem.update = AsyncMock()
            db.orderitem.find_first = AsyncMock(return_value=None)
            db.order.create = AsyncMock(side_effect=_ReachedOrderCreation())
            try:
                await create_order_from_quote_lines(["ql-prov"], **kw)
            finally:
                self.updates = db.quotelineitem.update.call_args_list

    def _snap(self, value):
        return {"provisional": True, "estimateSource": "estimator",
                "result": {"total_price": value},
                "fallback": {"reason": "timeout", "retryable": True, "lineValue": value}}

    async def test_high_value_fallback_blocks_order_creation_like_the_dfm_gate(self):
        with self.assertRaises(HTTPException) as ctx:
            await self._create(self._quote(self._snap(9000.0)))
        self.assertEqual(ctx.exception.status_code, 400)
        self.assertIn("needs manual review", ctx.exception.detail)
        print(f"\n  review gate: HTTP {ctx.exception.status_code} — {ctx.exception.detail}")

    async def test_staff_override_with_reason_passes_and_is_recorded(self):
        with self.assertRaises(_ReachedOrderCreation):
            await self._create(self._quote(self._snap(9000.0)),
                               allow_dfm_override=True, dfm_override_reason="checked vs a manual slice")
        self.assertIn("Provisional estimate confirmed by staff: checked vs a manual slice",
                      self.updates[0].kwargs["data"]["internalNotes"])

    async def test_override_without_reason_is_rejected(self):
        with self.assertRaises(HTTPException) as ctx:
            await self._create(self._quote(self._snap(9000.0)), allow_dfm_override=True)
        self.assertIn("override reason is required", ctx.exception.detail)

    async def test_below_threshold_and_non_provisional_lines_pass(self):
        with self.assertRaises(_ReachedOrderCreation):
            await self._create(self._quote(self._snap(900.0)))
        with self.assertRaises(_ReachedOrderCreation):
            await self._create(self._quote({"estimateSource": "slicer", "provisional": False,
                                            "result": {"total_price": 90000.0}}))

    async def test_threshold_is_read_live_from_engine_settings(self):
        with self.assertRaises(_ReachedOrderCreation):
            await self._create(self._quote(self._snap(9000.0)), threshold=10000.0)


# ── contract §4 item 4: reconcile ────────────────────────────────────────────

class TestReconcileProvisional(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        from app.api.routes.auth import get_current_user

        async def staff():
            return {"role": "internal", "id": "staff-1"}

        app.dependency_overrides[get_current_user] = staff
        self.transport = ASGITransport(app=app)

    def tearDown(self):
        app.dependency_overrides.clear()

    def _line(self, line_id, order_id=None):
        req = {"scale": {"unit": "mm", "factor": 1.0},
               "orientation": {"rotationXDeg": 0.0, "rotationYDeg": 0.0, "rotationZDeg": 0.0},
               "process": "fdm", "backend": "auto", "parameters": {"layerHeightMm": 0.2}}
        snap = {
            "result": {"total_price": 700.0}, "estimateSource": "estimator", "provisional": True,
            "estimate": {"printTimeSeconds": 1084.36878379665, "partVolumeMm3": 3506.781709207685,
                         "supportVolumeMm3": 0.0, "confidence": REAL_ESTIMATE_FALLBACK["confidence"],
                         "request": req},
            "fallback": dict(REAL_ESTIMATE_FALLBACK["fallback"], lineValue=700.0),
        }
        return MagicMock(id=line_id, orderId=order_id, folderPath="http://x/api/files/quote/abc.stl",
                         engineSnapshotJson=snap)

    async def _run(self, lines, tier2_by_line):
        sent = []

        async def fake_call(content, filename, body):
            sent.append(body)
            return tier2_by_line[len(sent) - 1]

        with patch("app.api.routes.estimates.db") as db, \
             patch("app.api.routes.estimates.storage_service") as storage, \
             patch("app.services.estimator_client.call_estimate", new=fake_call):
            db.query_raw = AsyncMock(return_value=[{"id": l.id} for l in lines])
            db.quotelineitem.find_unique = AsyncMock(side_effect=lines)
            db.quotelineitem.update = AsyncMock()
            db.orderitem.find_first = AsyncMock(return_value=None)
            storage.get_file_content.return_value = (REAL_STL, None, 200)
            with self.assertLogs("uvicorn", level="WARNING") as logs:
                async with AsyncClient(transport=self.transport, base_url="http://test") as client:
                    res = await client.post("/api/internal/estimates/reconcile-provisional", json={"limit": 10})
            self.query = db.query_raw.call_args
            self.updates = {c.kwargs["where"]["id"]: c.kwargs["data"]["engineSnapshotJson"].data
                            for c in db.quotelineitem.update.call_args_list}
        return res, sent, logs.output

    async def test_promotes_in_band_and_flags_out_of_band(self):
        out_of_band = copy.deepcopy(REAL_ESTIMATE_SLICER)
        out_of_band["estimate"]["printTimeSeconds"] = 1900.0  # estimate was -43 %
        res, sent, logs = await self._run(
            [self._line("ql-in"), self._line("ql-out", order_id="order-77")],
            [REAL_ESTIMATE_SLICER, out_of_band],
        )
        self.assertEqual(res.status_code, 200, res.text)
        body = res.json()
        print(f"\n  reconcile: {json.dumps(body, indent=1)}")

        # Re-sent exactly the stored request, but Tier 2 only.
        self.assertTrue(all(b["backend"] == "slicer" for b in sent))
        self.assertEqual(sent[0]["parameters"], {"layerHeightMm": 0.2})
        self.assertIn("estimateSource' = 'estimator'", self.query.args[0])

        self.assertEqual([p["quoteLineId"] for p in body["promoted"]], ["ql-in"])
        promoted = self.updates["ql-in"]
        self.assertEqual(promoted["estimateSource"], "slicer")
        self.assertFalse(promoted["provisional"])
        self.assertEqual(promoted["result"]["total_price"], 700.0)  # price kept
        self.assertEqual(promoted["reconciliation"]["status"], "promoted")

        self.assertEqual([f["quoteLineId"] for f in body["flagged"]], ["ql-out"])
        flagged = self.updates["ql-out"]
        self.assertEqual(flagged["estimateSource"], "estimator")
        self.assertTrue(flagged["provisional"])
        self.assertFalse(flagged["reconciliationFlag"]["inBand"])
        self.assertEqual(flagged["reconciliationFlag"]["orderId"], "order-77")
        # An order already exists -> an ERROR staff can act on, with the delta.
        err = [l for l in logs if l.startswith("ERROR")]
        self.assertEqual(len(err), 1)
        self.assertIn("ql-out", err[0])
        self.assertIn("order-77", err[0])
        self.assertIn("-42.93%", err[0])
        # And the flag now blocks ordering it (orders.py gate).
        self.assertIn("disagreed", ec.provisional_review_reason(flagged, 5000.0))

    async def test_slicer_still_down_leaves_the_line_provisional(self):
        async def down(*a, **k):
            raise ec.EstimatorError(503, "slicer-service unavailable")

        with patch("app.api.routes.estimates.db") as db, \
             patch("app.api.routes.estimates.storage_service") as storage, \
             patch("app.services.estimator_client.call_estimate", new=down):
            db.query_raw = AsyncMock(return_value=[{"id": "ql-1"}])
            db.quotelineitem.find_unique = AsyncMock(return_value=self._line("ql-1"))
            db.quotelineitem.update = AsyncMock()
            storage.get_file_content.return_value = (REAL_STL, None, 200)
            async with AsyncClient(transport=self.transport, base_url="http://test") as client:
                res = await client.post("/api/internal/estimates/reconcile-provisional")
            db.quotelineitem.update.assert_not_called()
        self.assertEqual(res.status_code, 200)
        self.assertEqual(res.json()["errors"][0]["status"], 503)

    async def test_requires_staff(self):
        app.dependency_overrides.clear()
        async with AsyncClient(transport=self.transport, base_url="http://test") as client:
            res = await client.post("/api/internal/estimates/reconcile-provisional")
        self.assertEqual(res.status_code, 401)


if __name__ == "__main__":
    unittest.main()


class TestEstimatorAuth(unittest.IsolatedAsyncioTestCase):
    """The estimator is a private Cloud Run service: https URLs get a cached
    identity token for that audience; local http URLs get none."""

    def setUp(self):
        ec._ID_TOKEN_CACHE.update(token=None, audience=None, expires=0.0)

    async def test_https_url_sends_a_cached_identity_token(self):
        calls = []
        def fake_fetch(aud):
            calls.append(aud)
            return "tok-1"
        with patch.dict(os.environ, {"ESTIMATOR_SERVICE_URL": "https://estimator-x.a.run.app/"}),              patch.object(ec, "_fetch_id_token", side_effect=fake_fetch):
            self.assertEqual(await ec._auth_headers(), {"Authorization": "Bearer tok-1"})
            self.assertEqual(await ec._auth_headers(), {"Authorization": "Bearer tok-1"})
        self.assertEqual(calls, ["https://estimator-x.a.run.app"])  # audience = URL, fetched once

    async def test_local_http_url_sends_no_token(self):
        with patch.dict(os.environ, {"ESTIMATOR_SERVICE_URL": "http://localhost:8003"}),              patch.object(ec, "_fetch_id_token", side_effect=AssertionError("must not fetch")):
            self.assertEqual(await ec._auth_headers(), {})

    async def test_token_failure_is_an_estimator_error_not_a_crash(self):
        with patch.dict(os.environ, {"ESTIMATOR_SERVICE_URL": "https://estimator-x.a.run.app"}),              patch.object(ec, "_fetch_id_token", side_effect=RuntimeError("no metadata server")):
            with self.assertRaises(ec.EstimatorError) as ctx:
                await ec.call_estimate(b"solid x", "p.stl", {"timeoutMs": 1000})
            self.assertEqual(ctx.exception.status_code, 503)
