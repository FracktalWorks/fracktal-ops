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
    for rule in rule_rows:
        dfm_rules.setdefault(rule.processFamily, []).append({
            "check": rule.check, "threshold": rule.threshold,
            "severity": rule.severity, "action": rule.action,
            "surchargeId": rule.surchargeId,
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


def dfm_rules_for(config: dict, family: str) -> list:
    """Family-specific rules plus '*' catch-alls (family row wins per check)."""
    rules = {r["check"]: r for r in config.get("dfmRules", {}).get("*", [])}
    for r in config.get("dfmRules", {}).get(family, []):
        rules[r["check"]] = r
    return list(rules.values())
