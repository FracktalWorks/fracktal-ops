"""
config_snapshot -- REAL Postgres round-trip tests (needs Docker)
================================================================
Spins up two throwaway postgres:17-alpine containers on random localhost
ports, applies this repo's migrations to both with `prisma migrate deploy`,
seeds the source with the repo's own seeders plus hand-inserted edge rows,
then exercises scripts/config_snapshot.py end to end.

NOT in .github/workflows/backend-tests.yml (CI has no Docker there). Skips
cleanly -- with a reason -- when Docker or psycopg is unavailable. Run:

    uv run --extra snapshot python -m unittest test_config_snapshot_roundtrip -v

Only ever talks to 127.0.0.1 containers it created itself; it overrides
DATABASE_URL/DIRECT_URL for every subprocess and never reads a .env.
"""

import importlib.util
import io
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
import uuid
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path

BACKEND = Path(__file__).parent
_spec = importlib.util.spec_from_file_location("config_snapshot", BACKEND / "scripts" / "config_snapshot.py")
cs = importlib.util.module_from_spec(_spec)
sys.modules["config_snapshot"] = cs
_spec.loader.exec_module(cs)

PG_IMAGE = "postgres:17-alpine"
PG_PASSWORD = "cs_pw_Zq9xT"  # throwaway; asserted absent from snapshot files/output


def _docker_available() -> bool:
    if not shutil.which("docker"):
        return False
    try:
        return subprocess.run(["docker", "info"], capture_output=True, timeout=30).returncode == 0
    except (OSError, subprocess.TimeoutExpired):
        return False


_HAS_PSYCOPG = importlib.util.find_spec("psycopg") is not None
_HAS_DOCKER = _docker_available()

# stable ids for hand-inserted edge rows
P_SLS = "11111111-1111-4111-8111-111111111111"
M_EDGE = "22222222-2222-4222-8222-222222222222"
M_EDGE2 = "22222222-2222-4222-8222-222222222223"
MACH_EDGE = "33333333-3333-4333-8333-333333333333"
CHG_EDGE = "44444444-4444-4444-8444-444444444444"
U_STAFF = "55555555-5555-4555-8555-555555555555"
U_CUSTOMER = "66666666-6666-4666-8666-666666666666"
U_PLAIN = "77777777-7777-4777-8777-777777777777"
TS = "2026-01-02 03:04:05.678"

DATA_TABLES = [
    "processes", "materials", "machines", "machine_materials", "infill_options", "precision_options",
    "parameter_sets", "process_parameters", "engine_settings", "post_processing_charges", "dfm_rules",
    "app_settings",
]
ALL_TABLES = DATA_TABLES + ["users"]
STAFF_WHERE = "\"role\" IN ('internal','admin')"


class PgContainer:
    def __init__(self):
        self.name = "cs-test-" + uuid.uuid4().hex[:10]
        self.port = None

    def start(self):
        subprocess.run(
            ["docker", "run", "-d", "--rm", "--name", self.name,
             "-e", f"POSTGRES_PASSWORD={PG_PASSWORD}", "-e", "POSTGRES_USER=fracktal", "-e", "POSTGRES_DB=snap",
             "-p", "127.0.0.1::5432", PG_IMAGE],
            check=True, capture_output=True,
        )
        out = subprocess.run(["docker", "port", self.name, "5432/tcp"], check=True, capture_output=True, text=True).stdout
        self.port = int(re.search(r"127\.0\.0\.1:(\d+)", out).group(1))

    def wait_ready(self, timeout=90):
        # The image restarts postgres after init: wait for the 2nd "ready" line.
        deadline = time.time() + timeout
        while time.time() < deadline:
            logs = subprocess.run(["docker", "logs", self.name], capture_output=True, text=True)
            if (logs.stdout + logs.stderr).count("database system is ready to accept connections") >= 2:
                return
            time.sleep(1)
        raise RuntimeError(f"{self.name} not ready in {timeout}s")

    @property
    def url(self):
        return f"postgresql://fracktal:{PG_PASSWORD}@127.0.0.1:{self.port}/snap"

    def stop(self):
        subprocess.run(["docker", "rm", "-f", self.name], capture_output=True)


def _env_for(url):
    assert "127.0.0.1" in url, "tests must only ever touch local throwaway containers"
    return {**os.environ, "DATABASE_URL": url, "DIRECT_URL": url, "PYTHONUTF8": "1", "PYTHONIOENCODING": "utf-8"}


def _run_cli(*argv):
    out, err = io.StringIO(), io.StringIO()
    with redirect_stdout(out), redirect_stderr(err):
        rc = cs.main(list(argv))
    return rc, out.getvalue(), err.getvalue()


@unittest.skipUnless(_HAS_DOCKER, "Docker is not available/running -- skipping real-Postgres round-trip tests")
@unittest.skipUnless(_HAS_PSYCOPG, "psycopg not installed -- run with `uv run --extra snapshot ...`")
class TestConfigSnapshotRoundTrip(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        import psycopg
        from unittest import mock

        # The tool (correctly) refuses to run with libpq endpoint variables set.
        clean = {k: v for k, v in os.environ.items() if k not in cs._LIBPQ_ENDPOINT_ENV}
        env_patch = mock.patch.dict(os.environ, clean, clear=True)
        env_patch.start()
        cls.addClassCleanup(env_patch.stop)

        cls.psycopg = psycopg
        cls.tmp = tempfile.mkdtemp(prefix="cs-snap-")
        cls.addClassCleanup(shutil.rmtree, cls.tmp, ignore_errors=True)
        cls.src, cls.tgt = PgContainer(), PgContainer()
        cls.addClassCleanup(cls.src.stop)
        cls.addClassCleanup(cls.tgt.stop)
        cls.src.start()
        cls.tgt.start()
        cls.src.wait_ready()
        cls.tgt.wait_ready()

        # Apply this repo's migrations to both (deploy only -- never `migrate dev`).
        procs = [
            subprocess.Popen([sys.executable, "-m", "prisma", "migrate", "deploy"], cwd=BACKEND,
                             env=_env_for(c.url), stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
            for c in (cls.src, cls.tgt)
        ]
        for p in procs:
            out, _ = p.communicate(timeout=300)
            if p.returncode != 0:
                raise RuntimeError("prisma migrate deploy failed:\n" + out)

        # Seed the source with the repo's real seeders, in the documented order.
        env = _env_for(cls.src.url)
        seed_env = {**env, "ADMIN_EMAIL": "admin@cs.test", "ADMIN_PASSWORD": "admin-pw-12345", "ADMIN_NAME": "Seed Admin"}
        for script in ("seed_config.py", "seed_catalog.py", "seed_admin.py"):
            r = subprocess.run([sys.executable, script], cwd=BACKEND, env=seed_env, capture_output=True, text=True, timeout=300)
            if r.returncode != 0:
                raise RuntimeError(f"{script} failed:\n{r.stdout}\n{r.stderr}")

        cls._insert_edge_rows()

    @classmethod
    def _insert_edge_rows(cls):
        with cls.psycopg.connect(cls.src.url, autocommit=True) as c:
            x = c.execute
            x('INSERT INTO processes (id,name,description,family,multiplier,"isActive","createdAt","updatedAt") '
              "VALUES (%s,%s,NULL,'sls',%s,true,%s,%s)", (P_SLS, "SLS \"Edge\" ünïcode 'q'", 0.1 + 0.2, TS, TS))
            x('INSERT INTO materials (id,name,description,"pricePerGram",colors,"isActive","createdAt","updatedAt",density,'
              '"marginPercent","machineCostPerHour",family,"slicerMaterialKey","printTemperatureC") '
              "VALUES (%s,%s,%s,%s,%s,true,%s,%s,%s,NULL,%s,'sls',NULL,NULL)",
              (M_EDGE, "Edge, \"Material\"\nline2 ✓", "multi\nline\tdesc \\ back", 1e-9,
               ["red", "a,b", 'c"d', "", None, "ü✓", "{x}", "\\back", "NULL"], TS, TS,
               5e-324, 1.7976931348623157e308))
            x('INSERT INTO materials (id,name,"pricePerGram",colors,"isActive","createdAt","updatedAt",family) '
              "VALUES (%s,'Empty colours',12345678.123456789,%s,false,%s,%s,'fdm')", (M_EDGE2, [], TS, TS))
            x('INSERT INTO machines (id,name,model,"buildVolumeX","buildVolumeY","buildVolumeZ","nozzleSizeMm","costPerHour",'
              '"isAvailable",family,"processId","heatedChamber","createdAt","updatedAt") '
              "VALUES (%s,'Edge machine','m-1',1e3,2.5,0.1,0.4,99.99,false,'sls',%s,true,%s,%s)", (MACH_EDGE, P_SLS, TS, TS))
            x('INSERT INTO machine_materials (id,"machineId","materialId","costPerHourOverride","isActive","createdAt","updatedAt") '
              "VALUES (gen_random_uuid(),%s,%s,%s,true,%s,%s)", (MACH_EDGE, M_EDGE, 0.1, TS, TS))
            x('INSERT INTO parameter_sets (id,"processId",label,"layerHeightMm","speedMmS","wallCount",multiplier,"isActive","createdAt","updatedAt") '
              "VALUES (gen_random_uuid(),%s,'Ultra',0.05,NULL,3,1.15,true,%s,%s)", (P_SLS, TS, TS))
            x('INSERT INTO process_parameters (id,"processFamily","processId",key,value,unit,"minValue","maxValue",description,"updatedAt") '
              "VALUES (gen_random_uuid(),NULL,%s,'recoat_s_per_layer',7.25,'s',NULL,99.5,'per-process override',%s)", (P_SLS, TS))
            x('INSERT INTO post_processing_charges (id,name,"processFamily","processId",trigger,"chargeType",amount,description,"isActive") '
              "VALUES (%s,'Bead blasting',NULL,%s,'manual','per_cm2',0.35,NULL,true)", (CHG_EDGE, P_SLS))
            x('INSERT INTO dfm_rules (id,"processFamily","processId","check",threshold,severity,action,"surchargeId","materialId","isActive","updatedAt") '
              "VALUES (gen_random_uuid(),'sls',%s,'powder_escape',NULL,'critical','surcharge',%s,%s,true,%s)", (P_SLS, CHG_EDGE, M_EDGE, TS))
            x('INSERT INTO app_settings (id,key,value,description,"updatedAt") '
              "VALUES (gen_random_uuid(),'production_handoff_email','ops@fracktal.in','where the handoff goes',%s)", (TS,))
            # users: one staff with a real-looking bcrypt hash, one customer, one plain user
            x('INSERT INTO users (id,name,email,"passwordHash",phone,company,role,"createdAt","updatedAt") '
              "VALUES (%s,'Staff \"S\"','staff@cs.test',%s,NULL,%s,'internal',%s,%s)",
              (U_STAFF, "$2b$12$abcDEF/ghiJKL.mnoPQR$stUVWxyz0123456789ABCDEFGHIJKLMNOPQ", "O'Reilly & Sons", TS, TS))
            x('INSERT INTO users (id,name,email,"passwordHash",role,"createdAt","updatedAt") '
              "VALUES (%s,'Cust','cust@cs.test','$2b$12$customerhash','customer',%s,%s)", (U_CUSTOMER, TS, TS))
            x('INSERT INTO users (id,name,email,"passwordHash",role,"createdAt","updatedAt") '
              "VALUES (%s,'Plain','plain@cs.test',NULL,'user',%s,%s)", (U_PLAIN, TS, TS))

    # ---- helpers ---------------------------------------------------------

    def setUp(self):
        self._reset_target()
        self.addCleanup(self._reset_target)

    def _connect(self, container, autocommit=True):
        return self.psycopg.connect(container.url, autocommit=autocommit)

    def _reset_target(self):
        with self._connect(self.tgt) as c:
            c.execute('ALTER TABLE materials ADD COLUMN IF NOT EXISTS "printTemperatureC" double precision')
            c.execute("ALTER TABLE materials DROP COLUMN IF EXISTS cs_extra")
            c.execute("ALTER TABLE materials DROP COLUMN IF EXISTS cs_extra_nn")
            c.execute("TRUNCATE " + ", ".join(ALL_TABLES) + " CASCADE")

    def _rows(self, container, table, staff_only=False, columns=None):
        with self._connect(container) as c, c.cursor() as cur:
            q = f'SELECT * FROM "{table}"' + (f" WHERE {STAFF_WHERE}" if staff_only else "") + " ORDER BY id"
            cur.execute(q)
            names = [d.name for d in cur.description]
            rows = [dict(zip(names, r)) for r in cur.fetchall()]
        if columns is not None:
            rows = [{k: r[k] for k in columns} for r in rows]
        return rows

    def _count(self, container, table):
        with self._connect(container) as c:
            return c.execute(f'SELECT count(*) FROM "{table}"').fetchone()[0]

    def _export(self, name="s.snapshot.json", staff=True):
        path = os.path.join(self.tmp, name)
        argv = ["export", "--source-url", self.src.url, "--out", path, "--force"] + (["--include-staff"] if staff else [])
        rc, out, err = _run_cli(*argv)
        self.assertEqual(rc, 0, out + err)
        return path

    def _import(self, path, *extra, host="127.0.0.1", allow_same_host=True):
        # Both throwaway containers are 127.0.0.1, which the same-host guard would (rightly) refuse.
        more = ["--allow-same-host"] if allow_same_host else []
        return _run_cli("import", "--target-url", self.tgt.url, "--in", path, "--confirm-host", host, *more, *extra)

    def _assert_target_untouched(self):
        for t in ALL_TABLES:
            self.assertEqual(self._count(self.tgt, t), 0, f"{t} must be untouched")

    def _assert_tables_equal(self, tables=ALL_TABLES):
        for t in tables:
            s = self._rows(self.src, t, staff_only=(t == "users"))
            g = self._rows(self.tgt, t, staff_only=(t == "users"))
            self.assertEqual(g, s, f"table {t}: target rows differ from source")

    # ---- the main event --------------------------------------------------

    def test_full_round_trip_every_table_row_for_row(self):
        for t in DATA_TABLES:
            self.assertGreater(self._count(self.src, t), 0, f"source {t} should have rows")
        path = self._export()
        rc, out, err = self._import(path)
        self.assertEqual(rc, 0, out + err)
        self.assertIn("committed.", out)
        self._assert_tables_equal()
        # per-table counts were printed
        self.assertRegex(out, r"materials\s+22\s+0\s+22")
        # only staff crossed over
        with self._connect(self.tgt) as c:
            roles = {r[0] for r in c.execute("SELECT role::text FROM users")}
        self.assertEqual(roles, {"internal", "admin"})
        # the edge rows really are the exact values (not merely equal to themselves)
        m = self._rows(self.tgt, "materials", columns=["id", "name", "colors", "pricePerGram", "density", "machineCostPerHour"])
        edge = next(r for r in m if str(r["id"]) == M_EDGE)
        self.assertEqual(edge["colors"], ["red", "a,b", 'c"d', "", None, "ü✓", "{x}", "\\back", "NULL"])
        self.assertEqual(edge["density"], 5e-324)
        self.assertEqual(edge["machineCostPerHour"], 1.7976931348623157e308)
        self.assertEqual(edge["pricePerGram"], 1e-9)
        p = next(r for r in self._rows(self.tgt, "processes") if str(r["id"]) == P_SLS)
        self.assertEqual(p["multiplier"], 0.1 + 0.2)
        u = next(r for r in self._rows(self.tgt, "users") if str(r["id"]) == U_STAFF)
        self.assertEqual(u["passwordHash"], "$2b$12$abcDEF/ghiJKL.mnoPQR$stUVWxyz0123456789ABCDEFGHIJKLMNOPQ")
        self.assertEqual(u["company"], "O'Reilly & Sons")

    def test_header_has_host_counts_and_migrations_but_never_credentials(self):
        path = self._export()
        text = Path(path).read_text(encoding="utf-8")
        snap = json.loads(text)
        self.assertEqual(snap["source_host"], "127.0.0.1")
        self.assertEqual(snap["tool"], "config_snapshot")
        self.assertTrue(snap["exported_at"].endswith("Z"))
        self.assertNotIn(PG_PASSWORD, text)
        self.assertNotIn("postgresql://", text)
        self.assertNotIn(str(self.src.port), text)
        self.assertEqual(snap["row_counts"], {n: self._count(self.src, n) if n != "users" else 2 for n in cs.fk_order()})
        on_disk = {p.name for p in (BACKEND / "prisma" / "migrations").iterdir() if p.is_dir()}
        self.assertEqual(set(snap["migrations"]), on_disk)

    def test_export_without_include_staff_has_no_users_or_password_hashes(self):
        path = self._export("nostaff.snapshot.json", staff=False)
        text = Path(path).read_text(encoding="utf-8")
        snap = json.loads(text)
        self.assertNotIn("users", snap["tables"])
        self.assertFalse(snap["includes_staff"])
        self.assertNotIn("passwordHash", text)
        self.assertNotIn("$2b$", text)
        rc, out, err = self._import(path)
        self.assertEqual(rc, 0, out + err)
        self.assertEqual(self._count(self.tgt, "users"), 0)
        self._assert_tables_equal(DATA_TABLES)

    def test_fk_order_matches_the_real_foreign_keys(self):
        order = {n: i for i, n in enumerate(cs.fk_order())}
        with self._connect(self.src) as c:
            fks = c.execute(
                "SELECT conrelid::regclass::text, confrelid::regclass::text FROM pg_constraint WHERE contype='f'"
            ).fetchall()
        checked = 0
        for child, parent in fks:
            child, parent = child.strip('"'), parent.strip('"')
            if child in order:
                self.assertIn(parent, order, f"{child} has an FK to {parent}, which the snapshot does not carry")
                self.assertLess(order[parent], order[child], f"{parent} must be imported before {child}")
                checked += 1
        self.assertGreaterEqual(checked, 8)

    # ---- read-only export ------------------------------------------------

    def test_export_session_is_read_only_at_the_database_level(self):
        before = {t: self._count(self.src, t) for t in ALL_TABLES}
        conn, _schema = cs.open_export_connection(self.src.url)
        try:
            with conn.cursor() as cur:
                cur.execute("SHOW transaction_read_only")
                self.assertEqual(cur.fetchone()[0], "on")
                with self.assertRaises(self.psycopg.errors.ReadOnlySqlTransaction):
                    cur.execute("INSERT INTO app_settings (id,key,value,description,\"updatedAt\") "
                                "VALUES (gen_random_uuid(),'evil','x','x',now())")
            conn.rollback()
            with conn.cursor() as cur:  # a fresh transaction on the same connection is read-only too
                with self.assertRaises(self.psycopg.errors.ReadOnlySqlTransaction):
                    cur.execute("DELETE FROM engine_settings")
            conn.rollback()
        finally:
            conn.close()
        self.assertEqual({t: self._count(self.src, t) for t in ALL_TABLES}, before)

    def test_export_leaves_source_untouched(self):
        with self._connect(self.src) as c:
            def fingerprint():
                return [c.execute(f'SELECT md5(string_agg(t::text, \'|\' ORDER BY t::text)) FROM "{n}" t').fetchone()[0]
                        for n in ALL_TABLES + ["_prisma_migrations"]]
            before = fingerprint()
            self._export()
            self.assertEqual(fingerprint(), before)

    # ---- import gates ----------------------------------------------------

    def test_wrong_or_missing_confirm_host_refuses_and_writes_nothing(self):
        path = self._export()
        rc, _, err = self._import(path, host="localhost")  # resolves to the same box, but is not the URL's host
        self.assertEqual(rc, 2)
        self.assertIn("does not match", err)
        rc, _, err = _run_cli("import", "--target-url", self.tgt.url, "--in", path)
        self.assertEqual(rc, 2)
        self.assertIn("--confirm-host is required", err)
        self.assertNotIn(PG_PASSWORD, err)
        self.assertNotIn("127.0.0.1", err)  # never hands the required value back
        for t in ALL_TABLES:
            self.assertEqual(self._count(self.tgt, t), 0)

    def test_hostaddr_in_the_url_is_refused_even_though_it_would_have_connected(self):
        path = self._export()
        # bogus name + hostaddr pointing at the REAL throwaway target: pre-fix this passed the gate.
        url = f"postgresql://fracktal:{PG_PASSWORD}@totally-bogus-host.invalid:1/snap?hostaddr=127.0.0.1&port={self.tgt.port}"
        rc, out, err = _run_cli("import", "--target-url", url, "--in", path, "--confirm-host", "totally-bogus-host.invalid")
        self.assertEqual(rc, 2, out + err)
        self.assertIn("hostaddr", err)
        self.assertNotIn(PG_PASSWORD, out + err)
        self._assert_target_untouched()

    def test_pghostaddr_env_is_refused_even_though_it_would_have_connected(self):
        from unittest import mock

        path = self._export()
        url = f"postgresql://fracktal:{PG_PASSWORD}@totally-bogus-host.invalid:{self.tgt.port}/snap"
        with mock.patch.dict(os.environ, {"PGHOSTADDR": "127.0.0.1"}):
            rc, out, err = _run_cli("import", "--target-url", url, "--in", path,
                                    "--confirm-host", "totally-bogus-host.invalid")
            self.assertEqual(rc, 2, out + err)
            self.assertIn("PGHOSTADDR", err)
            rc, out, err = _run_cli("export", "--source-url", self.src.url, "--out",
                                    os.path.join(self.tmp, "envcheck.snapshot.json"), "--force")
            self.assertEqual(rc, 2, out + err)
        self._assert_target_untouched()

    def test_target_host_equal_to_source_host_is_refused_unless_loopback_override(self):
        path = self._export()
        rc, _, err = self._import(path, allow_same_host=False)
        self.assertEqual(rc, 2)
        self.assertIn("same as the snapshot's source host", err)
        self._assert_target_untouched()
        rc, out, err = self._import(path)  # loopback + explicit flag: allowed (the normal test path)
        self.assertEqual(rc, 0, out + err)

    def test_post_connect_host_mismatch_aborts_before_any_write(self):
        from unittest import mock

        path = self._export()
        # The gate is satisfied (parsed host == confirmed host == "127.0.0.1") but the URL actually
        # connects to "localhost": the live-connection check must catch it before import runs.
        url = self.tgt.url.replace("127.0.0.1", "localhost")
        with mock.patch.object(cs, "extract_host", return_value="127.0.0.1"), \
             mock.patch.object(cs, "import_snapshot", side_effect=AssertionError("import ran")) as imp:
            rc, out, err = _run_cli("import", "--target-url", url, "--in", path,
                                    "--confirm-host", "127.0.0.1", "--allow-same-host")
        self.assertEqual(rc, 2, out + err)
        self.assertIn("aborted before touching the database", err)
        imp.assert_not_called()
        self._assert_target_untouched()

    def test_connect_verification_runs_before_the_first_statement(self):
        # Direct check on the library seam: a mismatched expected host closes the connection unused.
        url = self.tgt.url.replace("127.0.0.1", "localhost")
        with self.assertRaises(cs.Refusal):
            cs._connect(url, expected_host="127.0.0.1")
        with self.psycopg.connect(self.tgt.url, autocommit=True) as c:
            n = c.execute("SELECT count(*) FROM pg_stat_activity WHERE datname='snap' AND state='idle in transaction'").fetchone()[0]
        self.assertEqual(n, 0)

    def test_not_null_violation_on_users_leaks_neither_row_contents_nor_the_password_hash(self):
        path = self._export()
        snap = json.loads(Path(path).read_text(encoding="utf-8"))
        secret = "$2b$12$SECRETHASH0123456789abcdefghijklmnopqrstuvwxyz012"
        row = snap["tables"]["users"]["rows"][0]
        row["name"] = None            # violates NOT NULL on users.name
        row["passwordHash"] = secret
        bad = os.path.join(self.tmp, "bad.snapshot.json")
        Path(bad).write_text(json.dumps(snap), encoding="utf-8")

        # Non-vacuous: without redaction, Postgres itself puts the hash in the error detail.
        with self._connect(self.tgt) as c:
            with self.assertRaises(self.psycopg.errors.NotNullViolation) as raw:
                c.execute('INSERT INTO users (id,name,email,"passwordHash",role,"createdAt","updatedAt") '
                          "VALUES (gen_random_uuid(), NULL, 'x@y.z', %s, 'internal', now(), now())", (secret,))
        self.assertIn(secret, raw.exception.diag.message_detail or "")

        rc, out, err = self._import(bad)
        self.assertEqual(rc, 1, out + err)
        self.assertIn("users", err)
        self.assertIn("23502", err)
        self.assertIn("column name", err)
        for leak in ("SECRETHASH", "$2b$", "Failing row", "staff@cs.test", PG_PASSWORD):
            self.assertNotIn(leak, out + err)
        self._assert_target_untouched()

    def test_unique_violation_error_carries_only_identifiers(self):
        path = self._export()
        with self._connect(self.tgt) as c:
            c.execute('INSERT INTO users (id,name,email,role,"createdAt","updatedAt") '
                      "VALUES (gen_random_uuid(),'clash','staff@cs.test','admin',%s,%s)", (TS, TS))
        rc, out, err = self._import(path, "--merge")
        self.assertEqual(rc, 1)
        self.assertIn("users_email_key", err)
        self.assertNotIn("staff@cs.test", out + err)   # the DETAIL line "Key (email)=(...) already exists" is gone
        self.assertNotIn("already exists", out + err)

    def test_export_out_exists_fails_before_connecting_to_the_source(self):
        from unittest import mock

        out_path = os.path.join(self.tmp, "already.snapshot.json")
        Path(out_path).write_text("x", encoding="utf-8")
        with mock.patch.object(cs, "open_export_connection", side_effect=AssertionError("connected")) as oec:
            rc, _, err = _run_cli("export", "--source-url", self.src.url, "--out", out_path)
        self.assertEqual(rc, 2)
        self.assertIn("already exists", err)
        oec.assert_not_called()

    def test_dry_run_reports_and_writes_nothing(self):
        path = self._export()
        rc, out, err = self._import(path, "--dry-run")
        self.assertEqual(rc, 0, out + err)
        self.assertIn("DRY RUN", out)
        self.assertIn("nothing was committed", out)
        self.assertRegex(out, r"materials\s+22\s+0\s+22")  # would insert 22
        for t in ALL_TABLES:
            self.assertEqual(self._count(self.tgt, t), 0, t)

    def test_non_empty_target_refused_without_merge(self):
        path = self._export()
        self.assertEqual(self._import(path)[0], 0)
        snapshot_of_target = {t: self._rows(self.tgt, t) for t in ALL_TABLES}
        rc, _, err = self._import(path)
        self.assertEqual(rc, 2)
        self.assertIn("not empty", err)
        self.assertIn("materials", err)
        self.assertEqual({t: self._rows(self.tgt, t) for t in ALL_TABLES}, snapshot_of_target)

    def test_merge_is_idempotent_and_only_fills_gaps(self):
        path = self._export()
        self.assertEqual(self._import(path)[0], 0)
        rc, out, err = self._import(path, "--merge")
        self.assertEqual(rc, 0, out + err)
        self.assertRegex(out, r"materials\s+0\s+22\s+22")  # nothing new, all skipped
        self._assert_tables_equal()
        # knock holes in the target, merge fills exactly those
        with self._connect(self.tgt) as c:
            c.execute("DELETE FROM machine_materials")
            c.execute("DELETE FROM app_settings")
        rc, out, err = self._import(path, "--merge")
        self.assertEqual(rc, 0, out + err)
        self._assert_tables_equal()

    def test_merge_never_overwrites_an_existing_row(self):
        path = self._export()
        with self._connect(self.tgt) as c:
            c.execute('INSERT INTO materials (id,name,"pricePerGram",colors,"isActive","createdAt","updatedAt",family) '
                      "VALUES (%s,%s,999.0,%s,true,%s,%s,'sls')", (M_EDGE, "Edge, \"Material\"\nline2 ✓", [], TS, TS))
            # M_EDGE has FK children (machine_materials/dfm_rules) that reference the process the snapshot brings.
        rc, out, err = self._import(path, "--merge")
        self.assertEqual(rc, 0, out + err)
        with self._connect(self.tgt) as c:
            price = c.execute('SELECT "pricePerGram" FROM materials WHERE id=%s', (M_EDGE,)).fetchone()[0]
        self.assertEqual(price, 999.0, "an existing row must be left exactly as it was")

    def test_import_is_all_or_nothing(self):
        path = self._export()
        # A different-id staff row with the same email makes the LAST table fail on a unique violation,
        # after every earlier table has already been inserted inside the same transaction.
        with self._connect(self.tgt) as c:
            c.execute('INSERT INTO users (id,name,email,role,"createdAt","updatedAt") '
                      "VALUES (gen_random_uuid(),'clash','staff@cs.test','admin',%s,%s)", (TS, TS))
        rc, _, err = self._import(path, "--merge")
        self.assertEqual(rc, 1)
        self.assertIn("users", err)
        self.assertIn("rolled back", err)
        for t in DATA_TABLES:
            self.assertEqual(self._count(self.tgt, t), 0, f"{t} must have been rolled back")
        self.assertEqual(self._count(self.tgt, "users"), 1)

    # ---- schema / migration guards ---------------------------------------

    def test_snapshot_with_a_migration_the_target_lacks_is_refused(self):
        path = self._export()
        snap = json.loads(Path(path).read_text(encoding="utf-8"))
        snap["migrations"].append("20991231000000_from_the_future")
        Path(path).write_text(json.dumps(snap), encoding="utf-8")
        rc, _, err = self._import(path)
        self.assertEqual(rc, 2)
        self.assertIn("20991231000000_from_the_future", err)
        self.assertIn("migrations the target has not applied", err)
        self.assertIn("prisma migrate deploy", err)
        for t in ALL_TABLES:
            self.assertEqual(self._count(self.tgt, t), 0)

    def test_target_missing_a_snapshot_column_fails_with_a_readable_diff(self):
        path = self._export()
        with self._connect(self.tgt) as c:
            c.execute('ALTER TABLE materials DROP COLUMN "printTemperatureC"')
        rc, _, err = self._import(path)
        self.assertEqual(rc, 2)
        self.assertIn('table "materials"', err)
        self.assertIn('"printTemperatureC"', err)
        self.assertIn("missing from the target", err)
        for t in ALL_TABLES:
            self.assertEqual(self._count(self.tgt, t), 0)

    def test_extra_target_columns_are_tolerated_unless_they_block_the_insert(self):
        path = self._export()
        with self._connect(self.tgt) as c:
            c.execute("ALTER TABLE materials ADD COLUMN cs_extra text")
        rc, out, err = self._import(path)
        self.assertEqual(rc, 0, out + err)
        common = [c["name"] for c in json.loads(Path(path).read_text(encoding="utf-8"))["tables"]["materials"]["columns"]]
        self.assertEqual(self._rows(self.tgt, "materials", columns=common), self._rows(self.src, "materials", columns=common))
        self._reset_target()
        with self._connect(self.tgt) as c:
            c.execute("ALTER TABLE materials ADD COLUMN cs_extra_nn text NOT NULL")
        rc, _, err = self._import(path)
        self.assertEqual(rc, 2)
        self.assertIn('NOT NULL column "cs_extra_nn"', err)
        self.assertEqual(self._count(self.tgt, "materials"), 0)

    def test_target_without_migrations_table_is_refused_cleanly(self):
        path = self._export()
        with self._connect(self.tgt) as c:
            c.execute("ALTER TABLE _prisma_migrations RENAME TO _pm_hidden")
        try:
            rc, _, err = self._import(path)
        finally:
            with self._connect(self.tgt) as c:
                c.execute("ALTER TABLE _pm_hidden RENAME TO _prisma_migrations")
        self.assertEqual(rc, 1)
        self.assertIn("_prisma_migrations", err)


# --------------------------------------------------------------------------
# Generic type fidelity, on a probe table with every awkward column type
# --------------------------------------------------------------------------

PROBE_DDL = """
CREATE TABLE cs_probe (
  id uuid PRIMARY KEY,
  j jsonb, jj json, n numeric(20,6), n_any numeric, na numeric[],
  ts timestamptz, ts0 timestamp(3), d date, tm time, iv interval,
  ua uuid[], ta text[], f float8, fa float8[], i4 int, i8 bigint, b boolean, by bytea, t text
)
"""


@unittest.skipUnless(_HAS_DOCKER, "Docker is not available/running -- skipping real-Postgres round-trip tests")
@unittest.skipUnless(_HAS_PSYCOPG, "psycopg not installed -- run with `uv run --extra snapshot ...`")
class TestGenericTypeFidelity(unittest.TestCase):
    """uuid[]/Json/Decimal/timestamps/float8 edge cases via the library API
    (the config tables themselves carry no Json or uuid[] columns today)."""

    @classmethod
    def setUpClass(cls):
        import psycopg

        cls.psycopg = psycopg
        from unittest import mock

        clean = {k: v for k, v in os.environ.items() if k not in cs._LIBPQ_ENDPOINT_ENV}
        env_patch = mock.patch.dict(os.environ, clean, clear=True)
        env_patch.start()
        cls.addClassCleanup(env_patch.stop)
        cls.tmp = tempfile.mkdtemp(prefix="cs-probe-")
        cls.addClassCleanup(shutil.rmtree, cls.tmp, ignore_errors=True)
        cls.src, cls.tgt = PgContainer(), PgContainer()
        cls.addClassCleanup(cls.src.stop)
        cls.addClassCleanup(cls.tgt.stop)
        cls.src.start(); cls.tgt.start()
        cls.src.wait_ready(); cls.tgt.wait_ready()
        for c in (cls.src, cls.tgt):
            with psycopg.connect(c.url, autocommit=True) as conn:
                conn.execute("CREATE TABLE _prisma_migrations (migration_name text, finished_at timestamptz, rolled_back_at timestamptz)")
                conn.execute("INSERT INTO _prisma_migrations VALUES ('0_probe', now(), NULL)")
                conn.execute(PROBE_DDL)
        u1, u2 = str(uuid.uuid4()), str(uuid.uuid4())
        rows = [
            # everything populated, JSON *object*
            (str(uuid.uuid4()), '{"a": [1, 2.5, null, "x"], "b": {"c": true}}', '{"k": "v"}', "1.100000", "12345678901234567890.123456789",
             ["1.50", "2"], "2026-03-04 05:06:07.123456+05:30", "2026-03-04 05:06:07.123", "2026-03-04", "23:59:59.999999", "1 day 02:03:04",
             [u1, None, u2], ["a", None, "b,c", "", '"q"'], 0.1 + 0.2, [1e-9, 2.5], 2**31 - 1, 2**62, True, b"\xde\xad\xbe\xef\x00", "plain"),
            # JSON *null literal* in jsonb (distinct from SQL NULL) + special floats
            (str(uuid.uuid4()), "null", "null", "0.000000", "-0.5", [], "1999-12-31 23:59:59+00", "2000-01-01 00:00:00.001", "0001-01-01",
             "00:00:00", "-1 mon", [], [], float("nan"), [float("inf"), float("-inf")], -(2**31), -(2**62), False, b"", ""),
            # all-NULL row
            (str(uuid.uuid4()),) + (None,) * 19,
            # scalar JSON strings/numbers/arrays; extreme doubles
            (str(uuid.uuid4()), '"just a string"', '[1,2,3]', "99999999999999.999999", None, None, None, None, None, None, None,
             None, None, 1.7976931348623157e308, [5e-324], 0, 0, None, None, "üñí✓ 🙂 \n\t\\"),
            (str(uuid.uuid4()), "12345678901234567890", "3.14159", None, None, None, None, None, None, None, None, None, None,
             -1.7976931348623157e308, None, None, None, None, None, "'; DROP TABLE cs_probe; --"),
        ]
        with psycopg.connect(cls.src.url, autocommit=True) as conn:
            for r in rows:
                conn.execute(
                    "INSERT INTO cs_probe VALUES (%s,%s::jsonb,%s::json,%s,%s,%s::numeric[],%s,%s,%s,%s,%s,%s::uuid[],%s,%s,%s,%s,%s,%s,%s,%s)",
                    r,
                )

    def _texts(self, container):
        with self.psycopg.connect(container.url, autocommit=True) as c:
            return [r[0] for r in c.execute("SELECT pr::text FROM cs_probe pr ORDER BY id")]

    def test_probe_round_trips_exactly_including_via_a_file(self):
        spec = (cs.TableSpec("cs_probe"),)
        conn, schema = cs.open_export_connection(self.src.url)
        try:
            snap = cs.export_snapshot(conn, schema, source_host="127.0.0.1", specs=spec)
        finally:
            conn.close()
        path = os.path.join(self.tmp, "p.snapshot.json")
        cs.write_snapshot_file(path, snap)
        with open(path, encoding="utf-8") as f:
            snap = json.load(f)  # through real JSON text, like the CLI
        tconn, tschema = cs._connect(self.tgt.url)
        try:
            report = cs.import_snapshot(tconn, tschema, snap, specs=spec)
        finally:
            tconn.close()
        self.assertEqual(report["cs_probe"]["inserted"], 5)
        src_text, tgt_text = self._texts(self.src), self._texts(self.tgt)
        self.assertEqual(len(src_text), 5)
        self.assertEqual(tgt_text, src_text)  # Postgres' own canonical record text: exact, incl. NaN, scale, jsonb null vs NULL
        # spot checks that the equality above is not vacuous
        joined = "\n".join(tgt_text)
        self.assertIn("1.100000", joined)                      # numeric scale preserved
        self.assertIn("12345678901234567890.123456789", joined)  # beyond float64 precision
        self.assertIn("NaN", joined)
        self.assertIn("DROP TABLE cs_probe", joined)           # stored as data, never executed
        self.assertIn('"[1,2,3]"', joined)                     # plain `json` keeps its exact text (no re-spacing)
        # SQL NULL vs JSON-null-literal in a jsonb column stay distinct after the trip.
        for label, container in (("source", self.src), ("target", self.tgt)):
            with self.psycopg.connect(container.url, autocommit=True) as c:
                self.assertEqual(c.execute("SELECT count(*) FROM cs_probe WHERE j IS NULL").fetchone()[0], 1, label)
                self.assertEqual(c.execute("SELECT count(*) FROM cs_probe WHERE j = 'null'::jsonb").fetchone()[0], 1, label)


if __name__ == "__main__":
    unittest.main()
