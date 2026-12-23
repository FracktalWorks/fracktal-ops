"""
engine_settings.py — Admin CRUD over EngineSetting (global pricing knobs)
========================================================================
Split from engine_config.py 2026-09-12 — see engine_shared.py's docstring
for why. Still mounted at /api/internal/engine (main.py) — no URL moved.
"""

from fastapi import APIRouter, HTTPException, status, Depends
from pydantic import BaseModel
from app.api.core.db import db
from app.api.routes.auth import require_role
from app.services import config as engine_config
from app.api.routes.engine_shared import write_audit, check_range
from app.services.shipping import SHIPPING_SETTINGS

router = APIRouter(dependencies=[Depends(require_role(["internal", "admin"]))])


class ValueUpdate(BaseModel):
    value: float


def _default_row(key: str) -> dict:
    """A shipping setting with no row yet, shown with the rate checkout uses
    (services/shipping.py), so an admin can see and change it."""
    spec = SHIPPING_SETTINGS[key]
    return {
        "id": f"default:{key}", "key": key, "value": spec.default, "unit": spec.unit,
        "minValue": spec.min_value, "maxValue": spec.max_value, "description": spec.description,
    }


@router.get("/settings")
async def list_settings():
    rows = await db.enginesetting.find_many(order={"key": "asc"})
    have = {r.key for r in rows}
    missing = [_default_row(k) for k in SHIPPING_SETTINGS if k not in have]
    if not missing:
        return {"settings": rows}
    merged = [r.model_dump() if hasattr(r, "model_dump") else r for r in rows] + missing
    return {"settings": sorted(merged, key=lambda r: r["key"] if isinstance(r, dict) else r.key)}


@router.patch("/settings/{key}")
async def update_setting(key: str, body: ValueUpdate, current_user: dict = Depends(require_role(["internal", "admin"]))):
    row = await db.enginesetting.find_unique(where={"key": key})
    if not row and key in SHIPPING_SETTINGS:
        # First change to a courier rate that has no row yet: create it, so
        # checkout, quotes and orders charge with it (services/shipping.py).
        default = _default_row(key)
        check_range(body.value, default["minValue"], default["maxValue"], key)
        async with db.tx() as tx:
            created = await tx.enginesetting.create(data={
                "key": key, "value": body.value, "unit": default["unit"],
                "minValue": default["minValue"], "maxValue": default["maxValue"],
                "description": default["description"],
            })
            await write_audit(current_user.get("id"), "create", [
                {"scope": "EngineSetting", "key": key, "oldValue": default["value"], "newValue": body.value},
            ], client=tx)
        engine_config.invalidate()
        return {"setting": created}
    if not row:
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"Unknown setting '{key}'")
    check_range(body.value, row.minValue, row.maxValue, key)
    async with db.tx() as tx:
        updated = await tx.enginesetting.update(where={"key": key}, data={"value": body.value})
        await write_audit(current_user.get("id"), "update", [
            {"scope": "EngineSetting", "key": key, "oldValue": row.value, "newValue": body.value},
        ], client=tx)
    engine_config.invalidate()
    return {"setting": updated}
