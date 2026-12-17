"""
engine_shared.py — helpers shared across the split engine_config.py routers
========================================================================
engine_config.py was one 752-line file covering 8 unrelated resources
(settings, process parameters, DFM rules, charges, machine-materials,
parameter sets, audit log, backtest, slice-cache metrics) under one
prefix — a "God router" flagged in the 2026-09-11 API surface audit.
Split 2026-09-12 into engine_settings.py / engine_pricing_rules.py /
engine_parameter_sets.py / engine_ops.py (all still mounted at
/api/internal/engine — this is a code-organization change only, no URL
moved) plus machine_materials.py (genuinely relocated to its own
/api/internal/machine-materials prefix, a peer of machines.py, per the
audit's own recommendation). This module holds the pieces every split-out
file needs so none of them duplicate it.
"""

import math
from typing import Optional, Any, cast
from fastapi import HTTPException, status
from app.api.core.db import db


# ── Audit trail ──────────────────────────────────────────────────────────────
# Every write records who changed what, from what, to what — closes the gap
# docs/contracts/admin-config.md §7 calls "non-negotiable once more than one
# person can change pricing": EngineSetting.updatedAt existed but recorded no
# actor or before/after value. The EngineConfigAudit table itself has existed
# since 2026-08-11 but nothing wrote to it until this was added.
#
# `client` is required and must be the db.tx() that made the change (#611).
# Writing the audit row after the change, outside a transaction, meant a
# failed audit insert left the change live with no record, and the caller
# got a 500 for a save that had worked. Inside one tx, both land or neither
# does. Callers clear their caches only after the tx block exits.
async def write_audit(user_id: Optional[str], action: str, changes: list[dict], *, client: Any):
    if not changes:
        return
    from prisma import Json
    await client.engineconfigaudit.create(data=cast(Any, {
        "userId": user_id,
        "action": action,
        "changes": Json(changes),
    }))


async def resolve_process_family(process_id: Optional[str], given_family):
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


def require_finite(value: float, label: str):
    # NaN/±inf compare False against both bounds below (`nan < min_v` and
    # `nan > max_v` are both False), so a naive range check on its own lets
    # a NaN value through untouched — it then propagates silently into every
    # subsequent quote's arithmetic (round(nan, 2) == nan, still "succeeds").
    if not math.isfinite(value):
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY,
                            f"{label} must be a finite number, got {value!r}")


def check_range(value: float, min_v, max_v, label: str):
    require_finite(value, label)
    if min_v is not None and value < min_v:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY,
                            f"{label} must be >= {min_v}")
    if max_v is not None and value > max_v:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY,
                            f"{label} must be <= {max_v}")


VALID_ACTIONS = {"pass", "warn", "surcharge", "consult", "block"}
VALID_SEVERITIES = {"info", "warning", "critical"}
# Every check dfm_policy.py::_check_violated actually knows how to evaluate.
# A DfmRule with any other `check` string was previously accepted (no
# validation existed) and would then silently NEVER fire — _check_violated
# falls through to `return False` for an unrecognized check name, so a
# misspelled rule (e.g. "thinwall") looks like it saved fine in the admin
# console but is dead weight forever, with no error anywhere.
VALID_CHECKS = {
    "thin_wall", "manifold", "overhang", "support_burn", "oversize",
    "trapped_volume", "powder_escape"
    # "clearance" removed 2026-08-20 — no real measurement ever fed it
    # (pricing.py hardcoded 999.0, which can never violate any threshold)
    # and apps/dfm has no distinct clearance check to source one from; see
    # dfm_policy.py's _BELOW_THRESHOLD_CHECKS comment for the full reasoning.
}

VALID_TRIGGERS = {"oversize_split", "dfm_rule", "manual"}
VALID_CHARGE_TYPES = {"flat", "per_seam", "per_cm2", "per_hour"}
