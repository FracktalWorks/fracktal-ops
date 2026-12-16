"""
engine_parameter_sets.py — ParameterSet (per-process quality tiers)
========================================================================
Split from engine_config.py 2026-09-12 — see engine_shared.py's docstring
for why. Still mounted at /api/internal/engine (main.py) — no URL moved.

Closes the gap docs/PRICING-ENGINE-SPEC.md's reconciliation note flagged:
today's PrecisionOption is a flat, non-technology-scoped stand-in — one
global precision list shared across every process, not real per-process
quality tiers. ParameterSet has existed in schema.prisma since 2026-08-11
but nothing read or wrote it until this router. See pricing.py's
precision-resolution block for the read side (a ParameterSet scoped to the
resolved process wins over the flat PrecisionOption fallback when both
exist for the same label).
"""

from typing import Optional, Any, cast
from fastapi import APIRouter, HTTPException, status, Depends
from pydantic import BaseModel
from app.api.core.db import db
from app.api.routes.auth import require_role
from app.services import config as engine_config
from app.services import reference_cache
from app.api.routes.engine_shared import write_audit, require_finite

router = APIRouter(dependencies=[Depends(require_role(["internal", "admin"]))])


class ParameterSetCreate(BaseModel):
    processId: str
    label: str
    layerHeightMm: float
    speedMmS: Optional[float] = None
    wallCount: int
    multiplier: float = 1.0


class ParameterSetUpdate(BaseModel):
    layerHeightMm: Optional[float] = None
    speedMmS: Optional[float] = None
    wallCount: Optional[int] = None
    multiplier: Optional[float] = None
    isActive: Optional[bool] = None


@router.get("/parameter-sets")
async def list_parameter_sets(processId: Optional[str] = None):
    where = {"processId": processId} if processId else {}
    rows = await db.parameterset.find_many(
        where=cast(Any, where), order=[{"processId": "asc"}, {"label": "asc"}], include={"process": True} # type: ignore
    )
    return {"parameterSets": [r.model_dump() for r in rows]}


@router.post("/parameter-sets", status_code=status.HTTP_201_CREATED)
async def create_parameter_set(body: ParameterSetCreate, current_user: dict = Depends(require_role(["internal", "admin"]))):
    process = await db.process.find_unique(where={"id": body.processId})
    if not process:
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"Unknown process '{body.processId}'")
    require_finite(body.layerHeightMm, "layerHeightMm")
    if body.layerHeightMm <= 0:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "layerHeightMm must be > 0")
    require_finite(body.multiplier, "multiplier")
    existing = await db.parameterset.find_first(where={"processId": body.processId, "label": body.label})
    if existing:
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            f"A parameter set '{body.label}' already exists for process '{process.name}' — edit it instead.",
        )
    async with db.tx() as tx:
        created = await tx.parameterset.create(data=cast(Any, body.model_dump()), include={"process": True})
        await write_audit(current_user.get("id"), "create", [
            {"scope": "ParameterSet", "key": f"{process.name}.{body.label}", "oldValue": None, "newValue": {"layerHeightMm": body.layerHeightMm, "multiplier": body.multiplier}},
        ], client=tx)
    engine_config.invalidate()
    reference_cache.invalidate("parameter_sets")
    return {"parameterSet": created.model_dump()}


@router.patch("/parameter-sets/{param_set_id}")
async def update_parameter_set(param_set_id: str, body: ParameterSetUpdate, current_user: dict = Depends(require_role(["internal", "admin"]))):
    row = await db.parameterset.find_unique(where={"id": param_set_id}, include={"process": True})
    if not row:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Parameter set not found")
    data = body.model_dump(exclude_unset=True)
    if not data:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "No fields to update")
    if "layerHeightMm" in data:
        require_finite(data["layerHeightMm"], "layerHeightMm")
        if data["layerHeightMm"] <= 0:
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "layerHeightMm must be > 0")
    if "multiplier" in data:
        require_finite(data["multiplier"], "multiplier")
    async with db.tx() as tx:
        updated = await tx.parameterset.update(where={"id": param_set_id}, data=cast(Any, data), include={"process": True})
        if not updated:
            raise HTTPException(status.HTTP_404_NOT_FOUND, "Parameter set not found during update")
        process_name = row.process.name if row.process else row.processId
        await write_audit(current_user.get("id"), "update", [
            {"scope": "ParameterSet", "key": f"{process_name}.{row.label}.{field}", "oldValue": getattr(row, field, None), "newValue": new_value}
            for field, new_value in data.items()
        ], client=tx)
    engine_config.invalidate()
    reference_cache.invalidate("parameter_sets")
    return {"parameterSet": updated.model_dump()}


@router.delete("/parameter-sets/{param_set_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_parameter_set(param_set_id: str, current_user: dict = Depends(require_role(["internal", "admin"]))):
    row = await db.parameterset.find_unique(where={"id": param_set_id}, include={"process": True})
    if not row:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Parameter set not found")
    async with db.tx() as tx:
        await tx.parameterset.delete(where={"id": param_set_id})
        process_name = row.process.name if row.process else row.processId
        await write_audit(current_user.get("id"), "delete", [
            {"scope": "ParameterSet", "key": f"{process_name}.{row.label}", "oldValue": {"layerHeightMm": row.layerHeightMm, "multiplier": row.multiplier}, "newValue": None},
        ], client=tx)
    engine_config.invalidate()
    reference_cache.invalidate("parameter_sets")
    return None
