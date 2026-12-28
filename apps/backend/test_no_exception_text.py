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

# A name that usually holds an exception or its text: e, err, exc, error,
# err_msg, upload_err, slicer_error, ...
EXC = r'(?:e|exc|err|error|err_\w+|\w+_err|\w+_error)'
# Any 5xx status, positional or keyword: 500, 502, status.HTTP_503_..., ...
STATUS_5XX = r'(?:status_code=)?(?:status\.HTTP_5\d\d_\w+|5\d\d)'
# The exception text itself, or an f-string that interpolates it.
FROM_EXC = r'(?:str\(' + EXC + r'\)|f"[^"]*\{(?:str\()?' + EXC + r'\)?\}|f\'[^\']*\{(?:str\()?' + EXC + r'\)?\})'

LEAK = re.compile(
    # A 5xx response whose message is, or interpolates, the caught exception
    # (#433 found seven 500s; the 502 in routes/dfm.py and the 503 in
    # routes/slicer.py were missed when this matched only 500 for str(e)):
    #   raise HTTPException(500, f"Failed to X: {e}")
    #   raise HTTPException(status_code=502, detail=str(e))
    r'HTTPException\(\s*' + STATUS_5XX + r'\s*,\s*(?:detail=)?' + FROM_EXC +
    # A `detail` variable built from the exception, passed on to an
    # HTTPException whose status is itself a variable (so it may be a 5xx):
    #   detail = ... f"Failed to store file: {err_msg}"
    # An assignment has spaces around "="; a keyword argument (detail=...,
    # covered above for 5xx) has none.
    r'|^[ \t]*detail[ \t]+=[ \t][^\n]*' + FROM_EXC,
    re.S | re.M,
)

# Known offenders not fixed yet. Each entry is "path:line" and needs a reason;
# CI fails if an entry stops matching, so the list cannot go stale.
ALLOWED = {
    # Pending, file edited by an open PR (Metorite task 1556).
    "app/api/routes/upload.py:181",
    "app/services/quote_calculation.py:107",
    "app/services/quote_calculation.py:515",
}


def _offenders():
    found = []
    root = pathlib.Path(__file__).resolve().parent
    for p in (root / "app").rglob("*.py"):
        if p.name == "errors.py":  # its docstring shows the old pattern
            continue
        text = p.read_text(encoding="utf-8")
        for m in LEAK.finditer(text):
            line = text[: m.start()].count("\n") + 1
            found.append(f"{p.relative_to(root).as_posix()}:{line}")
    return found


class NoLeaks(unittest.TestCase):
    def test_no_5xx_response_interpolates_the_exception(self):
        offenders = [o for o in _offenders() if o not in ALLOWED]
        self.assertEqual(offenders, [], "use app.api.core.errors.server_error instead")

    def test_every_allowed_offender_still_exists(self):
        # Fixed (or moved) lines must leave the allow-list, not linger in it.
        self.assertEqual(sorted(ALLOWED - set(_offenders())), [])

    def test_the_guard_matches_the_shapes_it_names(self):
        for src in (
            'raise HTTPException(status_code=502, detail=str(e))',
            'raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, str(e))',
            'raise HTTPException(500, f"Failed: {exc}")',
            "raise HTTPException(\n    status_code=504,\n    detail=f'Timed out: {str(upload_err)}',\n)",
            '    detail = "x" if ok else f"Failed to store file: {err_msg}"',
        ):
            self.assertRegex(src, LEAK, src)
        for src in (
            'raise HTTPException(status_code=400, detail=str(e))',  # 4xx: the message is the point
            'raise HTTPException(\n    status_code=422,\n    detail=str(val_err),\n)',
            'raise HTTPException(500, "Failed to X. Please try again.")',
            'raise HTTPException(500, f"Order {order_number} failed")',
            '    detail = f"Order {order.orderNumber} has already been placed."',
        ):
            self.assertNotRegex(src, LEAK, src)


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
