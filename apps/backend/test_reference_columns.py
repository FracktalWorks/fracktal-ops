"""
#449 M4: reference columns and their foreign keys.

Some id columns had no foreign key, so they could point at rows that no longer
exist and had no delete rule. Six got keys; the rest are left without one on
purpose, for a stated reason. The guard below fails when a new id column is
added with neither, so "no key" is always a decision, not an accident.

No database: the schema file is read as text, and the Prisma client is mocked.
"""

import os
import re
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock, patch

os.environ.setdefault("JWT_SECRET_KEY", "local-test")

from fastapi import HTTPException

SCHEMA = Path(__file__).parent / "prisma" / "schema.prisma"

# (model, column) -> why it has no foreign key. Keep in step with the comments
# in schema.prisma and the M4 migration's header.
NO_KEY_ON_PURPOSE = {
    ("QuoteLineItem", "statusActorId"): "customers set it too; gets an actor kind with the split (#396)",
    ("NotificationEvent", "actorUserId"): "staff or customer, like statusActorId; gets an actor kind with the split (#396)",
    ("QuoteLineItem", "quoteGroupId"): "no quote-group table yet (quotes header)",
    ("ProjectItem", "fileId"): "the browser's id for the file, not an uploaded_files id",
    ("OrderItem", "infillOptionId"): "never written; dropped in the schema prune",
    ("OrderItem", "precisionOptionId"): "never written; dropped in the schema prune",
    ("EngineConfigAudit", "idempotencyKey"): "a request key, not a reference",
}

# The keys M4 added, with their delete rule.
M4_KEYS = {
    ("DfmRule", "surchargeId"): "Restrict",
    ("OrderItem", "actualsCapturedBy"): "SetNull",
    ("QuoteLineItem", "sentById"): "SetNull",
    ("ProjectItem", "quoteLineId"): "SetNull",
    ("ActivityLog", "orderId"): "SetNull",
    ("ActivityLog", "quoteLineId"): "SetNull",
}


def _models():
    text = SCHEMA.read_text(encoding="utf-8").replace("\r\n", "\n")
    return {m.group(1): m.group(2) for m in re.finditer(r"^model (\w+) \{\n(.*?)^\}", text, re.S | re.M)}


def _relations(body):
    """column -> the @relation(...) text that uses it."""
    out = {}
    for rel in re.findall(r"@relation\(([^)]*)\)", body):
        fields = re.search(r"fields:\s*\[([^\]]+)\]", rel)
        if fields:
            for f in fields.group(1).split(","):
                out[f.strip()] = rel
    return out


class TestReferenceColumns(unittest.TestCase):
    def test_every_uuid_column_has_a_key_or_a_reason(self):
        missing = []
        for model, body in _models().items():
            rels = _relations(body)
            for line in body.split("\n"):
                m = re.match(r"\s*(\w+)\s+String\??\s.*@db\.Uuid", line)
                if not m or "@id" in line:
                    continue
                col = m.group(1)
                if col not in rels and (model, col) not in NO_KEY_ON_PURPOSE:
                    missing.append(f"{model}.{col}")
        self.assertEqual(missing, [], "id columns with no foreign key and no stated reason; "
                         "add a @relation, or add them to NO_KEY_ON_PURPOSE with the reason")

    def test_the_m4_keys_exist_with_their_delete_rule(self):
        models = _models()
        for (model, col), rule in M4_KEYS.items():
            rel = _relations(models[model]).get(col)
            self.assertIsNotNone(rel, f"{model}.{col} has no @relation")
            self.assertIn(f"onDelete: {rule}", rel, f"{model}.{col}")

    def test_the_reasons_list_has_no_stale_entries(self):
        models = _models()
        for model, col in NO_KEY_ON_PURPOSE:
            self.assertIn(model, models)
            self.assertRegex(models[model], rf"\n\s*{col}\s", f"{model}.{col} no longer exists")
            self.assertNotIn(col, _relations(models[model]), f"{model}.{col} has a key now; remove it from the list")


class TestDfmRuleSurchargeMustExist(unittest.IsolatedAsyncioTestCase):
    async def _create(self, charge):
        from app.api.routes.engine_pricing_rules import DfmRuleCreate, create_dfm_rule
        from prisma.enums import ProcessFamily

        with patch("app.api.routes.engine_pricing_rules.db") as mock_db, \
             patch("app.api.routes.engine_shared.db", mock_db):
            mock_db.process.find_unique = AsyncMock(return_value=MagicMock(family=ProcessFamily.fdm))
            mock_db.postprocessingcharge.find_unique = AsyncMock(return_value=charge)
            mock_db.dfmrule.find_many = AsyncMock(return_value=[])
            mock_db.dfmrule.create = AsyncMock(side_effect=lambda data, include=None: MagicMock(**data))
            mock_db.engineconfigaudit.create = AsyncMock(return_value=None)
            # The rule and its audit row are written in one transaction (#611/#612):
            # point the transaction at the same mock.
            ctx = MagicMock()
            ctx.__aenter__ = AsyncMock(return_value=mock_db)
            ctx.__aexit__ = AsyncMock(return_value=False)
            mock_db.tx = MagicMock(return_value=ctx)
            body = DfmRuleCreate(processId="p1", check="overhang", threshold=60, severity="warning",
                                 action="surcharge", surchargeId="charge-1")
            await create_dfm_rule(body, current_user={"id": "u1", "role": "admin"})
            return mock_db

    async def test_an_unknown_surcharge_is_a_404_not_a_failed_insert(self):
        with self.assertRaises(HTTPException) as ctx:
            await self._create(charge=None)
        self.assertEqual(ctx.exception.status_code, 404)
        self.assertIn("charge-1", ctx.exception.detail)

    async def test_a_known_surcharge_is_saved(self):
        db = await self._create(charge=MagicMock(id="charge-1"))
        self.assertEqual(db.dfmrule.create.await_args.kwargs["data"]["surchargeId"], "charge-1")


if __name__ == "__main__":
    unittest.main()
