"""
config_snapshot -- always-on unit tests (no database, no Docker, no psycopg needed)
====================================================================================
Covers the pure logic of scripts/config_snapshot.py: FK ordering, URL/host
handling, the schema-compatibility diff, snapshot validation, and the CLI's
refusal gates (which fire BEFORE any connection is attempted).

The real Postgres round-trip lives in test_config_snapshot_roundtrip.py
(needs Docker; deliberately not in the CI list).
"""

import importlib.util
import io
import json
import os
import re
import stat
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest.mock import patch

_MODULE_PATH = Path(__file__).parent / "scripts" / "config_snapshot.py"
_spec = importlib.util.spec_from_file_location("config_snapshot", _MODULE_PATH)
cs = importlib.util.module_from_spec(_spec)
sys.modules["config_snapshot"] = cs  # dataclasses resolve annotations via sys.modules
_spec.loader.exec_module(cs)

_HAS_PSYCOPG = importlib.util.find_spec("psycopg") is not None


def _col(name, type_="text", udt=None, **kw):
    return {"name": name, "type": type_, "udt": udt or type_, **kw}


class TestFkOrder(unittest.TestCase):
    def test_every_parent_comes_before_its_children(self):
        order = cs.fk_order()
        pos = {n: i for i, n in enumerate(order)}
        for spec in cs.CONFIG_TABLES:
            for parent in spec.parents:
                self.assertLess(pos[parent], pos[spec.name], f"{parent} must precede {spec.name}")

    def test_covers_exactly_the_twelve_config_tables_plus_users(self):
        self.assertEqual(
            set(cs.fk_order()),
            {
                "processes", "materials", "machines", "machine_materials", "infill_options",
                "precision_options", "parameter_sets", "process_parameters", "engine_settings",
                "post_processing_charges", "dfm_rules", "app_settings", "users",
            },
        )

    def test_documented_fk_chains(self):
        pos = {n: i for i, n in enumerate(cs.fk_order())}
        for child in ("process_parameters", "dfm_rules", "post_processing_charges", "machines", "parameter_sets"):
            self.assertLess(pos["processes"], pos[child])
        for child in ("dfm_rules", "machine_materials"):
            self.assertLess(pos["materials"], pos[child])
        self.assertLess(pos["machines"], pos["machine_materials"])

    def test_unrelated_tables_keep_catalogue_order(self):
        specs = (cs.TableSpec("b"), cs.TableSpec("a"), cs.TableSpec("c", ("b",)))
        self.assertEqual(cs.fk_order(specs), ["b", "a", "c"])

    def test_child_listed_before_parent_is_reordered(self):
        specs = (cs.TableSpec("child", ("parent",)), cs.TableSpec("parent"))
        self.assertEqual(cs.fk_order(specs), ["parent", "child"])

    def test_cycle_and_unknown_parent_are_rejected(self):
        with self.assertRaises(ValueError):
            cs.fk_order((cs.TableSpec("a", ("b",)), cs.TableSpec("b", ("a",))))
        with self.assertRaises(ValueError):
            cs.fk_order((cs.TableSpec("a", ("ghost",)),))

    def test_only_users_is_staff_only_and_filtered_to_staff_roles(self):
        staff = [s for s in cs.CONFIG_TABLES if s.staff_only]
        self.assertEqual([s.name for s in staff], ["users"])
        self.assertIn("'internal'", staff[0].where)
        self.assertIn("'admin'", staff[0].where)
        self.assertNotIn("customer", staff[0].where)


class TestUrlHandling(unittest.TestCase):
    def test_extract_host(self):
        self.assertEqual(cs.extract_host("postgresql://u:p@db.example.com:5432/postgres"), "db.example.com")
        self.assertEqual(cs.extract_host("postgres://u:p@localhost/x"), "localhost")
        self.assertEqual(cs.extract_host("postgresql://u:p@[::1]:5433/x"), "::1")

    def test_percent_encoded_at_sign_in_password_is_fine(self):
        self.assertEqual(cs.extract_host("postgresql://u:p%40ss@10.0.0.5/x"), "10.0.0.5")

    def test_unescaped_at_sign_in_password_is_refused_not_guessed(self):
        # urllib takes the text after the LAST '@' as host, libpq splits on the FIRST:
        # the tool must not pick one interpretation, it must refuse.
        for url in ("postgresql://u:p@ss@10.0.0.5/x", "postgresql://u:p@localhost@evil.example/x"):
            with self.assertRaises(cs.Refusal) as cm:
                cs.extract_host(url)
            self.assertIn("Percent-encode", str(cm.exception))
            with self.assertRaises(cs.Refusal):
                cs.split_prisma_url(url)

    def test_hostaddr_is_refused_however_it_is_spelled(self):
        for url in (
            "postgresql://u:p@totally-bogus-host.invalid:1/db?hostaddr=127.0.0.1&port=5433",
            "postgresql://u:p@localhost/db?HOSTADDR=10.1.2.3",
            "postgresql://u:p@localhost/db?%68ostaddr=10.1.2.3",       # percent-encoded key
            "postgresql://u:p@localhost/db?schema=public&hostaddr=",
        ):
            with self.subTest(url=url), self.assertRaises(cs.Refusal) as cm:
                cs.extract_host(url)
            self.assertIn("hostaddr", str(cm.exception).lower())

    def test_service_param_and_multiple_hosts_are_refused(self):
        for url in ("postgresql://u:p@localhost/db?service=prod",
                    "postgresql://u:p@a.example,b.example/db",
                    "postgresql://u:p@localhost/db?host=a.example,b.example"):
            with self.subTest(url=url), self.assertRaises(cs.Refusal):
                cs.extract_host(url)

    def test_libpq_endpoint_env_vars_are_refused(self):
        cs.check_libpq_env({})
        cs.check_libpq_env({"PGSSLMODE": "require", "PGUSER": "x"})  # not endpoint vars
        for var in ("PGHOSTADDR", "PGHOST", "PGPORT", "PGSERVICE", "PGSERVICEFILE"):
            with self.subTest(var=var), self.assertRaises(cs.Refusal) as cm:
                cs.check_libpq_env({var: "10.0.0.1"})
            self.assertIn(var, str(cm.exception))

    def test_cloud_sql_socket_url_uses_host_query_param(self):
        url = "postgresql://u:p@/app?host=/cloudsql/proj:asia-south1:inst"
        self.assertEqual(cs.extract_host(url), "/cloudsql/proj:asia-south1:inst")

    def test_host_query_param_overrides_the_authority_host_like_libpq(self):
        url = "postgresql://u:p@localhost/app?host=/cloudsql/proj:asia-south1:inst&schema=public"
        self.assertEqual(cs.extract_host(url), "/cloudsql/proj:asia-south1:inst")

    def test_hostless_url_yields_empty_host(self):
        self.assertEqual(cs.extract_host("postgresql:///app"), "")

    def test_non_postgres_scheme_is_rejected(self):
        with self.assertRaises(cs.SnapshotError):
            cs.extract_host("mysql://u:p@h/db")

    def test_prisma_only_params_are_dropped_and_schema_read(self):
        url = "postgresql://u:p@h:6543/postgres?pgbouncer=true&connection_limit=1&schema=app&sslmode=require"
        clean, schema = cs.split_prisma_url(url)
        self.assertEqual(schema, "app")
        self.assertIn("sslmode=require", clean)
        for gone in ("pgbouncer", "connection_limit", "schema"):
            self.assertNotIn(gone, clean)

    def test_default_schema_is_public_and_url_otherwise_untouched(self):
        clean, schema = cs.split_prisma_url("postgresql://u:p%40x@h:5432/db")
        self.assertEqual(schema, "public")
        self.assertEqual(clean, "postgresql://u:p%40x@h:5432/db")

    def test_socket_host_param_survives_cleaning(self):
        clean, _ = cs.split_prisma_url("postgresql://u:p@/app?host=/cloudsql/p:r:i&schema=public")
        from urllib.parse import parse_qs, urlparse
        # percent-encoded in the URL (libpq decodes it); what matters is the value survives
        self.assertEqual(parse_qs(urlparse(clean).query)["host"], ["/cloudsql/p:r:i"])
        self.assertNotIn("schema", clean)

    def test_redact_removes_url_and_password(self):
        url = "postgresql://user:s3cr3tpw@db.example.com/x"
        msg = f"failed for {url}; also s3cr3tpw leaked"
        out = cs.redact(msg, url)
        self.assertNotIn("s3cr3tpw", out)
        self.assertNotIn("user:", out)


class _Info:
    def __init__(self, host, hostaddr=""):
        self.host, self.hostaddr = host, hostaddr


class TestVerifyConnectionHost(unittest.TestCase):
    """The post-connect check: what we are LIVE connected to must match the confirmed host."""

    def test_matching_host_and_address_pass(self):
        cs.verify_connection_host(_Info("db.example.com", "34.1.2.3"), "DB.example.com")
        cs.verify_connection_host(_Info("127.0.0.1", "127.0.0.1"), "127.0.0.1")
        cs.verify_connection_host(_Info("localhost", "::1"), "localhost")
        cs.verify_connection_host(_Info("/cloudsql/p:r:i", ""), "/cloudsql/p:r:i")
        cs.verify_connection_host(_Info("::1", "::1"), "::1")

    def test_different_host_is_refused(self):
        with self.assertRaisesRegex(cs.Refusal, "aborted before touching"):
            cs.verify_connection_host(_Info("other.example.com", "1.2.3.4"), "db.example.com")

    def test_ip_literal_must_match_the_live_address(self):
        with self.assertRaisesRegex(cs.Refusal, "connected to address"):
            cs.verify_connection_host(_Info("10.0.0.5", "34.9.9.9"), "10.0.0.5")

    def test_localhost_resolving_off_box_is_refused(self):
        with self.assertRaisesRegex(cs.Refusal, "non-loopback"):
            cs.verify_connection_host(_Info("localhost", "34.9.9.9"), "localhost")

    def test_unknown_address_does_not_block_a_matching_hostname(self):
        cs.verify_connection_host(_Info("db.example.com", ""), "db.example.com")


class TestErrorRedaction(unittest.TestCase):
    def test_describe_db_error_carries_identifiers_only(self):
        class _Diag:
            sqlstate = "23502"
            table_name = "users"
            column_name = "name"
            constraint_name = None
            message_primary = 'null value in column "name" of relation "users" violates not-null constraint'
            message_detail = "Failing row contains (uuid, X, a@b.c, $2b$12$SECRETHASH)"

        class NotNullViolation(Exception):
            sqlstate = "23502"
            diag = _Diag()

        text = cs.describe_db_error(NotNullViolation("Failing row contains ($2b$12$SECRETHASH)"))
        self.assertIn("23502", text)
        self.assertIn("table users", text)
        self.assertIn("column name", text)
        for leak in ("SECRETHASH", "$2b$", "Failing row", "a@b.c", "violates"):
            self.assertNotIn(leak, text)


class TestDiffColumns(unittest.TestCase):
    def test_identical_is_clean(self):
        cols = [_col("id", "uuid"), _col("name")]
        self.assertEqual(cs.diff_columns("t", cols, [dict(c, notnull=True, hasdefault=False) for c in cols]), ([], []))

    def test_missing_table(self):
        errs, _ = cs.diff_columns("materials", [_col("id")], None)
        self.assertIn('table "materials": missing in the target', errs[0])

    def test_missing_column_is_named_readably(self):
        errs, _ = cs.diff_columns("materials", [_col("id"), _col("printTemperatureC", "double precision")], [_col("id")])
        self.assertEqual(len(errs), 1)
        self.assertIn('"printTemperatureC"', errs[0])
        self.assertIn("missing from the target", errs[0])

    def test_type_mismatch_is_an_error(self):
        errs, _ = cs.diff_columns("t", [_col("v", "integer", "int4")], [_col("v", "text", "text")])
        self.assertIn("is integer in the snapshot but text in the target", errs[0])

    def test_same_base_type_different_modifier_is_only_a_warning(self):
        errs, warns = cs.diff_columns(
            "t", [_col("ts", "timestamp(3) without time zone", "timestamp")],
            [_col("ts", "timestamp(0) without time zone", "timestamp")],
        )
        self.assertEqual(errs, [])
        self.assertEqual(len(warns), 1)

    def test_extra_nullable_target_column_is_tolerated(self):
        tgt = [_col("id"), _col("extra", notnull=False, hasdefault=False)]
        self.assertEqual(cs.diff_columns("t", [_col("id")], tgt), ([], []))

    def test_extra_not_null_column_with_default_is_tolerated(self):
        tgt = [_col("id"), _col("extra", notnull=True, hasdefault=True)]
        self.assertEqual(cs.diff_columns("t", [_col("id")], tgt), ([], []))

    def test_extra_not_null_column_without_default_blocks_the_insert(self):
        tgt = [_col("id"), _col("extra", notnull=True, hasdefault=False)]
        errs, _ = cs.diff_columns("t", [_col("id")], tgt)
        self.assertIn('NOT NULL column "extra"', errs[0])


class TestMigrationCheck(unittest.TestCase):
    def test_missing_migrations_sorted(self):
        self.assertEqual(cs.missing_migrations(["b", "a", "c"], ["a"]), ["b", "c"])

    def test_target_may_have_more_migrations_than_the_snapshot(self):
        self.assertEqual(cs.missing_migrations(["a"], ["a", "b"]), [])


def _good_snapshot():
    return {
        "tool": "config_snapshot", "format_version": 1, "source_host": "h", "exported_at": "2026-01-01T00:00:00Z",
        "migrations": ["0_init"], "row_counts": {"materials": 1},
        "tables": {"materials": {"columns": [_col("id"), _col("name")], "rows": [{"id": "1", "name": "PLA"}]}},
    }


class TestValidateSnapshot(unittest.TestCase):
    def test_good_snapshot_passes(self):
        cs.validate_snapshot(_good_snapshot())

    def test_wrong_tool_or_version_rejected(self):
        s = _good_snapshot(); s["tool"] = "other"
        with self.assertRaises(cs.SnapshotError):
            cs.validate_snapshot(s)
        s = _good_snapshot(); s["format_version"] = 99
        with self.assertRaises(cs.SnapshotError):
            cs.validate_snapshot(s)

    def test_unknown_table_rejected(self):
        s = _good_snapshot(); s["tables"]["pg_shadow"] = s["tables"]["materials"]; s["row_counts"]["pg_shadow"] = 1
        with self.assertRaisesRegex(cs.SnapshotError, "unknown table"):
            cs.validate_snapshot(s)

    def test_truncated_file_detected_by_row_count(self):
        s = _good_snapshot(); s["row_counts"]["materials"] = 5
        with self.assertRaisesRegex(cs.SnapshotError, "header says 5 rows"):
            cs.validate_snapshot(s)

    def test_row_with_undeclared_column_rejected(self):
        s = _good_snapshot(); s["tables"]["materials"]["rows"][0]["evil"] = 1
        with self.assertRaisesRegex(cs.SnapshotError, "not in its column list"):
            cs.validate_snapshot(s)


class TestWriteSnapshotFile(unittest.TestCase):
    def test_refuses_to_overwrite_without_force(self):
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "x.snapshot.json")
            cs.write_snapshot_file(path, _good_snapshot())
            with self.assertRaises(cs.Refusal):
                cs.write_snapshot_file(path, _good_snapshot())
            cs.write_snapshot_file(path, _good_snapshot(), force=True)
            self.assertEqual(json.loads(Path(path).read_text(encoding="utf-8"))["tool"], "config_snapshot")

    @unittest.skipIf(os.name == "nt", "POSIX permission bits are not meaningful on Windows")
    def test_force_replaces_the_file_so_an_old_loose_mode_is_not_kept(self):
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "x.snapshot.json")
            Path(path).write_text("old", encoding="utf-8")
            os.chmod(path, 0o644)
            cs.write_snapshot_file(path, _good_snapshot(), force=True)  # O_TRUNC alone would keep 0644
            self.assertEqual(stat.S_IMODE(os.stat(path).st_mode), 0o600)

    def test_force_removes_the_old_file_before_writing(self):
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "x.snapshot.json")
            Path(path).write_text("old", encoding="utf-8")
            with patch.object(cs.os, "unlink", wraps=os.unlink) as unlink:
                cs.write_snapshot_file(path, _good_snapshot(), force=True)
            unlink.assert_called_once_with(path)

    def test_check_out_path_fails_early(self):
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "x.snapshot.json")
            cs.check_out_path(path)  # nothing there yet: fine
            Path(path).write_text("x", encoding="utf-8")
            with self.assertRaises(cs.Refusal):
                cs.check_out_path(path)
            cs.check_out_path(path, force=True)
            with self.assertRaisesRegex(cs.Refusal, "does not exist"):
                cs.check_out_path(os.path.join(d, "nope", "x.snapshot.json"))

    @unittest.skipIf(os.name == "nt", "POSIX permission bits are not meaningful on Windows")
    def test_file_is_owner_only(self):
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "x.snapshot.json")
            cs.write_snapshot_file(path, _good_snapshot())
            self.assertEqual(stat.S_IMODE(os.stat(path).st_mode), 0o600)


def _run(*argv):
    out, err = io.StringIO(), io.StringIO()
    with redirect_stdout(out), redirect_stderr(err):
        rc = cs.main(list(argv))
    return rc, out.getvalue(), err.getvalue()


class TestImportRefusalGates(unittest.TestCase):
    """These all fire before any connection is opened -- proven by making
    _connect explode if it is ever reached."""

    URL = "postgresql://u:pw@target.example.com:5432/db"

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.path = os.path.join(self._tmp.name, "s.snapshot.json")
        cs.write_snapshot_file(self.path, _good_snapshot())
        p = patch.object(cs, "_connect", side_effect=AssertionError("connected before the gate passed"))
        p.start(); self.addCleanup(p.stop)
        # a developer machine may have PG* set; the tool (correctly) refuses those
        env = {k: v for k, v in os.environ.items() if k not in cs._LIBPQ_ENDPOINT_ENV}
        e = patch.dict(os.environ, env, clear=True)
        e.start(); self.addCleanup(e.stop)

    def _snapshot_from(self, source_host):
        snap = _good_snapshot(); snap["source_host"] = source_host
        path = os.path.join(self._tmp.name, "from-" + source_host.replace("/", "_") + ".snapshot.json")
        cs.write_snapshot_file(path, snap, force=True)
        return path

    def test_missing_confirm_host_refuses_and_does_not_hand_over_the_host(self):
        rc, _, err = _run("import", "--target-url", self.URL, "--in", self.path)
        self.assertEqual(rc, 2)
        self.assertIn("--confirm-host is required", err)
        self.assertNotIn("target.example.com", err)  # the operator must read it off their own URL

    def test_wrong_confirm_host_refuses_without_revealing_the_required_value(self):
        rc, out, err = _run("import", "--target-url", self.URL, "--in", self.path, "--confirm-host", "other.example.com")
        self.assertEqual(rc, 2)
        self.assertIn("does not match", err)
        self.assertNotIn("target.example.com", out + err)

    def test_hostaddr_url_is_refused_before_any_connection(self):
        url = "postgresql://u:pw@totally-bogus-host.invalid:1/db?hostaddr=127.0.0.1&port=5433"
        rc, _, err = _run("import", "--target-url", url, "--in", self.path, "--confirm-host", "totally-bogus-host.invalid")
        self.assertEqual(rc, 2)
        self.assertIn("hostaddr", err)

    def test_pghostaddr_env_is_refused_before_any_connection(self):
        with patch.dict(os.environ, {"PGHOSTADDR": "127.0.0.1"}):
            rc, _, err = _run("import", "--target-url", self.URL, "--in", self.path, "--confirm-host", "target.example.com")
        self.assertEqual(rc, 2)
        self.assertIn("PGHOSTADDR", err)

    def test_export_also_refuses_hostaddr_and_env(self):
        out = os.path.join(self._tmp.name, "o.snapshot.json")
        rc, _, err = _run("export", "--source-url", "postgresql://u:p@h.example/db?hostaddr=1.2.3.4", "--out", out)
        self.assertEqual(rc, 2)
        with patch.dict(os.environ, {"PGHOST": "elsewhere"}):
            rc, _, err = _run("export", "--source-url", self.URL, "--out", out)
        self.assertEqual(rc, 2)
        self.assertIn("PGHOST", err)

    def test_target_host_equal_to_snapshot_source_host_is_refused(self):
        path = self._snapshot_from("target.example.com")
        rc, _, err = _run("import", "--target-url", self.URL, "--in", path, "--confirm-host", "target.example.com")
        self.assertEqual(rc, 2)
        self.assertIn("same as the snapshot's source host", err)

    def test_allow_same_host_is_loopback_only(self):
        path = self._snapshot_from("target.example.com")
        rc, _, err = _run("import", "--target-url", self.URL, "--in", path, "--confirm-host", "target.example.com",
                          "--allow-same-host")
        self.assertEqual(rc, 2)  # a real host stays refused even with the flag
        local = self._snapshot_from("127.0.0.1")
        rc, _, err = _run("import", "--target-url", "postgresql://u:pw@127.0.0.1:5433/db", "--in", local,
                          "--confirm-host", "127.0.0.1", "--allow-same-host")
        self.assertEqual(rc, 1)  # passed the gate; the (exploding) connect is what stopped it
        self.assertIn("connected before the gate passed", err)

    def test_export_with_existing_out_fails_before_connecting(self):
        out = os.path.join(self._tmp.name, "exists.snapshot.json")
        Path(out).write_text("x", encoding="utf-8")
        with patch.object(cs, "open_export_connection", side_effect=AssertionError("connected")) as oec:
            rc, _, err = _run("export", "--source-url", self.URL, "--out", out)
        self.assertEqual(rc, 2)
        self.assertIn("already exists", err)
        oec.assert_not_called()

    def test_wrong_confirm_host_refuses(self):
        rc, _, err = _run("import", "--target-url", self.URL, "--in", self.path, "--confirm-host", "other.example.com")
        self.assertEqual(rc, 2)
        self.assertIn("does not match", err)

    def test_dry_run_is_not_exempt_from_the_host_confirmation(self):
        rc, _, _ = _run("import", "--target-url", self.URL, "--in", self.path, "--dry-run")
        self.assertEqual(rc, 2)

    def test_hostless_target_url_refuses(self):
        rc, _, err = _run("import", "--target-url", "postgresql:///db", "--in", self.path, "--confirm-host", "x")
        self.assertEqual(rc, 2)
        self.assertIn("cannot determine", err)

    def test_correct_host_passes_the_gate_case_insensitively(self):
        # main() turns the (deliberately exploding) _connect into a generic exit-1 error,
        # not a refusal (exit 2): the gate itself let it through.
        rc, _, err = _run("import", "--target-url", self.URL, "--in", self.path, "--confirm-host", "TARGET.example.com")
        self.assertEqual(rc, 1)
        self.assertIn("connected before the gate passed", err)

    def test_credentials_never_appear_in_error_output(self):
        rc, out, err = _run("import", "--target-url", self.URL, "--in", self.path, "--confirm-host", "nope")
        self.assertEqual(rc, 2)
        self.assertNotIn(":pw@", out + err)
        self.assertNotIn("postgresql://", out + err)

    def test_missing_source_url_is_a_clean_error(self):
        with patch.dict(os.environ, {}, clear=False):
            os.environ.pop("SNAPSHOT_SOURCE_URL", None)
            rc, _, err = _run("export", "--out", os.path.join(self._tmp.name, "o.snapshot.json"))
        self.assertEqual(rc, 1)
        self.assertIn("--source-url", err)


class TestSqlBuilders(unittest.TestCase):
    """Rendering the SQL needs psycopg (the optional extra) -- skipped in CI."""

    COLS = [
        {"name": "id", "type": "uuid", "udt": "uuid"},
        {"name": "n", "type": "numeric", "udt": "numeric"},
        {"name": "j", "type": "jsonb", "udt": "jsonb"},
    ]

    @unittest.skipUnless(_HAS_PSYCOPG, "psycopg not installed (optional extra 'snapshot')")
    def test_merge_uses_on_conflict_id_do_nothing_and_plain_import_does_not(self):
        merge = cs.build_import_query("public", "materials", self.COLS, True).as_string()
        plain = cs.build_import_query("public", "materials", self.COLS, False).as_string()
        self.assertIn('ON CONFLICT ("id") DO NOTHING', merge)
        self.assertNotIn("ON CONFLICT", plain)

    @unittest.skipUnless(_HAS_PSYCOPG, "psycopg not installed (optional extra 'snapshot')")
    def test_export_query_is_a_plain_ordered_select_with_staff_filter(self):
        q = cs.build_export_query("public", cs.CONFIG_TABLES[-1], self.COLS).as_string()
        self.assertTrue(q.startswith("SELECT jsonb_build_object("))
        self.assertIn('WHERE "role" IN', q)
        self.assertIn('ORDER BY t."id"', q)
        self.assertIn("::text)", q)  # numeric carried as text

    def test_module_never_contains_destructive_sql(self):
        src = _MODULE_PATH.read_text(encoding="utf-8")
        code = "\n".join(l for l in src.splitlines() if not l.lstrip().startswith("#"))
        for pattern in (r"DELETE\s+FROM", r"\bTRUNCATE\b", r"\bDROP\s+(TABLE|SCHEMA|DATABASE|COLUMN)",
                        r"\bUPDATE\s+[\"{]", r"\bALTER\s+TABLE"):
            self.assertIsNone(re.search(pattern, code, re.I), f"module contains {pattern}")


def _find_bash():
    import shutil
    exe = shutil.which("bash")
    if exe and os.name == "nt" and "system32" in exe.lower():
        return None  # the WSL launcher, not Git Bash: it cannot run repo-relative scripts here
    return exe


_BASH = _find_bash()
_REPO_ROOT = Path(__file__).resolve().parents[2]


@unittest.skipUnless(_BASH and (_REPO_ROOT / "scripts" / "dev-db.sh").exists(), "bash / scripts/dev-db.sh not available")
class TestDevDbUrlAllowList(unittest.TestCase):
    """scripts/dev-db.sh `check-url` runs only its require_local_url guard."""

    def _check(self, url):
        import subprocess
        env = {k: v for k, v in os.environ.items() if k != "LOCAL_DATABASE_URL"}
        env["LOCAL_DATABASE_URL"] = url
        r = subprocess.run([_BASH, "scripts/dev-db.sh", "check-url"], cwd=_REPO_ROOT, env=env,
                           capture_output=True, text=True, timeout=60)
        return r.returncode, r.stdout + r.stderr

    def test_allowed_shapes(self):
        for url in (
            "postgresql://fracktal:fracktal_dev@localhost:5433/fracktal_dev",
            "postgres://u:p@127.0.0.1/db",
            "postgresql://u:p@[::1]:5433/db",
            "postgresql://u:p%40x@localhost:5433/db?schema=public&sslmode=disable",
            "postgresql://localhost/db",
            "postgresql://localhost:5433",
        ):
            with self.subTest(url=url):
                rc, out = self._check(url)
                self.assertEqual(rc, 0, out)

    def test_percent_encoded_host_key_is_refused(self):
        rc, out = self._check("postgresql://u:p@localhost:5433/db?%68ost=evil.example")
        self.assertEqual(rc, 1)
        self.assertIn("not allowed", out)

    def test_everything_off_the_allow_list_is_refused(self):
        for url in (
            "postgresql://u:p@db.abc.supabase.co:5432/postgres",
            "postgresql://u:p@localhost/db?host=/cloudsql/p:r:i",
            "postgresql://u:p@localhost/db?schema=x&hostaddr=10.1.1.1",
            "postgresql://u:p@localhost/db?%68ostaddr=10.1.1.1",
            "postgresql://u:p@localhost/db?sslmode=disable&%73ervice=x",
            "postgresql://u:p@localhost/db?schema=public&&sslmode=disable",
            "postgresql://u:p@localhost/db?pgbouncer=true",
            "postgresql://u:p@/db",
            "postgresql:///db",
            "postgresql://localhost@evil.example/db",
            "postgresql://u:p@localhost:5433@evil.example/db",
            "postgresql://u:p@localhost.evil.example/db",
            "postgresql://u:p@localhostx/db",
            "postgresql://u:p@10.0.0.5/db",
            "postgresql://u:p@localhost:5433/db#frag",
            "mysql://u:p@localhost/db",
            "postgresql://u:p@LOCALHOST/db",
            "postgresql://u:p@localhost/db?schema=public sslmode=x",
        ):
            with self.subTest(url=url):
                rc, out = self._check(url)
                self.assertEqual(rc, 1, out)
                self.assertIn("refusing", out)


if __name__ == "__main__":
    unittest.main()
