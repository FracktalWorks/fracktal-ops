# Database Restore Rehearsal Evidence & Audit Record

This template must be completed and committed to `docs/operations/rehearsals/` following every quarterly disaster recovery drill or post-incident review, in accordance with `docs/DATABASE-BACKUP-DISASTER-RECOVERY.md`.

---

## 1. Rehearsal Identification & Metadata

| Field | Record |
|---|---|
| **Rehearsal Identifier** | `DR-REHEARSAL-YYYYMMDD-01` |
| **Date & Time (UTC)** | `YYYY-MM-DD HH:MM:SS UTC` |
| **Lead Operator** | `<Name> (<Role>)` |
| **Peer Reviewer / Sign-off** | `<Name> (<Role>)` |
| **Source Environment** | Production Supabase (`project-ref: <redacted-ref>`) |
| **Target Scratch Environment** | Scratch Supabase / Isolated Postgres (`project-ref: <scratch-ref>`) |
| **Recovery Strategy Tested** | [ ] Daily Snapshot Restore &nbsp;&nbsp; [ ] Point-in-Time Recovery (PITR) &nbsp;&nbsp; [ ] Network `pg_dump` / `pg_restore` |

---

## 2. Backup Snapshot Information

| Attribute | Details |
|---|---|
| **Snapshot Generation Time (UTC)** | `YYYY-MM-DD HH:MM:SS UTC` |
| **Backup File / Snapshot Ref** | `<filename.dump or snapshot-id>` |
| **Snapshot Size** | `<e.g. 45.2 MB>` |
| **PostgreSQL Version** | `<e.g. PostgreSQL 17.2>` |
| **Checksum (SHA-256)** | `<sha256 of downloaded dump if applicable>` |

---

## 3. Timeline & Target Metrics

| Milestone | Timestamp (UTC) | Notes |
|---|---|---|
| **Rehearsal Drill Initiated** | `HH:MM:SS` | Drill kick-off |
| **Target Scratch Environment Ready** | `HH:MM:SS` | Empty database provisioned |
| **Restore Initiated** | `HH:MM:SS` | `pg_restore` / dashboard restore trigger |
| **Restore Completed** | `HH:MM:SS` | Database tables populated |
| **Prisma Migrations Advanced** | `HH:MM:SS` | `prisma migrate deploy` executed |
| **Automated Verification Completed** | `HH:MM:SS` | `verify_db_restore.py` completed |
| **Manual Application Verification Completed** | `HH:MM:SS` | API / smoke tests verified |
| **Scratch Teardown Completed** | `HH:MM:SS` | Test project destroyed |

### Calculated Recovery Metrics

- **Measured RTO (Recovery Time Objective):** `XX minutes` *(Target: < 60 minutes)*
- **Measured RPO (Recovery Point Objective):** `XX hours / minutes` *(Age of backup data at drill start; Target: < 24h for daily, < 5m for PITR)*

---

## 4. Safety & Isolation Verification

Confirm that safety guards were active to guarantee zero impact on real users or production systems:

- [ ] **No Production Secret Exposure:** No passwords, pooler keys, or secrets are recorded unredacted in this document.
- [ ] **Outbound Email Disabled:** `SMTP_HOST` was left empty or redirected to a local mock, ensuring zero emails were sent to customers.
- [ ] **Payment Gateway Disabled:** Live Razorpay keys were not configured; sandbox or fake provider was used.
- [ ] **Storage Preserved:** No files in production Supabase Storage / GCS were deleted or overwritten during testing.
- [ ] **Isolated Traffic:** At no point was production Cloud Run traffic routed to the scratch database.

---

## 5. Automated Verification Results (`verify_db_restore.py`)

Attach or paste the command output from `apps/backend/scripts/verify_db_restore.py`:

```
Command executed:
uv run python scripts/verify_db_restore.py --target-url "$TARGET_DIRECT_URL" --confirm-non-production

Output:
[PASS] Connection to PostgreSQL established (PostgreSQL 17.x, latency: XX ms)
[PASS] Prisma migrations verified: 17/17 migrations applied, 0 pending
[PASS] Table structure check: 24/24 core tables present with correct schema
[PASS] Row counts sanity check:
       - users: XX rows (internal/admin accounts present)
       - materials: XX rows
       - processes: XX rows
       - machines: XX rows
       - engine_settings: XX rows
       - orders: XX rows
       - quote_line_items: XX rows
[PASS] Foreign key & referential integrity checks: 0 orphaned items detected
Overall Verification Verdict: PASS
```

---

## 6. Manual Smoke & Application Flow Verification

| Check | Expected Result | Actual Result | Status |
|---|---|---|---|
| **Admin Login** | Staff user authentication succeeds | Staff user token issued | [PASS / FAIL] |
| **Catalog API** | `GET /api/materials/` returns active materials | Returns list of configured materials | [PASS / FAIL] |
| **Pricing Engine** | Sample pricing calculation executes | Pricing matches snapshot | [PASS / FAIL] |
| **Historical Order** | `GET /customers/orders/<id>` loads order | Order items and status intact | [PASS / FAIL] |

---

## 7. Anomalies, Bottlenecks & Action Items

| # | Observation / Anomaly | Severity | Remediation Plan | Assignee |
|---|---|---|---|---|
| 1 | *e.g. Migration deploy took longer than expected due to connection pooling* | Low | *Use DIRECT_URL (port 5432) rather than pooler* | Backend Lead |

---

## 8. Final Verdict & Sign-off

- [ ] **PASS:** Restoration met both RPO and RTO criteria with 100% data and referential integrity.
- [ ] **CONDITIONAL PASS:** Restoration succeeded but identified non-critical bottlenecks.
- [ ] **FAIL:** Restoration failed to restore data or exceeded recovery thresholds.

**Lead Operator Signature:** ___________________________ &nbsp;&nbsp;&nbsp;&nbsp; **Date:** _______________  
**Reviewer Signature:** ___________________________ &nbsp;&nbsp;&nbsp;&nbsp; **Date:** _______________

---

## 9. Redacted Evidence Links & Artifacts

- **Redacted Dashboard Screenshot:** `docs/operations/evidence/rehearsal-YYYYMMDD-dashboard.png` *(project reference and connection strings redacted)*
- **Verification Tool Output (JSON):** `docs/operations/evidence/rehearsal-YYYYMMDD-verify.json` *(redacted CLI report)*
- **Smoke Test Log Summary:** `docs/operations/evidence/rehearsal-YYYYMMDD-smoke.log`
