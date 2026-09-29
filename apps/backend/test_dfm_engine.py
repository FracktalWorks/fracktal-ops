import unittest
from unittest.mock import patch, AsyncMock, MagicMock
from app.services.dfm_engine import analyze_with_dfm_engine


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


if __name__ == "__main__":
    unittest.main()
