"""Change history filters and paging (#611): area, date range, Load more."""
import json
import os
import unittest
import uuid
from datetime import datetime, timedelta, timezone
from unittest.mock import MagicMock, patch

os.environ.setdefault("JWT_SECRET_KEY", "ci-test-secret-not-for-production-use")

from httpx import ASGITransport, AsyncClient  # noqa: E402
from prisma.models import EngineConfigAudit  # noqa: E402

from main import app  # noqa: E402
from app.api.routes.auth import get_current_user  # noqa: E402

T0 = datetime(2026, 12, 1, tzinfo=timezone.utc)


def _row(n, scope, *, minutes=None, extra=None):
    changes = [{"scope": scope, "key": f"k{n}", "oldValue": n, "newValue": n + 1}] + (extra or [])
    return EngineConfigAudit.model_validate({
        "id": str(uuid.UUID(int=n)), "userId": None, "user": None, "action": "update",
        "reason": None, "changes": json.dumps(changes), "idempotencyKey": None,
        "createdAt": T0 + timedelta(minutes=n if minutes is None else minutes),
    })


class FakeAuditTable:
    """find_many with Prisma's semantics for the arguments the route uses."""

    def __init__(self, rows):
        self.rows, self.calls = rows, []

    async def find_many(self, *, where, order, take, include, cursor=None, skip=0):
        self.calls.append({"where": where, "take": take, "cursor": cursor, "skip": skip})
        assert order == [{"createdAt": "desc"}, {"id": "desc"}]
        rows = sorted(self.rows, key=lambda r: (r.createdAt, r.id), reverse=True)
        created = where.get("createdAt", {})
        if "gte" in created:
            rows = [r for r in rows if r.createdAt >= created["gte"]]
        if "lt" in created:
            rows = [r for r in rows if r.createdAt < created["lt"]]
        if cursor is not None:
            ids = [r.id for r in rows]
            rows = rows[ids.index(cursor["id"]):] if cursor["id"] in ids else []
        return rows[skip:skip + take]


async def _get(table, role="internal", **params):
    db = MagicMock()
    db.engineconfigaudit = table
    app.dependency_overrides[get_current_user] = lambda: {"id": "viewer", "role": role}
    try:
        with patch("app.api.routes.engine_ops.db", db):
            async with AsyncClient(transport=ASGITransport(app=app), base_url="http://t") as c:
                return await c.get("/api/internal/engine/audit", params=params)
    finally:
        app.dependency_overrides.pop(get_current_user, None)


class AreaFilter(unittest.IsolatedAsyncioTestCase):
    async def test_only_rows_touching_the_area_with_changes_narrowed(self):
        table = FakeAuditTable([
            _row(1, "Material"), _row(2, "Machine"),
            _row(3, "Machine", extra=[{"scope": "Material", "key": "x", "oldValue": 1, "newValue": 2}]),
        ])
        r = await _get(table, scope="Material")
        self.assertEqual(r.status_code, 200, r.text)
        audit = r.json()["audit"]
        self.assertEqual([a["id"] for a in audit], [str(uuid.UUID(int=3)), str(uuid.UUID(int=1))])
        self.assertTrue(all(c["scope"] == "Material" for a in audit for c in a["changes"]))
        self.assertIsNone(r.json()["nextCursor"])

    async def test_sparse_matches_are_found_across_scan_batches(self):
        rows = [_row(n, "Machine") for n in range(1, 30)] + [_row(0, "DfmRule")]
        table = FakeAuditTable(rows)
        with patch("app.api.routes.engine_ops._SCAN_BATCH", 7):
            r = await _get(table, scope="DfmRule")
        self.assertEqual([a["id"] for a in r.json()["audit"]], [str(uuid.UUID(int=0))])
        self.assertGreater(len(table.calls), 1)
        self.assertIsNone(r.json()["nextCursor"])

    async def test_scan_cap_returns_a_cursor_to_keep_looking(self):
        rows = [_row(n, "Machine") for n in range(1, 30)] + [_row(0, "DfmRule")]
        with patch("app.api.routes.engine_ops._SCAN_BATCH", 5), \
             patch("app.api.routes.engine_ops._SCAN_CAP", 10):
            first = await _get(FakeAuditTable(rows), scope="DfmRule")
            body = first.json()
            self.assertEqual(body["audit"], [])
            self.assertEqual(body["nextCursor"], str(uuid.UUID(int=20)))
            later, cursor, found = body, body["nextCursor"], []
            while cursor:
                later = (await _get(FakeAuditTable(rows), scope="DfmRule", before=cursor)).json()
                found += later["audit"]
                cursor = later["nextCursor"]
        self.assertEqual([a["id"] for a in found], [str(uuid.UUID(int=0))])

    async def test_unknown_area_is_rejected(self):
        r = await _get(FakeAuditTable([]), scope="Materials")
        self.assertEqual(r.status_code, 422)

    async def test_app_settings_history_is_admin_only(self):
        rows = [_row(1, "AppSetting")]
        self.assertEqual((await _get(FakeAuditTable(rows), scope="AppSetting")).status_code, 403)
        r = await _get(FakeAuditTable(rows), role="admin", scope="AppSetting")
        self.assertEqual(r.status_code, 200)
        self.assertEqual(len(r.json()["audit"]), 1)


class DateRange(unittest.IsolatedAsyncioTestCase):
    async def test_from_inclusive_to_exclusive(self):
        rows = [_row(n, "Material", minutes=n * 60 * 24) for n in range(0, 5)]  # one per day
        table = FakeAuditTable(rows)
        r = await _get(table, **{"from": "2026-12-02T00:00:00Z", "to": "2026-12-04T00:00:00Z"})
        self.assertEqual(r.status_code, 200, r.text)
        days = [a["createdAt"][:10] for a in r.json()["audit"]]
        self.assertEqual(days, ["2026-12-03", "2026-12-02"])
        self.assertEqual(set(table.calls[0]["where"]["createdAt"]), {"gte", "lt"})

    async def test_time_without_zone_is_read_as_utc(self):
        rows = [_row(n, "Material", minutes=n * 60 * 24) for n in range(0, 5)]
        r = await _get(FakeAuditTable(rows), **{"from": "2026-12-02T00:00:00", "to": "2026-12-04T00:00:00Z"})
        self.assertEqual(r.status_code, 200, r.text)
        self.assertEqual([a["createdAt"][:10] for a in r.json()["audit"]], ["2026-12-03", "2026-12-02"])

    async def test_from_after_to_is_rejected(self):
        r = await _get(FakeAuditTable([]), **{"from": "2026-12-04T00:00:00Z", "to": "2026-12-02T00:00:00Z"})
        self.assertEqual(r.status_code, 422)


class Paging(unittest.IsolatedAsyncioTestCase):
    async def test_load_more_walks_every_row_once_newest_first(self):
        rows = [_row(n, "Material") for n in range(1, 8)]
        seen, cursor, pages = [], None, 0
        while True:
            params = {"limit": 3}
            if cursor:
                params["before"] = cursor
            body = (await _get(FakeAuditTable(rows), **params)).json()
            seen += [a["id"] for a in body["audit"]]
            pages += 1
            cursor = body["nextCursor"]
            if not cursor:
                break
        self.assertEqual(seen, [str(uuid.UUID(int=n)) for n in range(7, 0, -1)])
        self.assertLessEqual(pages, 4)

    async def test_equal_timestamps_do_not_drop_or_repeat_rows(self):
        rows = [_row(n, "Material", minutes=0) for n in range(1, 6)]
        first = (await _get(FakeAuditTable(rows), limit=2)).json()
        second = (await _get(FakeAuditTable(rows), limit=10, before=first["nextCursor"])).json()
        ids = [a["id"] for a in first["audit"] + second["audit"]]
        self.assertEqual(sorted(ids), sorted(str(uuid.UUID(int=n)) for n in range(1, 6)))
        self.assertEqual(len(ids), len(set(ids)))

    async def test_bad_cursor_and_limit_are_rejected(self):
        self.assertEqual((await _get(FakeAuditTable([]), before="not-a-uuid")).status_code, 422)
        self.assertEqual((await _get(FakeAuditTable([]), limit=0)).status_code, 422)
        self.assertEqual((await _get(FakeAuditTable([]), limit=501)).status_code, 422)


if __name__ == "__main__":
    unittest.main()
