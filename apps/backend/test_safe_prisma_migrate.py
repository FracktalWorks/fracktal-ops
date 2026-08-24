"""
safe_prisma_migrate guard — unit tests
=========================================
Tests scripts/safe_prisma_migrate.py's pre-flight logic in isolation.
Never lets the real `prisma migrate dev` subprocess run — subprocess.run
is patched out in every test, so this only verifies the guard's own
decision logic (host classification, confirmation gating, fail-closed
behavior), matching the actual regression this script exists to prevent
(the 2026-08-07 full-reset incident against the shared dev DB).
"""

import importlib.util
import os
import sys
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

_MODULE_PATH = Path(__file__).parent / "scripts" / "safe_prisma_migrate.py"
_spec = importlib.util.spec_from_file_location("safe_prisma_migrate", _MODULE_PATH)
safe_prisma_migrate = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(safe_prisma_migrate)


class TestHostClassification(unittest.TestCase):
    def test_localhost_variants_are_safe(self):
        for host in ["localhost", "127.0.0.1", "::1", "0.0.0.0"]:
            self.assertFalse(safe_prisma_migrate._is_shared_host(host))

    def test_supabase_host_is_shared(self):
        self.assertTrue(safe_prisma_migrate._is_shared_host("aws-0-ap-south-1.pooler.supabase.com"))
        self.assertTrue(safe_prisma_migrate._is_shared_host("db.abcxyz.supabase.co"))

    def test_empty_host_treated_as_shared(self):
        # Malformed/unparseable DATABASE_URL -- fail closed, not silently safe.
        self.assertTrue(safe_prisma_migrate._is_shared_host(""))

    def test_extract_host_from_postgres_url(self):
        url = "postgresql://user:pass@db.example.supabase.co:5432/postgres"
        self.assertEqual(safe_prisma_migrate._extract_host(url), "db.example.supabase.co")

    def test_extract_host_from_localhost_url(self):
        url = "postgresql://postgres:postgres@localhost:5432/dev"
        self.assertEqual(safe_prisma_migrate._extract_host(url), "localhost")


class TestMainGuardBehavior(unittest.TestCase):
    def _run_main_with_env(self, database_url, extra_env=None, argv=None, isatty=False, input_value=""):
        env = {"DATABASE_URL": database_url, **(extra_env or {})}
        with patch.dict(os.environ, env, clear=False), \
             patch.object(sys, "argv", ["safe_prisma_migrate.py", *(argv or [])]), \
             patch("sys.stdin") as mock_stdin, \
             patch("builtins.input", return_value=input_value), \
             patch("subprocess.run") as mock_run, \
             patch.object(safe_prisma_migrate, "load_dotenv", lambda **kw: None):
            mock_stdin.isatty.return_value = isatty
            mock_run.return_value = MagicMock(returncode=0)
            exit_code = safe_prisma_migrate.main()
            return exit_code, mock_run

    def test_missing_database_url_aborts(self):
        exit_code, mock_run = self._run_main_with_env(database_url="")
        self.assertEqual(exit_code, 1)
        mock_run.assert_not_called()

    def test_local_host_proceeds_without_confirmation(self):
        exit_code, mock_run = self._run_main_with_env(
            database_url="postgresql://postgres:postgres@localhost:5432/dev",
            argv=["--name", "add_index"],
        )
        self.assertEqual(exit_code, 0)
        mock_run.assert_called_once()
        called_cmd = mock_run.call_args[0][0]
        self.assertIn("migrate", called_cmd)
        self.assertIn("dev", called_cmd)
        self.assertIn("--name", called_cmd)
        self.assertIn("add_index", called_cmd)

    def test_shared_host_noninteractive_no_confirm_fails_closed(self):
        exit_code, mock_run = self._run_main_with_env(
            database_url="postgresql://user:pass@db.example.supabase.co:5432/postgres",
            isatty=False,
        )
        self.assertEqual(exit_code, 1)
        mock_run.assert_not_called()

    def test_shared_host_env_confirm_matching_host_proceeds(self):
        exit_code, mock_run = self._run_main_with_env(
            database_url="postgresql://user:pass@db.example.supabase.co:5432/postgres",
            extra_env={"SAFE_MIGRATE_CONFIRM": "db.example.supabase.co"},
            isatty=False,
        )
        self.assertEqual(exit_code, 0)
        mock_run.assert_called_once()

    def test_shared_host_env_confirm_mismatched_aborts(self):
        exit_code, mock_run = self._run_main_with_env(
            database_url="postgresql://user:pass@db.example.supabase.co:5432/postgres",
            extra_env={"SAFE_MIGRATE_CONFIRM": "wrong-host"},
            isatty=False,
        )
        self.assertEqual(exit_code, 1)
        mock_run.assert_not_called()

    def test_shared_host_interactive_correct_input_proceeds(self):
        exit_code, mock_run = self._run_main_with_env(
            database_url="postgresql://user:pass@db.example.supabase.co:5432/postgres",
            isatty=True,
            input_value="db.example.supabase.co",
        )
        self.assertEqual(exit_code, 0)
        mock_run.assert_called_once()

    def test_shared_host_interactive_wrong_input_aborts(self):
        exit_code, mock_run = self._run_main_with_env(
            database_url="postgresql://user:pass@db.example.supabase.co:5432/postgres",
            isatty=True,
            input_value="yes",
        )
        self.assertEqual(exit_code, 1)
        mock_run.assert_not_called()


if __name__ == "__main__":
    unittest.main()
