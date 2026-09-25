#!/usr/bin/env python
"""
verify_db_restore.py -- Non-destructive verification and audit tool for
restored PostgreSQL databases.

Validates that a restored or newly provisioned PostgreSQL instance satisfies all
schema, migration, catalog, and referential integrity requirements for Fracktal Ops.

Usage:
    # Test an ephemeral scratch database:
    uv run python scripts/verify_db_restore.py --target-url "$TARGET_DIRECT_URL" --confirm-remote

    # Output JSON for rehearsal evidence templates or CI:
    uv run python scripts/verify_db_restore.py --target-url "$TARGET_DIRECT_URL" --confirm-remote --json

Safety properties:
  - Read-only: executes only SELECT queries and transaction rollbacks. Never executes INSERT,
    UPDATE, DELETE, ALTER, or DROP.
  - Secret redaction: database credentials (passwords, auth tokens) are stripped from all output.
  - Remote-host guard: non-loopback hosts require explicit `--confirm-remote` confirmation.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import sys
import time
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any
from urllib.parse import parse_qsl, urlparse, urlunparse

try:
    import asyncpg
except ImportError:
    asyncpg = None  # Handled with friendly error message at runtime

# ---------------------------------------------------------------------------
# Constants & Catalogue
# ---------------------------------------------------------------------------

LOOPBACK_HOSTS = {"localhost", "127.0.0.1", "::1", "0.0.0.0"}

# All 24 core domain tables mapped in Prisma schema
REQUIRED_TABLES = (
    "materials",
    "processes",
    "engine_settings",
    "app_settings",
    "process_parameters",
    "dfm_rules",
    "post_processing_charges",
    "machines",
    "machine_materials",
    "infill_options",
    "precision_options",
    "users",
    "customers",
    "uploaded_files",
    "dfm_shadow_results",
    "orders",
    "order_items",
    "quote_line_items",
    "projects",
    "project_items",
    "slice_cache",
    "parameter_sets",
    "engine_config_audits",
    "payments",
)

# (label, child table, FK column as named in schema.prisma, parent table)
ORPHAN_CHECKS = (
    ("order_items", "order_items", "orderId", "orders"),
    ("payments", "payments", "orderId", "orders"),
    ("quote_line_items_project", "quote_line_items", "projectId", "projects"),
    ("quote_line_items_order", "quote_line_items", "orderId", "orders"),
    ("project_items", "project_items", "projectId", "projects"),
    ("orders_project", "orders", "projectId", "projects"),
)

CATALOG_TABLES = (
    "materials",
    "processes",
    "engine_settings",
    "machines",
    "infill_options",
    "precision_options",
)


# ---------------------------------------------------------------------------
# Data Classes
# ---------------------------------------------------------------------------

@dataclass
class CheckResult:
    name: str
    status: str  # "PASS", "WARN", "FAIL"
    message: str
    details: dict[str, Any] = field(default_factory=dict)


@dataclass
class VerificationReport:
    timestamp: str
    target_host: str
    overall_status: str  # "PASS", "WARN", "FAIL"
    checks: list[CheckResult] = field(default_factory=list)
    summary: dict[str, Any] = field(default_factory=dict)


class SafetyRefusal(Exception):
    """Raised when safety checks refuse execution against an unconfirmed target."""
    exit_code = 2


# ---------------------------------------------------------------------------
# Helper Functions
# ---------------------------------------------------------------------------

def redact_database_url(url: str) -> str:
    """Masks password and secrets from a database connection string."""
    if not url:
        return ""
    try:
        parsed = urlparse(url)
        if not parsed.netloc:
            return "<invalid-url>"
        user = parsed.username or ""
        netloc = ""
        if user:
            netloc += f"{user}:***@"
        if parsed.hostname:
            netloc += parsed.hostname
        if parsed.port:
            netloc += f":{parsed.port}"
        return urlunparse((
            parsed.scheme,
            netloc,
            parsed.path,
            parsed.params,
            parsed.query,
            parsed.fragment,
        ))
    except Exception:
        return "<redacted-database-url>"


def extract_host(url: str) -> str:
    """Extracts target hostname, checking both URL authority and host query parameter."""
    try:
        p = urlparse(url)
        host = p.hostname or ""
        for k, v in parse_qsl(p.query, keep_blank_values=True):
            if k == "host" and v:
                host = v
                break
        return host
    except Exception:
        return ""


def clean_asyncpg_dsn(url: str) -> str:
    """Removes Prisma-specific query params (like ?schema=public) that asyncpg rejects."""
    p = urlparse(url)
    clean_params = []
    for k, v in parse_qsl(p.query, keep_blank_values=True):
        if k in ("schema", "pgbouncer", "connection_limit", "pool_timeout"):
            continue
        clean_params.append((k, v))
    from urllib.parse import urlencode
    query_str = urlencode(clean_params)
    return urlunparse((p.scheme, p.netloc, p.path, p.params, query_str, p.fragment))


def discover_disk_migrations(migrations_dir: Path | None = None) -> list[str]:
    """Finds all Prisma migration directory names committed to disk."""
    if migrations_dir is None:
        migrations_dir = Path(__file__).resolve().parent.parent / "prisma" / "migrations"
    if not migrations_dir.is_dir():
        return []
    migrations = []
    for entry in sorted(migrations_dir.iterdir()):
        if entry.is_dir() and (entry / "migration.sql").exists():
            migrations.append(entry.name)
    return migrations


# ---------------------------------------------------------------------------
# Verification Engine
# ---------------------------------------------------------------------------

class DatabaseVerifier:
    def __init__(self, target_url: str, confirm_remote: bool = False, migrations_dir: Path | None = None):
        self.target_url = target_url
        self.confirm_remote = confirm_remote
        self.migrations_dir = migrations_dir
        self.host = extract_host(target_url)

    def validate_safety(self) -> None:
        if not self.target_url:
            raise SafetyRefusal("No database URL provided. Pass --target-url or set RESTORE_TARGET_URL.")

        if not self.host:
            raise SafetyRefusal(f"Could not parse valid hostname from database URL: {redact_database_url(self.target_url)}")

        is_local = self.host.lower() in LOOPBACK_HOSTS
        if not is_local and not self.confirm_remote:
            raise SafetyRefusal(
                f"SAFETY REFUSAL: Target database host '{self.host}' is not a local loopback address.\n"
                f"To verify a remote or scratch database, you must pass the --confirm-remote flag."
            )

    async def run_checks(self) -> VerificationReport:
        self.validate_safety()

        if asyncpg is None:
            raise RuntimeError("asyncpg is required to run database verification. Run with `uv run python ...`.")

        report = VerificationReport(
            timestamp=time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
            target_host=self.host,
            overall_status="PASS",
        )

        clean_url = clean_asyncpg_dsn(self.target_url)
        t_start = time.perf_counter()

        try:
            conn = await asyncpg.connect(clean_url, timeout=15)
        except Exception as e:
            report.overall_status = "FAIL"
            report.checks.append(CheckResult(
                name="connection",
                status="FAIL",
                message=f"Failed to connect to database at {self.host}: {str(e)}",
            ))
            return report

        try:
            latency_ms = round((time.perf_counter() - t_start) * 1000, 2)
            version_row = await conn.fetchrow("SELECT version();")
            pg_version = version_row["version"] if version_row else "Unknown"

            report.checks.append(CheckResult(
                name="connection",
                status="PASS",
                message=f"Successfully connected to PostgreSQL (latency: {latency_ms} ms)",
                details={"version": pg_version, "latency_ms": latency_ms},
            ))

            # 1. Prisma Migrations Check
            await self._check_migrations(conn, report)

            # 2. Table Existence Check
            await self._check_tables(conn, report)

            # 3. Row Counts & Catalog Sanity
            await self._check_row_counts(conn, report)

            # 4. Referential Integrity Checks
            await self._check_referential_integrity(conn, report)

        finally:
            await conn.close()

        # Compute overall status
        statuses = {c.status for c in report.checks}
        if "FAIL" in statuses:
            report.overall_status = "FAIL"
        elif "WARN" in statuses:
            report.overall_status = "WARN"
        else:
            report.overall_status = "PASS"

        return report

    async def _check_migrations(self, conn: asyncpg.Connection, report: VerificationReport) -> None:
        table_exists = await conn.fetchval(
            "SELECT to_regclass('public._prisma_migrations');"
        )
        if not table_exists:
            report.checks.append(CheckResult(
                name="prisma_migrations",
                status="FAIL",
                message="Prisma migrations table '_prisma_migrations' does not exist.",
            ))
            return

        rows = await conn.fetch(
            "SELECT migration_name, finished_at, rolled_back_at FROM _prisma_migrations ORDER BY finished_at ASC;"
        )
        applied_names = {r["migration_name"] for r in rows if r["finished_at"] and not r["rolled_back_at"]}
        failed_names = {r["migration_name"] for r in rows if r["rolled_back_at"] or not r["finished_at"]}

        disk_migrations = discover_disk_migrations(self.migrations_dir)
        missing_on_db = [m for m in disk_migrations if m not in applied_names]

        if failed_names:
            report.checks.append(CheckResult(
                name="prisma_migrations",
                status="FAIL",
                message=f"Found {len(failed_names)} failed migration(s) in _prisma_migrations",
                details={"failed": list(failed_names)},
            ))
        elif missing_on_db:
            report.checks.append(CheckResult(
                name="prisma_migrations",
                status="WARN",
                message=f"Restored DB is missing {len(missing_on_db)} newer migration(s) committed on disk. Run `prisma migrate deploy`.",
                details={"missing": missing_on_db, "applied_count": len(applied_names), "disk_count": len(disk_migrations)},
            ))
        else:
            report.checks.append(CheckResult(
                name="prisma_migrations",
                status="PASS",
                message=f"All {len(disk_migrations)} disk migrations are applied and healthy in _prisma_migrations.",
                details={"applied_count": len(applied_names)},
            ))

    async def _check_tables(self, conn: asyncpg.Connection, report: VerificationReport) -> None:
        rows = await conn.fetch(
            "SELECT table_name FROM information_schema.tables WHERE table_schema = 'public';"
        )
        existing_tables = {r["table_name"] for r in rows}
        missing_tables = [t for t in REQUIRED_TABLES if t not in existing_tables]

        if missing_tables:
            report.checks.append(CheckResult(
                name="table_schema",
                status="FAIL",
                message=f"Missing {len(missing_tables)} of {len(REQUIRED_TABLES)} required core tables.",
                details={"missing_tables": missing_tables},
            ))
        else:
            report.checks.append(CheckResult(
                name="table_schema",
                status="PASS",
                message=f"All {len(REQUIRED_TABLES)} core domain tables are present in the public schema.",
            ))

    async def _check_row_counts(self, conn: asyncpg.Connection, report: VerificationReport) -> None:
        counts = {}
        empty_catalogs = []

        for table in REQUIRED_TABLES:
            try:
                cnt = await conn.fetchval(f"SELECT count(*) FROM {table};")
                counts[table] = cnt
                if table in CATALOG_TABLES and cnt == 0:
                    empty_catalogs.append(table)
            except Exception:
                counts[table] = -1

        if empty_catalogs:
            report.checks.append(CheckResult(
                name="catalog_data",
                status="WARN",
                message=f"{len(empty_catalogs)} core catalog table(s) have 0 rows: {', '.join(empty_catalogs)}.",
                details={"counts": counts, "empty_catalogs": empty_catalogs},
            ))
        else:
            report.checks.append(CheckResult(
                name="catalog_data",
                status="PASS",
                message="Core manufacturing catalog and configuration tables contain populated data.",
                details={"counts": counts},
            ))

    async def _check_referential_integrity(self, conn: asyncpg.Connection, report: VerificationReport) -> None:
        orphans = {}
        errors = {}
        for label, child, fk, parent in ORPHAN_CHECKS:
            # Prisma keeps camelCase field names as column names (no @map on
            # these FKs), so the column must be double-quoted.
            query = (
                f'SELECT count(*) FROM {child} c LEFT JOIN {parent} p ON c."{fk}" = p.id '
                f'WHERE c."{fk}" IS NOT NULL AND p.id IS NULL;'
            )
            try:
                cnt = await conn.fetchval(query)
            except Exception as e:
                # A check that could not run is not a pass.
                errors[label] = type(e).__name__
                continue
            if cnt:
                orphans[label] = cnt

        if orphans or errors:
            parts = []
            if orphans:
                parts.append(f"orphaned records with broken foreign keys: {orphans}")
            if errors:
                parts.append(f"checks that could not run: {errors}")
            report.checks.append(CheckResult(
                name="referential_integrity",
                status="FAIL",
                message="Found " + "; ".join(parts),
                details={"orphans": orphans, "errors": errors},
            ))
        else:
            report.checks.append(CheckResult(
                name="referential_integrity",
                status="PASS",
                message=f"Referential integrity check passed: 0 orphaned child records across {len(ORPHAN_CHECKS)} foreign keys.",
            ))


# ---------------------------------------------------------------------------
# CLI & Formatting
# ---------------------------------------------------------------------------

def format_text_report(report: VerificationReport) -> str:
    lines = [
        "============================================================",
        "          Fracktal Ops — Database Restore Verification      ",
        "============================================================",
        f"Timestamp   : {report.timestamp}",
        f"Target Host : {report.target_host}",
        f"Verdict     : [{report.overall_status}]",
        "------------------------------------------------------------",
    ]
    for check in report.checks:
        status_marker = f"[{check.status}]"
        lines.append(f"{status_marker:<8} {check.name}: {check.message}")
        if check.details:
            for k, v in check.details.items():
                if k == "counts":
                    lines.append("         Table row counts:")
                    for t, c in sorted(v.items()):
                        lines.append(f"           - {t:<24}: {c}")
                else:
                    lines.append(f"         {k}: {v}")
    lines.append("============================================================")
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Verify restored PostgreSQL database schema, migrations, and integrity."
    )
    parser.add_argument(
        "--target-url",
        # Deliberately NOT DATABASE_URL/DIRECT_URL: a shell that exports the
        # production URL would otherwise "verify" production and the result
        # would be filed as restore-rehearsal evidence.
        default=os.getenv("RESTORE_TARGET_URL", ""),
        help="PostgreSQL connection string of the restored database (defaults to RESTORE_TARGET_URL).",
    )
    parser.add_argument(
        "--confirm-remote",
        action="store_true",
        help="Required for any non-loopback host (a scratch project, or production after an in-place PITR restore). The tool is read-only either way.",
    )
    parser.add_argument(
        "--json",
        action="store_true",
        help="Output report as formatted JSON instead of plaintext.",
    )

    args = parser.parse_args(argv)

    verifier = DatabaseVerifier(
        target_url=args.target_url,
        confirm_remote=args.confirm_remote,
    )

    try:
        report = asyncio.run(verifier.run_checks())
    except SafetyRefusal as e:
        print(f"ERROR: {e}", file=sys.stderr)
        return SafetyRefusal.exit_code
    except Exception as e:
        print(f"FATAL: Database verification failed: {e}", file=sys.stderr)
        return 1

    if args.json:
        report_dict = asdict(report)
        print(json.dumps(report_dict, indent=2))
    else:
        print(format_text_report(report))

    if report.overall_status == "FAIL":
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
