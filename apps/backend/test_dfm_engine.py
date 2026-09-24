import unittest
from unittest.mock import patch, AsyncMock
from app.services.dfm_engine import analyze_with_dfm_engine

class TestDfmEngine(unittest.IsolatedAsyncioTestCase):
    async def test_analyze_with_dfm_engine_passes_process_family(self):
        # We want to intercept the httpx.AsyncClient.post call
        # and verify that processFamily is in the `data` payload.
        
        with patch("httpx.AsyncClient.post") as mock_post:
            # Set up the mock response to simulate a successful DFM engine response
            from unittest.mock import MagicMock
            mock_response = AsyncMock()
            mock_response.status_code = 200
            mock_response.json = MagicMock(return_value={
                "score": 100,
                "mesh_integrity": {"is_manifold": True},
                "wall_thickness": {"thin_wall_percentage": 0.0},
                "overhang": {"overhang_percentage": 0.0},
                "cavity": {"total_trapped_volume_mm3": 0.0},
                "recommendations": [],
                "process_family": "sls",
                "fdm_approximation_note": "Note: Automatic DFM checks for non-FDM processes are not yet supported."
            })
            mock_post.return_value = mock_response

            # Call the engine
            await analyze_with_dfm_engine(
                content=b"dummy",
                filename="dummy.stl",
                process_family="sls"
            )
            
            # Verify post was called
            mock_post.assert_called_once()
            
            # Check kwargs
            _, kwargs = mock_post.call_args
            
            # `data` should contain the processFamily field
            self.assertIn("data", kwargs)
            self.assertEqual(kwargs["data"].get("processFamily"), "sls")

if __name__ == "__main__":
    unittest.main()

