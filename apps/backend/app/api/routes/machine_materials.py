"""
machine_materials.py — MachineMaterial (per-machine cost/hour overrides)
========================================================================
Split out of engine_config.py 2026-09-12 and given its own top-level
mount point (/api/internal/machine-materials in main.py) rather than
staying nested under /engine — it's conceptually a peer of machines.py
(machines.py:/api/internal/machines), not a piece of pricing-engine
config. The 2026-09-11 API surface audit called this out by name:
"machine-materials is a peer of /api/internal/machines conceptually —
it ended up here because of which file it was convenient to add it to,
not because 'engine' is where it belongs."
"""

from typing import Optional, Any, cast
from fastapi import APIRouter, HTTPException, status, Depends
from pydantic import BaseModel
from app.api.core.db import db
from app.api.routes.auth import require_role
from app.services import config as engine_config
from app.services import reference_cache
from app.api.routes.engine_shared import write_audit

router = APIRouter(dependencies=[Depends(require_role(["internal", "admin"]))])


class MachineMaterialCreate(BaseModel):
    machineId: str
    materialId: str
    costPerHourOverride: Optional[float] = None


class MachineMaterialUpdate(BaseModel):
    costPerHourOverride: Optional[float] = None
    isActive: Optional[bool] = None


@router.get("/")
async def list_machine_materials():
    rows = await db.machinematerial.find_many(
        include={"machine": True, "material": True}
    )
    return {"machineMaterials": [r.model_dump() for r in rows]}


@router.post("/", status_code=status.HTTP_201_CREATED)
async def create_machine_material(body: MachineMaterialCreate, current_user: dict = Depends(require_role(["internal", "admin"]))):
    existing = await db.machinematerial.find_first(where={"machineId": body.machineId, "materialId": body.materialId})
    if existing:
        raise HTTPException(status.HTTP_409_CONFLICT, "Mapping already exists for this machine and material.")
    data = body.model_dump(exclude_none=True)
    async with db.tx() as tx:
        created = await tx.machinematerial.create(data=cast(Any, data), include={"machine": True, "material": True})
        await write_audit(current_user.get("id"), "create", [
            {"scope": "MachineMaterial", "key": f"{body.machineId}.{body.materialId}", "oldValue": None, "newValue": body.costPerHourOverride},
        ], client=tx)
    engine_config.invalidate()
    reference_cache.invalidate("machine_materials")
    return {"machineMaterial": created.model_dump()}


@router.patch("/{id}")
async def update_machine_material(id: str, body: MachineMaterialUpdate, current_user: dict = Depends(require_role(["internal", "admin"]))):
    row = await db.machinematerial.find_unique(where={"id": id})
    if not row:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "MachineMaterial not found")
    data = body.model_dump(exclude_unset=True)
    if not data:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "No fields to update")
    async with db.tx() as tx:
        updated = await tx.machinematerial.update(where={"id": id}, data=cast(Any, data), include={"machine": True, "material": True})
        if not updated:
            raise HTTPException(status.HTTP_404_NOT_FOUND, "MachineMaterial not found during update")
        await write_audit(current_user.get("id"), "update", [
            {"scope": "MachineMaterial", "key": f"{row.machineId}.{row.materialId}.{field}", "oldValue": getattr(row, field, None), "newValue": new_value}
            for field, new_value in data.items()
        ], client=tx)
    engine_config.invalidate()
    reference_cache.invalidate("machine_materials")
    return {"machineMaterial": updated.model_dump()}


@router.delete("/{id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_machine_material(id: str, current_user: dict = Depends(require_role(["internal", "admin"]))):
    row = await db.machinematerial.find_unique(where={"id": id})
    if not row:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "MachineMaterial not found")
    async with db.tx() as tx:
        await tx.machinematerial.delete(where={"id": id})
        await write_audit(current_user.get("id"), "delete", [
            {"scope": "MachineMaterial", "key": f"{row.machineId}.{row.materialId}", "oldValue": row.costPerHourOverride, "newValue": None},
        ], client=tx)
    engine_config.invalidate()
    reference_cache.invalidate("machine_materials")
    return None
