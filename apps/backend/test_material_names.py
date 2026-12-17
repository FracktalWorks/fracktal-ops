"""Material names and colours are saved trimmed (2026-10-24).

Production had "PLA " and "ABS ": the trailing space reached customers, and
"PLA " and "PLA" were two different materials to the unique name check.
"""
import os
import unittest
from unittest.mock import AsyncMock, MagicMock, patch

os.environ.setdefault("JWT_SECRET_KEY", "ci-test-secret-not-for-production-use")

from httpx import ASGITransport, AsyncClient  # noqa: E402

from main import app  # noqa: E402
from app.api.routes.auth import get_current_user  # noqa: E402
from tx_stub import same_client_tx  # noqa: E402


class MaterialNames(unittest.IsolatedAsyncioTestCase):
    async def _send(self, method, path, body):
        db = MagicMock()
        db.tx = same_client_tx(db)
        saved = MagicMock(colors=[])
        saved.name = "saved"
        db.material.create = AsyncMock(return_value=saved)
        db.material.update = AsyncMock(return_value=saved)
        db.material.find_unique = AsyncMock(return_value=saved)
        app.dependency_overrides[get_current_user] = lambda: {"id": "s", "role": "internal"}
        try:
            with patch("app.api.routes.materials.db", db), \
                 patch("app.api.routes.materials.write_audit", new=AsyncMock()):
                async with AsyncClient(transport=ASGITransport(app=app), base_url="http://t") as c:
                    r = await c.request(method, path, json=body)
        finally:
            app.dependency_overrides.pop(get_current_user, None)
        return r, db

    async def test_a_new_material_is_saved_trimmed(self):
        r, db = await self._send("POST", "/api/internal/materials/", {
            "name": "  PLA ", "colors": [" White", "white", "", "Black "], "pricePerGram": 5,
        })
        self.assertEqual(r.status_code, 201, r.text)
        data = db.material.create.await_args.kwargs["data"]
        self.assertEqual(data["name"], "PLA")
        self.assertEqual(data["colors"], ["White", "Black"])

    async def test_renaming_trims_and_leaves_other_fields_alone(self):
        r, db = await self._send("PATCH", "/api/internal/materials/m1", {"name": "ABS "})
        self.assertEqual(r.status_code, 200, r.text)
        self.assertEqual(db.material.update.await_args.kwargs["data"], {"name": "ABS"})

    async def test_a_blank_name_is_rejected(self):
        r, db = await self._send("POST", "/api/internal/materials/", {"name": "   ", "colors": [], "pricePerGram": 5})
        self.assertEqual(r.status_code, 422)
        db.material.create.assert_not_called()


if __name__ == "__main__":
    unittest.main()
