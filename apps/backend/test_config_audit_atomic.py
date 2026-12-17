"""Config changes and their audit records land together or not at all (#611).

Before this, every config route saved the change, cleared the pricing caches,
and only then wrote the audit row as a separate statement. If that insert
failed, the change was already live in the next quote with no record, and
the caller got a 500 for a save that had worked.
"""
import ast
import os
import pathlib
import unittest
from unittest.mock import AsyncMock, MagicMock, patch

os.environ.setdefault("JWT_SECRET_KEY", "ci-test-secret-not-for-production-use")

from httpx import ASGITransport, AsyncClient  # noqa: E402

from main import app  # noqa: E402
from app.api.routes.auth import get_current_user  # noqa: E402
from app.api.routes.engine_shared import write_audit  # noqa: E402

ROUTES = pathlib.Path(__file__).parent / "app" / "api" / "routes"


def _is_tx_call(node):
    return (isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)
            and node.func.attr == "tx")


class EveryAuditIsInsideTheChangesTransaction(unittest.TestCase):
    """Structural guard: catches a new config route that audits outside a tx."""

    def test_write_audit_calls(self):
        problems, seen = [], 0
        for path in sorted(ROUTES.glob("*.py")):
            tree = ast.parse(path.read_text(encoding="utf-8"))
            parents = {}
            for parent in ast.walk(tree):
                for child in ast.iter_child_nodes(parent):
                    parents[child] = parent
            for node in ast.walk(tree):
                if not (isinstance(node, ast.Call) and getattr(node.func, "id", None) == "write_audit"):
                    continue
                seen += 1
                where = f"{path.name}:{node.lineno}"
                tx_names = []
                p = parents.get(node)
                while p is not None:
                    if isinstance(p, ast.AsyncWith):
                        for item in p.items:
                            if _is_tx_call(item.context_expr) and isinstance(item.optional_vars, ast.Name):
                                tx_names.append(item.optional_vars.id)
                    p = parents.get(p)
                if not tx_names:
                    problems.append(f"{where}: write_audit is not inside `async with db.tx() as tx`")
                    continue
                client = next((k.value for k in node.keywords if k.arg == "client"), None)
                if not (isinstance(client, ast.Name) and client.id in tx_names):
                    problems.append(f"{where}: write_audit must pass client=<the enclosing tx>")
        for path in sorted(ROUTES.glob("*.py")):
            tree = ast.parse(path.read_text(encoding="utf-8"))
            for w in ast.walk(tree):
                if isinstance(w, ast.AsyncWith) and any(_is_tx_call(i.context_expr) for i in w.items):
                    body_calls = [n for b in w.body for n in ast.walk(b) if isinstance(n, ast.Call)]
                    has_audit = any(getattr(n.func, "id", None) == "write_audit" for n in body_calls)
                    clears = [n for n in body_calls
                              if isinstance(n.func, ast.Attribute) and n.func.attr == "invalidate"]
                    if has_audit and clears:
                        problems.append(f"{path.name}:{clears[0].lineno}: cache cleared inside the tx; "
                                        "clear it after the block so a rolled-back change is never served")
        self.assertGreaterEqual(seen, 29, "expected every config write route to audit")
        self.assertEqual(problems, [], "\n".join(problems))

    def test_client_is_required(self):
        with self.assertRaises(TypeError):
            write_audit("u", "update", [{"scope": "X"}])  # noqa: coroutine never created


class _Tx:
    """db.tx() stand-in: yields `client`, records whether the block failed."""

    def __init__(self, client, log):
        self.client, self.log = client, log

    async def __aenter__(self):
        return self.client

    async def __aexit__(self, exc_type, exc, tb):
        self.log.append("rolled back" if exc_type else "committed")
        return False


def _dbs(audit_error=None):
    """A route-level db mock whose tx() yields a separate client.

    Writes made on `db` directly (outside the tx) are visible as calls on
    `db`, so a test can tell which client a change went through.
    """
    db, tx, log = MagicMock(), MagicMock(), []
    db.tx = MagicMock(side_effect=lambda *a, **k: _Tx(tx, log))
    for client in (db, tx):
        client.engineconfigaudit.create = AsyncMock(side_effect=audit_error)
    return db, tx, log


async def _send(method, path, body, role="internal"):
    app.dependency_overrides[get_current_user] = lambda: {"id": "staff-1", "role": role}
    try:
        transport = ASGITransport(app=app, raise_app_exceptions=False)
        async with AsyncClient(transport=transport, base_url="http://t") as c:
            return await c.request(method, path, json=body)
    finally:
        app.dependency_overrides.pop(get_current_user, None)


class EngineSettingUpdate(unittest.IsolatedAsyncioTestCase):
    def _row(self):
        row = MagicMock(key="DEFAULT_MARGIN_PERCENT", value=30.0, minValue=0.0, maxValue=200.0)
        return row

    async def test_audit_failure_keeps_change_out_and_caches_untouched(self):
        db, tx, log = _dbs(audit_error=RuntimeError("audit insert failed"))
        for client in (db, tx):
            client.enginesetting.find_unique = AsyncMock(return_value=self._row())
            client.enginesetting.update = AsyncMock(return_value=self._row())
        with patch("app.api.routes.engine_settings.db", db), \
             patch("app.api.routes.engine_shared.db", db), \
             patch("app.api.routes.engine_settings.engine_config") as cfg:
            r = await _send("PATCH", "/api/internal/engine/settings/DEFAULT_MARGIN_PERCENT", {"value": 45.0})

        self.assertGreaterEqual(r.status_code, 500)
        db.enginesetting.update.assert_not_called()
        tx.enginesetting.update.assert_awaited_once()
        self.assertEqual(log, ["rolled back"])
        cfg.invalidate.assert_not_called()

    async def test_success_records_on_the_same_tx_then_clears_cache(self):
        db, tx, log = _dbs()
        for client in (db, tx):
            client.enginesetting.find_unique = AsyncMock(return_value=self._row())
            client.enginesetting.update = AsyncMock(return_value={"key": "DEFAULT_MARGIN_PERCENT", "value": 45.0})
        with patch("app.api.routes.engine_settings.db", db), \
             patch("app.api.routes.engine_shared.db", db), \
             patch("app.api.routes.engine_settings.engine_config") as cfg:
            r = await _send("PATCH", "/api/internal/engine/settings/DEFAULT_MARGIN_PERCENT", {"value": 45.0})

        self.assertEqual(r.status_code, 200, r.text)
        db.engineconfigaudit.create.assert_not_called()
        tx.engineconfigaudit.create.assert_awaited_once()
        data = tx.engineconfigaudit.create.await_args.kwargs["data"]
        self.assertEqual(data["userId"], "staff-1")
        self.assertEqual(data["action"], "update")
        self.assertEqual(log, ["committed"])
        cfg.invalidate.assert_called_once()


class MaterialUpdate(unittest.IsolatedAsyncioTestCase):
    def _material(self):
        m = MagicMock(colors=[], pricePerGram=5)
        m.name = "PLA"
        return m

    async def test_audit_failure_rolls_back_price_change(self):
        db, tx, log = _dbs(audit_error=RuntimeError("audit insert failed"))
        for client in (db, tx):
            client.material.find_unique = AsyncMock(return_value=self._material())
            client.material.update = AsyncMock(return_value=self._material())
        with patch("app.api.routes.materials.db", db), \
             patch("app.api.routes.engine_shared.db", db), \
             patch("app.api.routes.materials.reference_cache") as cache:
            r = await _send("PATCH", "/api/internal/materials/m-1", {"pricePerGram": 7})

        self.assertEqual(r.status_code, 500)
        db.material.update.assert_not_called()
        tx.material.update.assert_awaited_once()
        self.assertEqual(log, ["rolled back"])
        cache.invalidate.assert_not_called()


class DfmRuleUpdate(unittest.IsolatedAsyncioTestCase):
    async def test_audit_failure_rolls_back_rule_change(self):
        db, tx, log = _dbs(audit_error=RuntimeError("audit insert failed"))
        row = MagicMock(processFamily="FDM", processId=None, check="overhang", materialId=None,
                        action="warn", threshold=45.0)
        for client in (db, tx):
            client.dfmrule.find_unique = AsyncMock(return_value=row)
            client.dfmrule.update = AsyncMock(return_value={"id": "r-1"})
        with patch("app.api.routes.engine_pricing_rules.db", db), \
             patch("app.api.routes.engine_shared.db", db), \
             patch("app.api.routes.engine_pricing_rules.engine_config") as cfg:
            r = await _send("PATCH", "/api/internal/engine/dfm-rules/r-1", {"threshold": 60.0})

        self.assertGreaterEqual(r.status_code, 500)
        db.dfmrule.update.assert_not_called()
        tx.dfmrule.update.assert_awaited_once()
        self.assertEqual(log, ["rolled back"])
        cfg.invalidate.assert_not_called()


class AppSettingUpdate(unittest.IsolatedAsyncioTestCase):
    """App settings (handoff email, sender identity, checkout mode, retention)
    were changed with no record at all before #611."""

    def _row(self, value):
        return MagicMock(key="production_handoff_email", value=value)

    def _dbs(self, audit_error=None):
        db, tx, log = _dbs(audit_error)
        for client in (db, tx):
            client.appsetting.find_unique = AsyncMock(return_value=self._row("ops@old.example"))
            client.appsetting.update = AsyncMock(return_value={"key": "production_handoff_email",
                                                               "value": "ops@new.example"})
        return db, tx, log

    async def test_change_is_recorded_with_actor_and_old_new(self):
        db, tx, log = self._dbs()
        with patch("app.api.routes.app_settings.db", db), patch("app.api.routes.engine_shared.db", db):
            r = await _send("PATCH", "/api/internal/app-settings/production_handoff_email",
                            {"value": "ops@new.example"}, role="admin")

        self.assertEqual(r.status_code, 200, r.text)
        db.appsetting.update.assert_not_called()
        tx.appsetting.update.assert_awaited_once()
        data = tx.engineconfigaudit.create.await_args.kwargs["data"]
        self.assertEqual(data["userId"], "staff-1")
        self.assertEqual(data["action"], "update")
        change = data["changes"].data[0]
        self.assertEqual(change, {"scope": "AppSetting", "key": "production_handoff_email",
                                  "oldValue": "ops@old.example", "newValue": "ops@new.example"})
        self.assertEqual(log, ["committed"])

    async def test_audit_failure_rolls_back_the_change(self):
        db, tx, log = self._dbs(audit_error=RuntimeError("audit insert failed"))
        with patch("app.api.routes.app_settings.db", db), patch("app.api.routes.engine_shared.db", db):
            r = await _send("PATCH", "/api/internal/app-settings/production_handoff_email",
                            {"value": "ops@new.example"}, role="admin")

        self.assertGreaterEqual(r.status_code, 500)
        db.appsetting.update.assert_not_called()
        self.assertEqual(log, ["rolled back"])

    async def test_internal_staff_still_cannot_change_app_settings(self):
        db, tx, log = self._dbs()
        with patch("app.api.routes.app_settings.db", db), patch("app.api.routes.engine_shared.db", db):
            r = await _send("PATCH", "/api/internal/app-settings/production_handoff_email",
                            {"value": "ops@new.example"}, role="internal")

        self.assertEqual(r.status_code, 403)
        tx.appsetting.update.assert_not_called()
        db.appsetting.update.assert_not_called()


if __name__ == "__main__":
    unittest.main()
