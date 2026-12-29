"""One active process per family (2026-12-23, the "FDM v0.1" duplicate).

A quote that names no process uses its family's active process, and staff can
pick any process in the Quote Builder, so a second active FDM row let staff
and customer quotes price differently.
"""

import os
import unittest
from datetime import datetime
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

os.environ.setdefault("JWT_SECRET_KEY", "local-test")

from fastapi import HTTPException  # noqa: E402
from prisma.enums import ProcessFamily  # noqa: E402

from app.api.routes import processes  # noqa: E402

FDM = SimpleNamespace(id="p-fdm", name="FDM", family=ProcessFamily.fdm, isActive=True, multiplier=1.0)
ADMIN = {"id": "admin-1", "role": "admin"}


def _db(active_other=None, existing=None):
    db = MagicMock()
    db.process.find_first = AsyncMock(return_value=active_other)
    db.process.find_unique = AsyncMock(return_value=existing)
    tx = MagicMock()
    tx.process.create = AsyncMock(side_effect=lambda data: SimpleNamespace(id="new", **data))
    tx.process.update = AsyncMock(side_effect=lambda where, data: SimpleNamespace(id=where["id"], **data))
    tx.engineconfigaudit.create = AsyncMock()
    ctx = MagicMock()
    ctx.__aenter__ = AsyncMock(return_value=tx)
    ctx.__aexit__ = AsyncMock(return_value=False)
    db.tx = MagicMock(return_value=ctx)
    return db, tx


class CreateProcess(unittest.IsolatedAsyncioTestCase):
    async def _create(self, db, **body):
        with patch.object(processes, "db", db), patch.object(processes.reference_cache, "invalidate"):
            return await processes.create_process(processes.ProcessCreate(**body), current_user=ADMIN)

    async def test_a_second_active_fdm_process_is_refused(self):
        db, tx = _db(active_other=FDM)
        with self.assertRaises(HTTPException) as e:
            await self._create(db, name="FDM v0.1", family=ProcessFamily.fdm)
        self.assertEqual(e.exception.status_code, 409)
        self.assertIn("'FDM' is already the active fdm process", e.exception.detail)
        tx.process.create.assert_not_awaited()

    async def test_an_inactive_one_or_another_family_is_allowed(self):
        for body, other in ((dict(name="FDM draft", family=ProcessFamily.fdm, isActive=False), FDM),
                            (dict(name="SLA", family=ProcessFamily.sla), None)):
            with self.subTest(name=body["name"]):
                db, tx = _db(active_other=other)
                await self._create(db, **body)
                tx.process.create.assert_awaited_once()


class UpdateProcess(unittest.IsolatedAsyncioTestCase):
    async def _update(self, db, process_id, **body):
        with patch.object(processes, "db", db), patch.object(processes.reference_cache, "invalidate"):
            return await processes.update_process(process_id, processes.ProcessUpdate(**body), current_user=ADMIN)

    async def test_turning_a_second_fdm_process_back_on_is_refused(self):
        old = SimpleNamespace(id="p-old", name="FDM v0.1", family=ProcessFamily.fdm, isActive=False, multiplier=1.0)
        db, tx = _db(active_other=FDM, existing=old)
        with self.assertRaises(HTTPException) as e:
            await self._update(db, "p-old", isActive=True)
        self.assertEqual(e.exception.status_code, 409)
        tx.process.update.assert_not_awaited()
        self.assertEqual(db.process.find_first.await_args.kwargs["where"]["NOT"], {"id": "p-old"})

    async def test_editing_an_active_process_still_works_even_with_a_duplicate(self):
        # Production has two active FDM rows today: staff must still be able
        # to edit them while cleaning up.
        db, tx = _db(active_other=FDM, existing=SimpleNamespace(**{**vars(FDM), "id": "p-dup", "name": "FDM v0.1"}))
        await self._update(db, "p-dup", multiplier=1.2)
        tx.process.update.assert_awaited_once()
        db.process.find_first.assert_not_awaited()

    async def test_moving_an_active_process_into_a_family_that_has_one_is_refused(self):
        sla = SimpleNamespace(id="p-sla", name="SLA", family=ProcessFamily.sla, isActive=True, multiplier=1.0)
        db, tx = _db(active_other=FDM, existing=sla)
        with self.assertRaises(HTTPException) as e:
            await self._update(db, "p-sla", family=ProcessFamily.fdm)
        self.assertEqual(e.exception.status_code, 409)
        tx.process.update.assert_not_awaited()


class QuotingWithADuplicate(unittest.IsolatedAsyncioTestCase):
    async def test_it_prices_with_the_oldest_and_logs_the_duplicate(self):
        from app.services import quote_calculation
        old = SimpleNamespace(id="p1", name="FDM", family=ProcessFamily.fdm, multiplier=1.0, createdAt=datetime(2026, 1, 1))
        new = SimpleNamespace(id="p2", name="FDM v0.1", family=ProcessFamily.fdm, multiplier=1.3, createdAt=datetime(2026, 12, 1))
        deps = MagicMock()
        deps.reference_cache.get_active_processes = AsyncMock(return_value=[new, old])
        with self.assertLogs("uvicorn", level="ERROR") as logs:
            resolved, family = await quote_calculation._resolve_process(None, deps)
        self.assertEqual(resolved["id"], "p1")
        self.assertIn("FDM, FDM v0.1", logs.output[0])


if __name__ == "__main__":
    unittest.main()
