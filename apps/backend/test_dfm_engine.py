import unittest
from unittest.mock import patch, AsyncMock, MagicMock
from app.services.dfm_engine import analyze_with_dfm_engine, clear_dfm_cache


def _make_mock_response(score: int = 100) -> AsyncMock:
    """Returns a minimal mock httpx response that adapt_dfm_response_to_legacy_shape
    can process without raising."""
    mock_response = AsyncMock()
    mock_response.status_code = 200
    mock_response.json = MagicMock(return_value={
        "score": score,
        "mesh_integrity": {"is_manifold": True},
        "wall_thickness": {"thin_wall_percentage": 0.0},
        "overhang": {"overhang_percentage": 0.0},
        "cavity": {"total_trapped_volume_mm3": 0.0},
        "recommendations": [],
        "process_family": "fdm",
        "fdm_approximation_note": None,
    })
    return mock_response


class TestDfmEngine(unittest.IsolatedAsyncioTestCase):

    def setUp(self):
        clear_dfm_cache()  # each test asserts on a real engine call

    async def test_analyze_with_dfm_engine_passes_process_family(self):
        """Pre-existing: processFamily is forwarded when supplied."""
        with patch("httpx.AsyncClient.post") as mock_post:
            mock_post.return_value = _make_mock_response()
            await analyze_with_dfm_engine(
                content=b"dummy",
                filename="dummy.stl",
                process_family="sls",
            )
            mock_post.assert_called_once()
            _, kwargs = mock_post.call_args
            self.assertIn("data", kwargs)
            self.assertEqual(kwargs["data"].get("processFamily"), "sls")

    # ── Fix: overhang/thin-wall omitted when not set by admin DfmRule ─────────

    async def test_no_explicit_thresholds_when_none_given(self):
        """The core fix: when pricing.py has no matching DfmRule for overhang/
        thin_wall (both arrive as None), dfm_engine must NOT send those fields
        in the form body — apps/dfm must be free to resolve from materialKey."""
        with patch("httpx.AsyncClient.post") as mock_post:
            mock_post.return_value = _make_mock_response()
            await analyze_with_dfm_engine(
                content=b"dummy",
                filename="dummy.stl",
                overhang_threshold=None,
                thin_wall_limit=None,
                material_key="tpu",
                process_family="fdm",
            )
            mock_post.assert_called_once()
            _, kwargs = mock_post.call_args
            data = kwargs["data"]
            self.assertNotIn(
                "overhangThreshold", data,
                "overhangThreshold must be omitted when None so materialKey can drive resolution",
            )
            self.assertNotIn(
                "thinWallLimit", data,
                "thinWallLimit must be omitted when None so materialKey can drive resolution",
            )
            # materialKey must still be forwarded
            self.assertEqual(data.get("materialKey"), "tpu")

    async def test_explicit_thresholds_sent_when_admin_rule_sets_them(self):
        """When an admin DfmRule provides explicit values, they ARE sent and
        take precedence (admin overrides material — unchanged behaviour)."""
        with patch("httpx.AsyncClient.post") as mock_post:
            mock_post.return_value = _make_mock_response()
            await analyze_with_dfm_engine(
                content=b"dummy",
                filename="dummy.stl",
                overhang_threshold=50.0,
                thin_wall_limit=1.5,
                material_key="pla",
                process_family="fdm",
            )
            mock_post.assert_called_once()
            _, kwargs = mock_post.call_args
            data = kwargs["data"]
            self.assertEqual(data.get("overhangThreshold"), "50.0")
            self.assertEqual(data.get("thinWallLimit"), "1.5")

    async def test_material_key_none_when_no_match(self):
        """material_key must be None (not 'PLA') when no material is matched —
        pricing.py removed the hardcoded 'PLA' sentinel. apps/dfm should fall
        through to processFamily → global default, not PLA physics."""
        with patch("httpx.AsyncClient.post") as mock_post:
            mock_post.return_value = _make_mock_response()
            await analyze_with_dfm_engine(
                content=b"dummy",
                filename="dummy.stl",
                material_key=None,
                process_family="sls",
            )
            mock_post.assert_called_once()
            _, kwargs = mock_post.call_args
            data = kwargs["data"]
            # None values are filtered out by the engine; materialKey must be absent
            self.assertNotIn(
                "materialKey", data,
                "materialKey must not appear in the form body when no material matched",
            )


class TestDfmTriangleCap(unittest.IsolatedAsyncioTestCase):

    def setUp(self):
        clear_dfm_cache()  # each test asserts on a real engine call
    """#203: a legal 996k-triangle upload OOM-killed DFM. The backend applies
    DFM's own cap (not the slicer's 3M) and never sends it such a file."""

    @staticmethod
    def _binary_stl(triangles: int) -> bytes:
        import struct
        return b"\x00" * 80 + struct.pack("<I", triangles) + b"\x00" * (50 * triangles)

    async def test_over_the_dfm_cap_is_not_sent_to_dfm(self):
        from app.services.dfm_engine import DFM_MAX_TRIANGLES, DfmComplexityNotice
        with patch("httpx.AsyncClient.post") as mock_post:
            with self.assertRaises(DfmComplexityNotice) as ctx:
                await analyze_with_dfm_engine(content=self._binary_stl(DFM_MAX_TRIANGLES + 1), filename="big.stl")
            mock_post.assert_not_called()
        self.assertIn("limit", str(ctx.exception))
        self.assertEqual(ctx.exception.code, "DFM_TRIANGLE_LIMIT")
        self.assertEqual(ctx.exception.triangle_count, DFM_MAX_TRIANGLES + 1)
        self.assertEqual(ctx.exception.limit, DFM_MAX_TRIANGLES)
        self.assertTrue(ctx.exception.requires_manual_review)
        self.assertIsInstance(ctx.exception, RuntimeError)

    async def test_at_the_cap_is_sent(self):
        from app.services.dfm_engine import DFM_MAX_TRIANGLES
        with patch("httpx.AsyncClient.post") as mock_post:
            mock_post.return_value = _make_mock_response()
            await analyze_with_dfm_engine(content=self._binary_stl(DFM_MAX_TRIANGLES), filename="ok.stl")
            mock_post.assert_called_once()

    def test_cap_can_trip_on_a_legal_upload(self):
        """The 30 MB upload cap allows ~600k binary triangles; a cap at or above
        that (like the slicer's 3M) protects DFM from nothing."""
        from app.services.dfm_engine import DFM_MAX_TRIANGLES
        from app.api.core.upload_limits import MAX_UPLOAD_BYTES
        self.assertLess(DFM_MAX_TRIANGLES, (MAX_UPLOAD_BYTES - 84) // 50 // 2)


if __name__ == "__main__":
    unittest.main()
