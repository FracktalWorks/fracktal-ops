"""
account_mail.py — the password-reset email.

Sent straight away rather than through the notification outbox: the person is
waiting for this one email, and a lost one is fixed by asking again. The
route awaits it inside the request (Cloud Run may stop the CPU once the
response is out) and pads every answer to the same minimum time.
"""

import logging
import os
from typing import Any
from urllib.parse import quote

from app.services.account_tokens import password_reset_tokens
from app.services.email import send_email_async
from app.services.email_identity import no_reply_identity

logger = logging.getLogger("uvicorn")


def _frontend_url() -> str:
    # Same variable and default as the other links the backend emails
    # (customer.py, projects.py, quotes.py).
    return os.environ.get("FRONTEND_URL", "http://localhost:5173").rstrip("/")


async def _send(to: str, subject: str, body: str) -> bool:
    """Never raises: it runs after the response, where an error has nowhere
    to go. The person can ask for the email again."""
    try:
        from_address, from_name, reply_to = await no_reply_identity()
        return await send_email_async(
            to=to, subject=subject, body=body,
            from_address=from_address, from_name=from_name, reply_to=reply_to,
        )
    except Exception:
        logger.error(f"Account email '{subject}' to {to} failed", exc_info=True)
        return False


async def send_password_reset_email(user: Any) -> bool:
    try:
        link = f"{_frontend_url()}/reset-password?token={quote(password_reset_tokens.issue(user))}"
    except Exception:
        logger.error(f"Could not make a reset link for user {getattr(user, 'id', None)}", exc_info=True)
        return False
    return await _send(
        user.email,
        "Reset your Fracktal password",
        f"Hi {user.name or 'there'},\n\n"
        "We got a request to reset the password for your Fracktal account.\n\n"
        f"Choose a new password here. The link works once, for 15 minutes:\n{link}\n\n"
        "Then sign in with the new password as usual.\n\n"
        "If you didn't ask for this, ignore this email. Your password stays as it is.\n\n"
        "— Fracktal Works",
    )
