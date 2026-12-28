"""
account_mail.py — account emails: the password-reset link, and the notice
that a password was changed.

Sent straight away rather than through the notification outbox: the person is
waiting for the reset email, and a lost one is fixed by asking again. The
routes await these inside the request (Cloud Run may stop the CPU once the
response is out); /forgot-password pads every answer to the same minimum time.
"""

import logging
import os
from datetime import datetime
from typing import Any, Awaitable, Callable
from urllib.parse import quote

from app.services.account_tokens import password_reset_tokens
from app.services.email import send_email_async
from app.services.email_identity import no_reply_identity, support_identity
from app.services.local_time import as_ist, format_ist_date

logger = logging.getLogger("uvicorn")


def _frontend_url() -> str:
    # Same variable and default as the other links the backend emails
    # (customer.py, projects.py, quotes.py).
    return os.environ.get("FRONTEND_URL", "http://localhost:5173").rstrip("/")


async def _send(
    to: str, subject: str, body: str,
    identity: Callable[[], Awaitable[tuple]] = no_reply_identity,
) -> bool:
    """Never raises: a failed email must never fail the request that sent it.
    The person can ask for a reset email again."""
    try:
        from_address, from_name, reply_to = await identity()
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


async def send_ask_an_admin_email(user: Any) -> bool:
    """Sent instead of a reset link to a staff account without two-factor
    login, which can't reset by email (auth.may_self_reset)."""
    return await _send(
        user.email,
        "About your Fracktal password",
        f"Hi {user.name or 'there'},\n\n"
        "We got a request to reset the password for your Fracktal staff account.\n\n"
        "Staff accounts without two-factor login can't reset their password by email. "
        "Ask an admin to set a temporary password for you.\n\n"
        "If you didn't ask for this, ignore this email. Your password stays as it is.\n\n"
        "— Fracktal Works",
    )


async def send_password_changed_email(user: Any, changed_at: datetime) -> bool:
    """Tell the account's stored address that its password was just changed
    (after a reset by email). From the support identity,
    so a reply reaches someone, like the other customer emails."""
    try:
        sender = await support_identity()
    except Exception:
        logger.error("Support sender unavailable; using the default sender", exc_info=True)
        sender = (None, None, None)

    async def identity() -> tuple:
        return sender

    reply_to = sender[2]
    contact = f"reply to this email or write to {reply_to}" if reply_to else "reply to this email"
    when = f"{format_ist_date(changed_at)} at {as_ist(changed_at):%H:%M} IST"
    return await _send(
        user.email,
        "Your Fracktal password was changed",
        f"Hi {user.name or 'there'},\n\n"
        f"The password for your Fracktal account was just changed, on {when}.\n\n"
        "If this was you, there's nothing more to do.\n\n"
        "If this wasn't you, reset your password now and contact us:\n"
        f"{_frontend_url()}/forgot-password\n"
        f"To contact us, {contact}.\n\n"
        "— Fracktal Works",
        identity=identity,
    )
