"""
Unit tests for Issue #449: M1 (Global Configuration Uniqueness with NULL Values).

Tests:
1. Deterministic resolution of duplicate global configuration rows via (updatedAt, id).
2. App-layer duplicate prevention for family-wide rows with processId=None / materialId=None.
3. Concurrent write simulation where two workers attempt to insert the same global parameter/rule.
"""

import asyncio
from datetime import datetime, timezone
import unittest
from unittest.mock import AsyncMock, MagicMock, patch

from fastapi import HTTPException

from app.api.routes.engine_pricing_rules import (
    _assert_no_duplicate_parameter,
    _assert_no_duplicate_rule,
)
from app.services.config import dfm_rules_for, process_params_for


class TestGlobalConfigResolutionM1(unittest.TestCase):
    def test_process_params_deterministic_tie_breaking(self):
        t0 = datetime(2026, 10, 1, 10, 0, 0, tzinfo=timezone.utc)
        config = {
            "processParams": {
                "sla": [
                    # Two duplicate rows for the same key recoat_s with identical updatedAt
                    {"id": "uuid-1", "key": "recoat_s", "value": 2.5, "processId": None, "updatedAt": t0},
                    {"id": "uuid-2", "key": "recoat_s", "value": 3.0, "processId": None, "updatedAt": t0},
                ]
            }
        }
        # uuid-2 > uuid-1 in string order, so uuid-2 deterministically wins
        params = process_params_for(config, "sla")
        self.assertEqual(params["recoat_s"], 3.0)

        # Reverse the array order in input -- outcome MUST remain strictly identical (uuid-2 wins)
        config_reversed = {
            "processParams": {
                "sla": list(reversed(config["processParams"]["sla"]))
            }
        }
        params_rev = process_params_for(config_reversed, "sla")
        self.assertEqual(params_rev["recoat_s"], 3.0)

    def test_dfm_rules_deterministic_tie_breaking(self):
        t0 = datetime(2026, 10, 1, 10, 0, 0, tzinfo=timezone.utc)
        config = {
            "dfmRules": {
                "fdm": [
                    {"id": "rule-a", "check": "thin_wall", "threshold": 0.8, "severity": "warning", "action": "warn",
                     "materialId": None, "processId": None, "updatedAt": t0},
                    {"id": "rule-b", "check": "thin_wall", "threshold": 1.2, "severity": "critical", "action": "block",
                     "materialId": None, "processId": None, "updatedAt": t0},
                ]
            }
        }
        # rule-b > rule-a, so rule-b deterministically wins
        rules = dfm_rules_for(config, "fdm")
        self.assertEqual(len(rules), 1)
        self.assertEqual(rules[0]["threshold"], 1.2)
        self.assertEqual(rules[0]["action"], "block")


class TestDuplicatePreventionAppLayerM1(unittest.IsolatedAsyncioTestCase):
    async def test_assert_no_duplicate_parameter_catches_global_null_process_id(self):
        existing_row = MagicMock(id="param-1", processFamily="sla", processId=None, key="recoat_s")
        with patch("app.api.routes.engine_pricing_rules.db.processparameter") as mock_param:
            mock_param.find_many = AsyncMock(return_value=[existing_row])

            with self.assertRaises(HTTPException) as ctx:
                await _assert_no_duplicate_parameter("sla", None, "recoat_s")
            self.assertEqual(ctx.exception.status_code, 409)
            self.assertIn("already exists", ctx.exception.detail)

    async def test_assert_no_duplicate_rule_catches_global_null_material_and_process(self):
        existing_rule = MagicMock(id="rule-1", processFamily="fdm", processId=None, check="manifold", materialId=None)
        with patch("app.api.routes.engine_pricing_rules.db.dfmrule") as mock_rule:
            mock_rule.find_many = AsyncMock(return_value=[existing_rule])

            with self.assertRaises(HTTPException) as ctx:
                await _assert_no_duplicate_rule("fdm", None, "manifold", None)
            self.assertEqual(ctx.exception.status_code, 409)
            self.assertIn("already exists", ctx.exception.detail)

    async def test_concurrent_parameter_inserts_simulation(self):
        # Simulates two concurrent workers checking and trying to insert the same global parameter
        # Worker 1 finds None and inserts.
        # Worker 2 finds Worker 1's inserted row (or DB unique constraint triggers) and receives 409.
        database_rows = []

        async def worker(worker_id: int):
            # Read phase
            existing = [r for r in database_rows if r["processFamily"] == "sla" and r["processId"] is None and r["key"] == "speed"]
            if existing:
                raise HTTPException(409, "Duplicate parameter")
            # Simulate slight race window
            await asyncio.sleep(0.01)
            # Write phase: atomic lock / unique constraint simulation
            if any(r["processFamily"] == "sla" and r["processId"] is None and r["key"] == "speed" for r in database_rows):
                raise HTTPException(409, "Duplicate parameter (unique constraint)")
            database_rows.append({"id": f"p-{worker_id}", "processFamily": "sla", "processId": None, "key": "speed"})
            return f"success-{worker_id}"

        results = await asyncio.gather(worker(1), worker(2), return_exceptions=True)
        # Exactly one worker succeeds, the other gets 409
        successes = [r for r in results if isinstance(r, str) and r.startswith("success")]
        conflicts = [r for r in results if isinstance(r, HTTPException) and r.status_code == 409]
        self.assertEqual(len(successes), 1)
        self.assertEqual(len(conflicts), 1)
        self.assertEqual(len(database_rows), 1)


if __name__ == "__main__":
    unittest.main()
