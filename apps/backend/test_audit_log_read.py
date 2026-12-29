"""GET /api/internal/engine/audit shows who changed what, and nothing more.

It used to dump each audit row with its whole linked User record, so any
internal account could read the passwordHash of every staff member who had
edited pricing config.
"""
import json
import os
import unittest
from datetime import datetime, timezone
from unittest.mock import AsyncMock, MagicMock, patch

os.environ.setdefault("JWT_SECRET_KEY", "ci-test-secret-not-for-production-use")

from httpx import ASGITransport, AsyncClient  # noqa: E402
from prisma.models import EngineConfigAudit, User  # noqa: E402

from main import app  # noqa: E402
from app.api.routes.auth import get_current_user  # noqa: E402

HASH = "$2b$12$not-a-real-hash-but-shaped-like-one"
NOW = datetime(2026, 12, 16, tzinfo=timezone.utc)


def _editor():
    return User.model_validate({
        "id": "11111111-1111-1111-1111-111111111111", "name": "Asha", "email": "asha@example.com",
        "passwordHash": HASH, "phone": "9999999999", "company": None, "role": "admin",
        "createdAt": NOW, "updatedAt": NOW,
        # Two-factor login (#527): the encrypted secret must never leak either.
        "totpSecret": "ENCRYPTED-TOTP-SECRET", "totpFailedCount": 0,
    })


def _row(row_id, changes):
    return EngineConfigAudit.model_validate({
        "id": row_id, "userId": "11111111-1111-1111-1111-111111111111", "user": _editor(),
        "action": "update", "reason": None, "changes": json.dumps(changes), "idempotencyKey": None,
        "createdAt": NOW,
    })


PRICE = {"scope": "Material", "key": "PLA.pricePerGram", "oldValue": 5, "newValue": 7}
HANDOFF = {"scope": "AppSetting", "key": "production_handoff_email",
           "oldValue": "ops@old.example", "newValue": "ops@new.example"}


async def _get(role, rows):
    db = MagicMock()
    db.engineconfigaudit.find_many = AsyncMock(return_value=rows)
    app.dependency_overrides[get_current_user] = lambda: {"id": "viewer", "role": role}
    try:
        with patch("app.api.routes.engine_ops.db", db):
            async with AsyncClient(transport=ASGITransport(app=app), base_url="http://t") as c:
                return await c.get("/api/internal/engine/audit")
    finally:
        app.dependency_overrides.pop(get_current_user, None)


class AuditLogRead(unittest.IsolatedAsyncioTestCase):
    async def test_no_password_hash_or_private_contact_fields(self):
        for role in ("internal", "admin"):
            r = await _get(role, [_row("a1", [PRICE])])
            self.assertEqual(r.status_code, 200, r.text)
            self.assertNotIn(HASH, r.text, role)
            self.assertNotIn("passwordHash", r.text, role)
            self.assertNotIn("ENCRYPTED-TOTP-SECRET", r.text, role)
            self.assertNotIn("totp", r.text, role)
            user = r.json()["audit"][0]["user"]
            self.assertEqual(user, {"id": "11111111-1111-1111-1111-111111111111", "name": "Asha",
                                    "email": "asha@example.com", "role": "admin"})

    async def test_row_still_says_who_what_and_when(self):
        r = await _get("internal", [_row("a1", [PRICE])])
        row = r.json()["audit"][0]
        self.assertEqual(row["action"], "update")
        self.assertEqual(row["changes"], [PRICE])
        self.assertEqual(row["userId"], "11111111-1111-1111-1111-111111111111")
        self.assertTrue(row["createdAt"].startswith("2026-12-16"))

    async def test_internal_staff_do_not_see_admin_only_app_setting_history(self):
        rows = [_row("a1", [HANDOFF]), _row("a2", [PRICE, HANDOFF])]
        r = await _get("internal", rows)
        audit = r.json()["audit"]
        self.assertEqual([a["id"] for a in audit], ["a2"])
        self.assertEqual(audit[0]["changes"], [PRICE])
        self.assertNotIn("ops@new.example", r.text)

    async def test_admins_see_app_setting_history(self):
        r = await _get("admin", [_row("a1", [HANDOFF])])
        self.assertEqual(r.json()["audit"][0]["changes"], [HANDOFF])

    async def test_customers_are_refused(self):
        r = await _get("user", [_row("a1", [PRICE])])
        self.assertEqual(r.status_code, 403)


if __name__ == "__main__":
    unittest.main()
