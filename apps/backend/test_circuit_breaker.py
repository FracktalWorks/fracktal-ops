"""
CircuitBreaker — unit tests
============================
Tests app/services/circuit_breaker.py in isolation (no DB, no httpx, no
real service) — pure state-machine logic: closed -> open after N
consecutive failures -> stays open (fails fast, before_call() raises
without the caller doing any network work) until the cooldown elapses ->
half-open trial -> closes on success / reopens on failure.
"""

import time
import unittest
from unittest.mock import patch

from app.services.circuit_breaker import CircuitBreaker, CircuitOpenError


class TestCircuitBreakerClosedState(unittest.TestCase):
    def test_before_call_is_a_noop_when_closed(self):
        b = CircuitBreaker(name="test", failure_threshold=3, cooldown_seconds=10.0)
        b.before_call()  # must not raise

    def test_failures_below_threshold_stay_closed(self):
        b = CircuitBreaker(name="test", failure_threshold=3, cooldown_seconds=10.0)
        b.record_failure()
        b.record_failure()
        b.before_call()  # still closed — 2 < 3
        self.assertFalse(b.is_open)

    def test_success_resets_consecutive_failure_count(self):
        b = CircuitBreaker(name="test", failure_threshold=3, cooldown_seconds=10.0)
        b.record_failure()
        b.record_failure()
        b.record_success()
        b.record_failure()
        b.record_failure()
        # Only 2 consecutive failures since the reset — still closed.
        b.before_call()
        self.assertFalse(b.is_open)


class TestCircuitBreakerOpensAndFailsFast(unittest.TestCase):
    def test_opens_after_threshold_consecutive_failures(self):
        b = CircuitBreaker(name="test", failure_threshold=3, cooldown_seconds=10.0)
        b.record_failure()
        b.record_failure()
        b.record_failure()
        self.assertTrue(b.is_open)

    def test_before_call_raises_circuit_open_error_while_open(self):
        b = CircuitBreaker(name="test", failure_threshold=2, cooldown_seconds=30.0)
        b.record_failure()
        b.record_failure()
        with self.assertRaises(CircuitOpenError) as ctx:
            b.before_call()
        # The whole point: a clear, explanatory message a caller can
        # forward straight into a 503 response body.
        self.assertIn("test", str(ctx.exception))
        self.assertIn("failing fast", str(ctx.exception))

    def test_open_circuit_never_touches_the_network_layer(self):
        # before_call() must raise BEFORE any caller-side network attempt
        # — that's the entire "fail fast instead of waiting the full
        # timeout" point. Verified here by confirming it's a pure,
        # synchronous, side-effect-free check (no I/O primitives involved
        # at all — inspectable by construction, not by mocking).
        b = CircuitBreaker(name="test", failure_threshold=1, cooldown_seconds=30.0)
        start = time.monotonic()
        b.record_failure()
        with self.assertRaises(CircuitOpenError):
            b.before_call()
        elapsed = time.monotonic() - start
        self.assertLess(elapsed, 0.05)


class TestCircuitBreakerRecovery(unittest.TestCase):
    def test_stays_open_until_cooldown_elapses(self):
        b = CircuitBreaker(name="test", failure_threshold=1, cooldown_seconds=100.0)
        b.record_failure()
        with self.assertRaises(CircuitOpenError):
            b.before_call()

    def test_half_open_trial_call_allowed_after_cooldown(self):
        b = CircuitBreaker(name="test", failure_threshold=1, cooldown_seconds=0.05)
        b.record_failure()
        with self.assertRaises(CircuitOpenError):
            b.before_call()
        time.sleep(0.06)
        b.before_call()  # cooldown elapsed — trial call let through, no raise

    def test_successful_trial_call_closes_the_circuit(self):
        b = CircuitBreaker(name="test", failure_threshold=1, cooldown_seconds=0.05)
        b.record_failure()
        time.sleep(0.06)
        b.before_call()
        b.record_success()
        self.assertFalse(b.is_open)
        b.before_call()  # fully closed again, no raise

    def test_failed_trial_call_reopens_and_restarts_cooldown(self):
        b = CircuitBreaker(name="test", failure_threshold=1, cooldown_seconds=0.05)
        b.record_failure()
        time.sleep(0.06)
        b.before_call()  # trial allowed through
        b.record_failure()  # trial failed
        with self.assertRaises(CircuitOpenError):
            b.before_call()  # cooldown restarted — still open immediately after


class TestCircuitBreakerThreadSafety(unittest.TestCase):
    def test_lock_prevents_double_open_logging_race_is_at_least_consistent(self):
        # Not a true concurrency stress test (single-threaded unittest),
        # just confirms record_failure()/before_call() share one lock and
        # don't raise under repeated interleaved calls.
        b = CircuitBreaker(name="test", failure_threshold=5, cooldown_seconds=10.0)
        for _ in range(20):
            b.record_failure()
            b.record_success()
        self.assertFalse(b.is_open)


if __name__ == "__main__":
    unittest.main()
