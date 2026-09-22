#!/usr/bin/env python
"""
config_snapshot.py -- export/import the admin-defined CONFIG rows (and,
optionally, staff logins) between two Postgres databases built from this
repo's Prisma migrations.

Why: the production database is moving to a fresh Cloud SQL instance created
with `prisma migrate deploy`. Customer/transactional rows are NOT carried
over; only the hand-tuned config tables and staff users are.

    # needs the optional dependency:  uv sync --frozen --extra snapshot
    uv run --extra snapshot python scripts/config_snapshot.py export \
        --source-url "$SOURCE_URL" --out cutover.snapshot.json [--include-staff]

    uv run --extra snapshot python scripts/config_snapshot.py import \
        --target-url "$TARGET_URL" --in cutover.snapshot.json \
        --confirm-host <target host> [--dry-run] [--merge]

URLs may instead come from the SNAPSHOT_SOURCE_URL / SNAPSHOT_TARGET_URL
environment variables (keeps credentials out of shell history and `ps`).
This tool never reads a .env file.

Safety properties (each covered by test_config_snapshot_roundtrip.py):
  * export runs inside ONE `BEGIN ISOLATION LEVEL REPEATABLE READ READ ONLY`
    transaction -- the database itself rejects writes, and all tables are read
    from one consistent snapshot.
  * the snapshot header records the source HOST only, never the URL/credentials.
    passwordHash is present only when --include-staff is given.
  * import refuses unless --confirm-host equals the target's real host, unless
    every migration recorded in the snapshot is applied on the target, unless
    the target has every column the snapshot has, and unless every table it
    would write to is empty (or --merge is given).
  * import inserts in foreign-key order inside ONE transaction (all-or-nothing)
    and never deletes or updates anything.

Fidelity: values are encoded/decoded by Postgres itself (to_jsonb /
jsonb_populate_record), so uuid, enums, text[]/uuid[] arrays, timestamps and
float8 round-trip exactly. numeric is carried as text (scale preserved) and
json/jsonb values are wrapped so SQL NULL and JSON null stay distinct.
"""

from __future__ import annotations

import argparse
import datetime as _dt
import json
import os
import sys
from dataclasses import dataclass
from typing import Any, Iterable, Sequence
from urllib.parse import parse_qsl, quote, urlencode, urlparse, urlunparse

TOOL_NAME = "config_snapshot"
TOOL_VERSION = "1.0.0"
FORMAT_VERSION = 1

STAFF_ROLES = ("internal", "admin")
_LOOPBACK_HOSTS = {"localhost", "127.0.0.1", "::1"}


class SnapshotError(Exception):
    """An operational failure (exit code 1)."""

    exit_code = 1


class Refusal(SnapshotError):
    """A deliberate safety refusal (exit code 2) -- nothing was written."""

    exit_code = 2


# ---------------------------------------------------------------------------
# Table catalogue + FK ordering
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class TableSpec:
    name: str
    parents: tuple[str, ...] = ()
    # Static SQL predicate applied on export (no user input ever reaches it).
    where: str | None = None
    # Exported only when --include-staff is given.
    staff_only: bool = False


# `parents` must be imported first. dfm_rules -> post_processing_charges is a
# *logical* link only (dfm_rules."surchargeId" has no FK constraint), listed so
# the charge always exists before a rule that names it.
CONFIG_TABLES: tuple[TableSpec, ...] = (
    TableSpec("processes"),
    TableSpec("materials"),
    TableSpec("machines", ("processes",)),
    TableSpec("machine_materials", ("machines", "materials")),
    TableSpec("infill_options"),
    TableSpec("precision_options"),
    TableSpec("parameter_sets", ("processes",)),
    TableSpec("process_parameters", ("processes",)),
    TableSpec("engine_settings"),
    TableSpec("post_processing_charges", ("processes",)),
    TableSpec("dfm_rules", ("processes", "materials", "post_processing_charges")),
    TableSpec("app_settings"),
    TableSpec(
        "users",
        where='"role" IN (' + ", ".join("'%s'" % r for r in STAFF_ROLES) + ")",
        staff_only=True,
    ),
)


def fk_order(specs: Sequence[TableSpec] = CONFIG_TABLES) -> list[str]:
    """Parents-before-children order (stable: ties keep catalogue order)."""
    by_name = {s.name: s for s in specs}
    if len(by_name) != len(specs):
        raise ValueError("duplicate table in spec list")
    for s in specs:
        for p in s.parents:
            if p not in by_name:
                raise ValueError(f"table {s.name!r} names unknown parent {p!r}")
    done: list[str] = []
    remaining = [s.name for s in specs]
    while remaining:
        progressed = False
        for name in list(remaining):
            if all(p in done for p in by_name[name].parents):
                done.append(name)
                remaining.remove(name)
                progressed = True
        if not progressed:
            raise ValueError(f"foreign-key cycle among {remaining}")
    return done


# ---------------------------------------------------------------------------
# URL handling (pure)
# ---------------------------------------------------------------------------

# Prisma-only connection-string parameters that libpq rejects.
_PRISMA_ONLY_PARAMS = {
    "schema", "pgbouncer", "connection_limit", "pool_timeout", "socket_timeout",
    "statement_cache_size", "sslaccept", "sslidentity", "sslpassword", "pool",
}


# Query keys that would make libpq connect somewhere other than the host name
# the operator confirms: `hostaddr` bypasses DNS/host entirely; `service` pulls
# host/hostaddr from a pg_service.conf the operator cannot see in the URL.
_FORBIDDEN_URL_KEYS = {"hostaddr", "service", "servicefile"}

# libpq environment variables that silently redirect a connection (PGHOSTADDR
# overrides where the socket goes even when the URL names a host; the others
# fill in whatever the URL omits).
_LIBPQ_ENDPOINT_ENV = ("PGHOST", "PGHOSTADDR", "PGPORT", "PGSERVICE", "PGSERVICEFILE")


def check_libpq_env(environ: Any = None) -> None:
    """Refuse to run while a libpq endpoint variable is set: what the operator
    reads in the URL must be what is connected to."""
    env = os.environ if environ is None else environ
    bad = [k for k in _LIBPQ_ENDPOINT_ENV if env.get(k)]
    if bad:
        raise Refusal(
            "these libpq environment variables can redirect the connection away from the host in the URL: "
            + ", ".join(bad)
            + ". Unset them for this command."
        )


def _parse(url: str):
    p = urlparse(url)
    if p.scheme not in ("postgres", "postgresql"):
        raise SnapshotError("database URL must start with postgresql:// or postgres://")
    if p.netloc.count("@") > 1:
        # urllib takes the text after the LAST '@' as the host, libpq splits on
        # the FIRST: the two would disagree about where we connect.
        raise Refusal(
            "the URL's user:password part contains an unescaped '@'. Percent-encode it in the password "
            "(@ -> %40, also : -> %3A, / -> %2F, ? -> %3F, # -> %23) and retry."
        )
    for k, _v in parse_qsl(p.query, keep_blank_values=True):
        if k.strip().lower() in _FORBIDDEN_URL_KEYS:
            raise Refusal(
                f"the URL carries a '{k}' parameter, which makes libpq connect to a different address than "
                "the host name you confirm. Remove it."
            )
    return p


def extract_host(url: str) -> str:
    """The host a URL actually connects to. libpq lets a `host` query
    parameter override the authority part, which is how Cloud SQL socket URLs
    work (`postgresql://u:p@localhost/db?host=/cloudsql/proj:region:inst`), so
    that wins. Empty string if it cannot be determined. Refuses URLs that can
    connect elsewhere (hostaddr/service, multiple hosts, ambiguous '@')."""
    p = _parse(url)
    host = p.hostname or ""
    for k, v in parse_qsl(p.query, keep_blank_values=True):
        if k == "host" and v:
            host = v
            break
    if "," in host:
        raise Refusal("multiple hosts in the URL (libpq would fail over between them); use exactly one host.")
    return host


def verify_connection_host(info: Any, expected_host: str) -> None:
    """After connecting, check the LIVE connection is to the host that was
    confirmed. `info` is a psycopg ConnectionInfo (or anything with .host and
    .hostaddr). Raises Refusal on any inconsistency."""
    import ipaddress

    exp = expected_host.strip().lower().rstrip("/")
    got = (getattr(info, "host", "") or "").strip().lower().rstrip("/")
    if got != exp:
        raise Refusal(
            f"connected to host {got!r} but the confirmed host is {exp!r}; aborted before touching the database."
        )
    try:
        addr = getattr(info, "hostaddr", "") or ""
    except Exception:  # libpq < 12 cannot report it
        addr = ""
    if not addr:
        return
    try:
        live = ipaddress.ip_address(addr.split("%")[0])
    except ValueError:
        return
    try:
        expected_ip = ipaddress.ip_address(exp.strip("[]"))
    except ValueError:
        expected_ip = None
    if expected_ip is not None and live != expected_ip:
        raise Refusal(
            f"connected to address {addr} but the confirmed host is {exp!r}; aborted before touching the database."
        )
    if expected_ip is None and exp == "localhost" and not live.is_loopback:
        raise Refusal(
            f"'localhost' resolved to non-loopback address {addr}; aborted before touching the database."
        )


def split_prisma_url(url: str) -> tuple[str, str]:
    """(libpq-safe URL, schema). Drops Prisma-only query parameters and reads
    `schema` (default "public")."""
    p = _parse(url)
    schema = "public"
    keep = []
    for k, v in parse_qsl(p.query, keep_blank_values=True):
        if k == "schema":
            schema = v or "public"
        elif k not in _PRISMA_ONLY_PARAMS:
            keep.append((k, v))
    return urlunparse(p._replace(query=urlencode(keep, quote_via=quote))), schema


def describe_db_error(e: BaseException) -> str:
    """A database error reduced to identifiers only: SQLSTATE, error class,
    table, column, constraint. NEVER the primary message, DETAIL or row
    contents -- Postgres puts the failing row (e.g. a password hash) and
    offending values there."""
    diag = getattr(e, "diag", None)
    parts = [f"{type(e).__name__} (sqlstate {getattr(e, 'sqlstate', None) or getattr(diag, 'sqlstate', None) or '?'})"]
    for label, attr in (("table", "table_name"), ("column", "column_name"), ("constraint", "constraint_name")):
        v = getattr(diag, attr, None) if diag is not None else None
        if v:
            parts.append(f"{label} {v}")
    return ", ".join(parts)


def redact(text: str, *urls: str | None) -> str:
    """Scrub credentials (and whole URLs) from a message before printing."""
    out = text
    for u in urls:
        if not u:
            continue
        out = out.replace(u, "<url>")
        try:
            pw = urlparse(u).password
        except ValueError:
            pw = None
        if pw:
            out = out.replace(pw, "***")
    return out


# ---------------------------------------------------------------------------
# Column model + compatibility diff (pure)
# ---------------------------------------------------------------------------
# A column is a dict: name, type (format_type), udt (pg typname), and, for
# live catalog reads, notnull / hasdefault.

_SUPPORTED_BAD_UDTS = {"_json", "_jsonb"}


def missing_migrations(snapshot_migrations: Iterable[str], target_migrations: Iterable[str]) -> list[str]:
    have = set(target_migrations)
    return sorted(m for m in set(snapshot_migrations) if m not in have)


def diff_columns(
    table: str,
    snap_cols: Sequence[dict],
    target_cols: Sequence[dict] | None,
) -> tuple[list[str], list[str]]:
    """Compare a snapshot table's columns with the target's. Returns
    (errors, warnings). Extra target columns are tolerated unless they are
    NOT NULL without a default (the insert could never succeed)."""
    if target_cols is None:
        return [f'table "{table}": missing in the target database'], []
    errors: list[str] = []
    warnings: list[str] = []
    tgt = {c["name"]: c for c in target_cols}
    snap_names = set()
    for c in snap_cols:
        snap_names.add(c["name"])
        t = tgt.get(c["name"])
        if t is None:
            errors.append(
                f'table "{table}": column "{c["name"]}" ({c["type"]}) is in the snapshot '
                "but missing from the target"
            )
        elif t["udt"] != c["udt"]:
            errors.append(
                f'table "{table}": column "{c["name"]}" is {c["type"]} in the snapshot '
                f'but {t["type"]} in the target'
            )
        elif t["type"] != c["type"]:
            warnings.append(
                f'table "{table}": column "{c["name"]}" is {c["type"]} in the snapshot, '
                f'{t["type"]} in the target (same base type; check for truncation)'
            )
    for t in target_cols:
        if t["name"] in snap_names:
            continue
        if t.get("notnull") and not t.get("hasdefault"):
            errors.append(
                f'table "{table}": target has NOT NULL column "{t["name"]}" ({t["type"]}) '
                "with no default that the snapshot does not provide"
            )
    return errors, warnings


# ---------------------------------------------------------------------------
# SQL builders
# ---------------------------------------------------------------------------


def _sql():
    """psycopg is optional (extra `snapshot`); import lazily so the pure
    helpers above stay importable without it (CI runs those)."""
    try:
        import psycopg  # noqa: F401
        from psycopg import sql
    except ImportError as e:  # pragma: no cover - exercised manually
        raise SnapshotError(
            "psycopg is not installed. Install the optional extra: "
            "`uv sync --frozen --extra snapshot` (or run with `uv run --extra snapshot ...`)."
        ) from e
    return sql


def _check_supported(table: str, cols: Sequence[dict]) -> None:
    for c in cols:
        if c["udt"] in _SUPPORTED_BAD_UDTS:
            raise SnapshotError(
                f'table "{table}": column "{c["name"]}" is {c["type"]} -- json arrays are not supported by this tool'
            )


def _export_col_expr(col: dict):
    sql = _sql()
    ident = sql.SQL("t.") + sql.Identifier(col["name"])
    udt = col["udt"]
    if udt == "numeric":
        return sql.SQL("to_jsonb({}::text)").format(ident)
    if udt == "_numeric":
        return sql.SQL("to_jsonb({}::text[])").format(ident)
    if udt == "json":
        # `json` keeps its text verbatim (whitespace, key order): carry the raw text.
        # SQL NULL -> JSON null, a present value -> {"$jsontext": "<text>"}.
        return sql.SQL(
            "CASE WHEN {c} IS NULL THEN NULL::jsonb ELSE jsonb_build_object('$jsontext', {c}::text) END"
        ).format(c=ident)
    if udt == "jsonb":
        # Wrap so SQL NULL (-> JSON null) stays distinct from a JSON-null value.
        return sql.SQL(
            "CASE WHEN {c} IS NULL THEN NULL::jsonb ELSE jsonb_build_object('$json', {c}::jsonb) END"
        ).format(c=ident)
    return sql.SQL("to_jsonb({})").format(ident)


def build_export_query(schema: str, spec: TableSpec, cols: Sequence[dict]):
    sql = _sql()
    if len(cols) > 45:
        raise SnapshotError(f'table "{spec.name}" has too many columns for jsonb_build_object')
    if not any(c["name"] == "id" for c in cols):
        raise SnapshotError(f'table "{spec.name}" has no "id" column to order by')
    pairs = []
    for c in cols:
        pairs.append(sql.Literal(c["name"]))
        pairs.append(_export_col_expr(c))
    query = sql.SQL("SELECT jsonb_build_object({})::text FROM {} t").format(
        sql.SQL(", ").join(pairs), sql.Identifier(schema, spec.name)
    )
    if spec.where:
        query += sql.SQL(" WHERE ") + sql.SQL(spec.where)
    query += sql.SQL(' ORDER BY t."id"')
    return query


def build_import_query(schema: str, table: str, cols: Sequence[dict], merge: bool):
    sql = _sql()
    tbl = sql.Identifier(schema, table)
    select_items = []
    for c in cols:
        name = c["name"]
        if c["udt"] == "json":
            select_items.append(
                sql.SQL("((d.j -> {n}) ->> '$jsontext')::json").format(n=sql.Literal(name))
            )
        elif c["udt"] == "jsonb":
            select_items.append(
                sql.SQL(
                    "(CASE WHEN jsonb_typeof(d.j -> {n}) = 'object' AND (d.j -> {n}) ? '$json' "
                    "THEN (d.j -> {n}) -> '$json' END)"
                ).format(n=sql.Literal(name))
            )
        else:
            select_items.append(sql.SQL("p.") + sql.Identifier(name))
    query = sql.SQL(
        "INSERT INTO {tbl} ({cols}) SELECT {sel} "
        "FROM jsonb_array_elements(%s) AS d(j) "
        "CROSS JOIN LATERAL jsonb_populate_record(NULL::{tbl}, d.j) AS p"
    ).format(
        tbl=tbl,
        cols=sql.SQL(", ").join(sql.Identifier(c["name"]) for c in cols),
        sel=sql.SQL(", ").join(select_items),
    )
    if merge:
        query += sql.SQL(' ON CONFLICT ("id") DO NOTHING')
    return query


_COLUMNS_QUERY = """
SELECT a.attname AS name,
       format_type(a.atttypid, a.atttypmod) AS type,
       t.typname AS udt,
       a.attnotnull AS notnull,
       (a.atthasdef OR a.attidentity <> '' OR a.attgenerated <> '') AS hasdefault,
       (a.attgenerated <> '') AS generated
FROM pg_attribute a
JOIN pg_class c ON c.oid = a.attrelid
JOIN pg_namespace n ON n.oid = c.relnamespace
JOIN pg_type t ON t.oid = a.atttypid
WHERE n.nspname = %s AND c.relname = %s AND c.relkind IN ('r', 'p')
  AND a.attnum > 0 AND NOT a.attisdropped
ORDER BY a.attnum
"""


def read_columns(cur, schema: str, table: str) -> list[dict] | None:
    """Catalog columns for schema.table, or None if the table does not exist.
    Generated columns are omitted (they cannot be inserted)."""
    cur.execute(_COLUMNS_QUERY, (schema, table))
    rows = [
        {"name": r[0], "type": r[1], "udt": r[2], "notnull": r[3], "hasdefault": r[4]}
        for r in cur.fetchall()
        if not r[5]
    ]
    return rows or None


def read_applied_migrations(cur, schema: str) -> list[str]:
    sql = _sql()
    cur.execute("SELECT to_regclass(%s)", (f'"{schema}"._prisma_migrations',))
    if cur.fetchone()[0] is None:
        raise SnapshotError(
            "the database has no _prisma_migrations table -- was `prisma migrate deploy` ever run against it?"
        )
    cur.execute(
        sql.SQL(
            "SELECT migration_name FROM {} WHERE finished_at IS NOT NULL AND rolled_back_at IS NULL "
            "ORDER BY migration_name"
        ).format(sql.Identifier(schema, "_prisma_migrations"))
    )
    return [r[0] for r in cur.fetchall()]


# ---------------------------------------------------------------------------
# Connections
# ---------------------------------------------------------------------------


def _connect(url: str, expected_host: str | None = None):
    """Open a connection. When `expected_host` is given, the live connection is
    verified against it BEFORE anything is executed (no transaction has begun
    yet, so an abort here touches nothing)."""
    _sql()
    import psycopg

    check_libpq_env()
    conninfo, schema = split_prisma_url(url)
    conn = psycopg.connect(conninfo, autocommit=False, connect_timeout=15)
    try:
        if expected_host is not None:
            verify_connection_host(conn.info, expected_host)
    except BaseException:
        conn.close()
        raise
    # Never auto-prepare: poolers in transaction mode (Supabase pgbouncer) break it.
    conn.prepare_threshold = None
    return conn, schema


def open_export_connection(url: str, expected_host: str | None = None):
    """Connection whose every transaction is `BEGIN ISOLATION LEVEL REPEATABLE
    READ READ ONLY`: Postgres rejects any write, and every table is read from
    one consistent snapshot. Returns (connection, schema)."""
    import psycopg

    conn, schema = _connect(url, expected_host)
    conn.isolation_level = psycopg.IsolationLevel.REPEATABLE_READ
    conn.read_only = True
    return conn, schema


def _session_settings(cur) -> None:
    # SET LOCAL: transaction-scoped, so safe behind transaction-mode poolers.
    cur.execute("SET LOCAL TimeZone = 'UTC'")
    cur.execute("SET LOCAL extra_float_digits = 3")


# ---------------------------------------------------------------------------
# Export
# ---------------------------------------------------------------------------


def export_snapshot(
    conn,
    schema: str,
    *,
    source_host: str,
    include_staff: bool = False,
    specs: Sequence[TableSpec] = CONFIG_TABLES,
    now: _dt.datetime | None = None,
) -> dict:
    """Read the config tables from `conn` (which should come from
    open_export_connection) into a snapshot dict."""
    selected = [s for s in specs if include_staff or not s.staff_only]
    order = [n for n in fk_order(specs) if n in {s.name for s in selected}]
    by_name = {s.name: s for s in selected}
    tables: dict[str, Any] = {}
    with conn.cursor() as cur:
        _session_settings(cur)
        migrations = read_applied_migrations(cur, schema)
        for name in order:
            spec = by_name[name]
            cols = read_columns(cur, schema, name)
            if cols is None:
                raise SnapshotError(f'table "{name}" does not exist in the source database')
            _check_supported(name, cols)
            cur.execute(build_export_query(schema, spec, cols))
            rows = [json.loads(r[0]) for r in cur.fetchall()]
            tables[name] = {
                "columns": [{"name": c["name"], "type": c["type"], "udt": c["udt"]} for c in cols],
                "rows": rows,
            }
    conn.rollback()  # read-only; just ends the transaction
    stamp = (now or _dt.datetime.now(_dt.timezone.utc)).strftime("%Y-%m-%dT%H:%M:%SZ")
    return {
        "tool": TOOL_NAME,
        "tool_version": TOOL_VERSION,
        "format_version": FORMAT_VERSION,
        "exported_at": stamp,
        "source_host": source_host,  # host only -- never the URL or credentials
        "schema": schema,
        "includes_staff": include_staff,
        "row_counts": {n: len(tables[n]["rows"]) for n in order},
        "migrations": migrations,
        "tables": tables,
    }


def check_out_path(path: str, *, force: bool = False) -> None:
    """Fail before connecting to anything if the output cannot be written."""
    if os.path.lexists(path) and not force:
        raise Refusal(f"{path} already exists (pass --force to overwrite)")
    parent = os.path.dirname(os.path.abspath(path))
    if not os.path.isdir(parent):
        raise Refusal(f"output directory {parent} does not exist")


def write_snapshot_file(path: str, snapshot: dict, *, force: bool = False) -> None:
    if force:
        # O_TRUNC would keep the OLD file's mode/ACL; remove it so the new file
        # is created fresh with 0600.
        try:
            os.unlink(path)
        except FileNotFoundError:
            pass
    try:
        # 0600: a snapshot with --include-staff carries password hashes.
        # (POSIX only -- os.open's mode is a no-op on Windows; see the runbook.)
        fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    except FileExistsError:
        raise Refusal(f"{path} already exists (pass --force to overwrite)") from None
    with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as f:
        json.dump(snapshot, f, indent=1, ensure_ascii=False)
        f.write("\n")


# ---------------------------------------------------------------------------
# Import
# ---------------------------------------------------------------------------


def validate_snapshot(snapshot: Any, specs: Sequence[TableSpec] = CONFIG_TABLES) -> None:
    if not isinstance(snapshot, dict) or snapshot.get("tool") != TOOL_NAME:
        raise SnapshotError("not a config_snapshot file")
    if snapshot.get("format_version") != FORMAT_VERSION:
        raise SnapshotError(
            f"unsupported snapshot format_version {snapshot.get('format_version')!r} (this tool reads {FORMAT_VERSION})"
        )
    known = {s.name for s in specs}
    tables = snapshot.get("tables")
    if not isinstance(tables, dict):
        raise SnapshotError("snapshot has no tables")
    for name, t in tables.items():
        if name not in known:
            raise SnapshotError(f'snapshot contains unknown table "{name}"')
        cols = {c["name"] for c in t["columns"]}
        declared = snapshot.get("row_counts", {}).get(name)
        if declared != len(t["rows"]):
            raise SnapshotError(
                f'table "{name}": header says {declared} rows but the file holds {len(t["rows"])} (truncated/edited file?)'
            )
        for r in t["rows"]:
            extra = set(r) - cols
            if extra:
                raise SnapshotError(f'table "{name}": row has keys not in its column list: {sorted(extra)}')
    if not isinstance(snapshot.get("migrations"), list):
        raise SnapshotError("snapshot has no migration list")


def import_snapshot(
    conn,
    schema: str,
    snapshot: dict,
    *,
    merge: bool = False,
    dry_run: bool = False,
    specs: Sequence[TableSpec] = CONFIG_TABLES,
) -> dict[str, dict]:
    """Insert the snapshot into `conn` in one transaction. Returns per-table
    {"inserted", "skipped", "rows_after"}. Raises Refusal/SnapshotError (after
    rolling back) on any problem; never deletes or updates."""
    import psycopg
    from psycopg.types.json import Jsonb

    sql = _sql()
    validate_snapshot(snapshot, specs)
    order = [n for n in fk_order(specs) if n in snapshot["tables"]]
    report: dict[str, dict] = {}
    try:
        with conn.cursor() as cur:
            _session_settings(cur)
            cur.execute("SET LOCAL lock_timeout = '15s'")

            # 1. migrations present?
            missing = missing_migrations(snapshot["migrations"], read_applied_migrations(cur, schema))
            if missing:
                raise Refusal(
                    "the snapshot was taken from a database with migrations the target has not applied:\n  - "
                    + "\n  - ".join(missing)
                    + "\nRun `prisma migrate deploy` against the target (with this repo's migrations) first."
                )

            # 2. columns compatible?
            problems: list[str] = []
            for name in order:
                errs, warns = diff_columns(name, snapshot["tables"][name]["columns"], read_columns(cur, schema, name))
                problems += errs
                for w in warns:
                    print(f"warning: {w}", file=sys.stderr)
            if problems:
                raise Refusal("the target schema does not match the snapshot:\n  - " + "\n  - ".join(problems))

            # 3. target tables empty (unless --merge)?
            if not merge:
                nonempty = []
                for name in order:
                    if not snapshot["tables"][name]["rows"]:
                        continue
                    cur.execute(sql.SQL("SELECT EXISTS (SELECT 1 FROM {})").format(sql.Identifier(schema, name)))
                    if cur.fetchone()[0]:
                        nonempty.append(name)
                if nonempty:
                    raise Refusal(
                        "target tables are not empty: "
                        + ", ".join(nonempty)
                        + ". Refusing to write into them (pass --merge to insert only rows whose id is not already present)."
                    )

            # 4. insert in FK order (same transaction as the checks above)
            for name in order:
                t = snapshot["tables"][name]
                inserted = 0
                if t["rows"]:
                    try:
                        cur.execute(build_import_query(schema, name, t["columns"], merge), (Jsonb(t["rows"]),))
                    except psycopg.Error as e:
                        raise SnapshotError(
                            f'table "{name}": {describe_db_error(e)}'
                            "\n(nothing was written: the whole import was rolled back)"
                        ) from None
                    inserted = cur.rowcount
                cur.execute(sql.SQL("SELECT count(*) FROM {}").format(sql.Identifier(schema, name)))
                report[name] = {
                    "inserted": inserted,
                    "skipped": len(t["rows"]) - inserted,
                    "rows_after": cur.fetchone()[0],
                }
    except BaseException:
        conn.rollback()
        raise
    if dry_run:
        conn.rollback()
    else:
        conn.commit()
    return report


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------


def _print_report(report: dict[str, dict], *, dry_run: bool) -> None:
    head = "WOULD insert (dry run, rolled back)" if dry_run else "inserted"
    print(f"\n{'table':<26}{head:>34}{'skipped':>9}{'rows after':>12}")
    for name, r in report.items():
        print(f"{name:<26}{r['inserted']:>34}{r['skipped']:>9}{r['rows_after']:>12}")


def cmd_export(args: argparse.Namespace) -> int:
    url = args.source_url or os.environ.get("SNAPSHOT_SOURCE_URL")
    if not url:
        raise SnapshotError("--source-url (or SNAPSHOT_SOURCE_URL) is required")
    check_libpq_env()
    host = extract_host(url)
    check_out_path(args.out, force=args.force)  # fail before connecting to the source
    conn, schema = open_export_connection(url, expected_host=host)
    try:
        snap = export_snapshot(conn, schema, source_host=host, include_staff=args.include_staff)
    finally:
        conn.close()
    write_snapshot_file(args.out, snap, force=args.force)
    print(f"exported from host {host!r} (schema {schema}) -> {args.out}")
    for name, n in snap["row_counts"].items():
        print(f"  {name:<26}{n:>6} rows")
    print(f"  migrations recorded: {len(snap['migrations'])}")
    if args.include_staff:
        print("NOTE: this file contains staff password hashes. Keep it private and delete it after the import.")
        if os.name == "nt":
            print(
                "WARNING (Windows): file permissions are NOT restricted to you by this tool. Keep the file in a "
                "directory only you can read, and delete it after the import.",
                file=sys.stderr,
            )
    return 0


def cmd_import(args: argparse.Namespace) -> int:
    url = args.target_url or os.environ.get("SNAPSHOT_TARGET_URL")
    if not url:
        raise SnapshotError("--target-url (or SNAPSHOT_TARGET_URL) is required")
    check_libpq_env()
    host = extract_host(url)
    if not host:
        raise Refusal("cannot determine the target host from the URL; refusing")
    # Deliberately NOT echoing the host in these messages: the operator has to
    # read it off their own target URL and type it, not copy it from us.
    if not args.confirm_host:
        raise Refusal(
            "--confirm-host is required: type the host of the database you intend to write to, exactly as it "
            "appears in the target URL."
        )
    if args.confirm_host.strip().lower() != host.lower():
        raise Refusal(
            f"--confirm-host {args.confirm_host!r} does not match the host in the target URL. Nothing was done."
        )
    with open(args.infile, encoding="utf-8") as f:
        snapshot = json.load(f)
    validate_snapshot(snapshot)
    source_host = str(snapshot.get("source_host") or "")
    if source_host and source_host.lower() == host.lower():
        if not (args.allow_same_host and host.lower() in _LOOPBACK_HOSTS):
            raise Refusal(
                "the target host is the same as the snapshot's source host: this looks like importing a "
                "database into itself. (--allow-same-host exists only for loopback databases, e.g. two local "
                "dev/test containers.)"
            )
    print(
        f"snapshot from {snapshot.get('source_host')!r} taken {snapshot.get('exported_at')} "
        f"(tool {snapshot.get('tool_version')}, staff included: {snapshot.get('includes_staff')})"
    )
    print(f"target host: {host!r}{' [DRY RUN]' if args.dry_run else ''}{' [MERGE]' if args.merge else ''}")
    # Verifies the LIVE connection is to `host` before any statement runs.
    conn, schema = _connect(url, expected_host=host)
    try:
        report = import_snapshot(conn, schema, snapshot, merge=args.merge, dry_run=args.dry_run)
    finally:
        conn.close()
    _print_report(report, dry_run=args.dry_run)
    if args.dry_run:
        print("\ndry run: nothing was committed.")
    else:
        print("\ncommitted.")
    return 0


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="config_snapshot", description=__doc__.split("\n\n")[0])
    sub = p.add_subparsers(dest="cmd", required=True)

    e = sub.add_parser("export", help="read config tables (read-only) into a JSON snapshot")
    e.add_argument("--source-url", help="source DATABASE_URL (or env SNAPSHOT_SOURCE_URL)")
    e.add_argument("--out", required=True, help="snapshot file to write (must not exist unless --force)")
    e.add_argument("--include-staff", action="store_true", help="also export internal/admin users incl. passwordHash")
    e.add_argument("--force", action="store_true", help="overwrite an existing --out file")
    e.set_defaults(func=cmd_export)

    i = sub.add_parser("import", help="insert a snapshot into an (empty) target database")
    i.add_argument("--target-url", help="target DATABASE_URL (or env SNAPSHOT_TARGET_URL)")
    i.add_argument("--in", dest="infile", required=True, help="snapshot file to read")
    i.add_argument("--confirm-host", help="must equal the target URL's host (guards against wrong-database mistakes)")
    i.add_argument("--dry-run", action="store_true", help="do everything, report, then roll back")
    i.add_argument("--merge", action="store_true", help="allow non-empty target tables; skip rows whose id already exists")
    i.add_argument("--allow-same-host", action="store_true",
                   help="permit target host == snapshot source host, LOOPBACK hosts only (local/test databases)")
    i.set_defaults(func=cmd_import)
    return p


def main(argv: Sequence[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    urls = [getattr(args, "source_url", None), getattr(args, "target_url", None),
            os.environ.get("SNAPSHOT_SOURCE_URL"), os.environ.get("SNAPSHOT_TARGET_URL")]
    try:
        return args.func(args)
    except SnapshotError as e:
        print(f"{'refused' if isinstance(e, Refusal) else 'error'}: {redact(str(e), *urls)}", file=sys.stderr)
        return e.exit_code
    except Exception as e:  # driver/connection errors: never echo credentials or row data
        import importlib.util

        if importlib.util.find_spec("psycopg") is not None:
            import psycopg

            if isinstance(e, psycopg.Error) and not isinstance(e, psycopg.OperationalError):
                # e.g. a data/integrity error while reading: identifiers only.
                print(f"error: {describe_db_error(e)}", file=sys.stderr)
                return 1
        print(f"error: {type(e).__name__}: {redact(str(e), *urls)}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
