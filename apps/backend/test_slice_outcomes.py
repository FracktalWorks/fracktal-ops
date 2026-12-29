"""#232: a slicer timeout on one part is an engineer-review outcome, not an
outage -- no breaker failure, no raw CuraEngine detail for the customer, and
no second full slice of the same part with the same settings."""
import os
import unittest
from contextlib import ExitStack
from unittest.mock import AsyncMock, MagicMock, patch

os.environ.setdefault("JWT_SECRET_KEY", "ci-test-secret-not-for-production-use")

from fastapi import HTTPException  # noqa: E402

from app.services import slice_outcomes  # noqa: E402
from app.services.slice_outcomes import TooComplexMemo, part_key  # noqa: E402


class Memo(unittest.TestCase):
    def test_remembers_until_the_ttl_passes(self):
        now = [0.0]
        memo = TooComplexMemo(ttl_s=10, clock=lambda: now[0])
        memo.remember("a")
        self.assertTrue(memo.seen("a"))
        now[0] = 11
        self.assertFalse(memo.seen("a"))

    def test_is_bounded(self):
        now = [0.0]
        memo = TooComplexMemo(max_entries=2, clock=lambda: now[0])
        for k in ("a", "b", "c"):
            now[0] += 1
            memo.remember(k)
        self.assertFalse(memo.seen("a"))
        self.assertTrue(memo.seen("b") and memo.seen("c"))

    def test_key_depends_on_settings_not_their_order(self):
        self.assertEqual(part_key("h", {"a": 1, "b": 2}), part_key("h", {"b": 2, "a": 1}))
        self.assertNotEqual(part_key("h", {"supportEnabled": "true"}), part_key("h", {"supportEnabled": "false"}))


async def _no_rate_limit(self, request):
    return None


class PricingRoute(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        slice_outcomes.TOO_COMPLEX = TooComplexMemo()

    async def _calculate(self, stack, mock_post):
        from app.api.routes.pricing import PriceRequest, calculate_price_endpoint
        mock_db = stack.enter_context(patch("app.api.routes.pricing.db"))
        f = MagicMock(id="00000000-0000-0000-0000-000000000001", originalName="organic.stl",
                      geometryHash="hash-1", boundingBoxX=None, boundingBoxY=None, boundingBoxZ=None,
                      fileUrl="gs://b/organic.stl")
        mock_db.uploadedfile.find_first = AsyncMock(return_value=f)
        mock_db.uploadedfile.find_unique = AsyncMock(return_value=f)
        mock_db.machine.find_many = AsyncMock(return_value=[])
        cfg = MagicMock(processes=[MagicMock(id="proc-1", family="FDM")],
                        materials=[MagicMock(id="mat-1", name="PLA", slicerMaterialKey="pla", family="FDM", densityGramsPerCm3=1.24)])
        stack.enter_context(patch("app.services.config.get_config", AsyncMock(return_value=cfg)))
        stack.enter_context(patch("app.api.core.rate_limit.ComputeRateLimit.__call__", new=_no_rate_limit))
        rc = "app.api.routes.pricing.reference_cache."
        stack.enter_context(patch(rc + "get_active_processes", AsyncMock(return_value=cfg.processes)))
        stack.enter_context(patch(rc + "get_active_materials", AsyncMock(return_value=cfg.materials)))
        for name in ("get_active_machine_materials", "get_active_precision_options", "get_active_parameter_sets"):
            stack.enter_context(patch(rc + name, AsyncMock(return_value=[])))
        stack.enter_context(patch("app.api.routes.pricing.run_in_threadpool", AsyncMock(return_value=(b"solid", None, 200))))
        stack.enter_context(patch("app.services.dfm_engine.analyze_with_dfm_engine", AsyncMock(return_value={})))
        stack.enter_context(patch("httpx.AsyncClient.post", mock_post))
        req = PriceRequest(uploadedFileId="00000000-0000-0000-0000-000000000001",
                           config={"materialId": "mat-1", "processId": "proc-1", "supportEnabled": True})
        return await calculate_price_endpoint(req, current_user=None)

    async def test_a_timeout_routes_the_part_to_engineers_and_is_not_resliced(self):
        timeout = MagicMock(status_code=504)
        timeout.json.return_value = {"detail": "CuraEngine did not finish within 180s ... Command: /app/bin/CuraEngine slice ..."}
        mock_post = AsyncMock(return_value=timeout)
        breaker = MagicMock()
        for _ in range(2):
            with ExitStack() as stack:
                stack.enter_context(patch("app.api.routes.pricing.SLICER_SERVICE_BREAKER", breaker))
                with self.assertRaises(HTTPException) as e:
                    await self._calculate(stack, mock_post)
            self.assertEqual(e.exception.status_code, 422)
            self.assertNotIn("CuraEngine", e.exception.detail)
            self.assertNotIn("/tmp/", e.exception.detail)
            self.assertEqual(e.exception.detail, "This model took too long to process. Our engineers will review it.")
        self.assertEqual(mock_post.await_count, 1, "the second attempt must not slice again")
        breaker.record_failure.assert_not_called()

    async def test_a_real_outage_still_counts_toward_the_breaker(self):
        down = MagicMock(status_code=503)
        down.json.return_value = {"detail": "unavailable"}
        breaker = MagicMock()
        with ExitStack() as stack:
            stack.enter_context(patch("app.api.routes.pricing.SLICER_SERVICE_BREAKER", breaker))
            with self.assertRaises(HTTPException) as e:
                await self._calculate(stack, AsyncMock(return_value=down))
        self.assertEqual(e.exception.status_code, 500)
        breaker.record_failure.assert_called_once()


    async def test_support_complexity_422_routes_to_engineers_and_is_not_resliced(self):
        support_complex = MagicMock(status_code=422)
        support_complex.json.return_value = {
            "detail": "This part takes too long to slice automatically with these settings, so it needs a manual review."
        }
        support_complex.headers = {"X-Slicer-Decision": "provisional", "X-Slicer-Reason": "support_complexity"}
        mock_post = AsyncMock(return_value=support_complex)
        breaker = MagicMock()
        for _ in range(2):
            with ExitStack() as stack:
                stack.enter_context(patch("app.api.routes.pricing.SLICER_SERVICE_BREAKER", breaker))
                with self.assertRaises(HTTPException) as e:
                    await self._calculate(stack, mock_post)
            self.assertEqual(e.exception.status_code, 422)
            self.assertEqual(e.exception.detail, "This model took too long to process. Our engineers will review it.")
        self.assertEqual(mock_post.await_count, 1, "the second attempt must not slice again")
        breaker.record_failure.assert_not_called()


    async def test_slicer_error_strips_internal_computer_paths_and_commands(self):
        leaky_500 = MagicMock(status_code=500)
        leaky_500.json.return_value = {
            "detail": "CuraEngine error: crashed\nCommand: /app/bin/CuraEngine slice -v -j /tmp/def.json -l /tmp/slicer_upload_492.stl"
        }
        mock_post = AsyncMock(return_value=leaky_500)
        breaker = MagicMock()
        with ExitStack() as stack:
            stack.enter_context(patch("app.api.routes.pricing.SLICER_SERVICE_BREAKER", breaker))
            with self.assertRaises(HTTPException) as e:
                await self._calculate(stack, mock_post)
        self.assertNotIn("/tmp/", e.exception.detail)
        self.assertNotIn("/app/bin/", e.exception.detail)
        self.assertNotIn("slicer_upload_", e.exception.detail)
        self.assertNotIn("Command:", e.exception.detail)


    async def test_slicer_file_too_large_413_returns_friendly_error_without_tripping_breaker(self):
        too_large = MagicMock(status_code=413)
        too_large.json.return_value = {
            "error_code": "FILE_TOO_LARGE",
            "detail": "File exceeds the 50MB limit.",
        }
        mock_post = AsyncMock(return_value=too_large)
        breaker = MagicMock()
        with ExitStack() as stack:
            stack.enter_context(patch("app.api.routes.pricing.SLICER_SERVICE_BREAKER", breaker))
            with self.assertRaises(HTTPException) as e:
                await self._calculate(stack, mock_post)
        self.assertEqual(e.exception.status_code, 413)
        from app.api.core.upload_limits import FILE_TOO_LARGE_MESSAGE
        self.assertEqual(e.exception.detail, FILE_TOO_LARGE_MESSAGE)
        breaker.record_failure.assert_not_called()

    async def test_slicer_unsupported_format_415_returns_415(self):
        unsupported = MagicMock(status_code=415)
        unsupported.json.return_value = {"detail": "unsupported format"}
        mock_post = AsyncMock(return_value=unsupported)
        breaker = MagicMock()
        with ExitStack() as stack:
            stack.enter_context(patch("app.api.routes.pricing.SLICER_SERVICE_BREAKER", breaker))
            with self.assertRaises(HTTPException) as e:
                await self._calculate(stack, mock_post)
        self.assertEqual(e.exception.status_code, 415)
        self.assertIn("Unsupported 3D file format", e.exception.detail)
        breaker.record_failure.assert_not_called()


if __name__ == "__main__":
    unittest.main()
