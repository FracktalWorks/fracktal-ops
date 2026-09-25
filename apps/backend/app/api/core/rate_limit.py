import os
import time
import logging
import asyncio
from typing import Optional
from fastapi import Request, HTTPException, status, Depends
import redis.asyncio as redis_async
import redis.exceptions

logger = logging.getLogger("uvicorn")

REDIS_URL = os.getenv("REDIS_URL", "redis://localhost:6379")
# Fail-closed policy: tight timeouts (300ms) so an outage degrades to 503 quickly
redis_client = redis_async.from_url(
    REDIS_URL,
    decode_responses=True,
    socket_timeout=0.3,
    socket_connect_timeout=0.3
)

async def check_compute_rate_limit(
    request: Request,
):
    """
    Redis-backed token bucket rate limiter for heavy compute endpoints
    (Issue #199). Limits to 10 requests per minute per User ID or IP.
    
    Fail-closed policy: If Redis is unreachable, this blocks the request
    (503 Service Unavailable) rather than failing open, preventing an
    unbounded compute-exhaustion attack from slipping through during an
    infrastructure hiccup.
    """
    # Import locally to avoid circular dependencies (auth imports db, etc.)
    from app.api.routes.auth import get_current_user_optional
    
    current_user = await get_current_user_optional(request)
    if current_user and "id" in current_user:
        key = f"rate_limit:compute:user:{current_user['id']}"
    else:
        client_ip = request.client.host if request.client else "unknown"
        key = f"rate_limit:compute:ip:{client_ip}"
        
    limit = 10
    window = 60
    
    try:
        now = time.time()
        pipeline = redis_client.pipeline(transaction=True)
        pipeline.zremrangebyscore(key, 0, now - window)
        pipeline.zcard(key)
        pipeline.zadd(key, {str(now): now})
        pipeline.expire(key, window)
        
        # Execute the pipeline with a hard asyncio timeout as well, just in case
        # the socket timeout doesn't catch everything immediately.
        results = await asyncio.wait_for(pipeline.execute(), timeout=0.5)
        
        request_count = results[1]
        if request_count >= limit:
            raise HTTPException(
                status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                detail="Too many requests to compute endpoints. Try again later."
            )
    except HTTPException:
        raise
    except (redis.exceptions.RedisError, asyncio.TimeoutError, Exception) as e:
        logger.error(f"Redis rate limit check failed: {e}")
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Service temporarily unavailable. Please try again later."
        )
