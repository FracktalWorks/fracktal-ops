"""
app_settings.py — admin CRUD over AppSetting (string-valued config).

Sibling to engine_config.py's EngineSetting CRUD (which is Float-only) —
same shape, for config that isn't a number. Starts with
"production_handoff_email"; seeded lazily (get_or_seed) rather than via a
seed script, since it's the only row that exists so far.
"""

import logging
import os
import time
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel

from app.api.core.db import db
from app.api.routes.auth import require_role
from app.api.routes.engine_shared import write_audit

router = APIRouter(dependencies=[Depends(require_role(["admin"]))])
logger = logging.getLogger(__name__)


class AppSettingValueUpdate(BaseModel):
    value: str


# Settings the Settings page can save before any code has read (and so
# created) their row. Without this the first save was a 404: the alert inbox
# only got a row when the first order came in. {key: (description, is_address_list)}
KNOWN_APP_SETTINGS = {
    "online_payments_enabled": (
        "true = customers can pay online (Pay buttons, Razorpay). false (default) = "
        "online payment is paused: staff collect payment and record it on the order page.",
        False,
    ),
    "order_alert_email": (
        "Who is emailed when a customer places an order, submits parts for review or "
        "accepts a quote (comma-separated addresses, e.g. the sales inbox). Empty = no alert.",
        True,
    ),
    "production_handoff_email": ("Where Send to Production emails the job (factory inbox).", True),
    "email_support_address": ("Two-way address customer emails come from (and replies go to).", True),
    "email_support_name": ("Display name shown with the support address.", False),
    "email_no_reply_address": ("One-way address for mail customers shouldn't reply to.", True),
    "email_no_reply_name": ("Display name shown with the no-reply address.", False),
}


def _check_addresses(key: str, value: str) -> None:
    for part in (p.strip() for p in value.replace(";", ",").split(",")):
        if part and ("@" not in part or " " in part or part.startswith("@") or part.endswith("@")):
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, f"'{part}' is not an email address ({key}).")


class TestEmailRequest(BaseModel):
    to: Optional[str] = None


# A soft per-admin limit (per instance) so repeated tests to bad addresses
# can't push up the SES bounce rate, which can get the account paused.
TEST_EMAIL_LIMIT = 5
TEST_EMAIL_WINDOW_SECONDS = 600
_recent_test_emails: dict[str, list[float]] = {}


def _take_test_email_slot(user_id: str) -> bool:
    now = time.monotonic()
    recent = [t for t in _recent_test_emails.get(user_id, []) if now - t < TEST_EMAIL_WINDOW_SECONDS]
    if len(recent) >= TEST_EMAIL_LIMIT:
        _recent_test_emails[user_id] = recent
        return False
    _recent_test_emails[user_id] = recent + [now]
    return True


def _sender_address(from_address: Optional[str]) -> str:
    """Exactly the From that send_email() uses (email.py), so the page reports it truly."""
    return from_address or os.environ.get("SMTP_FROM", os.environ.get("SMTP_USER") or "noreply@fracktal.in")


def _safe_send_error(err: Exception) -> str:
    """The SMTP failure in words an admin can act on, never the password."""
    text = f"{type(err).__name__}: {err}"
    password = os.environ.get("SMTP_PASSWORD")
    if password:
        text = text.replace(password, "<hidden>")
    return text[:300]


@router.post("/test-email")
async def send_test_email(body: TestEmailRequest, current_user: dict = Depends(require_role(["admin"]))):
    """Send one test email through the real sending path (#395), so an admin can
    check the email settings (SMTP_* on the server, support address here) right
    after changing them. Goes to the admin's own address unless another is given."""
    to = (body.to or current_user.get("email") or "").strip()
    if not to or len(to) > 254 or any(c in to for c in ",;\r\n\t"):
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "Give one email address to send the test to.")
    _check_addresses("to", to)

    if not os.environ.get("SMTP_HOST"):
        return {
            "configured": False, "sent": False, "to": to, "fromAddress": None,
            "error": "Email isn't set up on this server yet (SMTP_HOST is not set), so nothing can be sent.",
        }

    if not _take_test_email_slot(str(current_user.get("id"))):
        raise HTTPException(
            status.HTTP_429_TOO_MANY_REQUESTS,
            f"You've sent {TEST_EMAIL_LIMIT} test emails in the last {TEST_EMAIL_WINDOW_SECONDS // 60} minutes. Try again in a few minutes.",
        )

    from app.services.email import send_email_async
    from app.services.email_identity import support_identity

    from_address, from_name, reply_to = await support_identity()
    sender = _sender_address(from_address)
    try:
        await send_email_async(
            to=to,
            subject="Test email from Fracktal Quotes",
            body=(
                "This is a test email from the Fracktal Quotes staff portal.\n\n"
                "If you can read this, order and quote emails can be sent from this server.\n\n"
                "— Fracktal Works"
            ),
            from_address=from_address, from_name=from_name, reply_to=reply_to,
        )
    except Exception as err:  # the reason is the point of this endpoint
        logger.warning("Test email to %s failed: %s", to, _safe_send_error(err))
        return {"configured": True, "sent": False, "to": to, "fromAddress": sender, "error": _safe_send_error(err)}
    return {"configured": True, "sent": True, "to": to, "fromAddress": sender, "error": None}


@router.get("/")
async def list_app_settings():
    rows = await db.appsetting.find_many(order={"key": "asc"})
    return {"settings": rows}


@router.patch("/{key}")
async def update_app_setting(key: str, body: AppSettingValueUpdate, current_user: dict = Depends(require_role(["admin"]))):
    known = KNOWN_APP_SETTINGS.get(key)
    if known and known[1]:
        _check_addresses(key, body.value)
    row = await db.appsetting.find_unique(where={"key": key})
    if not row and known:
        # First save of a known setting: create its row, audited.
        async with db.tx() as tx:
            created = await tx.appsetting.create(data={"key": key, "value": body.value, "description": known[0]})
            await write_audit(current_user.get("id"), "create", [
                {"scope": "AppSetting", "key": key, "oldValue": None, "newValue": body.value},
            ], client=tx)
        return {"setting": created}
    if not row:
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"Unknown setting '{key}'")
    # Recorded like every other config change (#611): these rows decide
    # where order emails go, who they come from, checkout mode and file
    # retention, so a change needs an actor and old -> new value.
    async with db.tx() as tx:
        updated = await tx.appsetting.update(where={"key": key}, data={"value": body.value})
        await write_audit(current_user.get("id"), "update", [
            {"scope": "AppSetting", "key": key, "oldValue": row.value, "newValue": body.value},
        ], client=tx)
    return {"setting": updated}


async def get_app_setting(key: str, *, default: str = "", description: str = "") -> str:
    """Read-through: creates the row with `default` on first access rather
    than requiring a separate seed script for a single row. Subsequent
    calls just read the (possibly admin-edited) value."""
    if not getattr(db, "is_connected", lambda: True)():
        if "Mock" not in type(db).__name__ and "Mock" not in type(getattr(db, "appsetting", None)).__name__:
            return default
    row = await db.appsetting.find_unique(where={"key": key})
    if row:
        return row.value
    created = await db.appsetting.create(
        data={"key": key, "value": default, "description": description}
    )
    return created.value
