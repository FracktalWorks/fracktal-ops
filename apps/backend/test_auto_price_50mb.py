"""Automatic prices up to 50 MB (Metorite 1588).

- A file of AUTO_PRICE_MAX_BYTES (50,000,000) or more is not downloaded,
  sliced or DFM-checked: 422 LARGE_FILE, priced by our team.
- With ENGINES_READ_FROM_STORAGE on (and STORAGE_BACKEND=gcs) slicer-service
  and DFM get the file's storage key instead of its bytes, so a 31-50 MB
  file is priced from a real slice. Off: exactly main (bytes, 31 MiB cut-off).
- DFM and the slice still run together, as on main: a blocked part keeps
  its 200 with price, score and block.

/pricing/calculate runs through the real app against a fake slicer, a fake
DFM and a fake storage service. No DB, no GCS.
"""
import asyncio
import contextlib
import hashlib
import io
import os
import unittest
import uuid
from unittest.mock import AsyncMock, MagicMock, patch

os.environ.setdefault("JWT_SECRET_KEY", "ci-test-secret-not-for-production-use")

import trimesh  # noqa: E402
from httpx import ASGITransport, AsyncClient  # noqa: E402
from prisma.enums import ProcessFamily  # noqa: E402

from main import app  # noqa: E402
from app.api.core import upload_limits  # noqa: E402
from app.api.core.upload_limits import (  # noqa: E402
    AUTO_PRICE_MAX_BYTES_DEFAULT,
    FORWARD_MAX_BYTES,
    LARGE_FILE_MESSAGE,
    auto_price_limit,
    auto_price_max_bytes,
    too_large_to_auto_price,
)
from app.services import reference_cache  # noqa: E402
from app.services.circuit_breaker import CircuitBreaker  # noqa: E402
from app.services.dfm_engine import DfmComplexityNotice, DfmStorageReadFailed  # noqa: E402
from app.services.storage_service import is_engine_readable_key  # noqa: E402

SLICE = {
    "geometry": {"volumeMm3": 1000.0, "surfaceAreaMm2": 600.0, "boundingBox": [10.0, 10.0, 10.0],
                 "triangleCount": 12, "isManifold": True},
    "slicer": {"printTimeSeconds": 1800.0, "filamentGrams": 12.4, "filamentMeters": 4.1,
               "filamentVolumeMm3": 10000.0, "massGrams": 12.4, "layers": 50, "supportVolumeMm3": 0.0,
               "infillVolumeMm3": 2000.0, "shellVolumeMm3": 8000.0, "wallTimeS": 900.0,
               "infillTimeS": 600.0, "supportTimeS": 0.0, "skirtTimeS": 10.0},
}


def _stl() -> bytes:
    buf = io.BytesIO()
    trimesh.creation.box(extents=[10, 10, 10]).export(buf, file_type="stl")
    return buf.getvalue()


STL = _stl()
SHA = hashlib.sha256(STL).hexdigest()
QUOTE_KEY = f"quote/{SHA}.stl"
ORDER_KEY = f"order/{SHA}.stl"
STORAGE_ON = {"ENGINES_READ_FROM_STORAGE": "true"}
STORAGE_OFF = {"ENGINES_READ_FROM_STORAGE": "false"}

CLEAN = {"printability_score": 0.9}
BLOCKED = {"printability_score": 0.1, "manifold": {"is_manifold": False}}  # 10 < DFM_MIN_SCORE 30


class _SliceTable:
    def __init__(self):
        self.rows: dict = {}

    async def find_unique(self, where):
        return self.rows.get(where["cacheKey"])

    async def update(self, where, data):
        return None

    async def create(self, data):
        self.rows[data["cacheKey"]] = MagicMock(id=str(uuid.uuid4()), **data)

    async def delete_many(self, where):
        return 0


class PricingHarness(unittest.IsolatedAsyncioTestCase):
    """Set these before _calculate(): size (UploadedFile.fileSizeBytes),
    content (what a download returns), provider ("local"/"gcs"), stored
    (what resolve_readable answers), dfm (a dict, an exception, or a list of
    them, one per call), staff, slicer_status/slicer_json, env."""

    async def asyncSetUp(self):
        from app.api.core import rate_limit
        rate_limit._request_counts.clear()
        self.size = 5_000_000
        self.content = STL
        self.file_url = f"http://t/api/files/{QUOTE_KEY}"
        self.provider = "local"
        self.stored = (QUOTE_KEY, None)
        self.dfm = CLEAN
        self.staff = False
        self.slicer_status = 200
        self.slicer_json = SLICE
        self.env = {}
        self.events: list[str] = []
        self.slicer_posts: list[dict] = []
        self.dfm_calls: list[dict] = []
        self.breaker = CircuitBreaker(name="test-slicer", failure_threshold=3, cooldown_seconds=30.0)

    def _storage(self):
        storage = MagicMock(name="storage_service")
        storage.provider_name = self.provider
        storage.get_file_content = MagicMock(return_value=(self.content, None, 200))
        key, size = self.stored
        storage.resolve_readable = MagicMock(
            return_value=None if key is None else (key, self.size if size is None else size)
        )
        storage.touch = MagicMock(return_value=True)
        return storage

    @contextlib.asynccontextmanager
    async def _app(self):
        process = MagicMock(id="proc-fdm", family=ProcessFamily.fdm, multiplier=1.0)
        pla = MagicMock(id="mat-pla", family=ProcessFamily.fdm, pricePerGram=8.0, density=1.24,
                        slicerMaterialKey="pla", marginPercent=None, pricePerArea=None,
                        startupCostBase=None, machineCostPerHour=None, printTemperatureC=210.0)
        pla.name = "PLA"
        machine = MagicMock(id="m-julia", isAvailable=True, family=ProcessFamily.fdm, costPerHour=100.0,
                            slicerPrinterId="julia_250", buildVolumeX=250, buildVolumeY=250,
                            buildVolumeZ=300, maxNozzleTempC=300.0)
        machine.name = "Julia 250"
        test = self

        class FakeSlicer:
            async def __aenter__(self): return self
            async def __aexit__(self, *a): return False

            async def post(self, url, *a, **kw):
                test.events.append("slicer")
                test.slicer_posts.append(kw)
                resp = MagicMock(status_code=test.slicer_status)
                resp.json.return_value = test.slicer_json
                resp.headers = {}
                resp.text = ""
                return resp

        script = list(self.dfm) if isinstance(self.dfm, list) else None

        async def fake_dfm(*args, **kwargs):
            test.events.append("dfm-start")
            test.dfm_calls.append(kwargs)
            await asyncio.sleep(0.05)
            outcome = script.pop(0) if script is not None else test.dfm
            test.events.append("dfm-end")
            if isinstance(outcome, BaseException):
                raise outcome
            return dict(outcome)

        self.storage = self._storage()
        config = {"settings": {"DFM_MIN_SCORE": 30.0}, "dfmRules": {}, "processParams": {}, "charges": []}
        uploaded = MagicMock(
            id=str(uuid.uuid4()), fileUrl=self.file_url, originalName="part.stl", fileType=".stl",
            fileSizeBytes=self.size, boundingBoxX=10.0, boundingBoxY=10.0, boundingBoxZ=10.0,
            geometryHash=SHA,
        )
        with patch.dict(os.environ, self.env), \
             patch("app.api.routes.pricing.db") as db, \
             patch("app.services.reference_cache.db") as ref_db, \
             patch("app.services.slice_cache.db", MagicMock(slicecache=_SliceTable())), \
             patch("app.api.routes.pricing.SLICER_SERVICE_BREAKER", self.breaker), \
             patch("app.api.routes.pricing.get_cloud_run_identity_token", return_value=None), \
             patch("app.api.routes.pricing.storage_service", self.storage), \
             patch("app.api.routes.pricing._is_staff_caller", return_value=self.staff), \
             patch("app.api.routes.pricing.httpx.AsyncClient", side_effect=lambda *a, **kw: FakeSlicer()), \
             patch("app.services.dfm_engine.analyze_with_dfm_engine", new=fake_dfm), \
             patch("app.services.config.get_config", new=AsyncMock(return_value=config)), \
             patch("app.services.dfm_policy.get_config", new=AsyncMock(return_value=config)):
            db.uploadedfile.find_unique = AsyncMock(return_value=uploaded)
            db.uploadedfile.update = AsyncMock()
            db.postprocessingcharge.find_many = AsyncMock(return_value=[])
            db.quotelineitem.create = AsyncMock(side_effect=lambda **kw: MagicMock(id=str(uuid.uuid4())))
            self.db = db
            ref_db.process.find_many = AsyncMock(return_value=[process])
            ref_db.material.find_many = AsyncMock(return_value=[pla])
            ref_db.machine.find_many = AsyncMock(return_value=[machine])
            ref_db.machinematerial.find_many = AsyncMock(return_value=[])
            ref_db.precisionoption.find_many = AsyncMock(return_value=[])
            ref_db.parameterset.find_many = AsyncMock(return_value=[])
            reference_cache.invalidate()
            try:
                async with AsyncClient(transport=ASGITransport(app=app), base_url="http://t") as client:
                    yield client
            finally:
                reference_cache.invalidate()

    async def _calculate(self):
        async with self._app() as client:
            return await client.post("/api/pricing/calculate", json={
                "uploadedFileId": str(uuid.uuid4()),
                "config": {"processId": "proc-fdm", "materialId": "mat-pla", "quantity": 1, "infillPercent": 20},
            })

    # what reached the engines
    def _downloaded(self) -> bool:
        return self.storage.get_file_content.called

    def _slicer_got_key(self, key):
        self.assertEqual(len(self.slicer_posts), 1)
        post = self.slicer_posts[0]
        self.assertIsNone(post["files"])
        self.assertEqual(post["data"]["storageKey"], key)

    def _slicer_got_bytes(self):
        self.assertEqual(len(self.slicer_posts), 1)
        post = self.slicer_posts[0]
        self.assertIn("file", post["files"])
        self.assertNotIn("storageKey", post["data"])

    def _assert_large_file(self, res, limit):
        self.assertEqual(res.status_code, 422, res.text)
        detail = res.json()["detail"]
        self.assertEqual(detail["code"], "LARGE_FILE")
        self.assertEqual(detail["message"], LARGE_FILE_MESSAGE)
        self.assertTrue(detail["requiresManualReview"])
        self.assertEqual(detail["limitBytes"], limit)
        self.assertEqual(self.slicer_posts, [])


class TheThreshold(unittest.TestCase):

    def test_default_is_50_mb_decimal(self):
        self.assertEqual(AUTO_PRICE_MAX_BYTES_DEFAULT, 50_000_000)
        with patch.dict(os.environ, {"AUTO_PRICE_MAX_BYTES": ""}):
            self.assertEqual(auto_price_max_bytes(), 50_000_000)

    def test_env_configurable_and_bad_values_fall_back(self):
        for raw, expected in (("60000000", 60_000_000), ("abc", 50_000_000), ("0", 50_000_000),
                              ("-5", 50_000_000), (" 42000000 ", 42_000_000), ("4.2e7", 50_000_000)):
            with self.subTest(raw=raw), patch.dict(os.environ, {"AUTO_PRICE_MAX_BYTES": raw}):
                self.assertEqual(auto_price_max_bytes(), expected)

    def test_boundaries(self):
        limit = 50_000_000
        self.assertFalse(too_large_to_auto_price(49_999_999, limit))
        self.assertTrue(too_large_to_auto_price(50_000_000, limit))
        self.assertTrue(too_large_to_auto_price(50_000_001, limit))
        for unknown in (None, 0, -1, True, "50000000"):
            self.assertFalse(too_large_to_auto_price(unknown, limit))

    def test_sending_bytes_the_limit_is_what_one_request_carries(self):
        self.assertEqual(auto_price_limit(engines_read_by_key=True), 50_000_000)
        self.assertEqual(auto_price_limit(engines_read_by_key=False), FORWARD_MAX_BYTES + 1)
        with patch.dict(os.environ, {"AUTO_PRICE_MAX_BYTES": "20000000"}):
            self.assertEqual(auto_price_limit(engines_read_by_key=False), 20_000_000)

    def test_only_content_addressed_stl_keys_go_to_the_engines(self):
        self.assertTrue(is_engine_readable_key(QUOTE_KEY))
        self.assertTrue(is_engine_readable_key(ORDER_KEY))
        for bad in (f"{SHA}.stl", "quote/x.stl", f"quote/{SHA}.STL", f"quote/{SHA}.obj",
                    f"quote/direct/{SHA}.stl", f"quote/../order/{SHA}.stl", "3f2a.stl", "", None,
                    f"quote/{SHA.upper()}.stl", f"orders/{SHA}.stl"):
            with self.subTest(key=bad):
                self.assertFalse(is_engine_readable_key(bad))


class ThresholdThroughTheRoute(PricingHarness):
    """Flag on, gcs: the 50 MB boundary, on the stored object's real size."""

    async def asyncSetUp(self):
        await super().asyncSetUp()
        self.env = STORAGE_ON
        self.provider = "gcs"

    async def test_49_999_999_bytes_is_sliced_from_storage(self):
        self.size = 49_999_999
        res = await self._calculate()
        self.assertEqual(res.status_code, 200, res.text)
        self._slicer_got_key(QUOTE_KEY)
        self.assertEqual(self.dfm_calls[0]["storage_key"], QUOTE_KEY)
        self.assertIsNotNone(res.json()["quoteLineId"])

    async def test_50_000_000_bytes_goes_to_our_team_unread(self):
        self.size = 50_000_000
        res = await self._calculate()
        self._assert_large_file(res, 50_000_000)
        self.assertFalse(self._downloaded())
        self.assertEqual(self.dfm_calls, [])
        self.storage.resolve_readable.assert_not_called()  # refused on the row's size alone

    async def test_50_000_001_bytes_goes_to_our_team_unread(self):
        self.size = 50_000_001
        res = await self._calculate()
        self._assert_large_file(res, 50_000_000)
        self.assertFalse(self._downloaded())
        self.assertEqual(self.dfm_calls, [])

    async def test_the_stored_objects_size_decides_when_the_row_has_none(self):
        self.size = None
        self.stored = (QUOTE_KEY, 50_000_000)
        res = await self._calculate()
        self._assert_large_file(res, 50_000_000)
        self.assertFalse(self._downloaded())

    async def test_threshold_is_configurable(self):
        self.size = 45_000_000
        self.env = {**STORAGE_ON, "AUTO_PRICE_MAX_BYTES": "40000000"}
        res = await self._calculate()
        self._assert_large_file(res, 40_000_000)

    async def test_promoted_file_is_read_by_its_order_key(self):
        self.size = 40_000_000
        self.stored = (ORDER_KEY, None)  # the quote/ copy expired
        res = await self._calculate()
        self.assertEqual(res.status_code, 200, res.text)
        self._slicer_got_key(ORDER_KEY)
        self.assertEqual(self.dfm_calls[0]["storage_key"], ORDER_KEY)

    async def test_31_mib_and_under_still_goes_as_bytes_with_the_flag_on(self):
        for size in (1_000, FORWARD_MAX_BYTES):
            with self.subTest(size=size):
                self.slicer_posts.clear()
                self.dfm_calls.clear()
                self.size = size
                res = await self._calculate()
                self.assertEqual(res.status_code, 200, res.text)
                self._slicer_got_bytes()
                self.assertIsNone(self.dfm_calls[0]["storage_key"])
                self.storage.resolve_readable.assert_not_called()

    async def test_one_byte_over_31_mib_goes_by_key(self):
        self.size = FORWARD_MAX_BYTES + 1
        res = await self._calculate()
        self.assertEqual(res.status_code, 200, res.text)
        self._slicer_got_key(QUOTE_KEY)

    async def test_a_stored_object_of_31_mib_or_less_goes_as_bytes(self):
        self.size = None  # unknown on the row: the stored size decides
        self.stored = (QUOTE_KEY, 1_000)
        res = await self._calculate()
        self.assertEqual(res.status_code, 200, res.text)
        self._slicer_got_bytes()

    async def test_the_slice_cache_key_is_the_same_by_key_or_by_bytes(self):
        from app.services import slice_cache
        self.size = 40_000_000
        res = await self._calculate()
        self.assertEqual(res.status_code, 200)
        data = dict(self.slicer_posts[0]["data"])
        data.pop("storageKey")
        self.assertEqual(slice_cache.key_for(SHA, data), slice_cache.key_for(hashlib.sha256(STL).hexdigest(), data))


class FlagOffIsMain(PricingHarness):
    """ENGINES_READ_FROM_STORAGE off: bytes, and the 31 MiB cut-off, as on main."""

    async def asyncSetUp(self):
        await super().asyncSetUp()
        self.env = STORAGE_OFF
        self.provider = "gcs"

    async def test_31_mib_is_sent_as_bytes(self):
        self.size = FORWARD_MAX_BYTES
        res = await self._calculate()
        self.assertEqual(res.status_code, 200, res.text)
        self._slicer_got_bytes()
        self.assertIsNone(self.dfm_calls[0]["storage_key"])
        self.storage.resolve_readable.assert_not_called()

    async def test_one_byte_over_31_mib_goes_to_our_team_unread(self):
        self.size = FORWARD_MAX_BYTES + 1
        res = await self._calculate()
        self._assert_large_file(res, FORWARD_MAX_BYTES + 1)
        self.assertIn("31 MiB", res.json()["detail"]["reason"])
        self.assertFalse(self._downloaded())

    async def test_a_40_mb_file_goes_to_our_team_unread(self):
        self.size = 40_000_000
        res = await self._calculate()
        self._assert_large_file(res, FORWARD_MAX_BYTES + 1)
        self.assertFalse(self._downloaded())

    async def test_unset_flag_is_off(self):
        self.env = {}
        with patch.dict(os.environ, {}, clear=False):
            os.environ.pop("ENGINES_READ_FROM_STORAGE", None)
            self.size = 40_000_000
            res = await self._calculate()
        self._assert_large_file(res, FORWARD_MAX_BYTES + 1)

    async def test_flag_on_with_local_storage_sends_bytes(self):
        self.env = STORAGE_ON
        self.provider = "local"
        self.size = 1_000
        res = await self._calculate()
        self.assertEqual(res.status_code, 200, res.text)
        self._slicer_got_bytes()
        self.storage.resolve_readable.assert_not_called()

    async def test_flag_on_with_a_legacy_flat_key_sends_bytes(self):
        self.env = STORAGE_ON
        self.file_url = "http://t/api/files/3f2a9c.stl"
        self.stored = ("3f2a9c.stl", None)
        self.size = 1_000
        res = await self._calculate()
        self.assertEqual(res.status_code, 200, res.text)
        self._slicer_got_bytes()

    async def test_bytes_larger_than_the_row_says_are_never_sent(self):
        self.size = 1_000  # wrong: the real file is over 31 MiB
        self.content = b"\0" * (FORWARD_MAX_BYTES + 1)
        res = await self._calculate()
        self._assert_large_file(res, FORWARD_MAX_BYTES + 1)
        self.assertEqual(self.dfm_calls, [])


class BlockedPartIsStillPriced(PricingHarness):
    """DFM and the slice still run together, as on main: a part DFM blocks
    gets the 200 with its real price, score and block, and its quote line
    carries the DFM report (the review flow reads both)."""

    async def test_blocked_part_gets_a_price_a_score_and_a_quote_line(self):
        self.dfm = BLOCKED
        res = await self._calculate()
        self.assertEqual(res.status_code, 200, res.text)
        body = res.json()
        self.assertEqual(body["dfmVerdict"], "block")
        self.assertEqual(body["dfmScore"], 10)
        self.assertGreater(body["unit_price"], 0)
        self.assertEqual(len(self.slicer_posts), 1)
        created = self.db.quotelineitem.create.call_args.kwargs["data"]
        self.assertEqual(created["dfmVerdict"], "block")
        self.assertIn("dfmAnalysisJson", created)

    async def test_slicer_and_dfm_overlap(self):
        self.dfm = CLEAN
        res = await self._calculate()
        self.assertEqual(res.status_code, 200, res.text)
        # The slice starts before DFM finishes (the fake DFM takes 50 ms).
        self.assertLess(self.events.index("slicer"), self.events.index("dfm-end"))


class DfmCannotReadStorage(PricingHarness):
    """Flag on, a file over 31 MiB, but DFM can't read the key (pin not
    bumped, bucket or internal key missing): the part goes to staff."""

    async def asyncSetUp(self):
        await super().asyncSetUp()
        self.env = STORAGE_ON
        self.provider = "gcs"
        self.size = 40_000_000

    async def test_each_storage_failure_goes_to_our_team(self):
        for reason in ("STORAGE_KEY_UNSUPPORTED", "STORAGE_KEY_FORBIDDEN", "STORAGE_UNAVAILABLE", "STORAGE_OBJECT_MISSING"):
            with self.subTest(reason=reason):
                self.dfm_calls.clear()
                self.dfm = DfmStorageReadFailed("DFM could not read it", reason)
                res = await self._calculate()
                self.assertEqual(res.status_code, 422, res.text)
                detail = res.json()["detail"]
                self.assertEqual(detail["code"], "LARGE_FILE")
                self.assertEqual(detail["message"], LARGE_FILE_MESSAGE)
                self.assertEqual(len(self.dfm_calls), 1)  # never resent as bytes
                self.db.quotelineitem.create.assert_not_called()

    async def test_an_ordinary_dfm_failure_still_prices(self):
        self.dfm = RuntimeError("DFM service returned 500")
        res = await self._calculate()
        self.assertEqual(res.status_code, 200, res.text)
        self.assertEqual(res.json()["dfmVerdict"], "consult")
        self._slicer_got_key(QUOTE_KEY)


class SlicerStorageErrors(PricingHarness):
    """The slicer can't read the key: staff price it, and the slicer's
    breaker is not touched (the slicer itself is up)."""

    async def asyncSetUp(self):
        await super().asyncSetUp()
        self.env = STORAGE_ON
        self.provider = "gcs"
        self.size = 40_000_000

    def _failures(self):
        return self.breaker._consecutive_failures

    async def _assert_staff_not_outage(self, status_code, body, times=1):
        self.slicer_status, self.slicer_json = status_code, body
        for _ in range(times):
            res = await self._calculate()
            self.assertEqual(res.status_code, 422, res.text)
            detail = res.json()["detail"]
            self.assertEqual(detail["code"], "LARGE_FILE")
            self.assertEqual(detail["message"], LARGE_FILE_MESSAGE)
            self.assertNotIn("Field required", res.text)
        self.assertEqual(self._failures(), 0)
        self.breaker.before_call()  # still closed
        self.db.quotelineitem.create.assert_not_called()

    async def test_an_old_slicer_without_storagekey_gives_large_file_not_field_required(self):
        await self._assert_staff_not_outage(
            422, {"detail": [{"type": "missing", "loc": ["body", "file"], "msg": "Field required"}]})

    async def test_gcs_bucket_missing_on_the_slicer_doesnt_trip_the_breaker(self):
        await self._assert_staff_not_outage(
            503, {"error_code": "STORAGE_UNAVAILABLE", "detail": "Could not read the file from storage. Try again shortly."},
            times=4)  # over the breaker's threshold of 3

    async def test_missing_object_goes_to_our_team(self):
        await self._assert_staff_not_outage(
            404, {"error_code": "STORAGE_OBJECT_MISSING", "detail": "No stored file under that storageKey."})

    async def test_a_plain_slicer_5xx_is_still_an_outage(self):
        self.slicer_status = 503
        self.slicer_json = {"detail": "Service Unavailable"}
        res = await self._calculate()
        self.assertGreaterEqual(res.status_code, 500)
        self.assertEqual(self._failures(), 1)

    async def test_slicer_size_cap_below_the_threshold_goes_to_our_team(self):
        self.slicer_status = 413
        self.slicer_json = {"error_code": "FILE_TOO_LARGE", "detail": "File exceeds the 30MB limit.",
                            "measured_values": {"file_size_bytes": 40_000_000}}
        res = await self._calculate()
        self.assertEqual(res.status_code, 422, res.text)
        detail = res.json()["detail"]
        self.assertEqual(detail["code"], "LARGE_FILE")
        self.assertEqual(detail["sizeBytes"], 40_000_000)


class UploadConfig(unittest.IsolatedAsyncioTestCase):

    async def _config(self, env, provider="gcs"):
        storage = MagicMock()
        storage.provider_name = provider
        with patch.dict(os.environ, env), patch("app.api.routes.direct_upload.storage_service", storage):
            async with AsyncClient(transport=ASGITransport(app=app), base_url="http://t") as client:
                res = await client.get("/api/upload/config")
        self.assertEqual(res.status_code, 200)
        return res.json()

    async def test_engines_reading_storage_auto_price_up_to_50_mb(self):
        body = await self._config({**STORAGE_ON, "AUTO_PRICE_MAX_BYTES": ""})
        self.assertEqual(body["autoPriceMaxBytes"], 50_000_000)

    async def test_flag_off_auto_price_stops_where_main_did(self):
        body = await self._config(STORAGE_OFF)
        self.assertEqual(body["autoPriceMaxBytes"], FORWARD_MAX_BYTES + 1)
        self.assertEqual(body["forwardMaxBytes"], FORWARD_MAX_BYTES)

    async def test_flag_on_with_local_storage_is_still_bytes(self):
        body = await self._config(STORAGE_ON, provider="local")
        self.assertEqual(body["autoPriceMaxBytes"], FORWARD_MAX_BYTES + 1)

    async def test_configured_threshold_is_reported(self):
        body = await self._config({**STORAGE_ON, "AUTO_PRICE_MAX_BYTES": "45000000"})
        self.assertEqual(body["autoPriceMaxBytes"], 45_000_000)


class DfmClientStorageKey(unittest.IsolatedAsyncioTestCase):
    """app/services/dfm_engine.py with a storage key."""

    def setUp(self):
        from app.services.dfm_engine import clear_dfm_cache
        clear_dfm_cache()

    @staticmethod
    def _response(status, body):
        resp = MagicMock(status_code=status)
        resp.json.return_value = body
        resp.text = str(body)
        return resp

    async def test_sends_the_key_and_no_file(self):
        from app.services.dfm_engine import analyze_raw_with_dfm_engine
        with patch("httpx.AsyncClient.post", new=AsyncMock(return_value=self._response(200, {"score": 90}))) as post, \
             patch("app.services.dfm_engine.get_cloud_run_identity_token", return_value=None):
            await analyze_raw_with_dfm_engine(STL, "part.stl", storage_key=QUOTE_KEY)
        kwargs = post.call_args.kwargs
        self.assertIsNone(kwargs["files"])
        self.assertEqual(kwargs["data"]["storageKey"], QUOTE_KEY)

    async def test_without_a_key_sends_the_file_as_before(self):
        from app.services.dfm_engine import analyze_raw_with_dfm_engine
        with patch("httpx.AsyncClient.post", new=AsyncMock(return_value=self._response(200, {"score": 90}))) as post, \
             patch("app.services.dfm_engine.get_cloud_run_identity_token", return_value=None):
            await analyze_raw_with_dfm_engine(STL, "part.stl")
        kwargs = post.call_args.kwargs
        self.assertIn("file", kwargs["files"])
        self.assertNotIn("storageKey", kwargs["data"])

    async def test_storage_failures_are_not_a_dfm_outage(self):
        from app.services.dfm_engine import DFM_SERVICE_BREAKER, analyze_raw_with_dfm_engine
        cases = {
            "STORAGE_KEY_UNSUPPORTED": self._response(422, {"detail": [{"type": "missing", "loc": ["body", "file"], "msg": "Field required"}]}),
            "STORAGE_KEY_FORBIDDEN": self._response(403, {"detail": "storageKey is accepted only from the Fracktal backend.", "error_code": "STORAGE_KEY_FORBIDDEN"}),
            "STORAGE_UNAVAILABLE": self._response(503, {"detail": "Could not read the file from storage. Try again shortly.", "error_code": "STORAGE_UNAVAILABLE"}),
            "STORAGE_OBJECT_MISSING": self._response(404, {"detail": "No stored file under that storageKey.", "error_code": "STORAGE_OBJECT_MISSING"}),
        }
        for reason, resp in cases.items():
            with self.subTest(reason=reason), \
                 patch("httpx.AsyncClient.post", new=AsyncMock(return_value=resp)), \
                 patch("app.services.dfm_engine.get_cloud_run_identity_token", return_value=None), \
                 patch.object(DFM_SERVICE_BREAKER, "record_failure") as failure:
                with self.assertRaises(DfmStorageReadFailed) as ctx:
                    await analyze_raw_with_dfm_engine(STL, "part.stl", storage_key=QUOTE_KEY)
                self.assertEqual(ctx.exception.reason, reason)
                failure.assert_not_called()

    async def test_a_plain_dfm_5xx_is_still_an_outage(self):
        from app.services.dfm_engine import DFM_SERVICE_BREAKER, analyze_raw_with_dfm_engine
        resp = self._response(503, {"detail": "Service Unavailable"})
        with patch("httpx.AsyncClient.post", new=AsyncMock(return_value=resp)), \
             patch("app.services.dfm_engine.get_cloud_run_identity_token", return_value=None), \
             patch.object(DFM_SERVICE_BREAKER, "record_failure") as failure:
            with self.assertRaises(RuntimeError) as ctx:
                await analyze_raw_with_dfm_engine(STL, "part.stl", storage_key=QUOTE_KEY)
        self.assertNotIsInstance(ctx.exception, DfmStorageReadFailed)
        failure.assert_called_once()


class DfmTriangleCapEnv(unittest.TestCase):
    """DFM_MAX_LOAD_TRIANGLES lets a person send DFM meshes up to its own
    load ceiling (DFM-Engine simplifies over 250k); unset, main's 250k."""

    def _cap(self, env):
        from app.services.dfm_engine import _dfm_max_triangles_from_env
        keys = ("DFM_MAX_LOAD_TRIANGLES", "DFM_MAX_TRIANGLES")
        with patch.dict(os.environ, {}):
            for k in keys:
                os.environ.pop(k, None)
            os.environ.update(env)
            return _dfm_max_triangles_from_env()

    def test_default_is_250k(self):
        self.assertEqual(self._cap({}), 250_000)

    def test_old_name_still_read(self):
        self.assertEqual(self._cap({"DFM_MAX_TRIANGLES": "300000"}), 300_000)

    def test_load_ceiling_wins(self):
        self.assertEqual(self._cap({"DFM_MAX_LOAD_TRIANGLES": "1500000", "DFM_MAX_TRIANGLES": "250000"}), 1_500_000)


if __name__ == "__main__":
    unittest.main()
