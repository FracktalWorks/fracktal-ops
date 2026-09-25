import asyncio
import unittest
from unittest.mock import patch, MagicMock
from fastapi import Request, HTTPException, status

from app.api.core.rate_limit import check_compute_rate_limit
import redis.exceptions

class TestComputeRateLimit(unittest.IsolatedAsyncioTestCase):

    async def test_compute_rate_limit_redis_down(self):
        """
        Test that the rate limiter fails closed (returns 503) when Redis is down
        or unreachable, to prevent an attack from bypassing the limit during an outage.
        """
        request = MagicMock(spec=Request)
        request.client.host = "127.0.0.1"

        with patch("app.api.core.rate_limit.redis_client.pipeline") as mock_pipeline:
            # Simulate a Redis connection error
            mock_pipeline.side_effect = redis.exceptions.ConnectionError("Redis is down")
            
            with self.assertRaises(HTTPException) as context:
                await check_compute_rate_limit(request)
                
            self.assertEqual(context.exception.status_code, status.HTTP_503_SERVICE_UNAVAILABLE)
            self.assertIn("temporarily unavailable", str(context.exception.detail))

    async def test_compute_rate_limit_timeout(self):
        """
        Test that the rate limiter fails closed (returns 503) when Redis hangs
        and asyncio.wait_for times out.
        """
        request = MagicMock(spec=Request)
        request.client.host = "127.0.0.1"

        with patch("app.api.core.rate_limit.redis_client.pipeline") as mock_pipeline:
            # Simulate pipeline execution taking too long
            mock_exec = MagicMock()
            async def slow_execute():
                await asyncio.sleep(2.0)
                return [0, 0, 0, 0]
            
            mock_exec.execute = slow_execute
            mock_pipeline.return_value = mock_exec
            
            with self.assertRaises(HTTPException) as context:
                await check_compute_rate_limit(request)
                
            self.assertEqual(context.exception.status_code, status.HTTP_503_SERVICE_UNAVAILABLE)

    async def test_compute_rate_limit_success_and_block(self):
        """
        Test that the token bucket allows N requests and rejects the N+1th request
        with a 429 Too Many Requests.
        """
        request = MagicMock(spec=Request)
        request.client.host = "192.168.1.100"

        with patch("app.api.core.rate_limit.redis_client.pipeline") as mock_pipeline:
            mock_exec = MagicMock()
            
            # Simulate 9 requests (allowed)
            async def fast_execute_allowed():
                return [0, 9, 0, 0] # 2nd item in pipeline result is the zcard count
                
            mock_exec.execute = fast_execute_allowed
            mock_pipeline.return_value = mock_exec
            
            # Should not raise
            await check_compute_rate_limit(request)
            
            # Simulate 10 requests (limit reached, rejected)
            async def fast_execute_blocked():
                return [0, 10, 0, 0]
                
            mock_exec.execute = fast_execute_blocked
            mock_pipeline.return_value = mock_exec
            
            with self.assertRaises(HTTPException) as context:
                await check_compute_rate_limit(request)
                
            self.assertEqual(context.exception.status_code, status.HTTP_429_TOO_MANY_REQUESTS)
