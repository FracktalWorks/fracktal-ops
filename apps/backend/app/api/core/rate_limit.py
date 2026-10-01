import time
import logging
import asyncio
from typing import Optional, Dict, List
from fastapi import Request, HTTPException, status
from app.services.config import get_config

logger = logging.getLogger("uvicorn")

# MaxScale=1 Assumption Warning:
# This rate limiter uses an in-memory dictionary because the backend currently 
# runs with maxScale=1 in production (Cloud Run). If the backend is ever scaled 
# out (maxScale > 1) for load reasons, this limiter will silently become per-instance 
# and stop working globally. Before scaling out, this MUST move to Redis/Memorystore 
# or Cloud Armor.
_request_counts: Dict[str, List[float]] = {}
_lock = asyncio.Lock()
_WINDOW_SECONDS = 60.0
# Keys are swept at most this often. Without it, every distinct IP that ever
# called a public compute endpoint kept an entry forever -- unbounded memory
# on a maxScale=1 instance that anyone can reach.
_SWEEP_INTERVAL_SECONDS = 60.0
_last_sweep = 0.0

# Staff build multi-part quotes (one /calculate per part, re-run on every
# config change); a per-minute budget sized for anonymous traffic would 429
# a legitimate 25-part internal quote. Their accounts are the audit trail.
_EXEMPT_ROLES = {"internal", "admin"}


def _sweep(now: float) -> None:
    global _last_sweep
    if now - _last_sweep < _SWEEP_INTERVAL_SECONDS:
        return
    _last_sweep = now
    cutoff = now - _WINDOW_SECONDS
    for stale in [k for k, ts in _request_counts.items() if not ts or ts[-1] <= cutoff]:
        del _request_counts[stale]


class ComputeRateLimit:
    """
    In-memory sliding window rate limiter for compute endpoints.
    Fetches the budget dynamically from EngineSetting via get_config().
    Fail-open policy: If the limiter errors, we log and allow the request.
    """
    def __init__(self, route_type: str, fallback_budget: int):
        self.route_type = route_type
        self.setting_key = f"rate_limit_compute_{route_type}"
        self.fallback_budget = fallback_budget

    async def __call__(self, request: Request):
        # Import locally to avoid circular dependencies (auth imports db, etc.)
        from app.api.routes.auth import get_current_user_optional

        try:
            current_user = await get_current_user_optional(request)
            if current_user and current_user.get("role") in _EXEMPT_ROLES:
                return
            if current_user and "id" in current_user:
                key = f"{self.route_type}:user:{current_user['id']}"
            else:
                client_ip = request.client.host if request.client else "unknown"
                key = f"{self.route_type}:ip:{client_ip}"

            # Fetch config for the dynamic limit
            config = await get_config()
            limit = int(config.get("settings", {}).get(self.setting_key, self.fallback_budget))
            now = time.time()
            cutoff = now - _WINDOW_SECONDS

            async with _lock:
                _sweep(now)
                timestamps = _request_counts.get(key, [])
                valid_timestamps = [t for t in timestamps if t > cutoff]
                _request_counts[key] = valid_timestamps

                if len(valid_timestamps) >= limit:
                    raise HTTPException(
                        status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                        detail="Too many requests to compute endpoints. Try again later."
                    )
                
                valid_timestamps.append(now)

        except HTTPException:
            raise
        except Exception as e:
            logger.error(f"In-memory rate limit check failed (fail-open): {e}")

# Maintain backward compatibility with the old name for any pending PRs, 
# though we will switch to the class-based one.
check_compute_rate_limit = ComputeRateLimit("calculate", 20)
