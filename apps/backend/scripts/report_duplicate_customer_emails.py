"""
report_duplicate_customer_emails.py — Read-only inspection tool for duplicate customer emails.

Issue #448: Case-insensitive customer email uniqueness.
Before applying the migration creating UNIQUE INDEX ON customers (LOWER(email)),
this script reports any duplicate normalized customer email records in the database.

Safety:
- READ-ONLY. Uses SELECT queries only. Does not alter, merge, or delete records.
- Refuses to run against non-localhost databases unless explicitly passed --confirm-remote.
- Database credentials in connection URLs are redacted from logs and console output.
- Supports tabular output and machine-readable --json.

Usage:
    uv run python scripts/report_duplicate_customer_emails.py
    uv run python scripts/report_duplicate_customer_emails.py --json
    uv run python scripts/report_duplicate_customer_emails.py --confirm-remote
"""

import argparse
import json
import os
import re
import sys
from typing import Any, Dict, List
from urllib.parse import urlparse

from prisma import Prisma


def redact_db_url(url: str) -> str:
    """Mask database passwords in connection URLs."""
    return re.sub(r"://([^:]+):([^@]+)@", r"://\1:***@", url)


def is_local_database(url: str) -> bool:
    """Check if database host is local (localhost, 127.0.0.1, ::1)."""
    try:
        parsed = urlparse(url)
        host = (parsed.hostname or "").lower()
        return host in ("localhost", "127.0.0.1", "::1", "")
    except Exception:
        return False


async def run_audit(confirm_remote: bool = False, json_output: bool = False) -> int:
    db_url = os.environ.get("DATABASE_URL", "")
    if not db_url:
        print("ERROR: DATABASE_URL environment variable is not set.", file=sys.stderr)
        return 1

    redacted = redact_db_url(db_url)
    is_local = is_local_database(db_url)

    if not is_local and not confirm_remote:
        print("=" * 70, file=sys.stderr)
        print("WARNING: NON-LOCAL DATABASE DETECTED!", file=sys.stderr)
        print(f"Target URL: {redacted}", file=sys.stderr)
        print("To run this read-only audit against a remote/shared database,", file=sys.stderr)
        print("you must explicitly provide the --confirm-remote flag.", file=sys.stderr)
        print("=" * 70, file=sys.stderr)
        return 2

    client = Prisma()
    await client.connect()

    try:
        # Query duplicate normalized customer emails using raw SQL
        query = """
            SELECT lower(trim(email)) AS normalized_email,
                   array_agg(email ORDER BY email) AS variants,
                   count(*) AS customer_count,
                   array_agg(id::text ORDER BY "createdAt" ASC) AS customer_ids
            FROM "customers"
            GROUP BY lower(trim(email))
            HAVING count(*) > 1
            ORDER BY customer_count DESC;
        """
        rows: List[Dict[str, Any]] = await client.query_raw(query)

        duplicates = []
        for r in rows:
            duplicates.append({
                "normalized_email": r.get("normalized_email"),
                "customer_count": int(r.get("customer_count", 0)),
                "variants": r.get("variants") or [],
                "customer_ids": r.get("customer_ids") or [],
            })

        if json_output:
            print(json.dumps({
                "target_database": redacted,
                "duplicate_groups_count": len(duplicates),
                "duplicate_groups": duplicates,
            }, indent=2))
            return 0

        print("\n" + "=" * 70)
        print("Fracktal OPS — Case-Insensitive Customer Email Duplicate Audit")
        print("=" * 70)
        print(f"Target Database: {redacted}")
        print(f"Total Duplicate Groups: {len(duplicates)}")
        print("-" * 70)

        if not duplicates:
            print("SUCCESS: No case-insensitive duplicate customer emails found.")
            print("The database is clean and ready for UNIQUE INDEX ON customers (LOWER(email)).")
            print("=" * 70 + "\n")
            return 0

        print(f"{'Normalized Email':<35} {'Count':<6} {'Variants'}")
        print("-" * 70)
        for d in duplicates:
            norm = d["normalized_email"]
            count = d["customer_count"]
            vars_str = ", ".join(d["variants"])
            print(f"{norm:<35} {count:<6} {vars_str}")
            print(f"  IDs: {', '.join(d['customer_ids'])}")

        print("\n" + "=" * 70)
        print("ACTION REQUIRED BY HUMAN OWNER / DBA:")
        print("1. Review each duplicate group above.")
        print("2. Determine which Customer record is canonical and migrate linked orders if necessary.")
        print("3. DO NOT automatically merge records. Merging requires explicit business approval.")
        print("4. Re-run this script until 0 duplicates remain before applying migration.")
        print("=" * 70 + "\n")
        return 1

    finally:
        await client.disconnect()


def main():
    parser = argparse.ArgumentParser(description="Inspect duplicate customer emails case-insensitively.")
    parser.add_argument("--confirm-remote", action="store_true", help="Allow running read-only inspection against remote DB.")
    parser.add_argument("--json", action="store_true", help="Output results in JSON format.")
    args = parser.parse_args()

    import asyncio
    exit_code = asyncio.run(run_audit(confirm_remote=args.confirm_remote, json_output=args.json))
    sys.exit(exit_code)


if __name__ == "__main__":
    main()
