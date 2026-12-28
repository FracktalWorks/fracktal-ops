"""H2 (2026-10-22 audit): unexpected failures must not send internal exception
text (DB errors, paths, library messages) to the caller."""
import os
import pathlib
import re
import tempfile
import unittest
from collections import Counter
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

# Known offenders not fixed yet: (file, the offending source text with its
# whitespace collapsed). Keyed by text, not line number, so an edit elsewhere
# in the file doesn't break CI. Each entry allows one occurrence, and CI
# fails if an entry stops matching, so the list cannot go stale.
ALLOWED = [
    # Pending, file edited by an open PR (Metorite task 1556).
    ("app/api/routes/upload.py",
     'detail = "File is larger than 50MB. Please upload a smaller file." if is_413 '
     'else f"Failed to store file {file.filename}: {err_msg}"'),
    ("app/services/quote_calculation.py",
     'raise HTTPException(status.HTTP_500_INTERNAL_SERVER_ERROR, f"Failed to download file: {dl_err}")'),
    ("app/services/quote_calculation.py",
     'raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, str(e))'),
]

BACKEND = pathlib.Path(__file__).resolve().parent


def _offenders(root=BACKEND):
    """(file, collapsed source text, line) for every match under root/app.
    The text is the whole source lines the match spans."""
    found = []
    for p in (root / "app").rglob("*.py"):
        if p.name == "errors.py":  # its docstring shows the old pattern
            continue
        text = p.read_text(encoding="utf-8")
        for m in LEAK.finditer(text):
            start = text.rfind("\n", 0, m.start()) + 1
            end = text.find("\n", m.end())
            snippet = " ".join(text[start: end if end != -1 else len(text)].split())
            line = text[: m.start()].count("\n") + 1
            found.append((p.relative_to(root).as_posix(), snippet, line))
    return found


def _check(found, allowed=ALLOWED):
    """(offenders not on the allow-list, allow-list entries matching nothing)."""
    left = Counter(allowed)
    offenders = []
    for path, snippet, line in found:
        if left[(path, snippet)] > 0:
            left[(path, snippet)] -= 1
        else:
            offenders.append(f"{path}:{line}: {snippet}")
    stale = sorted(k for k, n in left.items() if n > 0)
    return offenders, stale


class NoLeaks(unittest.TestCase):
    def test_no_5xx_response_interpolates_the_exception(self):
        offenders, _ = _check(_offenders())
        self.assertEqual(offenders, [], "use app.api.core.errors.server_error instead")

    def test_every_allowed_offender_still_exists(self):
        # Fixed (or changed) lines must leave the allow-list, not linger in it.
        _, stale = _check(_offenders())
        self.assertEqual(stale, [])

    def test_the_allow_list_survives_line_shifts_but_not_a_second_copy(self):
        line = '    raise HTTPException(500, f"Failed: {e}")\n'
        allowed = [("app/x.py", 'raise HTTPException(500, f"Failed: {e}")')]
        with tempfile.TemporaryDirectory() as tmp:
            src = pathlib.Path(tmp, "app", "x.py")
            src.parent.mkdir()
            src.write_text("def f():\n" + line, encoding="utf-8")
            self.assertEqual(_check(_offenders(pathlib.Path(tmp)), allowed), ([], []))
            # Lines added above: still allowed, not stale.
            src.write_text("\n\n# moved\ndef f():\n" + line, encoding="utf-8")
            self.assertEqual(_check(_offenders(pathlib.Path(tmp)), allowed), ([], []))
            # The same leak written again is a new offender.
            src.write_text("def f():\n" + line + line, encoding="utf-8")
            offenders, stale = _check(_offenders(pathlib.Path(tmp)), allowed)
            self.assertEqual((len(offenders), stale), (1, []))
            # Fixed: the entry is stale.
            src.write_text("def f():\n    pass\n", encoding="utf-8")
            self.assertEqual(_check(_offenders(pathlib.Path(tmp)), allowed), ([], allowed))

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
