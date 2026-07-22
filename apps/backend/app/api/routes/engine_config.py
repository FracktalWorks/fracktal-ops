"""
engine_config.py — Admin CRUD over the Pricing Engine V2 config tables
========================================================================
EngineSetting / ProcessParameter / DfmRule / PostProcessingCharge.

All reads and writes require the admin role (these are internal economics).
Every write validates against the row's min/max range (when present) and
invalidates the backend config cache so the next quote uses the new value.
"""

from typing import Optional
from fastapi import APIRouter, HTTPException, status, Depends
from pydantic import BaseModel
from app.api.core.db import db
from app.api.routes.auth import require_role
from app.services import config as engine_config

router = APIRouter(dependencies=[Depends(require_role(["admin"]))])


# ── Schemas ──────────────────────────────────────────────────────────────────

class ValueUpdate(BaseModel):
    value: float


class DfmRuleUpdate(BaseModel):
    threshold: Optional[float] = None
    severity: Optional[str] = None      # info | warning | critical
    action: Optional[str] = None        # pass | warn | surcharge | consult | block
    isActive: Optional[bool] = None


class ChargeUpdate(BaseModel):
    amount: Optional[float] = None
    isActive: Optional[bool] = None


_VALID_ACTIONS = {"pass", "warn", "surcharge", "consult", "block"}
_VALID_SEVERITIES = {"info", "warning", "critical"}


def _check_range(value: float, min_v, max_v, label: str):
    if min_v is not None and value < min_v:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY,
                            f"{label} must be >= {min_v}")
    if max_v is not None and value > max_v:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY,
                            f"{label} must be <= {max_v}")


# ── Engine settings ──────────────────────────────────────────────────────────

@router.get("/settings")
async def list_settings():
    rows = await db.enginesetting.find_many(order={"key": "asc"})
    return {"settings": rows}


@router.patch("/settings/{key}")
async def update_setting(key: str, body: ValueUpdate):
    row = await db.enginesetting.find_unique(where={"key": key})
    if not row:
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"Unknown setting '{key}'")
    _check_range(body.value, row.minValue, row.maxValue, key)
    updated = await db.enginesetting.update(where={"key": key}, data={"value": body.value})
    engine_config.invalidate()
    return {"setting": updated}


# ── Process parameters ───────────────────────────────────────────────────────

@router.get("/process-parameters")
async def list_process_parameters(processFamily: Optional[str] = None):
    import typing
    where: typing.Any = {"processFamily": processFamily} if processFamily else None
    rows = await db.processparameter.find_many(
        where=where, order=[{"processFamily": "asc"}, {"key": "asc"}])
    return {"parameters": rows}


@router.patch("/process-parameters/{param_id}")
async def update_process_parameter(param_id: str, body: ValueUpdate):
    row = await db.processparameter.find_unique(where={"id": param_id})
    if not row:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Parameter not found")
    _check_range(body.value, row.minValue, row.maxValue, f"{row.processFamily}.{row.key}")
    updated = await db.processparameter.update(where={"id": param_id}, data={"value": body.value})
    engine_config.invalidate()
    return {"parameter": updated}


# ── DFM rules ────────────────────────────────────────────────────────────────

@router.get("/dfm-rules")
async def list_dfm_rules():
    rows = await db.dfmrule.find_many(order=[{"processFamily": "asc"}, {"check": "asc"}])
    return {"rules": rows}


@router.patch("/dfm-rules/{rule_id}")
async def update_dfm_rule(rule_id: str, body: DfmRuleUpdate):
    row = await db.dfmrule.find_unique(where={"id": rule_id})
    if not row:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Rule not found")
    data = body.model_dump(exclude_unset=True)
    if "action" in data and data["action"] not in _VALID_ACTIONS:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY,
                            f"action must be one of {sorted(_VALID_ACTIONS)}")
    if "severity" in data and data["severity"] not in _VALID_SEVERITIES:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY,
                            f"severity must be one of {sorted(_VALID_SEVERITIES)}")
    if not data:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "No fields to update")
    import typing
    updated = await db.dfmrule.update(where={"id": rule_id}, data=typing.cast(typing.Any, data))
    engine_config.invalidate()
    return {"rule": updated}


# ── Post-processing charges ──────────────────────────────────────────────────

@router.get("/charges")
async def list_charges():
    rows = await db.postprocessingcharge.find_many(order={"name": "asc"})
    return {"charges": rows}


@router.patch("/charges/{charge_id}")
async def update_charge(charge_id: str, body: ChargeUpdate):
    row = await db.postprocessingcharge.find_unique(where={"id": charge_id})
    if not row:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Charge not found")
    data = body.model_dump(exclude_unset=True)
    if "amount" in data and data["amount"] < 0:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "amount must be >= 0")
    if not data:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "No fields to update")
    import typing
    updated = await db.postprocessingcharge.update(where={"id": charge_id}, data=typing.cast(typing.Any, data))
    engine_config.invalidate()
    return {"charge": updated}
