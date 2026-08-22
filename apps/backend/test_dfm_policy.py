"""
DFM Policy — Unit Tests
=========================
Tests for app/services/config.py::dfm_rules_for (material-aware resolution)
and app/services/dfm_policy.py::evaluate (measurement -> action dispatch).
Both are exercised as pure functions against synthetic config dicts — no DB.
"""

import unittest
from unittest.mock import patch

from app.services.config import dfm_rules_for, process_params_for
from app.services.dfm_policy import evaluate, _check_violated


def make_config(rules_by_family: dict) -> dict:
    return {"dfmRules": rules_by_family}


class TestDfmRulesFor(unittest.TestCase):
    def test_material_specific_rule_overrides_family_rule(self):
        config = make_config({
            "fdm": [
                {"check": "thin_wall", "threshold": 0.4, "action": "warn", "severity": "warning", "materialId": None, "updatedAt": 1},
                {"check": "thin_wall", "threshold": 0.6, "action": "block", "severity": "critical", "materialId": "mat-cf-nylon", "updatedAt": 2},
            ],
        })
        resolved = {r["check"]: r for r in dfm_rules_for(config, "fdm", material_id="mat-cf-nylon")}
        self.assertEqual(resolved["thin_wall"]["threshold"], 0.6)
        self.assertEqual(resolved["thin_wall"]["action"], "block")

    def test_material_without_specific_rule_falls_back_to_family(self):
        config = make_config({
            "fdm": [
                {"check": "thin_wall", "threshold": 0.4, "action": "warn", "severity": "warning", "materialId": None, "updatedAt": 1},
                {"check": "thin_wall", "threshold": 0.6, "action": "block", "severity": "critical", "materialId": "mat-cf-nylon", "updatedAt": 2},
            ],
        })
        # A different material (mat-pla) has no specific row -> gets the family fallback.
        resolved = {r["check"]: r for r in dfm_rules_for(config, "fdm", material_id="mat-pla")}
        self.assertEqual(resolved["thin_wall"]["threshold"], 0.4)

    def test_wildcard_family_rule_used_when_no_specific_family_rule(self):
        # None = "applies to every family" — was the "*" string sentinel
        # before the per-process schema redesign made processFamily a real
        # nullable ProcessFamily enum (see schema.prisma).
        config = make_config({
            None: [{"check": "manifold", "threshold": None, "action": "consult", "severity": "critical", "materialId": None, "updatedAt": 1}],
        })
        resolved = {r["check"]: r for r in dfm_rules_for(config, "fdm")}
        self.assertEqual(resolved["manifold"]["action"], "consult")

    def test_family_rule_overrides_wildcard(self):
        config = make_config({
            None: [{"check": "oversize", "threshold": None, "action": "consult", "severity": "warning", "materialId": None, "updatedAt": 1}],
            "fdm": [{"check": "oversize", "threshold": None, "action": "block", "severity": "critical", "materialId": None, "updatedAt": 2}],
        })
        resolved = {r["check"]: r for r in dfm_rules_for(config, "fdm")}
        self.assertEqual(resolved["oversize"]["action"], "block")

    def test_duplicate_null_material_rows_broken_by_updated_at(self):
        """The documented NULL-uniqueness gap: two materialId=NULL rows for
        the same family+check. Most recently updated must win, not whichever
        happened to be inserted first."""
        config = make_config({
            "fdm": [
                {"check": "overhang", "threshold": 45.0, "action": "warn", "severity": "warning", "materialId": None, "updatedAt": 1},
                {"check": "overhang", "threshold": 50.0, "action": "warn", "severity": "warning", "materialId": None, "updatedAt": 5},
            ],
        })
        resolved = {r["check"]: r for r in dfm_rules_for(config, "fdm")}
        self.assertEqual(resolved["overhang"]["threshold"], 50.0)

    def test_process_specific_rule_overrides_family_rule(self):
        """Two Process rows sharing a family (e.g. two SLA machines) must be
        able to diverge — a processId-scoped row wins over the family-wide
        default, same shape as the pre-existing material override."""
        config = make_config({
            "sla": [
                {"check": "thin_wall", "threshold": 0.4, "action": "warn", "severity": "warning", "materialId": None, "processId": None, "updatedAt": 1},
                {"check": "thin_wall", "threshold": 0.6, "action": "block", "severity": "critical", "materialId": None, "processId": "proc-sla-2", "updatedAt": 2},
            ],
        })
        resolved = {r["check"]: r for r in dfm_rules_for(config, "sla", process_id="proc-sla-2")}
        self.assertEqual(resolved["thin_wall"]["threshold"], 0.6)
        self.assertEqual(resolved["thin_wall"]["action"], "block")

    def test_process_without_specific_rule_falls_back_to_family(self):
        config = make_config({
            "sla": [
                {"check": "thin_wall", "threshold": 0.4, "action": "warn", "severity": "warning", "materialId": None, "processId": None, "updatedAt": 1},
                {"check": "thin_wall", "threshold": 0.6, "action": "block", "severity": "critical", "materialId": None, "processId": "proc-sla-2", "updatedAt": 2},
            ],
        })
        # A different process (proc-sla-1) has no specific row -> family fallback.
        resolved = {r["check"]: r for r in dfm_rules_for(config, "sla", process_id="proc-sla-1")}
        self.assertEqual(resolved["thin_wall"]["threshold"], 0.4)

    def test_process_and_material_specific_rule_is_most_specific(self):
        config = make_config({
            "sla": [
                {"check": "thin_wall", "threshold": 0.4, "action": "warn", "severity": "warning", "materialId": None, "processId": None, "updatedAt": 1},
                {"check": "thin_wall", "threshold": 0.5, "action": "warn", "severity": "warning", "materialId": "mat-resin", "processId": None, "updatedAt": 2},
                {"check": "thin_wall", "threshold": 0.6, "action": "block", "severity": "critical", "materialId": None, "processId": "proc-sla-2", "updatedAt": 3},
                {"check": "thin_wall", "threshold": 0.8, "action": "block", "severity": "critical", "materialId": "mat-resin", "processId": "proc-sla-2", "updatedAt": 4},
            ],
        })
        resolved = {r["check"]: r for r in dfm_rules_for(config, "sla", material_id="mat-resin", process_id="proc-sla-2")}
        self.assertEqual(resolved["thin_wall"]["threshold"], 0.8)


class TestProcessParamsFor(unittest.TestCase):
    def test_process_specific_param_overrides_family_default(self):
        config = {"processParams": {"sla": [
            {"key": "machine_cost_per_hour", "value": 2000.0, "processId": None, "updatedAt": 1},
            {"key": "machine_cost_per_hour", "value": 4000.0, "processId": "proc-sla-2", "updatedAt": 2},
        ]}}
        self.assertEqual(process_params_for(config, "sla", process_id="proc-sla-2")["machine_cost_per_hour"], 4000.0)

    def test_process_without_override_falls_back_to_family_default(self):
        config = {"processParams": {"sla": [
            {"key": "machine_cost_per_hour", "value": 2000.0, "processId": None, "updatedAt": 1},
            {"key": "machine_cost_per_hour", "value": 4000.0, "processId": "proc-sla-2", "updatedAt": 2},
        ]}}
        self.assertEqual(process_params_for(config, "sla", process_id="proc-sla-1")["machine_cost_per_hour"], 2000.0)

    def test_no_process_id_returns_family_default_only(self):
        config = {"processParams": {"sla": [
            {"key": "machine_cost_per_hour", "value": 2000.0, "processId": None, "updatedAt": 1},
            {"key": "machine_cost_per_hour", "value": 4000.0, "processId": "proc-sla-2", "updatedAt": 2},
        ]}}
        self.assertEqual(process_params_for(config, "sla")["machine_cost_per_hour"], 2000.0)


class TestCheckViolated(unittest.TestCase):
    def test_above_threshold_check_violates_when_over(self):
        self.assertTrue(_check_violated("overhang", 45.0, {"overhang": 60.0}))
        self.assertFalse(_check_violated("overhang", 45.0, {"overhang": 30.0}))

    def test_below_threshold_check_violates_when_under(self):
        self.assertTrue(_check_violated("thin_wall", 0.4, {"thin_wall": 0.2}))
        self.assertFalse(_check_violated("thin_wall", 0.4, {"thin_wall": 0.8}))

    def test_boolean_check_uses_flag_directly(self):
        self.assertTrue(_check_violated("manifold", None, {"manifold": True}))
        self.assertFalse(_check_violated("manifold", None, {"manifold": False}))

    def test_missing_measurement_never_violates(self):
        self.assertFalse(_check_violated("overhang", 45.0, {}))

    def test_new_above_threshold_checks(self):
        # trapped_volume is an above-threshold check
        self.assertTrue(_check_violated("trapped_volume", 50.0, {"trapped_volume": 100.0}))
        self.assertFalse(_check_violated("trapped_volume", 50.0, {"trapped_volume": 20.0}))

    def test_new_below_threshold_checks(self):
        # powder_escape is a below-threshold check
        self.assertTrue(_check_violated("powder_escape", 4.0, {"powder_escape": 2.0}))
        self.assertFalse(_check_violated("powder_escape", 4.0, {"powder_escape": 6.0}))

    def test_clearance_check_removed_never_violates(self):
        """"clearance" was removed from _BELOW_THRESHOLD_CHECKS 2026-08-20 —
        it was a dead field (pricing.py always fed it a hardcoded 999.0 that
        could never breach any threshold) with no real measurement to back
        it. An unrecognized check name must safely no-op via the
        `return False` fallthrough, not raise or silently misclassify —
        this is the regression test for that: it would have failed before
        the fix (clearance used to be a below-threshold check, so 0.2 < 0.5
        used to violate)."""
        self.assertFalse(_check_violated("clearance", 0.5, {"clearance": 0.2}))
        self.assertFalse(_check_violated("clearance", 0.5, {"clearance": 0.8}))


class TestEvaluate(unittest.IsolatedAsyncioTestCase):
    async def test_most_severe_action_wins_across_violations(self):
        config = {
            "dfmRules": {
                "fdm": [
                    {"check": "overhang", "threshold": 45.0, "action": "warn", "severity": "warning", "materialId": None, "surchargeId": None, "updatedAt": 1},
                    {"check": "manifold", "threshold": None, "action": "block", "severity": "critical", "materialId": None, "surchargeId": None, "updatedAt": 1},
                ],
            }
        }
        with patch("app.services.dfm_policy.get_config", return_value=config):
            result = await evaluate("fdm", None, {"overhang": 60.0, "manifold": True})
        self.assertEqual(result["verdict"], "block")
        self.assertEqual(len(result["violations"]), 2)

    async def test_no_violations_passes(self):
        config = {
            "dfmRules": {
                "fdm": [{"check": "overhang", "threshold": 45.0, "action": "warn", "severity": "warning", "materialId": None, "surchargeId": None, "updatedAt": 1}],
            }
        }
        with patch("app.services.dfm_policy.get_config", return_value=config):
            result = await evaluate("fdm", None, {"overhang": 10.0})
        self.assertEqual(result["verdict"], "pass")
        self.assertEqual(result["violations"], [])

    async def test_surcharge_action_collects_charge_id(self):
        config = {
            "dfmRules": {
                "fdm": [{"check": "support_burn", "threshold": 0.3, "action": "surcharge", "severity": "warning", "materialId": None, "surchargeId": "charge-123", "updatedAt": 1}],
            }
        }
        with patch("app.services.dfm_policy.get_config", return_value=config):
            result = await evaluate("fdm", None, {"support_burn": 0.5})
        self.assertEqual(result["verdict"], "surcharge")
        self.assertEqual(result["chargeIds"], ["charge-123"])


if __name__ == "__main__":
    unittest.main()
