import asyncio
import unittest
from unittest.mock import patch, MagicMock
from fastapi import Request, HTTPException, status

from app.api.core.rate_limit import ComputeRateLimit, _request_counts

class TestComputeRateLimit(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        # Clear the in-memory store before each test
        _request_counts.clear()

    @patch("app.api.core.rate_limit.get_config")
    @patch("app.api.routes.auth.get_current_user_optional")
    async def test_compute_rate_limit_fail_open(self, mock_auth, mock_get_config):
        """
        Test that the rate limiter fails OPEN (allows request) when an error occurs,
        since it uses an in-memory dictionary.
        """
        request = MagicMock(spec=Request)
        request.client.host = "127.0.0.1"
        mock_auth.return_value = None

        # Simulate an exception in the get_config call
        mock_get_config.side_effect = Exception("Config service is down")
        
        limiter = ComputeRateLimit("upload", 60)
        
        # Should NOT raise an exception, meaning it fails open and lets the request through
        try:
            await limiter(request)
        except HTTPException:
            self.fail("Limiter raised HTTPException instead of failing open!")
        except Exception:
            self.fail("Limiter raised internal exception instead of failing open!")

    @patch("app.api.core.rate_limit.get_config")
    @patch("app.api.routes.auth.get_current_user_optional")
    async def test_compute_rate_limit_success_and_block_calculate(self, mock_auth, mock_get_config):
        """
        Test the 'calculate' budget (20 requests/min).
        Allows 19, fails on 20th if it hits the limit.
        """
        request = MagicMock(spec=Request)
        request.client.host = "192.168.1.100"
        mock_auth.return_value = None

        mock_get_config.return_value = {"settings": {"rate_limit_compute_calculate": 20}}
        limiter = ComputeRateLimit("calculate", 20)

        # Simulate 20 fast requests
        for _ in range(20):
            await limiter(request)
            
        # 21st request should hit the limit since array size will become 20
        with self.assertRaises(HTTPException) as context:
            await limiter(request)
            
        self.assertEqual(context.exception.status_code, status.HTTP_429_TOO_MANY_REQUESTS)

    @patch("app.api.core.rate_limit.get_config")
    @patch("app.api.routes.auth.get_current_user_optional")
    async def test_compute_rate_limit_success_and_block_upload(self, mock_auth, mock_get_config):
        """
        Test the 'upload' budget (60 requests/min).
        """
        request = MagicMock(spec=Request)
        request.client.host = "192.168.1.100"
        mock_auth.return_value = None

        mock_get_config.return_value = {"settings": {"rate_limit_compute_upload": 60}}
        limiter = ComputeRateLimit("upload", 60)

        # Simulate 60 fast requests
        for _ in range(60):
            await limiter(request)
            
        # 61st request should raise 429
        with self.assertRaises(HTTPException) as context:
            await limiter(request)
            
        self.assertEqual(context.exception.status_code, status.HTTP_429_TOO_MANY_REQUESTS)

    @patch("app.api.core.rate_limit.get_config")
    @patch("app.api.routes.auth.get_current_user_optional")
    async def test_staff_are_not_rate_limited(self, mock_auth, mock_get_config):
        """A multi-part internal quote runs one /calculate per part; staff
        must never be 429'd by a budget sized for anonymous traffic."""
        request = MagicMock(spec=Request)
        request.client.host = "10.0.0.1"
        mock_get_config.return_value = {"settings": {"rate_limit_compute_calculate": 2}}
        limiter = ComputeRateLimit("calculate", 2)
        for role in ("internal", "admin"):
            mock_auth.return_value = {"id": f"staff-{role}", "role": role}
            for _ in range(10):
                await limiter(request)

    @patch("app.api.core.rate_limit.get_config")
    @patch("app.api.routes.auth.get_current_user_optional")
    async def test_idle_keys_are_swept(self, mock_auth, mock_get_config):
        """Every distinct caller used to keep an entry forever (unbounded
        memory on a public endpoint); idle keys must be dropped."""
        import app.api.core.rate_limit as rl
        mock_auth.return_value = None
        mock_get_config.return_value = {"settings": {}}
        limiter = ComputeRateLimit("upload", 60)
        request = MagicMock(spec=Request)
        with patch("app.api.core.rate_limit.time.time", return_value=1_000.0):
            for i in range(50):
                request.client.host = f"198.51.100.{i}"
                await limiter(request)
        self.assertEqual(len(_request_counts), 50)
        rl._last_sweep = 0.0
        with patch("app.api.core.rate_limit.time.time", return_value=1_000.0 + 3600):
            request.client.host = "203.0.113.1"
            await limiter(request)
        self.assertEqual(list(_request_counts), ["upload:ip:203.0.113.1"])
