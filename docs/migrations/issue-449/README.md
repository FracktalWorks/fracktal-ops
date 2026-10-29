# Database Audit Remediation (Issue #449) — Migration Runbook

This directory contains the production-safe SQL migrations, diagnostics, backfills, and rollback procedures for GitHub Issue #449:  
**"[High] Database audit 2026-10-26: findings ranked, with production sizing queries"**

---

## Safety & Governance Protocol

1. **Owner Gates:**
   - In accordance with repository rules and `.claude/plan-guard.config.json`, migrations are **never executed directly against production by an AI agent**.
   - Track A owns `apps/backend/prisma/schema.prisma`.
   - Human DBA / owner reviews diagnostics, confirms Point-In-Time-Recovery (PITR) backup, and executes migrations via `prisma migrate` or psql.

2. **Execution Sequence:**
   1. `01_diagnostics.sql` — Read-only verification of data integrity, duplicate detection, and orphan counts.
   2. `02_h2_m5_payments.sql` — Add `paidAt` to `orders`, backfill from existing succeeded payments, add unique constraint on `payments(gateway, intentId)`.
   3. `03_m1_global_uniqueness.sql` — Partial unique indexes for global configuration rows with NULL values (`process_parameters`, `dfm_rules`).
   4. `04_m2_canonical_paise.sql` — Backfill missing paise fields and check for float/paise rounding drift.
   5. `05_m4_foreign_keys.sql` — Resolve orphans and attach foreign key constraints with `ON DELETE SET NULL`.
   6. `06_l1_l2_enums_indexes.sql` — Add performance indexes, drop redundant index, and transition stable enums.
   7. `07_l4_timestamptz.sql` — Conversion of UTC naive timestamps to `timestamptz(3)`.

3. **Rollback Plan:**
   - In the event of an unexpected error, execute `08_rollback.sql` in reverse order.

---

## Sizing & Diagnostic Prerequisites

Before running any migration, run `01_diagnostics.sql` against the target database and ensure:
- M5: 0 duplicate payment references across orders (`HAVING count(DISTINCT "orderId") > 1`).
- M1: 0 duplicate global parameters/rules before index creation.
- M4: 0 unresolved orphaned foreign keys.
- M2: 0 unresolved float vs paise mismatches.

