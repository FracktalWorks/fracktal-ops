"""
account_mail.py — the emails behind account links: reset a password, verify
an email address. Sent straight away rather than through the notification
outbox: the customer is waiting on the screen for this one email, and a
lost one is fixed by pressing "send again".
"""

import logging
import os
from typing import Any
from urllib.parse import quote

from app.services.account_tokens import email_verification_tokens, password_reset_tokens
from app.services.email import send_email_async
from app.services.email_identity import no_reply_identity

logger = logging.getLogger("uvicorn")


def email_verification_required() -> bool:
    """Whether a customer must verify their email before ordering. Off until
    email delivery is live (#395): with no provider, nobody could verify."""
    return os.environ.get("REQUIRE_EMAIL_VERIFICATION", "").strip().lower() in ("1", "true", "yes")


def _frontend_url() -> str:
    return os.environ.get("FRONTEND_URL", "http://localhost:5173").rstrip("/")


async def _send(to: str, subject: str, body: str) -> bool:
    """Never raises: a registration or reset request mustn't fail because the
    email didn't go out; the customer can ask for it again."""
    try:
        from_address, from_name, reply_to = await no_reply_identity()
        return await send_email_async(
            to=to, subject=subject, body=body,
            from_address=from_address, from_name=from_name, reply_to=reply_to,
        )
    except Exception as err:
        logger.error(f"Account email '{subject}' to {to} failed: {err}")
        return False


async def send_password_reset_email(user: Any) -> bool:
    link = f"{_frontend_url()}/reset-password?token={quote(password_reset_tokens.issue(user))}"
    return await _send(
        user.email,
        "Reset your Fracktal password",
        f"Hi {user.name or 'there'},\n\n"
        "Someone (hopefully you) asked to reset the password for your Fracktal account.\n\n"
        f"Choose a new password here (the link works once, for 1 hour):\n{link}\n\n"
        "If you didn't ask for this, ignore this email; your password stays as it is.\n\n"
        "— Fracktal Works",
    )


async def send_verification_email(user: Any) -> bool:
    link = f"{_frontend_url()}/verify-email?token={quote(email_verification_tokens.issue(user))}"
    return await _send(
        user.email,
        "Confirm your email for Fracktal",
        f"Hi {user.name or 'there'},\n\n"
        "Confirm this is your email address so we can send your quotes, order updates and invoices:\n"
        f"{link}\n\n"
        "The link works for 3 days. If you didn't create a Fracktal account, ignore this email.\n\n"
        "— Fracktal Works",
    )
