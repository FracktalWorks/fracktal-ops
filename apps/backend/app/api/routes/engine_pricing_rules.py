"""
engine_pricing_rules.py — ProcessParameter / DfmRule / PostProcessingCharge
========================================================================
Split from engine_config.py 2026-09-12 — see engine_shared.py's docstring
for why these three specifically stayed together rather than each getting
its own file: all three share the same "resolve by process family / process
id" precedence pattern (config.py's process_params_for/dfm_rules_for), all
three are loaded together by InternalEngine.tsx's single per-process view,
and together they answer one real question — "what determines this
process's price and DFM gate" — rather than being three unrelated
resources that happen to live in the same file by convenience. Still
mounted at /api/internal/engine (main.py) — no URL moved.
"""

from typing import Optional, Any, cast
from fastapi import APIRouter, HTTPException, status, Depends
from pydantic import BaseModel
from app.api.core.db import db
from app.api.routes.auth import require_role
from app.services import config as engine_config
from prisma.enums import ProcessFamily
from prisma.errors import UniqueViolationError
from app.api.routes.engine_shared import (
    write_audit, resolve_process_family, require_finite, check_range,
    VALID_ACTIONS, VALID_SEVERITIES, VALID_CHECKS, VALID_TRIGGERS, VALID_CHARGE_TYPES,
)

router = APIRouter(dependencies=[Depends(require_role(["internal", "admin"]))])


# ── Schemas ──────────────────────────────────────────────────────────────────

class ValueUpdate(BaseModel):
    value: float


class DfmRuleCreate(BaseModel):
    # None = applies to every process family (was previously the "*" string
    # sentinel — a real nullable enum makes an unrecognized family a 422
    # instead of a silently-accepted typo).
    processFamily: Optional[ProcessFamily] = None
    # None = family-wide (or global, if processFamily is also None); set to
    # scope this rule to one specific Process row instead of its whole
    # family — see config.py::dfm_rules_for's process tier.
    processId: Optional[str] = None
    check: str                          # "thin_wall" | "manifold" | "overhang" | "support_burn" | "oversize"
    threshold: Optional[float] = None
    severity: str                       # info | warning | critical
    action: str                         # pass | warn | surcharge | consult | block
    materialId: Optional[str] = None    # null = applies to every material in this family
    surchargeId: Optional[str] = None


class DfmRuleUpdate(BaseModel):
    threshold: Optional[float] = None
    severity: Optional[str] = None      # info | warning | critical
    action: Optional[str] = None        # pass | warn | surcharge | consult | block
    materialId: Optional[str] = None    # explicit null clears it back to "all materials"
    isActive: Optional[bool] = None


class ProcessParameterCreate(BaseModel):
    processFamily: Optional[ProcessFamily] = None
    # None = family-wide default; set to scope this parameter to one
    # specific Process row — see config.py::process_params_for.
    processId: Optional[str] = None
    key: str
    value: float
    unit: Optional[str] = None
    minValue: Optional[float] = None
    maxValue: Optional[float] = None
    description: str


class ChargeCreate(BaseModel):
    name: str
    processFamily: Optional[ProcessFamily] = None
    processId: Optional[str] = None
    trigger: str                        # "oversize_split" | "dfm_rule" | "manual"
    chargeType: str                     # "flat" | "per_seam" | "per_cm2" | "per_hour"
    amount: float
    description: Optional[str] = None


class ChargeUpdate(BaseModel):
    amount: Optional[float] = None
    isActive: Optional[bool] = None


# ── Process parameters ───────────────────────────────────────────────────────

@router.get("/process-parameters")
async def list_process_parameters(processFamily: Optional[ProcessFamily] = None, processId: Optional[str] = None):
    where: dict = {}
    if processFamily:
        where["processFamily"] = processFamily
    if processId:
        where["processId"] = processId
    rows = await db.processparameter.find_many(
        where=where, order=[{"processFamily": "asc"}, {"key": "asc"}]) # type: ignore
    return {"parameters": rows}


def _conflict_on_duplicate(message: str):
    """The unique keys on process_parameters and dfm_rules are NULLS NOT
    DISTINCT (#449 M1), so two saves racing past the check below make the
    second insert fail in the database. Report that as the same 409."""
    return HTTPException(status.HTTP_409_CONFLICT, message)


async def _assert_no_duplicate_parameter(process_family: Optional[ProcessFamily], process_id: Optional[str], key: str, exclude_id: Optional[str] = None):
    """A friendly 409 before the insert. The database enforces the same
    rule (unique on family + process + key, NULLs equal since #449 M1); this
    check only gives a clearer message than the constraint error."""
    existing = await db.processparameter.find_many(where={"processFamily": process_family, "processId": process_id, "key": key}) # type: ignore
    existing = [r for r in existing if r.id != exclude_id]
    if existing:
        scope = f"process {process_id}" if process_id else "the whole family (no process override)"
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            f"A parameter for {process_family}/{key}/{scope} already exists — edit it instead of creating a duplicate.",
        )


@router.post("/process-parameters", status_code=status.HTTP_201_CREATED)
async def create_process_parameter(body: ProcessParameterCreate, current_user: dict = Depends(require_role(["internal", "admin"]))):
    family = await resolve_process_family(body.processId, body.processFamily)
    require_finite(body.value, body.key)
    if body.minValue is not None:
        require_finite(body.minValue, f"{body.key}.minValue")
    if body.maxValue is not None:
        require_finite(body.maxValue, f"{body.key}.maxValue")
    await _assert_no_duplicate_parameter(family, body.processId, body.key)
    data = body.model_dump(exclude_none=False)
    data["processFamily"] = family
    try:
        async with db.tx() as tx:
            created = await tx.processparameter.create(data=data) # type: ignore
            await write_audit(current_user.get("id"), "create", [
                {"scope": "ProcessParameter", "key": f"{family}.{body.key}", "oldValue": None, "newValue": body.value},
            ], client=tx)
    except UniqueViolationError:
        raise _conflict_on_duplicate(
            f"A parameter for {family}/{body.key} with this process scope already exists — edit it instead of creating a duplicate.")
    engine_config.invalidate()
    return {"parameter": created}


@router.patch("/process-parameters/{param_id}")
async def update_process_parameter(param_id: str, body: ValueUpdate, current_user: dict = Depends(require_role(["internal", "admin"]))):
    row = await db.processparameter.find_unique(where={"id": param_id})
    if not row:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Parameter not found")
    check_range(body.value, row.minValue, row.maxValue, f"{row.processFamily}.{row.key}")
    async with db.tx() as tx:
        updated = await tx.processparameter.update(where={"id": param_id}, data={"value": body.value})
        await write_audit(current_user.get("id"), "update", [
            {"scope": "ProcessParameter", "key": f"{row.processFamily}.{row.key}", "oldValue": row.value, "newValue": body.value},
        ], client=tx)
    engine_config.invalidate()
    return {"parameter": updated}


# ── DFM rules ────────────────────────────────────────────────────────────────

@router.get("/dfm-rules")
async def list_dfm_rules(processId: Optional[str] = None):
    where = {"processId": processId} if processId else None
    rows = await db.dfmrule.find_many(
        where=cast(Any, where),
        order=[{"processFamily": "asc"}, {"check": "asc"}], # type: ignore
        include={"material": True},
    )
    return {"rules": rows}


async def _assert_no_duplicate_rule(process_family: Optional[ProcessFamily], process_id: Optional[str], check: str, material_id: Optional[str], exclude_id: Optional[str] = None):
    """A friendly 409 before the write. The database enforces the same rule
    (unique on family + process + check + material, NULLs equal since #449
    M1). processId is part of the key: a rule for one process is an
    override of the family-wide rule, not a duplicate of it. Before #449
    this lookup left processId out, so a per-process rule could never be
    created once a family-wide one existed."""
    existing = await db.dfmrule.find_many(where={"processFamily": process_family, "processId": process_id, "check": check, "materialId": material_id}) # type: ignore
    existing = [r for r in existing if r.id != exclude_id]
    if existing:
        scope = f"material {material_id}" if material_id else "all materials (no material override)"
        proc_scope = f"process {process_id}" if process_id else "the whole family"
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            f"A rule for {process_family}/{proc_scope}/{check}/{scope} already exists — edit it instead of creating a duplicate.",
        )


@router.post("/dfm-rules", status_code=status.HTTP_201_CREATED)
async def create_dfm_rule(body: DfmRuleCreate, current_user: dict = Depends(require_role(["internal", "admin"]))):
    if body.action not in VALID_ACTIONS:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, f"action must be one of {sorted(VALID_ACTIONS)}")
    if body.severity not in VALID_SEVERITIES:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, f"severity must be one of {sorted(VALID_SEVERITIES)}")
    if body.check not in VALID_CHECKS:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, f"check must be one of {sorted(VALID_CHECKS)}")
    if body.threshold is not None:
        require_finite(body.threshold, "threshold")
    if body.materialId:
        material = await db.material.find_unique(where={"id": body.materialId})
        if not material:
            raise HTTPException(status.HTTP_404_NOT_FOUND, f"Unknown material '{body.materialId}'")
    if body.surchargeId:
        # The column has a foreign key now (#449 M4): an unknown id would fail
        # the insert, so say which charge is missing instead of a 500.
        charge = await db.postprocessingcharge.find_unique(where={"id": body.surchargeId})
        if not charge:
            raise HTTPException(status.HTTP_404_NOT_FOUND, f"Unknown surcharge '{body.surchargeId}'")

    family = await resolve_process_family(body.processId, body.processFamily)
    await _assert_no_duplicate_rule(family, body.processId, body.check, body.materialId)

    data = body.model_dump(exclude_none=False)
    data["processFamily"] = family
    try:
        async with db.tx() as tx:
            created = await tx.dfmrule.create(
                data=data, # type: ignore
                include={"material": True},
            )
            await write_audit(current_user.get("id"), "create", [
                {"scope": "DfmRule", "key": f"{family}.{body.check}", "oldValue": None, "newValue": {"action": body.action, "threshold": body.threshold}},
            ], client=tx)
    except UniqueViolationError:
        raise _conflict_on_duplicate(
            f"A rule for {family}/{body.check} with this process and material scope already exists — edit it instead of creating a duplicate.")
    engine_config.invalidate()
    return {"rule": created}


@router.patch("/dfm-rules/{rule_id}")
async def update_dfm_rule(rule_id: str, body: DfmRuleUpdate, current_user: dict = Depends(require_role(["internal", "admin"]))):
    row = await db.dfmrule.find_unique(where={"id": rule_id})
    if not row:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Rule not found")
    data = body.model_dump(exclude_unset=True)
    if "action" in data and data["action"] not in VALID_ACTIONS:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY,
                            f"action must be one of {sorted(VALID_ACTIONS)}")
    if "severity" in data and data["severity"] not in VALID_SEVERITIES:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY,
                            f"severity must be one of {sorted(VALID_SEVERITIES)}")
    if data.get("threshold") is not None:
        require_finite(data["threshold"], "threshold")
    if not data:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "No fields to update")
    if "materialId" in data:
        if data["materialId"]:
            material = await db.material.find_unique(where={"id": data["materialId"]})
            if not material:
                raise HTTPException(status.HTTP_404_NOT_FOUND, f"Unknown material '{data['materialId']}'")
        await _assert_no_duplicate_rule(row.processFamily, row.processId, row.check, data["materialId"], exclude_id=rule_id)
    try:
        async with db.tx() as tx:
            updated = await tx.dfmrule.update(where={"id": rule_id}, data=cast(Any, data), include={"material": True})
            await write_audit(current_user.get("id"), "update", [
                {"scope": "DfmRule", "key": f"{row.processFamily}.{row.check}.{field}", "oldValue": getattr(row, field, None), "newValue": new_value}
                for field, new_value in data.items()
            ], client=tx)
    except UniqueViolationError:
        raise _conflict_on_duplicate(
            f"A rule for {row.processFamily}/{row.check} with this material already exists — edit that one instead.")
    engine_config.invalidate()
    return {"rule": updated}


# ── Post-processing charges ──────────────────────────────────────────────────

@router.get("/charges")
async def list_charges(processId: Optional[str] = None):
    where = {"processId": processId} if processId else None
    rows = await db.postprocessingcharge.find_many(where=cast(Any, where), order={"name": "asc"})
    return {"charges": rows}


@router.post("/charges", status_code=status.HTTP_201_CREATED)
async def create_charge(body: ChargeCreate, current_user: dict = Depends(require_role(["internal", "admin"]))):
    if body.trigger not in VALID_TRIGGERS:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, f"trigger must be one of {sorted(VALID_TRIGGERS)}")
    if body.chargeType not in VALID_CHARGE_TYPES:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, f"chargeType must be one of {sorted(VALID_CHARGE_TYPES)}")
    require_finite(body.amount, "amount")
    if body.amount < 0:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "amount must be >= 0")

    family = await resolve_process_family(body.processId, body.processFamily)
    data = body.model_dump(exclude_none=False)
    data["processFamily"] = family
    async with db.tx() as tx:
        created = await tx.postprocessingcharge.create(data=cast(Any, data))
        await write_audit(current_user.get("id"), "create", [
            {"scope": "PostProcessingCharge", "key": body.name, "oldValue": None, "newValue": body.amount},
        ], client=tx)
    engine_config.invalidate()
    return {"charge": created}


@router.patch("/charges/{charge_id}")
async def update_charge(charge_id: str, body: ChargeUpdate, current_user: dict = Depends(require_role(["internal", "admin"]))):
    row = await db.postprocessingcharge.find_unique(where={"id": charge_id})
    if not row:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Charge not found")
    data = body.model_dump(exclude_unset=True)
    if "amount" in data:
        require_finite(data["amount"], "amount")
        if data["amount"] < 0:
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "amount must be >= 0")
    if not data:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "No fields to update")
    async with db.tx() as tx:
        updated = await tx.postprocessingcharge.update(where={"id": charge_id}, data=cast(Any, data))
        await write_audit(current_user.get("id"), "update", [
            {"scope": "PostProcessingCharge", "key": f"{row.name}.{field}", "oldValue": getattr(row, field, None), "newValue": new_value}
            for field, new_value in data.items()
        ], client=tx)
    engine_config.invalidate()
    return {"charge": updated}
