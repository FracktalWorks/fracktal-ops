"""
engine_config.py — Admin CRUD over the Pricing Engine V2 config tables
========================================================================
EngineSetting / ProcessParameter / DfmRule / PostProcessingCharge.

All reads and writes require internal or admin role (opened to internal
2026-08-12 at the founder's request — staff quoting/reviewing orders need
to see and adjust what's actually driving a price, not just admin).
Every write validates against the row's min/max range (when present) and
invalidates the backend config cache so the next quote uses the new value.
"""

import math
from typing import Optional, Any, cast
from fastapi import APIRouter, HTTPException, status, Depends
from pydantic import BaseModel
from app.api.core.db import db
from app.api.routes.auth import require_role
from app.services import config as engine_config
from app.services import reference_cache
from app.services.pricing_engine import calculate_price
from prisma.enums import ProcessFamily
from prisma.types import (
    ProcessParameterWhereInput,
    ProcessParameterCreateInput,
    ProcessParameterOrderByInput,
    DfmRuleWhereInput,
    DfmRuleCreateInput,
    DfmRuleOrderByInput,
    PostProcessingChargeWhereInput,
    PostProcessingChargeCreateInput,
)

router = APIRouter(dependencies=[Depends(require_role(["internal", "admin"]))])


# ── Audit trail ──────────────────────────────────────────────────────────────
# Every write below now also records who changed what, from what, to what —
# closes the gap docs/contracts/admin-config.md §7 calls "non-negotiable once
# more than one person can change pricing": EngineSetting.updatedAt existed
# but recorded no actor or before/after value. The EngineConfigAudit table
# itself has existed since 2026-08-11 (found already-applied on the shared
# dev DB while reviewing PR #126) but nothing wrote to it until now.
async def _write_audit(user_id: Optional[str], action: str, changes: list[dict]):
    if not changes:
        return
    from prisma import Json
    await db.engineconfigaudit.create(data=cast(Any, {
        "userId": user_id,
        "action": action,
        "changes": Json(changes),
    }))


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


async def _resolve_process_family(process_id: Optional[str], given_family: Optional[ProcessFamily]) -> Optional[ProcessFamily]:
    """A row scoped to a specific Process must live in that process's own
    family bucket, or config.py's family-first lookup will never find it.
    Auto-fills processFamily from the Process row when omitted; rejects a
    mismatch rather than silently overriding what the admin typed."""
    if not process_id:
        return given_family
    process = await db.process.find_unique(where={"id": process_id})
    if not process:
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"Unknown process '{process_id}'")
    if given_family is not None and given_family != process.family:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_ENTITY,
            f"processFamily '{given_family}' does not match process '{process.name}''s own family '{process.family}'",
        )
    return process.family


_VALID_ACTIONS = {"pass", "warn", "surcharge", "consult", "block"}
_VALID_SEVERITIES = {"info", "warning", "critical"}
# Every check dfm_policy.py::_check_violated actually knows how to evaluate.
# A DfmRule with any other `check` string was previously accepted (no
# validation existed) and would then silently NEVER fire — _check_violated
# falls through to `return False` for an unrecognized check name, so a
# misspelled rule (e.g. "thinwall") looks like it saved fine in the admin
# console but is dead weight forever, with no error anywhere.
_VALID_CHECKS = {
    "thin_wall", "manifold", "overhang", "support_burn", "oversize",
    "trapped_volume", "powder_escape"
    # "clearance" removed 2026-08-20 — no real measurement ever fed it
    # (pricing.py hardcoded 999.0, which can never violate any threshold)
    # and apps/dfm has no distinct clearance check to source one from; see
    # dfm_policy.py's _BELOW_THRESHOLD_CHECKS comment for the full reasoning.
}


def _require_finite(value: float, label: str):
    # NaN/±inf compare False against both bounds below (`nan < min_v` and
    # `nan > max_v` are both False), so _check_range on its own lets a NaN
    # value through untouched — it then propagates silently into every
    # subsequent quote's arithmetic (round(nan, 2) == nan, still "succeeds").
    if not math.isfinite(value):
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY,
                            f"{label} must be a finite number, got {value!r}")


def _check_range(value: float, min_v, max_v, label: str):
    _require_finite(value, label)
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
async def update_setting(key: str, body: ValueUpdate, current_user: dict = Depends(require_role(["internal", "admin"]))):
    row = await db.enginesetting.find_unique(where={"key": key})
    if not row:
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"Unknown setting '{key}'")
    _check_range(body.value, row.minValue, row.maxValue, key)
    updated = await db.enginesetting.update(where={"key": key}, data={"value": body.value})
    engine_config.invalidate()
    await _write_audit(current_user.get("id"), "update", [
        {"scope": "EngineSetting", "key": key, "oldValue": row.value, "newValue": body.value},
    ])
    return {"setting": updated}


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


async def _assert_no_duplicate_parameter(process_family: Optional[ProcessFamily], process_id: Optional[str], key: str, exclude_id: Optional[str] = None):
    """Same app-layer guard as _assert_no_duplicate_rule — the DB unique
    constraint can't stop two processId=NULL rows for the same
    family+key (NULLs are distinct in SQL), so enforce "at most one" here."""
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
    family = await _resolve_process_family(body.processId, body.processFamily)
    _require_finite(body.value, body.key)
    if body.minValue is not None:
        _require_finite(body.minValue, f"{body.key}.minValue")
    if body.maxValue is not None:
        _require_finite(body.maxValue, f"{body.key}.maxValue")
    await _assert_no_duplicate_parameter(family, body.processId, body.key)
    data = body.model_dump(exclude_none=False)
    data["processFamily"] = family
    created = await db.processparameter.create(data=data) # type: ignore
    engine_config.invalidate()
    await _write_audit(current_user.get("id"), "create", [
        {"scope": "ProcessParameter", "key": f"{family}.{body.key}", "oldValue": None, "newValue": body.value},
    ])
    return {"parameter": created}


@router.patch("/process-parameters/{param_id}")
async def update_process_parameter(param_id: str, body: ValueUpdate, current_user: dict = Depends(require_role(["internal", "admin"]))):
    row = await db.processparameter.find_unique(where={"id": param_id})
    if not row:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Parameter not found")
    _check_range(body.value, row.minValue, row.maxValue, f"{row.processFamily}.{row.key}")
    updated = await db.processparameter.update(where={"id": param_id}, data={"value": body.value})
    engine_config.invalidate()
    await _write_audit(current_user.get("id"), "update", [
        {"scope": "ProcessParameter", "key": f"{row.processFamily}.{row.key}", "oldValue": row.value, "newValue": body.value},
    ])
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
    """App-layer guard for the documented DB gap: the unique constraint
    can't stop two materialId=NULL rows for the same family+check (standard
    SQL treats NULLs as distinct), so enforce "at most one" here instead."""
    existing = await db.dfmrule.find_many(where={"processFamily": process_family, "check": check, "materialId": material_id}) # type: ignore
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
    if body.action not in _VALID_ACTIONS:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, f"action must be one of {sorted(_VALID_ACTIONS)}")
    if body.severity not in _VALID_SEVERITIES:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, f"severity must be one of {sorted(_VALID_SEVERITIES)}")
    if body.check not in _VALID_CHECKS:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, f"check must be one of {sorted(_VALID_CHECKS)}")
    if body.threshold is not None:
        _require_finite(body.threshold, "threshold")
    if body.materialId:
        material = await db.material.find_unique(where={"id": body.materialId})
        if not material:
            raise HTTPException(status.HTTP_404_NOT_FOUND, f"Unknown material '{body.materialId}'")

    family = await _resolve_process_family(body.processId, body.processFamily)
    await _assert_no_duplicate_rule(family, body.processId, body.check, body.materialId)

    data = body.model_dump(exclude_none=False)
    data["processFamily"] = family
    created = await db.dfmrule.create(
        data=data, # type: ignore
        include={"material": True},
    )
    engine_config.invalidate()
    await _write_audit(current_user.get("id"), "create", [
        {"scope": "DfmRule", "key": f"{family}.{body.check}", "oldValue": None, "newValue": {"action": body.action, "threshold": body.threshold}},
    ])
    return {"rule": created}


@router.patch("/dfm-rules/{rule_id}")
async def update_dfm_rule(rule_id: str, body: DfmRuleUpdate, current_user: dict = Depends(require_role(["internal", "admin"]))):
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
    if data.get("threshold") is not None:
        _require_finite(data["threshold"], "threshold")
    if not data:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "No fields to update")
    if "materialId" in data:
        if data["materialId"]:
            material = await db.material.find_unique(where={"id": data["materialId"]})
            if not material:
                raise HTTPException(status.HTTP_404_NOT_FOUND, f"Unknown material '{data['materialId']}'")
        await _assert_no_duplicate_rule(row.processFamily, row.processId, row.check, data["materialId"], exclude_id=rule_id)
    updated = await db.dfmrule.update(where={"id": rule_id}, data=cast(Any, data), include={"material": True})
    engine_config.invalidate()
    await _write_audit(current_user.get("id"), "update", [
        {"scope": "DfmRule", "key": f"{row.processFamily}.{row.check}.{field}", "oldValue": getattr(row, field, None), "newValue": new_value}
        for field, new_value in data.items()
    ])
    return {"rule": updated}


# ── Post-processing charges ──────────────────────────────────────────────────

@router.get("/charges")
async def list_charges(processId: Optional[str] = None):
    where = {"processId": processId} if processId else None
    rows = await db.postprocessingcharge.find_many(where=cast(Any, where), order={"name": "asc"})
    return {"charges": rows}


_VALID_TRIGGERS = {"oversize_split", "dfm_rule", "manual"}
_VALID_CHARGE_TYPES = {"flat", "per_seam", "per_cm2", "per_hour"}


@router.post("/charges", status_code=status.HTTP_201_CREATED)
async def create_charge(body: ChargeCreate, current_user: dict = Depends(require_role(["internal", "admin"]))):
    if body.trigger not in _VALID_TRIGGERS:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, f"trigger must be one of {sorted(_VALID_TRIGGERS)}")
    if body.chargeType not in _VALID_CHARGE_TYPES:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, f"chargeType must be one of {sorted(_VALID_CHARGE_TYPES)}")
    _require_finite(body.amount, "amount")
    if body.amount < 0:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "amount must be >= 0")

    family = await _resolve_process_family(body.processId, body.processFamily)
    data = body.model_dump(exclude_none=False)
    data["processFamily"] = family
    created = await db.postprocessingcharge.create(data=cast(Any, data))
    engine_config.invalidate()
    await _write_audit(current_user.get("id"), "create", [
        {"scope": "PostProcessingCharge", "key": body.name, "oldValue": None, "newValue": body.amount},
    ])
    return {"charge": created}


@router.patch("/charges/{charge_id}")
async def update_charge(charge_id: str, body: ChargeUpdate, current_user: dict = Depends(require_role(["internal", "admin"]))):
    row = await db.postprocessingcharge.find_unique(where={"id": charge_id})
    if not row:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Charge not found")
    data = body.model_dump(exclude_unset=True)
    if "amount" in data:
        _require_finite(data["amount"], "amount")
        if data["amount"] < 0:
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "amount must be >= 0")
    if not data:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "No fields to update")
    updated = await db.postprocessingcharge.update(where={"id": charge_id}, data=cast(Any, data))
    engine_config.invalidate()
    await _write_audit(current_user.get("id"), "update", [
        {"scope": "PostProcessingCharge", "key": f"{row.name}.{field}", "oldValue": getattr(row, field, None), "newValue": new_value}
        for field, new_value in data.items()
    ])
    return {"charge": updated}

# ── Machine Material Overrides ───────────────────────────────────────────────

class MachineMaterialCreate(BaseModel):
    machineId: str
    materialId: str
    costPerHourOverride: Optional[float] = None

class MachineMaterialUpdate(BaseModel):
    costPerHourOverride: Optional[float] = None
    isActive: Optional[bool] = None

@router.get("/machine-materials")
async def list_machine_materials():
    rows = await db.machinematerial.find_many(
        include={"machine": True, "material": True}
    )
    return {"machineMaterials": [r.model_dump() for r in rows]}

@router.post("/machine-materials", status_code=status.HTTP_201_CREATED)
async def create_machine_material(body: MachineMaterialCreate, current_user: dict = Depends(require_role(["internal", "admin"]))):
    existing = await db.machinematerial.find_first(where={"machineId": body.machineId, "materialId": body.materialId})
    if existing:
        raise HTTPException(status.HTTP_409_CONFLICT, "Mapping already exists for this machine and material.")
    data = body.model_dump(exclude_none=True)
    created = await db.machinematerial.create(data=cast(Any, data), include={"machine": True, "material": True})
    engine_config.invalidate()
    reference_cache.invalidate("machine_materials")
    await _write_audit(current_user.get("id"), "create", [
        {"scope": "MachineMaterial", "key": f"{body.machineId}.{body.materialId}", "oldValue": None, "newValue": body.costPerHourOverride},
    ])
    return {"machineMaterial": created.model_dump()}

@router.patch("/machine-materials/{id}")
async def update_machine_material(id: str, body: MachineMaterialUpdate, current_user: dict = Depends(require_role(["internal", "admin"]))):
    row = await db.machinematerial.find_unique(where={"id": id})
    if not row:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "MachineMaterial not found")
    data = body.model_dump(exclude_unset=True)
    if not data:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "No fields to update")
    updated = await db.machinematerial.update(where={"id": id}, data=cast(Any, data), include={"machine": True, "material": True})
    if not updated:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "MachineMaterial not found during update")
    engine_config.invalidate()
    reference_cache.invalidate("machine_materials")
    await _write_audit(current_user.get("id"), "update", [
        {"scope": "MachineMaterial", "key": f"{row.machineId}.{row.materialId}.{field}", "oldValue": getattr(row, field, None), "newValue": new_value}
        for field, new_value in data.items()
    ])
    return {"machineMaterial": updated.model_dump()}

@router.delete("/machine-materials/{id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_machine_material(id: str, current_user: dict = Depends(require_role(["internal", "admin"]))):
    row = await db.machinematerial.find_unique(where={"id": id})
    if not row:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "MachineMaterial not found")
    await db.machinematerial.delete(where={"id": id})
    engine_config.invalidate()
    reference_cache.invalidate("machine_materials")
    await _write_audit(current_user.get("id"), "delete", [
        {"scope": "MachineMaterial", "key": f"{row.machineId}.{row.materialId}", "oldValue": row.costPerHourOverride, "newValue": None},
    ])
    return None

# ── Parameter sets (per-process quality tiers) ────────────────────────────────
# Closes the gap docs/PRICING-ENGINE-SPEC.md's reconciliation note flagged:
# today's PrecisionOption is a flat, non-technology-scoped stand-in — one
# global precision list shared across every process, not real per-process
# quality tiers. ParameterSet has existed in schema.prisma since 2026-08-11
# but nothing read or wrote it. See pricing.py's precision-resolution block
# for the read side (a ParameterSet scoped to the resolved process wins over
# the flat PrecisionOption fallback when both exist for the same label).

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
    _require_finite(body.layerHeightMm, "layerHeightMm")
    if body.layerHeightMm <= 0:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "layerHeightMm must be > 0")
    _require_finite(body.multiplier, "multiplier")
    existing = await db.parameterset.find_first(where={"processId": body.processId, "label": body.label})
    if existing:
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            f"A parameter set '{body.label}' already exists for process '{process.name}' — edit it instead.",
        )
    created = await db.parameterset.create(data=cast(Any, body.model_dump()), include={"process": True})
    engine_config.invalidate()
    reference_cache.invalidate("parameter_sets")
    await _write_audit(current_user.get("id"), "create", [
        {"scope": "ParameterSet", "key": f"{process.name}.{body.label}", "oldValue": None, "newValue": {"layerHeightMm": body.layerHeightMm, "multiplier": body.multiplier}},
    ])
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
        _require_finite(data["layerHeightMm"], "layerHeightMm")
        if data["layerHeightMm"] <= 0:
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "layerHeightMm must be > 0")
    if "multiplier" in data:
        _require_finite(data["multiplier"], "multiplier")
    updated = await db.parameterset.update(where={"id": param_set_id}, data=cast(Any, data), include={"process": True})
    if not updated:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Parameter set not found during update")
    engine_config.invalidate()
    reference_cache.invalidate("parameter_sets")
    process_name = row.process.name if row.process else row.processId
    await _write_audit(current_user.get("id"), "update", [
        {"scope": "ParameterSet", "key": f"{process_name}.{row.label}.{field}", "oldValue": getattr(row, field, None), "newValue": new_value}
        for field, new_value in data.items()
    ])
    return {"parameterSet": updated.model_dump()}


@router.delete("/parameter-sets/{param_set_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_parameter_set(param_set_id: str, current_user: dict = Depends(require_role(["internal", "admin"]))):
    row = await db.parameterset.find_unique(where={"id": param_set_id}, include={"process": True})
    if not row:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Parameter set not found")
    await db.parameterset.delete(where={"id": param_set_id})
    engine_config.invalidate()
    reference_cache.invalidate("parameter_sets")
    process_name = row.process.name if row.process else row.processId
    await _write_audit(current_user.get("id"), "delete", [
        {"scope": "ParameterSet", "key": f"{process_name}.{row.label}", "oldValue": {"layerHeightMm": row.layerHeightMm, "multiplier": row.multiplier}, "newValue": None},
    ])
    return None


# ── Audit trail (read) ────────────────────────────────────────────────────────

@router.get("/audit")
async def list_audit_log(limit: int = 100):
    rows = await db.engineconfigaudit.find_many(
        order={"createdAt": "desc"},
        take=min(limit, 500),
        include={"user": True},
    )
    return {"audit": [r.model_dump() for r in rows]}


# ── Back-Test (Task D2) ──────────────────────────────────────────────────────

class BacktestRequest(BaseModel):
    orderItemId: str

@router.post("/backtest")
async def backtest_price(body: BacktestRequest):
    order_item = await db.orderitem.find_unique(
        where={"id": body.orderItemId},
        include={
            "order": {
                "include": {
                    "quoteLineItems": {
                        "include": {
                            "process": True,
                            "material": True,
                            "machine": True
                        }
                    }
                }
            }
        }
    )
    if not order_item:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "OrderItem not found")

    # Match slicer data from QuoteLineItem
    matched_qli = None
    if order_item.order and order_item.order.quoteLineItems:
        for qli in order_item.order.quoteLineItems:
            qli_process = qli.process.name if qli.process else None
            qli_material = qli.material.name if qli.material else None
            if (qli.folderPath == order_item.folderPath) or (qli_process == order_item.processName and qli_material == order_item.materialName):
                matched_qli = qli
                break

    if not matched_qli:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Could not match OrderItem to a QuoteLineItem for slicer data")

    # Try to find UploadedFile to get geometry
    file_data = None
    if order_item.folderPath:
        file_data = await db.uploadedfile.find_first(
            where={"fileUrl": order_item.folderPath}
        )

    geometry = {
        "volumeMm3": file_data.volumeMm3 if (file_data and file_data.volumeMm3) else 0.0,
        "surfaceAreaMm2": file_data.surfaceAreaMm2 if (file_data and file_data.surfaceAreaMm2) else 0.0,
        "boundingBox": [
            file_data.boundingBoxX if (file_data and file_data.boundingBoxX) else 0, 
            file_data.boundingBoxY if (file_data and file_data.boundingBoxY) else 0, 
            file_data.boundingBoxZ if (file_data and file_data.boundingBoxZ) else 0
        ],
        "triangleCount": file_data.triangleCount if (file_data and file_data.triangleCount) else 0,
        "isManifold": file_data.isManifold if (file_data and file_data.isManifold) else False
    }

    slicer = {
        "printTimeSeconds": matched_qli.printTimeSeconds or 0.0,
        "filamentGrams": matched_qli.filamentGrams or 0.0,
        "filamentMeters": 0.0,
        "filamentVolumeMm3": (matched_qli.filamentGrams * 1000.0 / 1.24) if matched_qli.filamentGrams else 0.0, # naive fallback
        "layers": matched_qli.layers or 0,
        "supportVolumeMm3": matched_qli.supportVolumeMm3 or 0.0,
        "infillVolumeMm3": matched_qli.infillVolumeMm3 or 0.0,
        "shellVolumeMm3": matched_qli.shellVolumeMm3 or 0.0,
    }

    process = matched_qli.process
    material = matched_qli.material
    machine = matched_qli.machine

    config = {
        "materialId": material.id if material else None,
        "precisionId": order_item.precisionLabel or "standard",
        "quantity": order_item.quantity,
        "machineId": machine.id if machine else None,
        "processId": process.id if process else None,
    }

    resolved_material = {
        "ratePerGram":        material.pricePerGram,
        "density":            material.density,
        "label":              material.name,
        "marginPercent":      material.marginPercent,
        "pricePerArea":       material.pricePerArea,
        "startupCostBase":    material.startupCostBase,
        "machineCostPerHour": material.machineCostPerHour,
    } if material else {}
    
    resolved_process = process.model_dump() if process else {}
    resolved_machine = {
        "name":        machine.name,
        "costPerHour": machine.costPerHour,
    } if machine else {}

    resolved_config = await engine_config.get_config()

    payload = {
        "geometry": geometry,
        "slicer": slicer,
        "config": config,
        "resolvedMaterial": resolved_material,
        "resolvedMachine": resolved_machine,
        "resolvedProcess": resolved_process,
        "resolvedConfig": resolved_config
    }

    try:
        price_data = calculate_price(payload)
        return {
            "oldPrice": order_item.totalPrice,
            "newPrice": price_data["total_price"],
            "breakdown": price_data["break_down"],
            "processBreakdown": price_data.get("processBreakdown")
        }
    except Exception as e:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Failed to backtest price: {str(e)}",
        )


# ──────────────────────────────────────────────────────────────────────────────
# GET /api/admin/engine/slice-cache/metrics — Slice Cache Telemetry
# ──────────────────────────────────────────────────────────────────────────────

@router.get("/slice-cache/metrics")
async def get_slice_cache_metrics():
    """
    Computes and returns telemetry metrics for the SliceCache.
    """
    try:
        # Total cached items (number of records)
        cached_count = await db.slicecache.count()
        
        # Calculate sum of hit counts using raw SQL
        sum_result = await db.query_raw('SELECT COALESCE(SUM("hitCount"), 0) as total_hits FROM "slice_cache";')
        total_hits = int(sum_result[0]["total_hits"]) if sum_result else 0
        
        # Misses are exactly equal to the number of records (each record represents a miss)
        total_misses = cached_count
        
        total_requests = total_hits + total_misses
        hit_rate = (total_hits / total_requests * 100.0) if total_requests > 0 else 0.0
        
        # Get the top 5 most frequently hit cache entries
        top_hits = await db.slicecache.find_many(
            order={"hitCount": "desc"},
            take=5
        )
        
        # Map top hits to clean response
        top_entries = []
        for entry in top_hits:
            top_entries.append({
                "id": entry.id,
                "fileHash": entry.fileHash,
                "hitCount": entry.hitCount,
                "lastAccessedAt": entry.lastAccessedAt,
                "createdAt": entry.createdAt,
                "config": entry.configJson
            })
            
        return {
            "cachedCount": cached_count,
            "totalHits": total_hits,
            "totalMisses": total_misses,
            "totalRequests": total_requests,
            "hitRatePercent": round(hit_rate, 2),
            "topEntries": top_entries
        }
    except Exception as e:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Failed to fetch slice cache metrics: {str(e)}",
        )

