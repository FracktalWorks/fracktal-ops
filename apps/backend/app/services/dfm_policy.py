"""
DFM policy — measurements to configured action
================================================
Turns raw DFM measurements into a configured action (pass/warn/surcharge/
consult/block) by evaluating them against the resolved DfmRule set for a
process family + material (see config.py::dfm_rules_for — material-specific
rows override material-agnostic ones, which override processFamily=NULL
catch-alls, formerly represented by a "*" string sentinel before the
per-process schema redesign made processFamily a real nullable enum).

This is the measurement -> action evaluator named in the existing backlog
(TEAM-TASKS.md C2.1); the *resolution* of which rule applies already lived in
config.py before this file existed. Wiring this into the live
/pricing/calculate response (TEAM-TASKS.md C2.2/C2.3) is separate, tracked,
not-yet-scheduled work — this module is deliberately usable standalone
(e.g. by apps/dfm's "Full DFM Report" quote-flow integration, F4) without
requiring that wiring first.
"""

from typing import Optional

from app.services.config import get_config, dfm_rules_for

# Each check's failure direction. Boolean checks have no threshold — the
# caller passes the flag already inverted so True always means "this
# violates the rule" (e.g. pass `not is_manifold`, not `is_manifold`).
_ABOVE_THRESHOLD_CHECKS = {"overhang", "support_burn", "trapped_volume"}
_BELOW_THRESHOLD_CHECKS = {"thin_wall", "powder_escape"}
_BOOLEAN_CHECKS = {"manifold", "oversize"}
# "clearance" deliberately removed 2026-08-20 (was in _BELOW_THRESHOLD_CHECKS).
# pricing.py fed it a hardcoded 999.0 that could never violate any realistic
# threshold — a check that LOOKED configurable in the admin UI (a DfmRule
# with check="clearance" saves fine) but was structurally dead: nothing
# anywhere ever measured a real "clearance" value. Investigated whether
# apps/dfm's check_cavity_access (narrow-opening diameter data) could be
# wired through as an honest proxy instead — it can't, because that exact
# data is already what powers the separate "powder_escape" check two lines
# up (see pricing.py's dfm_result["cavity"]["narrow_openings"] handling).
# Relabeling the same measurement as a second, differently-named check would
# just be a duplicate control, not a real one — apps/dfm has no distinct
# minimum-gap/clearance check to source a genuine value from (confirmed
# against apps/dfm/HOW_IT_WORKS.md's full check list and main.py's /analyze
# signature, which doesn't even accept a clearanceLimit param — FastAPI was
# silently dropping it). An unrecognized check name here still safely
# no-ops via _check_violated's fallthrough `return False`, so any
# already-seeded DfmRule row with check="clearance" (see seed_config.py's
# polyjet row) keeps behaving exactly as it silently did before — inert —
# instead of ever pretending to be a working gate. engine_config.py's
# _VALID_CHECKS was updated the same day so no *new* clearance rule can be
# created going forward.

_ACTION_SEVERITY = {"pass": 0, "warn": 1, "surcharge": 2, "consult": 3, "block": 4}


def _check_violated(check: str, threshold: Optional[float], measurements: dict) -> bool:
    if check in _BOOLEAN_CHECKS:
        return bool(measurements.get(check, False))
    value = measurements.get(check)
    if value is None or threshold is None:
        return False
    if check in _ABOVE_THRESHOLD_CHECKS:
        return value > threshold
    if check in _BELOW_THRESHOLD_CHECKS:
        return value < threshold
    return False


async def evaluate(process_family: str, material_id: Optional[str], measurements: dict) -> dict:
    """
    measurements example:
        {"overhang": 32.5, "thin_wall": 0.28, "manifold": False,
         "support_burn": 0.4, "oversize": False}
    Boolean entries (manifold, oversize) must already mean "True = violates
    the rule" — pass `not is_manifold`, and `is_oversized` as-is.

    Returns {"verdict": <most severe action across all violated rules>,
             "violations": [...], "chargeIds": [...]}.
    """
    config = await get_config()
    rules = dfm_rules_for(config, process_family, material_id)

    violations = []
    charge_ids = []
    worst_action = "pass"

    for rule in rules:
        if not _check_violated(rule["check"], rule.get("threshold"), measurements):
            continue
        violations.append({
            "check": rule["check"],
            "action": rule["action"],
            "severity": rule["severity"],
            "threshold": rule.get("threshold"),
        })
        if rule["action"] == "surcharge" and rule.get("surchargeId"):
            charge_ids.append(rule["surchargeId"])
        if _ACTION_SEVERITY.get(rule["action"], 0) > _ACTION_SEVERITY.get(worst_action, 0):
            worst_action = rule["action"]

    return {"verdict": worst_action, "violations": violations, "chargeIds": charge_ids}
