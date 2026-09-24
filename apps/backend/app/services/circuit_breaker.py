"""
circuit_breaker.py — simple in-memory failure-count/cooldown breaker for
outbound calls to slicer-service and apps/dfm.

Not a generic resilience framework — this exists to catch one specific,
already-observed failure mode (see docs/PROGRESS.md's slicer-service and
DFM incident writeups): a downstream service crashes or goes unreachable,
and every in-flight/new backend request against it then waits out the
full 120-300s httpx timeout one at a time instead of failing fast — a
single hung dependency taking the whole customer-facing flow down with
it. This backend is single-instance (same assumption auth.py's login
rate limiter already makes), so a plain in-memory counter is sufficient;
no distributed coordination needed.

State machine per breaker:
  CLOSED (normal)   -> `failure_threshold` consecutive failures -> OPEN
  OPEN               -> `cooldown_seconds` elapses               -> HALF-OPEN
  HALF-OPEN          -> next call succeeds                        -> CLOSED
  HALF-OPEN          -> next call fails                           -> OPEN (cooldown restarts)

While OPEN, before_call() raises CircuitOpenError immediately (no network
call attempted at all) — this is the "fail fast instead of waiting out
the full timeout" behavior the task asks for. Callers convert that into
whatever error shape they already return (a 503 for a route, an
error-tuple for a best-effort caller) — this module doesn't know or care
about HTTP.
"""

import logging
import time
from threading import Lock
from typing import Optional

logger = logging.getLogger("uvicorn")


class CircuitOpenError(RuntimeError):
    """Raised by CircuitBreaker.before_call() while the breaker is open."""


class CircuitBreaker:
    def __init__(
        self,
        name: str,
        failure_threshold: int = 3,
        cooldown_seconds: float = 30.0,
    ):
        self.name = name
        self.failure_threshold = failure_threshold
        self.cooldown_seconds = cooldown_seconds
        self._lock = Lock()
        self._consecutive_failures = 0
        self._opened_at: Optional[float] = None

    def before_call(self) -> None:
        """Raises CircuitOpenError if the breaker is open and still within
        its cooldown window. Once the cooldown has elapsed, lets exactly
        one "trial" call through (half-open) without resetting state —
        record_success()/record_failure() decide whether that trial
        actually closes or re-opens the breaker."""
        with self._lock:
            if self._opened_at is None:
                return
            elapsed = time.monotonic() - self._opened_at
            if elapsed < self.cooldown_seconds:
                remaining = self.cooldown_seconds - elapsed
                raise CircuitOpenError(
                    f"{self.name} is temporarily unavailable ({self._consecutive_failures} "
                    f"consecutive failures) — failing fast instead of waiting out the full "
                    f"timeout. Retrying automatically in {remaining:.0f}s."
                )
            logger.info(f"{self.name} circuit breaker cooldown elapsed — allowing a trial call through")

    def record_success(self) -> None:
        with self._lock:
            if self._consecutive_failures or self._opened_at is not None:
                logger.info(f"{self.name} circuit breaker recovered — closing")
            self._consecutive_failures = 0
            self._opened_at = None

    def record_failure(self) -> None:
        with self._lock:
            self._consecutive_failures += 1
            if self._opened_at is not None:
                # Trial call during half-open failed again — restart the cooldown clock.
                self._opened_at = time.monotonic()
                logger.error(
                    f"{self.name} circuit breaker trial call failed — reopening for another "
                    f"{self.cooldown_seconds:.0f}s"
                )
            elif self._consecutive_failures >= self.failure_threshold:
                self._opened_at = time.monotonic()
                logger.error(
                    f"{self.name} circuit breaker OPENED after {self._consecutive_failures} "
                    f"consecutive failures — failing fast for the next {self.cooldown_seconds:.0f}s"
                )

    @property
    def is_open(self) -> bool:
        with self._lock:
            if self._opened_at is None:
                return False
            return (time.monotonic() - self._opened_at) < self.cooldown_seconds


# Process-wide, one breaker per downstream service — shared across every
# call site that talks to that service (upload.py's preview call,
# pricing.py's pricing-determining call, and slicer.py's cached-proxy
# route all hit the same slicer-service; dfm_engine.py is the single DFM
# call site). Sharing state across call sites is the point: if
# slicer-service is down, EVERY caller should fail fast together, not
# just the one that happened to notice first.
SLICER_SERVICE_BREAKER = CircuitBreaker(name="slicer-service", failure_threshold=3, cooldown_seconds=30.0)
DFM_SERVICE_BREAKER = CircuitBreaker(name="DFM service", failure_threshold=3, cooldown_seconds=30.0)
# apps/estimator — /pricing/calculate's single estimate call (FC-5/E11).
# A slicer-service outage does NOT trip this: the estimator absorbs it as a
# contract §4 fallback and still answers 200. Only the estimator itself
# being unreachable/5xx counts.
ESTIMATOR_SERVICE_BREAKER = CircuitBreaker(name="estimator", failure_threshold=3, cooldown_seconds=30.0)
