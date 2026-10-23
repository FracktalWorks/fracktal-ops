"""
Refuse to run a DB-backed test against anything but a local database.

Why this exists (2026-09-23): the five test files that connect to a real
Postgres (test_customer_quotes, test_pricing_config_audit,
test_pricing_snapshot, test_quote_status, test_quotes_list) write rows to
whatever DATABASE_URL is configured. Run from a checkout whose .env pointed
at the shared cloud database, they left 10 "Snapshot Test Material", 2 "Test
Process", 2 "Test Infill" and 1 "Test Precision" rows live in production --
visible to customers in the configurator dropdowns -- plus 5 test staff
accounts. test_pricing_config_audit.py also ran an unscoped
engineconfigaudit.delete_many() in setUp, which on production deletes the
real pricing-config audit trail.

Local means: scheme postgres/postgresql, host exactly localhost / 127.0.0.1
/ ::1, and no query parameter that libpq would honour to connect somewhere
else (host, hostaddr, service) -- the same allow-list shape as
scripts/dev-db.sh's require_local_url. Start a local database with
`bash scripts/dev-db.sh up && bash scripts/dev-db.sh migrate && bash
scripts/dev-db.sh seed`, then point DATABASE_URL at it
(`bash scripts/dev-db.sh url` prints it).

Checks every place Prisma could take the URL from: the process environment
(main.py's load_dotenv(override=True) has already copied .env in, if main
was imported) and apps/backend/.env directly (prisma-client-py falls back to
it). Every candidate that is present must be local.
"""
import os
import unittest
from pathlib import Path
from urllib.parse import parse_qsl, unquote, urlsplit

LOCAL_HOSTS = {"localhost", "127.0.0.1", "::1"}
REDIRECTING_PARAMS = {"host", "hostaddr", "service", "servicefile"}
_ENV_FILE = Path(__file__).resolve().parent / ".env"


def non_local_reason(url: str) -> "str | None":
    """None if `url` is a local Postgres URL, otherwise a short reason.

    Never returns or echoes credentials -- only the host or the offending
    parameter name."""
    try:
        parts = urlsplit(url.strip())
    except ValueError:
        return "unparseable URL"
    if parts.scheme not in ("postgres", "postgresql"):
        return f"scheme {parts.scheme or '(none)'!r} is not postgres"
    host = (parts.hostname or "").lower()
    if host not in LOCAL_HOSTS:
        return f"host {host or '(none)'!r} is not local"
    for key, _ in parse_qsl(parts.query, keep_blank_values=True):
        if unquote(key).lower() in REDIRECTING_PARAMS:
            return f"query parameter {unquote(key)!r} could redirect the connection"
    return None


def _candidate_urls() -> "list[tuple[str, str]]":
    found = []
    for name in ("DATABASE_URL", "DIRECT_URL"):
        value = os.environ.get(name)
        if value:
            found.append((f"environment {name}", value))
    if _ENV_FILE.is_file():
        try:
            from dotenv import dotenv_values

            file_values = dotenv_values(_ENV_FILE)
        except Exception:
            file_values = {}
        for name in ("DATABASE_URL", "DIRECT_URL"):
            value = file_values.get(name)
            if value:
                found.append((f".env {name}", value))
    return found


def require_local_database() -> None:
    """Raise unittest.SkipTest unless every configured database URL is local.

    Call from setUpModule() so it runs before any test connects or writes.
    Skips (does not fail) when no URL is configured at all, matching how
    these suites behaved before -- they were never part of the CI list."""
    candidates = _candidate_urls()
    if not candidates:
        raise unittest.SkipTest("DB-backed test: no DATABASE_URL configured (run scripts/dev-db.sh for a local one)")
    for source, url in candidates:
        reason = non_local_reason(url)
        if reason:
            raise unittest.SkipTest(
                f"Refusing to run a DB-backed test against a non-local database ({source}: {reason}). "
                "These tests create and delete rows; point DATABASE_URL at a local database "
                "(bash scripts/dev-db.sh url)."
            )


async def connect_fresh(db) -> None:
    """Connect `db` on the current test's event loop.

    Each IsolatedAsyncioTestCase runs on a new event loop, but the Prisma
    client is a module-level singleton: if an earlier test left it connected,
    its connection belongs to a loop that is now closed, and the next query
    fails with "Event loop is closed" (found 2026-10-23 when these suites ran
    in one process for the first time). Drop any inherited connection first."""
    if db.is_connected():
        try:
            await db.disconnect()
        except Exception:
            pass
    await db.connect()
