"""H2 (2026-10-22 audit): unexpected failures must not send internal exception
text (DB errors, paths, library messages) to the caller."""
import os
import pathlib
import re
import unittest
from unittest.mock import AsyncMock, MagicMock, patch

os.environ.setdefault("JWT_SECRET_KEY", "ci-test-secret-not-for-production-use")

from httpx import ASGITransport, AsyncClient  # noqa: E402

SECRET = "connection to 10.1.2.3:5432 failed for user postgres password=hunter2"

# A 5xx response whose message interpolates the caught exception:
#   raise HTTPException(500, f"Failed to X: {e}")  /  detail=f"...{str(e)}"
# or, for a 500, is the exception text itself (#433 found seven of these):
#   raise HTTPException(status_code=500, detail=str(e))
LEAK = re.compile(
    r'HTTPException\(\s*(?:status_code=)?(?:status\.HTTP_5\d\d_\w+|5\d\d)\s*,\s*(?:detail=)?f"[^"]*\{(?:str\()?(?:e|err|exc)\)?\}'
    r'|HTTPException\(\s*(?:status_code=)?(?:status\.HTTP_500_\w+|500)\s*,\s*(?:detail=)?str\((?:e|err|exc)\)',
    re.S,
)


class NoLeaks(unittest.TestCase):
    def test_no_5xx_response_interpolates_the_exception(self):
        offenders = []
        for p in pathlib.Path(__file__).with_name("app").rglob("*.py"):
            if p.name == "errors.py":  # its docstring shows the old pattern
                continue
            for m in LEAK.finditer(p.read_text(encoding="utf-8")):
                line = p.read_text(encoding="utf-8")[: m.start()].count("\n") + 1
                offenders.append(f"{p.relative_to(p.parents[1])}:{line}")
        self.assertEqual(offenders, [], "use app.api.core.errors.server_error instead")


class FixedMessage(unittest.IsolatedAsyncioTestCase):
    async def test_a_failure_is_logged_but_not_sent(self):
        from main import app
        db = MagicMock()
        db.material.find_many = AsyncMock(side_effect=RuntimeError(SECRET))
        with patch("app.api.routes.materials.db", db), \
             patch("app.services.reference_cache.db", db), \
             patch("app.api.core.errors.logger") as log:
            async with AsyncClient(transport=ASGITransport(app=app), base_url="http://t") as c:
                r = await c.get("/api/materials/")
        self.assertEqual(r.status_code, 500)
        self.assertEqual(r.json()["detail"], "Failed to fetch materials. Please try again.")
        self.assertNotIn("hunter2", r.text)
        log.exception.assert_called_once_with("Failed to fetch materials")


if __name__ == "__main__":
    unittest.main()
