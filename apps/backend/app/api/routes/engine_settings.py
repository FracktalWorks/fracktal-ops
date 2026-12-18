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

router = APIRouter(dependencies=[Depends(require_role(["internal", "admin"]))])


class ValueUpdate(BaseModel):
    value: float


@router.get("/settings")
async def list_settings():
    rows = await db.enginesetting.find_many(order={"key": "asc"})
    return {"settings": rows}


@router.patch("/settings/{key}")
async def update_setting(key: str, body: ValueUpdate, current_user: dict = Depends(require_role(["internal", "admin"]))):
    row = await db.enginesetting.find_unique(where={"key": key})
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
