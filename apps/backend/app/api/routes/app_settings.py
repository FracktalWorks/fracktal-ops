"""
app_settings.py — admin CRUD over AppSetting (string-valued config).

Sibling to engine_config.py's EngineSetting CRUD (which is Float-only) —
same shape, for config that isn't a number. Starts with
"production_handoff_email"; seeded lazily (get_or_seed) rather than via a
seed script, since it's the only row that exists so far.
"""

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel

from app.api.core.db import db
from app.api.routes.auth import require_role
from app.api.routes.engine_shared import write_audit

router = APIRouter(dependencies=[Depends(require_role(["admin"]))])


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
