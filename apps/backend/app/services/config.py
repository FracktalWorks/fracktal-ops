"""
Engine config service
=====================
Read-through cache over the Pricing Engine V2 config tables
(EngineSetting / ProcessParameter / DfmRule / PostProcessingCharge).

Design (see docs/PRICING-ENGINE-V2-PROPOSAL.md §B2):
- The backend is the single policy owner; analyzer services stay stateless.
- Admin CRUD routes call invalidate() after every write (same process), and
  a TTL guards multi-replica deployments where another instance wrote.
- Consumers receive plain dicts so pricing_engine/process_models remain pure
  functions (config is injected through the payload, like resolvedMaterial).
"""

import time
import logging

from app.api.core.db import db

logger = logging.getLogger("uvicorn")

_TTL_SECONDS = 60.0

_cache: dict = {"data": None, "fetched_at": 0.0}


async def _load() -> dict:
    settings_rows = await db.enginesetting.find_many()
    param_rows = await db.processparameter.find_many()
    rule_rows = await db.dfmrule.find_many(where={"isActive": True})
    charge_rows = await db.postprocessingcharge.find_many(where={"isActive": True})

    settings = {r.key: r.value for r in settings_rows}

    process_params: dict[str, dict[str, float]] = {}
    for r in param_rows:
        process_params.setdefault(r.processFamily, {})[r.key] = r.value

    dfm_rules: dict[str, list] = {}
    for r in rule_rows:
        dfm_rules.setdefault(r.processFamily, []).append({
            "check": r.check, "threshold": r.threshold,
            "severity": r.severity, "action": r.action,
            "surchargeId": r.surchargeId,
            "materialId": r.materialId,
            "updatedAt": r.updatedAt,
        })

    charges = [{
        "id": c.id, "name": c.name, "processFamily": c.processFamily,
        "trigger": c.trigger, "chargeType": c.chargeType, "amount": c.amount,
    } for c in charge_rows]

    return {
        "settings": settings,
        "processParams": process_params,
        "dfmRules": dfm_rules,
        "charges": charges,
    }


async def get_config() -> dict:
    """Full config snapshot (cached). Returns empty structures on DB failure
    so pricing falls back to code defaults rather than erroring a quote."""
    now = time.monotonic()
    if _cache["data"] is not None and (now - _cache["fetched_at"]) < _TTL_SECONDS:
        return _cache["data"]
    try:
        _cache["data"] = await _load()
        _cache["fetched_at"] = now
    except Exception as e:
        logger.error(f"Engine config load failed — using code defaults: {e}")
        if _cache["data"] is None:
            return {"settings": {}, "processParams": {}, "dfmRules": {}, "charges": []}
    return _cache["data"]


def invalidate() -> None:
    """Called by admin CRUD routes after any config write."""
    _cache["data"] = None
    _cache["fetched_at"] = 0.0


def dfm_rules_for(config: dict, family: str, material_id: str | None = None) -> list:
    """
    Resolve the effective rule per check, precedence low-to-high:
      "*" family, no material  →  this family, no material  →  this family,
      this material.
    A later, more-specific row overrides an earlier one for the same check —
    same override-cascade shape as pricing_engine.py's material → process →
    global fallback.

    Ties (e.g. two materialId=NULL rows for the same family+check — possible
    per the DB constraint's documented NULL-uniqueness gap, see schema.prisma)
    are broken by `updatedAt`, most recent wins, rather than left to
    insertion-order chance.
    """
    def _apply(rules: dict, rows: list):
        # Sort so that within an equal-specificity group, the most recently
        # updated row is applied last (and therefore wins).
        for r in sorted(rows, key=lambda r: r.get("updatedAt") or 0):
            rules[r["check"]] = r

    rules: dict[str, dict] = {}
    # None-keyed bucket = rules with processFamily=NULL, i.e. applies to every
    # family (was previously a magic "*" string sentinel — see schema.prisma).
    _apply(rules, [r for r in config.get("dfmRules", {}).get(None, []) if not r.get("materialId")])
    _apply(rules, [r for r in config.get("dfmRules", {}).get(family, []) if not r.get("materialId")])
    if material_id:
        _apply(rules, [r for r in config.get("dfmRules", {}).get(family, []) if r.get("materialId") == material_id])
    return list(rules.values())
