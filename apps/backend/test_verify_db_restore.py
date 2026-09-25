"""
test_verify_db_restore.py -- Unit tests for verify_db_restore.py

Tests safety guards, URL redaction, migration discovery, schema checks,
and mock database verification flows using unittest.
"""

from __future__ import annotations

import json
import os
import re
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import AsyncMock, MagicMock, patch

from scripts.verify_db_restore import (
    ORPHAN_CHECKS,
    REQUIRED_TABLES,
    CheckResult,
    DatabaseVerifier,
    SafetyRefusal,
    VerificationReport,
    clean_asyncpg_dsn,
    discover_disk_migrations,
    extract_host,
    format_text_report,
    main,
    redact_database_url,
)


class TestHelpers(unittest.TestCase):
    def test_redact_database_url(self):
        # Normal password
        url = "postgresql://postgres:supersecretpassword@db.abcxyz.supabase.co:5432/postgres"
        redacted = redact_database_url(url)
        self.assertNotIn("supersecretpassword", redacted)
        self.assertIn("postgres:***@db.abcxyz.supabase.co:5432", redacted)

        # With parameters
        url_params = "postgresql://user:mypass@localhost:6543/db?schema=public&sslmode=require"
        redacted_params = redact_database_url(url_params)
        self.assertNotIn("mypass", redacted_params)
        self.assertIn("user:***@localhost:6543", redacted_params)
        self.assertIn("schema=public", redacted_params)

        # Passwordless
        url_nopass = "postgresql://localhost:5432/db"
        self.assertEqual(redact_database_url(url_nopass), "postgresql://localhost:5432/db")

        # Empty
        self.assertEqual(redact_database_url(""), "")

    def test_extract_host(self):
        self.assertEqual(extract_host("postgresql://u:p@db.example.com:5432/mydb"), "db.example.com")
        self.assertEqual(extract_host("postgresql://u:p@localhost:5432/mydb"), "localhost")
        # Query parameter host override
        self.assertEqual(
            extract_host("postgresql://u:p@localhost/mydb?host=/cloudsql/proj:region:inst"),
            "/cloudsql/proj:region:inst",
        )
        self.assertEqual(extract_host(""), "")

    def test_clean_asyncpg_dsn(self):
        url = "postgresql://u:p@host:5432/db?schema=public&pgbouncer=true&pool_timeout=10&sslmode=require"
        cleaned = clean_asyncpg_dsn(url)
        self.assertNotIn("schema=public", cleaned)
        self.assertNotIn("pgbouncer=true", cleaned)
        self.assertNotIn("pool_timeout=10", cleaned)
        self.assertIn("sslmode=require", cleaned)

    def test_discover_disk_migrations(self):
        with TemporaryDirectory() as tmp_dir:
            tmp_path = Path(tmp_dir)
            self.assertEqual(discover_disk_migrations(tmp_path), [])

            # Valid migrations
            m1 = tmp_path / "0_init"
            m1.mkdir()
            (m1 / "migration.sql").write_text("-- init")

            m2 = tmp_path / "20260805_add_feature"
            m2.mkdir()
            (m2 / "migration.sql").write_text("-- feature")

            # Directory without migration.sql (should be skipped)
            m3 = tmp_path / "readme_dir"
            m3.mkdir()

            discovered = discover_disk_migrations(tmp_path)
            self.assertEqual(discovered, ["0_init", "20260805_add_feature"])


class TestSafetyGuards(unittest.TestCase):
    def test_safety_refuses_empty_url(self):
        verifier = DatabaseVerifier(target_url="")
        with self.assertRaises(SafetyRefusal) as ctx:
            verifier.validate_safety()
        self.assertIn("No database URL provided", str(ctx.exception))

    def test_safety_refuses_remote_host_without_confirmation(self):
        url = "postgresql://user:pass@db.mycompany.supabase.co:5432/postgres"
        verifier = DatabaseVerifier(target_url=url, confirm_remote=False)
        with self.assertRaises(SafetyRefusal) as ctx:
            verifier.validate_safety()
        self.assertIn("SAFETY REFUSAL", str(ctx.exception))

    def test_safety_allows_remote_host_with_confirmation(self):
        url = "postgresql://user:pass@db.mycompany.supabase.co:5432/postgres"
        verifier = DatabaseVerifier(target_url=url, confirm_remote=True)
        verifier.validate_safety()  # Should not raise

    def test_safety_allows_localhost_without_confirmation(self):
        for loopback in ("localhost", "127.0.0.1", "0.0.0.0"):
            url = f"postgresql://user:pass@{loopback}:5432/postgres"
            verifier = DatabaseVerifier(target_url=url, confirm_remote=False)
            verifier.validate_safety()  # Should not raise

        # IPv6 loopback requires brackets in URI
        url_v6 = "postgresql://user:pass@[::1]:5432/postgres"
        verifier_v6 = DatabaseVerifier(target_url=url_v6, confirm_remote=False)
        verifier_v6.validate_safety()  # Should not raise


class TestDatabaseVerifierAsync(unittest.IsolatedAsyncioTestCase):
    async def test_run_checks_connection_failure(self):
        verifier = DatabaseVerifier(
            target_url="postgresql://user:pass@localhost:5432/postgres",
            confirm_remote=False,
        )

        mock_asyncpg = MagicMock()
        mock_asyncpg.connect = AsyncMock(side_effect=Exception("Connection refused"))

        with patch("scripts.verify_db_restore.asyncpg", mock_asyncpg):
            report = await verifier.run_checks()
            self.assertEqual(report.overall_status, "FAIL")
            self.assertEqual(len(report.checks), 1)
            self.assertEqual(report.checks[0].status, "FAIL")
            self.assertIn("Connection refused", report.checks[0].message)

    async def test_run_checks_full_pass(self):
        mock_conn = AsyncMock()
        mock_conn.fetchrow.return_value = {"version": "PostgreSQL 17.2 on x86_64"}

        mock_conn.fetchval.side_effect = [
            "public._prisma_migrations",  # to_regclass exists
            10,  # materials count
            5,   # processes count
            25,  # engine_settings count
            4,   # machines count
            3,   # infill_options count
            3,   # precision_options count
            # remaining required tables counts...
            *[1 for _ in range(len(REQUIRED_TABLES) - 6)],
            *[0 for _ in ORPHAN_CHECKS],  # no orphans for any FK
        ]

        mock_conn.fetch.side_effect = [
            [{"migration_name": "0_init", "finished_at": "2026-08-01", "rolled_back_at": None}],
            [{"table_name": t} for t in REQUIRED_TABLES],
        ]

        verifier = DatabaseVerifier(
            target_url="postgresql://user:pass@localhost:5432/postgres",
            confirm_remote=False,
        )

        mock_asyncpg = MagicMock()
        mock_asyncpg.connect = AsyncMock(return_value=mock_conn)

        with patch("scripts.verify_db_restore.asyncpg", mock_asyncpg), \
             patch("scripts.verify_db_restore.discover_disk_migrations", return_value=["0_init"]):
            report = await verifier.run_checks()

            self.assertEqual(report.overall_status, "PASS")
            check_names = [c.name for c in report.checks]
            self.assertEqual(check_names, ["connection", "prisma_migrations", "table_schema", "catalog_data", "referential_integrity"])
            self.assertTrue(all(c.status == "PASS" for c in report.checks))

    async def test_run_checks_missing_tables(self):
        mock_conn = AsyncMock()
        mock_conn.fetchrow.return_value = {"version": "PostgreSQL 17.2"}

        mock_conn.fetchval.side_effect = [
            "public._prisma_migrations",
            *[0 for _ in range(len(REQUIRED_TABLES))],
            0, 0, 0,
        ]

        mock_conn.fetch.side_effect = [
            [{"migration_name": "0_init", "finished_at": "2026-08-01", "rolled_back_at": None}],
            [{"table_name": "users"}],  # Only 1 table present!
        ]

        verifier = DatabaseVerifier(
            target_url="postgresql://user:pass@localhost:5432/postgres",
            confirm_remote=False,
        )

        mock_asyncpg = MagicMock()
        mock_asyncpg.connect = AsyncMock(return_value=mock_conn)

        with patch("scripts.verify_db_restore.asyncpg", mock_asyncpg), \
             patch("scripts.verify_db_restore.discover_disk_migrations", return_value=["0_init"]):
            report = await verifier.run_checks()

            self.assertEqual(report.overall_status, "FAIL")
            table_check = next(c for c in report.checks if c.name == "table_schema")
            self.assertEqual(table_check.status, "FAIL")
            self.assertIn("Missing 23 of 24 required core tables", table_check.message)

    async def test_run_checks_broken_referential_integrity(self):
        mock_conn = AsyncMock()
        mock_conn.fetchrow.return_value = {"version": "PostgreSQL 17.2"}

        mock_conn.fetchval.side_effect = [
            "public._prisma_migrations",
            *[5 for _ in range(len(REQUIRED_TABLES))],
            3,  # 3 orphaned order_items!
            *[0 for _ in ORPHAN_CHECKS[1:]],
        ]

        mock_conn.fetch.side_effect = [
            [{"migration_name": "0_init", "finished_at": "2026-08-01", "rolled_back_at": None}],
            [{"table_name": t} for t in REQUIRED_TABLES],
        ]

        verifier = DatabaseVerifier(
            target_url="postgresql://user:pass@localhost:5432/postgres",
            confirm_remote=False,
        )

        mock_asyncpg = MagicMock()
        mock_asyncpg.connect = AsyncMock(return_value=mock_conn)

        with patch("scripts.verify_db_restore.asyncpg", mock_asyncpg), \
             patch("scripts.verify_db_restore.discover_disk_migrations", return_value=["0_init"]):
            report = await verifier.run_checks()

            self.assertEqual(report.overall_status, "FAIL")
            ref_check = next(c for c in report.checks if c.name == "referential_integrity")
            self.assertEqual(ref_check.status, "FAIL")
            self.assertEqual(ref_check.details["orphans"]["order_items"], 3)


class TestReferentialIntegrity(unittest.IsolatedAsyncioTestCase):
    async def test_integrity_query_that_cannot_run_is_a_fail_not_a_pass(self):
        # The first version used snake_case columns that don't exist and
        # swallowed the errors, so the check always reported 0 orphans.
        conn = AsyncMock()
        conn.fetchval.side_effect = Exception("column c.order_id does not exist")
        report = VerificationReport(timestamp="t", target_host="localhost", overall_status="PASS")
        await DatabaseVerifier(target_url="postgresql://u:p@localhost/db")._check_referential_integrity(conn, report)
        self.assertEqual(report.checks[0].status, "FAIL")
        self.assertEqual(len(report.checks[0].details["errors"]), len(ORPHAN_CHECKS))

    async def test_integrity_sql_quotes_camelcase_columns(self):
        conn = AsyncMock()
        conn.fetchval.return_value = 0
        report = VerificationReport(timestamp="t", target_host="localhost", overall_status="PASS")
        await DatabaseVerifier(target_url="postgresql://u:p@localhost/db")._check_referential_integrity(conn, report)
        for call, (_, _, fk, _) in zip(conn.fetchval.await_args_list, ORPHAN_CHECKS):
            self.assertIn(f'"{fk}"', call.args[0])
        self.assertEqual(report.checks[0].status, "PASS")


class TestCliAndFormatting(unittest.TestCase):
    def test_orphan_checks_match_real_schema_columns(self):
        schema = (Path(__file__).parent / "prisma" / "schema.prisma").read_text()
        models = {}
        for body in re.findall(r"^model \w+ \{(.*?)^\}", schema, re.S | re.M):
            table = re.search(r'@@map\("([^"]+)"\)', body)
            if table:
                models[table.group(1)] = body
        for label, child, fk, parent in ORPHAN_CHECKS:
            self.assertIn(child, models, label)
            self.assertIn(parent, models, label)
            column = re.search(rf"^\s+{fk}\s+.*$", models[child], re.M)
            self.assertIsNotNone(column, f"{child} has no column {fk}")
            self.assertNotIn("@map(", column.group(0), f"{child}.{fk} is renamed in the DB")

    def test_cli_ignores_database_url_env(self):
        # Only an explicit target counts; DATABASE_URL is usually production.
        env = {"DATABASE_URL": "postgresql://u:p@prod.example.com/db", "DIRECT_URL": "postgresql://u:p@prod.example.com/db"}
        with patch.dict(os.environ, env):
            os.environ.pop("RESTORE_TARGET_URL", None)
            self.assertEqual(main([]), SafetyRefusal.exit_code)

    def test_cli_safety_refusal_exit_code(self):
        with patch("sys.stderr"):
            ret = main(["--target-url", "postgresql://u:p@db.supabase.co:5432/postgres"])
            self.assertEqual(ret, SafetyRefusal.exit_code)

    def test_cli_json_output(self):
        dummy_report = VerificationReport(
            timestamp="2026-09-23T12:00:00Z",
            target_host="localhost",
            overall_status="PASS",
            checks=[CheckResult(name="connection", status="PASS", message="OK")],
        )

        with patch.object(DatabaseVerifier, "run_checks", return_value=dummy_report), \
             patch("sys.stdout") as mock_stdout:
            # We can capture output via StringIO
            import io
            buf = io.StringIO()
            with patch("sys.stdout", buf):
                ret = main(["--target-url", "postgresql://localhost:5432/db", "--json"])
                self.assertEqual(ret, 0)
                data = json.loads(buf.getvalue())
                self.assertEqual(data["overall_status"], "PASS")
                self.assertEqual(data["target_host"], "localhost")

    def test_format_text_report(self):
        report = VerificationReport(
            timestamp="2026-09-23T12:00:00Z",
            target_host="127.0.0.1",
            overall_status="PASS",
            checks=[
                CheckResult(name="connection", status="PASS", message="Connected"),
                CheckResult(name="catalog_data", status="WARN", message="Some tables empty", details={"counts": {"materials": 0}}),
            ],
        )
        formatted = format_text_report(report)
        self.assertIn("[PASS]   connection: Connected", formatted)
        self.assertIn("[WARN]   catalog_data: Some tables empty", formatted)
        self.assertIn("materials", formatted)


if __name__ == "__main__":
    unittest.main()
