#!/usr/bin/env python
"""
audit_nullability.py -- Non-destructive, read-only nullability audit tool
for Fracktal OPS PostgreSQL database.

Implements Phase 7 of Issue #320:
Audits every scalar field across all domain tables, reporting total rows,
null counts, null percentages, representative record IDs, and lifecycle
distributions for in-progress vs invalid nulls.

Usage:
    # Audit local database:
    uv run python scripts/audit_nullability.py

    # Audit remote/staging database with explicit confirmation:
    uv run python scripts/audit_nullability.py --target-url "$DATABASE_URL" --confirm-remote

    # Output machine-readable JSON:
    uv run python scripts/audit_nullability.py --json
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import sys
import time
from dataclasses import asdict, dataclass, field
from typing import Any, Dict, List, Optional
from urllib.parse import parse_qsl, urlparse, urlunparse

try:
    import asyncpg
except ImportError:
    asyncpg = None

LOOPBACK_HOSTS = {"localhost", "127.0.0.1", "::1", "0.0.0.0"}

# Mapping of table -> column -> {category, nullable_expected, status_column}
COLUMN_METADATA: Dict[str, Dict[str, Dict[str, Any]]] = {
    "materials": {
        "id": {"cat": "A", "status_col": None},
        "name": {"cat": "A", "status_col": None},
        "description": {"cat": "C", "status_col": None},
        "pricePerGram": {"cat": "A", "status_col": None},
        "density": {"cat": "C", "status_col": None},
        "marginPercent": {"cat": "C", "status_col": None},
        "pricePerArea": {"cat": "C", "status_col": None},
        "startupCostBase": {"cat": "C", "status_col": None},
        "machineCostPerHour": {"cat": "C", "status_col": None},
        "family": {"cat": "A", "status_col": None},
        "slicerMaterialKey": {"cat": "C", "status_col": None},
        "printTemperatureC": {"cat": "C", "status_col": None},
    },
    "processes": {
        "id": {"cat": "A", "status_col": None},
        "name": {"cat": "A", "status_col": None},
        "description": {"cat": "C", "status_col": None},
        "family": {"cat": "A", "status_col": None},
        "multiplier": {"cat": "A", "status_col": None},
    },
    "machines": {
        "id": {"cat": "A", "status_col": None},
        "name": {"cat": "A", "status_col": None},
        "model": {"cat": "A", "status_col": None},
        "buildVolumeX": {"cat": "A", "status_col": None},
        "buildVolumeY": {"cat": "A", "status_col": None},
        "buildVolumeZ": {"cat": "A", "status_col": None},
        "nozzleSizeMm": {"cat": "A", "status_col": None},
        "costPerHour": {"cat": "A", "status_col": None},
        "family": {"cat": "A", "status_col": None},
        "processId": {"cat": "A", "status_col": None},
        "slicerPrinterId": {"cat": "C", "status_col": None},
        "qualityDirName": {"cat": "C", "status_col": None},
        "maxNozzleTempC": {"cat": "C", "status_col": None},
    },
    "customers": {
        "id": {"cat": "A", "status_col": None},
        "name": {"cat": "A", "status_col": None},
        "email": {"cat": "A", "status_col": None},
        "phone": {"cat": "B", "status_col": None},
        "company": {"cat": "C", "status_col": None},
        "address": {"cat": "B", "status_col": None},
        "city": {"cat": "B", "status_col": None},
        "state": {"cat": "B", "status_col": None},
        "pincode": {"cat": "B", "status_col": None},
    },
    "users": {
        "id": {"cat": "A", "status_col": None},
        "name": {"cat": "A", "status_col": None},
        "email": {"cat": "A", "status_col": None},
        "passwordHash": {"cat": "B", "status_col": None},
        "phone": {"cat": "C", "status_col": None},
        "company": {"cat": "C", "status_col": None},
        "role": {"cat": "A", "status_col": None},
    },
    "uploaded_files": {
        "id": {"cat": "A", "status_col": "analysisStatus"},
        "originalName": {"cat": "A", "status_col": "analysisStatus"},
        "fileUrl": {"cat": "A", "status_col": "analysisStatus"},
        "fileSizeBytes": {"cat": "A", "status_col": "analysisStatus"},
        "fileType": {"cat": "A", "status_col": "analysisStatus"},
        "geometryHash": {"cat": "A", "status_col": "analysisStatus"},
        "volumeMm3": {"cat": "B", "status_col": "analysisStatus"},
        "surfaceAreaMm2": {"cat": "B", "status_col": "analysisStatus"},
        "boundingBoxX": {"cat": "B", "status_col": "analysisStatus"},
        "boundingBoxY": {"cat": "B", "status_col": "analysisStatus"},
        "boundingBoxZ": {"cat": "B", "status_col": "analysisStatus"},
        "triangleCount": {"cat": "B", "status_col": "analysisStatus"},
        "isManifold": {"cat": "B", "status_col": "analysisStatus"},
        "analysisStatus": {"cat": "A", "status_col": "analysisStatus"},
    },
    "orders": {
        "id": {"cat": "A", "status_col": "status"},
        "orderNumber": {"cat": "A", "status_col": "status"},
        "customerId": {"cat": "B", "status_col": "status"},
        "userId": {"cat": "C", "status_col": "status"},
        "status": {"cat": "A", "status_col": "status"},
        "deliveryMethod": {"cat": "A", "status_col": "status"},
        "deliveryCost": {"cat": "A", "status_col": "status"},
        "deliveryCostPaise": {"cat": "D", "status_col": "status"},
        "estimatedDays": {"cat": "A", "status_col": "status"},
        "paymentMethod": {"cat": "A", "status_col": "status"},
        "subtotal": {"cat": "A", "status_col": "status"},
        "subtotalPaise": {"cat": "D", "status_col": "status"},
        "taxAmount": {"cat": "A", "status_col": "status"},
        "taxAmountPaise": {"cat": "D", "status_col": "status"},
        "totalAmount": {"cat": "A", "status_col": "status"},
        "totalAmountPaise": {"cat": "D", "status_col": "status"},
        "trackingNumber": {"cat": "B", "status_col": "status"},
        "sentToProductionAt": {"cat": "B", "status_col": "status"},
        "deliveredAt": {"cat": "B", "status_col": "status"},
    },
    "order_items": {
        "id": {"cat": "A", "status_col": None},
        "orderId": {"cat": "A", "status_col": None},
        "quantity": {"cat": "A", "status_col": None},
        "unitPrice": {"cat": "A", "status_col": None},
        "unitPricePaise": {"cat": "D", "status_col": None},
        "totalPrice": {"cat": "A", "status_col": None},
        "totalPricePaise": {"cat": "D", "status_col": None},
        "fileName": {"cat": "E", "status_col": None},
        "materialName": {"cat": "B", "status_col": None},
        "color": {"cat": "B", "status_col": None},
        "processName": {"cat": "B", "status_col": None},
        "uploadedFileId": {"cat": "B", "status_col": None},
        "actualMachineTimeSeconds": {"cat": "B", "status_col": None},
        "actualMaterialGrams": {"cat": "B", "status_col": None},
    },
    "quote_line_items": {
        "id": {"cat": "A", "status_col": "status"},
        "customerId": {"cat": "B", "status_col": "status"},
        "orderId": {"cat": "B", "status_col": "status"},
        "materialId": {"cat": "B", "status_col": "status"},
        "processId": {"cat": "B", "status_col": "status"},
        "color": {"cat": "B", "status_col": "status"},
        "quantity": {"cat": "A", "status_col": "status"},
        "calculatedPrice": {"cat": "A", "status_col": "status"},
        "calculatedPricePaise": {"cat": "D", "status_col": "status"},
        "status": {"cat": "A", "status_col": "status"},
        "sentAt": {"cat": "B", "status_col": "status"},
        "sentById": {"cat": "B", "status_col": "status"},
        "uploadedFileId": {"cat": "B", "status_col": "status"},
        "engineSnapshotJson": {"cat": "B", "status_col": "status"},
        "dfmVerdict": {"cat": "B", "status_col": "status"},
        "dfmScore": {"cat": "B", "status_col": "status"},
    },
    "projects": {
        "id": {"cat": "A", "status_col": "status"},
        "userId": {"cat": "C", "status_col": "status"},
        "name": {"cat": "A", "status_col": "status"},
        "status": {"cat": "A", "status_col": "status"},
        "totalPrice": {"cat": "B", "status_col": "status"},
        "customerEmail": {"cat": "B", "status_col": "status"},
    },
    "project_items": {
        "id": {"cat": "A", "status_col": None},
        "projectId": {"cat": "A", "status_col": None},
        "fileName": {"cat": "A", "status_col": None},
        "fileUrl": {"cat": "B", "status_col": None},
        "quantity": {"cat": "A", "status_col": None},
        "unitPrice": {"cat": "B", "status_col": None},
        "totalPrice": {"cat": "B", "status_col": None},
        "fileId": {"cat": "B", "status_col": None},
        "helpRequested": {"cat": "A", "status_col": None},
    },
    "payments": {
        "id": {"cat": "A", "status_col": "status"},
        "orderId": {"cat": "A", "status_col": "status"},
        "gateway": {"cat": "A", "status_col": "status"},
        "intentId": {"cat": "A", "status_col": "status"},
        "eventId": {"cat": "C", "status_col": "status"},
        "amount": {"cat": "A", "status_col": "status"},
        "status": {"cat": "A", "status_col": "status"},
    },
}


def redact_url(url: str) -> str:
    parsed = urlparse(url)
    netloc = parsed.hostname or ""
    if parsed.port:
        netloc = f"{netloc}:{parsed.port}"
    if parsed.username:
        netloc = f"{parsed.username}:***@{netloc}"
    return urlunparse(parsed._replace(netloc=netloc))


def sanitize_conn_url(raw_url: str) -> str:
    parsed = urlparse(raw_url.strip())
    query = [(k, v) for k, v in parse_qsl(parsed.query, keep_blank_values=True)
             if k.lower() not in ("pgbouncer", "connection_limit")]
    scheme = "postgresql" if parsed.scheme in ("postgres", "postgresql") else parsed.scheme
    return urlunparse(parsed._replace(scheme=scheme, query="&".join(f"{k}={v}" for k, v in query)))


async def audit_table(conn: asyncpg.Connection, table_name: str, cols: Dict[str, Dict[str, Any]]) -> Dict[str, Any]:
    # Check if table exists
    exists = await conn.fetchval(
        "SELECT EXISTS (SELECT 1 FROM information_schema.tables WHERE table_name = $1)",
        table_name
    )
    if not exists:
        return {"error": f"Table '{table_name}' does not exist"}

    total_rows = await conn.fetchval(f'SELECT COUNT(*) FROM "{table_name}"')
    col_results: Dict[str, Any] = {}

    for col, meta in cols.items():
        cat = meta["cat"]
        status_col = meta["status_col"]

        # Null count query
        null_count = await conn.fetchval(f'SELECT COUNT(*) FROM "{table_name}" WHERE "{col}" IS NULL')
        null_pct = round((null_count / total_rows * 100.0), 2) if total_rows > 0 else 0.0

        sample_ids = []
        if null_count > 0:
            sample_rows = await conn.fetch(f'SELECT id::text FROM "{table_name}" WHERE "{col}" IS NULL LIMIT 5')
            sample_ids = [r["id"] for r in sample_rows]

        status_breakdown = {}
        if null_count > 0 and status_col:
            status_counts = await conn.fetch(
                f'SELECT "{status_col}"::text AS st, COUNT(*) AS c FROM "{table_name}" WHERE "{col}" IS NULL GROUP BY "{status_col}"'
            )
            status_breakdown = {r["st"]: r["c"] for r in status_counts}

        is_violation = False
        if cat == "A" and null_count > 0:
            is_violation = True
        elif cat == "E" and null_count > 0:
            is_violation = True

        col_results[col] = {
            "category": cat,
            "null_count": null_count,
            "null_pct": null_pct,
            "sample_ids": sample_ids,
            "status_breakdown": status_breakdown,
            "is_violation": is_violation,
        }

    return {
        "total_rows": total_rows,
        "columns": col_results
    }


async def run_audit(target_url: str, output_json: bool) -> None:
    sanitized = sanitize_conn_url(target_url)
    conn = await asyncpg.connect(sanitized)
    report: Dict[str, Any] = {
        "timestamp": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "target": redact_url(target_url),
        "tables": {},
        "summary": {
            "total_tables_audited": len(COLUMN_METADATA),
            "violations_found": 0,
            "transitional_nulls": 0,
        }
    }

    try:
        violations = 0
        transitional = 0
        for table, cols in COLUMN_METADATA.items():
            res = await audit_table(conn, table, cols)
            report["tables"][table] = res
            if "columns" in res:
                for c_name, c_data in res["columns"].items():
                    if c_data.get("is_violation"):
                        violations += 1
                    if c_data.get("category") == "D" and c_data.get("null_count", 0) > 0:
                        transitional += 1

        report["summary"]["violations_found"] = violations
        report["summary"]["transitional_nulls"] = transitional

    finally:
        await conn.close()

    if output_json:
        print(json.dumps(report, indent=2))
    else:
        print("=" * 80)
        print(f" FRACKTAL OPS -- NULLABILITY AUDIT REPORT ({report['timestamp']})")
        print(f" Target: {report['target']}")
        print("=" * 80)
        for tbl, data in report["tables"].items():
            if "error" in data:
                print(f"\n[TABLE] {tbl}: {data['error']}")
                continue
            print(f"\n[TABLE] {tbl} (Total rows: {data['total_rows']})")
            print(f"  {'Column':<25} {'Cat':<5} {'Nulls':<10} {'Null %':<8} {'Status Breakdown / Notes'}")
            print(f"  {'-'*25} {'-'*5} {'-'*10} {'-'*8} {'-'*30}")
            for col, c_data in data["columns"].items():
                cat = c_data["category"]
                nc = c_data["null_count"]
                pct = f"{c_data['null_pct']}%"
                notes = ""
                if c_data["is_violation"]:
                    notes = f"VIOLATION! Sample IDs: {', '.join(c_data['sample_ids'][:2])}"
                elif c_data["status_breakdown"]:
                    notes = f"By status: {c_data['status_breakdown']}"
                elif cat == "C":
                    notes = "Expected semantic null"
                elif cat == "D" and nc > 0:
                    notes = "Transitional paise field"
                print(f"  {col:<25} {cat:<5} {nc:<10} {pct:<8} {notes}")
        print("\n" + "=" * 80)
        print(f" SUMMARY: Violations = {report['summary']['violations_found']}, Transitional Nulls = {report['summary']['transitional_nulls']}")
        print("=" * 80)


def main():
    parser = argparse.ArgumentParser(description="Audit database nullability against policy contract")
    parser.add_argument("--target-url", default=os.getenv("DIRECT_URL") or os.getenv("DATABASE_URL"),
                        help="Postgres URL to audit (defaults to DIRECT_URL or DATABASE_URL)")
    parser.add_argument("--confirm-remote", action="store_true",
                        help="Explicit confirmation required to audit a non-loopback host")
    parser.add_argument("--json", action="store_true", help="Output machine-readable JSON")
    args = parser.parse_args()

    if not args.target_url:
        print("Error: No database URL provided. Set DATABASE_URL or pass --target-url.")
        sys.exit(1)

    parsed = urlparse(args.target_url)
    host = (parsed.hostname or "").lower()
    if host not in LOOPBACK_HOSTS and not args.confirm_remote:
        print(f"Refusing to audit remote host '{host}' without explicit --confirm-remote flag.")
        print(f"Target: {redact_url(args.target_url)}")
        sys.exit(1)

    if asyncpg is None:
        print("Error: asyncpg is required. Install with `uv add asyncpg`.")
        sys.exit(1)

    asyncio.run(run_audit(args.target_url, args.json))


if __name__ == "__main__":
    main()
