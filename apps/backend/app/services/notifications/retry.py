"""
retry.py — Retry schedule and classification of transient vs permanent delivery errors.
Issue #307: Durable Notification Workflow
"""

import datetime
import smtplib
import socket
from typing import Optional

from app.services.email import EmailDeliveryUnavailable

from app.services.notifications.constants import (
    MAX_DELIVERY_ATTEMPTS,
    RETRY_DELAYS_SECONDS,
)


class PermanentDeliveryError(Exception):
    """Explicitly marks an error as non-retryable (e.g. invalid email address)."""
    pass


class TransientDeliveryError(Exception):
    """Explicitly marks an error as retryable (e.g. temporary network blip)."""
    pass


def is_retryable_error(exc: Exception) -> bool:
    """
    Determines if a delivery failure exception is transient and should be retried,
    or permanent and should immediately move to dead_letter.

    Retryable:
    - SMTP connection errors, server disconnects, temporary SMTP 4xx codes
    - Socket timeouts, connection errors, DNS resolution failures
    - HTTP 429 (rate limited), HTTP 5xx (server errors)

    Permanent:
    - Missing recipient or empty destination
    - Authentication errors, invalid template data, client errors (HTTP 4xx except 429)
    - PermanentDeliveryError
    """
    if isinstance(exc, PermanentDeliveryError):
        return False

    if isinstance(exc, (TransientDeliveryError, EmailDeliveryUnavailable)):
        return True

    # Check for HTTP status codes on response-like exceptions
    status_code = getattr(exc, "status_code", None) or getattr(getattr(exc, "response", None), "status_code", None)
    if status_code is not None:
        if status_code == 429 or status_code >= 500:
            return True
        if 400 <= status_code < 500:
            return False

    # SMTP exceptions
    if isinstance(exc, (smtplib.SMTPConnectError, smtplib.SMTPServerDisconnected)):
        return True

    if isinstance(exc, smtplib.SMTPResponseException):
        # 4xx SMTP codes are temporary failures; 5xx are permanent mailbox/syntax errors
        return 400 <= exc.smtp_code < 500

    if isinstance(exc, (TimeoutError, socket.timeout, ConnectionError, OSError)):
        return True

    # Standard data/typing errors are permanent
    if isinstance(exc, (ValueError, KeyError, TypeError)):
        return False

    # Default to permanent if unknown to avoid infinite retries
    return False


def is_retryable_event_error(exc: Exception) -> bool:
    """
    Whether a failed notification *event* (recipient lookup, rendering,
    writing delivery rows) should be tried again.

    Unlike a delivery, an event talks to the database, not to a mail server,
    and is_retryable_error() above treats any exception it doesn't recognise as
    permanent. Prisma's errors (connection dropped, pool exhausted, a Cloud
    SQL failover) are plain Exception subclasses, so a one-off database blip
    would end the event on its first attempt. Retries are bounded by
    MAX_EVENT_ATTEMPTS with backoff, so an event retries by default; only a
    bad payload or an explicitly permanent error ends it at once.
    """
    if isinstance(exc, PermanentDeliveryError):
        return False
    # A payload that can't be read or rendered fails the same way every time
    # (json.JSONDecodeError and pydantic's ValidationError are ValueErrors).
    if isinstance(exc, (ValueError, KeyError, TypeError)):
        return False
    return True


def get_next_retry_delay(attempt_count: int, max_attempts: int = MAX_DELIVERY_ATTEMPTS) -> Optional[int]:
    """
    Returns delay in seconds for the next attempt.
    attempt_count is the number of attempts already made (1-indexed).
    Returns None if attempt_count >= max_attempts (exhausted).
    """
    if attempt_count >= max_attempts:
        return None
    return RETRY_DELAYS_SECONDS.get(attempt_count, 1800)


def calculate_next_attempt_at(
    attempt_count: int,
    from_time: Optional[datetime.datetime] = None,
    max_attempts: int = MAX_DELIVERY_ATTEMPTS,
) -> Optional[datetime.datetime]:
    """
    Calculates the datetime of the next attempt based on the attempt count.
    Returns None if maximum retry limit has been reached.
    """
    delay = get_next_retry_delay(attempt_count, max_attempts=max_attempts)
    if delay is None:
        return None
    now = from_time or datetime.datetime.now(datetime.timezone.utc)
    return now + datetime.timedelta(seconds=delay)
