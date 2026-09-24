"""Pins local_db_guard: DB-backed tests must never run against a non-local
database (they left test rows live in production, 2026-09-23 -- see the
module docstring). Pure: no database, no network."""
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import local_db_guard
from local_db_guard import non_local_reason, require_local_database

LOCAL = "postgresql://fracktal:fracktal_dev@localhost:5433/fracktal_dev"
REMOTE = "postgresql://postgres.abcd:secret@aws-0-ap-southeast-1.pooler.supabase.com:6543/postgres?pgbouncer=true"


class TestNonLocalReason(unittest.TestCase):
    def test_local_hosts_pass(self):
        for url in (LOCAL,
                    "postgres://u:p@127.0.0.1:5432/db",
                    "postgresql://u:p@[::1]:5432/db",
                    "postgresql://u:p@LOCALHOST:5432/db?sslmode=disable"):
            self.assertIsNone(non_local_reason(url), url)

    def test_remote_host_refused_without_echoing_credentials(self):
        reason = non_local_reason(REMOTE)
        self.assertIsNotNone(reason)
        self.assertIn("pooler.supabase.com", reason)
        self.assertNotIn("secret", reason)

    def test_host_redirecting_query_params_refused(self):
        # libpq honours these over the URL's own host.
        for url in (LOCAL + "?host=db.example.com",
                    LOCAL + "?hostaddr=10.0.0.5",
                    LOCAL + "?%68ost=db.example.com",
                    LOCAL + "?service=prod"):
            self.assertIsNotNone(non_local_reason(url), url)

    def test_lookalike_hosts_refused(self):
        for url in ("postgresql://u:p@localhost.evil.com/db",
                    "postgresql://u:p@127.0.0.1.nip.io/db",
                    "mysql://u:p@localhost/db",
                    "postgresql:///db"):
            self.assertIsNotNone(non_local_reason(url), url)


class TestRequireLocalDatabase(unittest.TestCase):
    def setUp(self):
        # Point the .env lookup at an empty temp dir so a developer's real
        # apps/backend/.env can't influence these cases.
        self._tmp = tempfile.TemporaryDirectory()
        self._env_patch = patch.object(local_db_guard, "_ENV_FILE", Path(self._tmp.name) / ".env")
        self._env_patch.start()

    def tearDown(self):
        self._env_patch.stop()
        self._tmp.cleanup()

    def _env(self, **values):
        clean = {k: v for k, v in os.environ.items() if k not in ("DATABASE_URL", "DIRECT_URL")}
        clean.update(values)
        return patch.dict(os.environ, clean, clear=True)

    def test_remote_environment_url_skips(self):
        with self._env(DATABASE_URL=REMOTE):
            with self.assertRaises(unittest.SkipTest) as ctx:
                require_local_database()
        self.assertIn("non-local", str(ctx.exception))

    def test_local_environment_url_allowed(self):
        with self._env(DATABASE_URL=LOCAL, DIRECT_URL=LOCAL):
            require_local_database()  # must not raise

    def test_no_url_skips(self):
        with self._env():
            with self.assertRaises(unittest.SkipTest):
                require_local_database()

    def test_remote_direct_url_alone_is_enough_to_refuse(self):
        with self._env(DATABASE_URL=LOCAL, DIRECT_URL=REMOTE):
            with self.assertRaises(unittest.SkipTest):
                require_local_database()

    def test_remote_dotenv_refused_even_when_environment_is_local(self):
        # prisma-client-py can fall back to apps/backend/.env; every
        # candidate must be local, not just the first one found.
        (Path(self._tmp.name) / ".env").write_text(f"DATABASE_URL={REMOTE}\n", encoding="utf-8")
        with self._env(DATABASE_URL=LOCAL):
            with self.assertRaises(unittest.SkipTest):
                require_local_database()


if __name__ == "__main__":
    unittest.main()
