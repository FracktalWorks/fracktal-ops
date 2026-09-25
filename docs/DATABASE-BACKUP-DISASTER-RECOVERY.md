# Database Backup & Disaster Recovery Runbook — Supabase Postgres

**Document Version:** 1.1.0  
**Effective Date:** 2026-09-23  
**Status:** Operational Runbook (Cloud backup tier confirmation & live rehearsal pending operator execution)  
**Owners:** DevOps / Backend Engineering Lead  
**Applicable Services:** `apps/backend` (the only service with a database connection; slicer-service and dfm are stateless, and the frontend reaches data only through the backend)  
**Target Database:** Primary PostgreSQL database hosted on Supabase (accessed by Cloud Run backend via pooled and direct connections)

> **Platform note (2026-09-25):** production still runs on Supabase, but a Cloud SQL instance has been provisioned and a cutover is pending. When that cutover happens, the Supabase-specific steps here (dashboard PITR, pooler URLs, project-scoped restores) must be rewritten for Cloud SQL before this runbook is relied on. The verification script is database-agnostic and still applies.

---

## 1. Overview and Objectives

This runbook defines the backup architecture, disaster recovery procedures, and restore rehearsal protocols for the Supabase PostgreSQL database backing Fracktal Ops.

The backend is the only service that reads or writes this database; it holds:
- User identities, roles, and bcrypt password hashes (`users`)
- Customer profiles, billing addresses, and GST records (`customers`)
- Quotes, pricing breakdowns, accepted parameters, and project workspaces (`quote_line_items`, `projects`, `project_items`)
- Orders, order line items, and payment intent states (`orders`, `order_items`, `payments`)
- File metadata, file hashes, and storage keys (`uploaded_files`)
- Slicer telemetry, cached toolpaths, and DFM rule evaluations (`slice_cache`, `dfm_shadow_results`)
- The manufacturing catalog: materials, processes, machines, parameters, and pricing engine policy settings (`materials`, `processes`, `machines`, `machine_materials`, `infill_options`, `precision_options`, `parameter_sets`, `process_parameters`, `engine_settings`, `app_settings`, `dfm_rules`, `post_processing_charges`, `engine_config_audits`)

An unrecoverable failure or data corruption event in this database without a verified restore capability would result in catastrophic data loss and extended downtime.

### 1.1 Production Database Identification Method
Production credentials and database URLs are never committed to Git. The production Supabase instance is identified as follows:
- **Hosting Region:** AWS Mumbai / `ap-south-1`.
- **Runtime Environment:** Injected as environment variables into the GCP Cloud Run service `backend` in GCP project `calm-segment-184114` (region `asia-south1`):
  - `DATABASE_URL`: Transaction pooler connection string (`aws-0-ap-south-1.pooler.supabase.com:6543`, using session or transaction pooling).
  - `DIRECT_URL`: Direct PostgreSQL connection (`db.<project-ref>.supabase.co:5432`). Required for schema migrations and administrative tools.
- **CI/CD Deployment Secrets:** Injected into GitHub Actions (`.github/workflows/release.yml`) via repository secrets `PROD_DATABASE_URL` and `PROD_DIRECT_URL`.
- **Project Reference:** Extracted from the hostname of `DIRECT_URL` (`db.<project-ref>.supabase.co`).

### 1.2 Recovery Objectives

| Metric | Target | Rationale |
|---|---|---|
| **Recovery Point Objective (RPO)** | **< 24 hours** (Daily Backups)<br>**< 5 minutes** (with Supabase PITR) | Maximum acceptable transactional data loss. Daily snapshots limit exposure to 24h; Point-In-Time Recovery (WAL-G continuous archiving) reduces exposure to minutes. |
| **Recovery Time Objective (RTO)** | **< 60 minutes** | Target duration from disaster declaration to restored service serving healthy traffic. |

---

## 2. Supabase Backup Architecture & Tier Assessment

### 2.1 Supabase Backup Capabilities by Tier

Supabase provides different backup mechanisms depending on the project tier:

| Feature | Free Tier | Pro Tier ($25/mo) | Pro + PITR Add-on (+$100/mo) | Team / Enterprise |
|---|---|---|---|---|
| **Daily Automated Backups** | None (pauses after 7 days inactivity) | Yes (daily snapshot) | Yes (daily snapshot) | Yes (daily snapshot) |
| **Snapshot Retention** | 0 days | **7 days** | 7 days | 14 to 30 days |
| **Point-In-Time Recovery (PITR)** | Not available | Not included by default | **Continuous WAL-G archiving** (seconds-level granularity) | Included or customizable |
| **Backup Download (`pg_dump`)** | Manual via CLI | Dashboard download / CLI | Dashboard download / CLI | Dashboard download / CLI |
| **Automated Restores** | N/A | In-dashboard restore | In-dashboard restore to arbitrary minute | In-dashboard restore to arbitrary minute |

### 2.2 Backup Configuration & Verification Record

The actual configuration must be confirmed directly from the Supabase Project Dashboard by an operator with Cloud administrative permissions:

| Attribute | Documented Specification | Actual Dashboard Value | Status |
|---|---|---|---|
| **Supabase Project Ref** | Production Cloud Run backend instance | *To be filled by operator* | `Pending Operator Confirmation` |
| **Environment** | Production (`asia-south1` backend) | *Production* | `Confirmed in Cloud Run` |
| **Database Backup Type** | Automated snapshot / WAL-G PITR | *To be filled by operator* | `Pending Operator Confirmation` |
| **Backup Frequency** | Daily automated snapshot (00:00–06:00 UTC) | *To be filled by operator* | `Pending Operator Confirmation` |
| **Retention Duration** | 7 days (standard Pro) / 14–30 days (Team) | *To be filled by operator* | `Pending Operator Confirmation` |
| **PITR Availability** | Continuous WAL-G log shipping | *To be filled by operator* | `Pending Operator Confirmation` |
| **Storage Encryption** | Encrypted at rest (AES-256 via S3/GCS backend) | Enabled by Supabase infrastructure | `Confirmed by Provider Architecture` |
| **Backup Isolation** | Stored in isolated Supabase cloud storage | Independent of primary database disk | `Confirmed by Provider Architecture` |
| **Protection Scope** | PostgreSQL database tables only | Postgres only (Storage/secrets excluded) | `Confirmed by Application Design` |
| **Responsible Role** | DevOps / Backend Engineering Lead | DevOps Lead | `Confirmed in Repo Ownership` |
| **Last Verification Date** | N/A | *Pending first rehearsal* | `Pending Live Rehearsal` |
| **Next Verification Due** | 90 days following first rehearsal | *TBD upon first rehearsal* | `Scheduled Quarterly` |

> [!IMPORTANT]
> **Status: Requires manual confirmation in the Supabase dashboard**  
> **Owner:** Lead Engineer / Cloud Account Administrator  
> **Evidence Required:** Redacted screenshot or export of Supabase Project Dashboard (`Project Settings > Database > Backups`) placed in `docs/operations/evidence/`.

Because production credentials and external Cloud dashboards are not stored within the Git repository, the operator must complete and sign off the following verification checklist:

- [ ] **Project Reference Confirmed:** Record the Supabase project reference (e.g., `abcdefghijklmnop`).
- [ ] **Subscription Tier Verified:** Confirm that the project is on at least the **Pro Tier** (automated daily backups active).
- [ ] **Backup Schedule Verified:** Record the exact daily backup window (typically between `00:00` and `06:00 UTC`).
- [ ] **Retention Window Confirmed:** Confirm active retention duration (7 days standard on Pro).
- [ ] **PITR Status Checked:** Record whether Point-In-Time Recovery (WAL-G) is enabled.
- [ ] **Backup Download Capability:** Verify that the project administrator can download database backup snapshots or run `pg_dump` via direct connection (`port 5432`).
- [ ] **Storage Encryption:** Supabase stores database snapshots encrypted at rest in Amazon S3/Google Cloud Storage using AES-256.

---

## 3. Data Protection Scope & External Boundaries

### 3.1 What is Protected by Postgres Backups

The following 24 application models defined in `apps/backend/prisma/schema.prisma` are fully contained within the PostgreSQL database and restored during a database recovery:

1. **Authentication & Identity:** `User` (includes bcrypt password hashes, internal/admin/customer roles), `Customer`
2. **Transactional State:** `Order`, `OrderItem`, `Payment`, `QuoteLineItem`, `Project`, `ProjectItem`
3. **Analysis & File Records:** `UploadedFile` (metadata, size, hash, storage key), `DfmShadowResult`, `SliceCache`
4. **Catalog & Settings:** `Material`, `Process`, `Machine`, `MachineMaterial`, `InfillOption`, `PrecisionOption`, `ParameterSet`, `ProcessParameter`, `EngineSetting`, `DfmRule`, `PostProcessingCharge`, `AppSetting`, `EngineConfigAudit`
5. **Schema Tracking:** `_prisma_migrations`

### 3.2 What is NOT Protected by Postgres Backups

The following external dependencies are outside the PostgreSQL database and require separate operational procedures:

1. **Physical CAD/Mesh Files:**
   - Files uploaded to Supabase Storage (`models` bucket) or Google Cloud Storage (`GCS_BUCKET`).
   - *Impact during restore:* A Postgres restore restores records in `uploaded_files`. Any physical file uploaded *after* the backup snapshot will be missing from the restored DB, and any file deleted from storage will result in a 404 on download.
   - *Mitigation:* In GCS, object lifecycle rules and bucket versioning protect files. In Supabase Storage, do not delete historical objects until superseded.
2. **Third-Party Payment Gateway State:**
   - In-flight Razorpay payments created after the backup timestamp.
   - *Mitigation:* After database restore, query the Razorpay dashboard for payments captured between the backup timestamp and recovery time to reconcile any missing `Payment` or `Order` records.
3. **Runtime Secrets and Config:**
   - Environment variables (`DATABASE_URL`, `JWT_SECRET_KEY`, etc.) stored in GCP Cloud Run / GitHub Secrets.

---

## 4. Disaster Recovery Procedures

### 4.1 Incident Declaration & Communication

**Trigger Conditions:**
- Complete loss or corruption of production database instance.
- Accidental destructive query or drop table / drop database execution.
- Malicious tampering or ransomware infection.
- Unrecoverable failed schema migration that destroyed production data.

**Required Access and Permissions:**
- Supabase Project Admin access (to initiate restores, download backups, or provision projects).
- GCP Cloud Run Admin (to update environment variables on `backend` service).
- GitHub Repository Admin / Secrets access (to update `PROD_DATABASE_URL` and `PROD_DIRECT_URL`).

**Escalation Path:**
1. **Incident Commander:** Backend Lead / DevOps Lead.
2. **Notify Team:** Inform engineering and operations on Slack/Teams (`#incidents-ops`).
3. **Notify Customers:** If downtime will exceed 15 minutes, post maintenance banner on frontend.

---

### 4.2 Scenario A: In-Place Point-in-Time Recovery (PITR)

*Applicable when PITR is enabled on the Supabase project and corruption occurred at a known timestamp.*

1. **Determine Target Recovery Time:**
   - Identify the exact UTC timestamp $T_{\text{target}}$ immediately prior to the failure or corruption event.
2. **Initiate Restore in Supabase Dashboard:**
   - Log in to the [Supabase Dashboard](https://app.supabase.com).
   - Navigate to **Project Settings** > **Database** > **Backups** > **Point in Time Recovery**.
   - Select the target timestamp $T_{\text{target}}$.
   - Click **Restore to point in time**.
3. **Monitor Restoration:**
   - Supabase will spin up a replica, replay WAL logs to $T_{\text{target}}$, and swap the instance.
   - Expect 10–30 minutes depending on database size and WAL volume.
4. **Verify Application Connectivity:**
   - Once the dashboard marks the restore as `Complete`, run the safe verification tool:
     ```bash
     cd apps/backend
     uv run python scripts/verify_db_restore.py --target-url "$PROD_DIRECT_URL" --confirm-remote
     ```
   - Run the health smoke test:
     ```bash
     uv run python ../../scripts/smoke.py
     ```

---

### 4.3 Scenario B: Restoration to a Fresh Scratch/Failover Supabase Project

*Applicable if the existing Supabase project is corrupted, inaccessible, or during quarterly restore rehearsals.*

#### Step 1: Provision Target Scratch Project
1. Log in to Supabase and create a new project (e.g. `fracktal-ops-restore-test` or `fracktal-ops-prod-failover`).
2. Select the matching region: `ap-south-1` (Mumbai / India).
3. Record the generated project connection strings:
   - Transaction Pooler (Port 6543): `TARGET_DATABASE_URL`
   - Direct Connection (Port 5432): `TARGET_DIRECT_URL`

#### Step 2: Restore Data from Backup

**Option 1: Using Supabase Daily Backup Download (`pg_dump` format)**
1. In the source project, navigate to **Project Settings** > **Database** > **Backups** > **Scheduled Backups**.
2. Download the desired daily backup `.dump` or `.sql` file.
3. Restore into the target project using `pg_restore` (direct port 5432):
   ```bash
   # For custom/tar-format dump:
   pg_restore -v --clean --if-exists --no-owner --no-privileges \
     -d "$TARGET_DIRECT_URL" latest_backup.dump

   # For plain SQL dump:
   psql -d "$TARGET_DIRECT_URL" -f latest_backup.sql
   ```

**Option 2: Direct Network-to-Network `pg_dump` Pipe (if source is online)**
```bash
pg_dump "$SOURCE_DIRECT_URL" \
  --format=custom \
  --no-owner \
  --no-privileges \
  --exclude-schema='auth,storage,realtime,graphql,graphql_public,pgsodium,vault,pg_toast' \
  | pg_restore -d "$TARGET_DIRECT_URL" --no-owner --no-privileges
```

#### Step 3: Advance Schema with Prisma Migrations
If the restored backup is older than the latest codebase commit, apply any pending committed migrations:
```bash
cd apps/backend
DATABASE_URL="$TARGET_DIRECT_URL" DIRECT_URL="$TARGET_DIRECT_URL" uv run prisma migrate deploy
```

#### Step 4: Run Safe Database Integrity Verification
Execute the automated restore validation script:
```bash
cd apps/backend
uv run python scripts/verify_db_restore.py \
  --target-url "$TARGET_DIRECT_URL" \
  --confirm-remote \
  --json > restore_verification_report.json
```

The script verifies:
- Connection latency and PostgreSQL server version
- All 17 committed Prisma migrations are marked applied in `_prisma_migrations`
- All 24 core domain tables exist in the `public` schema
- Core manufacturing catalog row counts (e.g. materials, processes, engine settings) are non-zero
- Foreign key referential integrity checks (zero orphaned order items, payments, quote lines, or project items)

#### Step 5: Traffic Cutover (If Production Incident)
Once validation passes:
1. Update GCP Cloud Run backend environment variables:
   ```bash
   gcloud run services update backend \
     --project calm-segment-184114 \
     --region asia-south1 \
     --update-env-vars DATABASE_URL="<NEW_POOLER_URL>",DIRECT_URL="<NEW_DIRECT_URL>"
   ```
2. Trigger the smoke test:
   ```bash
   cd apps/backend
   uv run python ../../scripts/smoke.py
   ```
3. Update GitHub repository secrets `PROD_DATABASE_URL` and `PROD_DIRECT_URL` for future release workflows:
   ```bash
   gh secret set PROD_DATABASE_URL -b "<NEW_POOLER_URL>"
   gh secret set PROD_DIRECT_URL -b "<NEW_DIRECT_URL>"
   ```

---

## 5. Restore Rehearsal Protocol (Quarterly Cadence)

To guarantee operational readiness, a real restore rehearsal into an isolated scratch environment must be conducted **every 90 days**.

### 5.1 Rehearsal Isolation Requirements
To prevent accidental customer impact or side effects during rehearsals:
1. **Never use production credentials** in the rehearsal environment.
2. **Disable Outbound Emails:** Set `SMTP_HOST=""` so the application logs emails rather than dispatching them to real customer mailboxes.
3. **Disable Live Payments:** Ensure `RAZORPAY_KEY_ID` and `RAZORPAY_KEY_SECRET` are unset or set to test sandbox credentials.
4. **Read-Only Storage:** Do not delete or overwrite files in Supabase Storage or GCS.
5. **Clean Teardown:** Delete or pause the scratch Supabase project after recording evidence.

### 5.2 Step-by-Step Rehearsal Execution Procedure
Every drill must follow these 12 documented steps:

1. **Create/Select Scratch Project:** Create a fresh Supabase project (`fracktal-ops-rehearsal-scratch`) in `ap-south-1`.
2. **Confirm Isolation:** Verify the scratch database URL is entirely distinct from production and that no production Cloud Run service points to it.
3. **Restore Backup Snapshot:** Download the latest production backup snapshot and restore it into the scratch database using `pg_restore`.
4. **Apply Schema Migrations:** Run `prisma migrate deploy` against the scratch database to ensure all 17 migrations are up to date.
5. **Configure Safe Environment:** Point a local or ephemeral backend instance at the scratch database using throwaway secrets (`JWT_SECRET_KEY=drill-test-secret`).
6. **Prevent Production Side Effects:** Verify `SMTP_HOST=""`, `PAYMENT_PROVIDER="pinelabs"`, and live payment keys are empty.
7. **Run Database Integrity Verification:** Run `apps/backend/scripts/verify_db_restore.py --target-url "$SCRATCH_DIRECT_URL" --confirm-remote --json`.
8. **Verify Representative Application Flows:**
   - Authenticate as staff user.
   - Query materials catalog (`GET /api/materials/`).
   - Run pricing engine calculation.
   - Inspect historical customer order.
9. **Compare Schema and Catalog Availability:** Confirm all 24 tables and catalog tables contain populated data matching snapshot expectations.
10. **Record Rehearsal Audit Trail:** Record start time, completion time, source snapshot timestamp, RTO, RPO, and any anomalies in `docs/operations/database-restore-rehearsal-template.md`.
11. **Destroy Scratch Project:** Delete or terminate the scratch Supabase project upon completion of audit sign-off.
12. **Redact All Evidence:** Ensure no passwords, tokens, connection strings, or customer PII exist in the committed evidence file.

---

## 6. Rollback & Abort Criteria

During a disaster recovery operation, abort and revert to alternative recovery if:
1. **Integrity Validation Fails:** `verify_db_restore.py` reports missing tables, failed migrations, or orphaned records that cannot be resolved within 15 minutes.
2. **Target Incompatibility:** The restored PostgreSQL engine version or extensions conflict with Prisma or backend queries.
3. **Excessive Recovery Time:** The restore takes $> 45$ minutes without progress, requiring escalation to alternate snapshot or raw schema rebuild + config snapshot import (`scripts/config_snapshot.py`).

---

## 7. Audit & Maintenance Log

| Date | Reviewer | Action Taken | Next Scheduled Review |
|---|---|---|---|
| **2026-09-23** | DevOps / Antigravity | Authored production runbook, automated verification tooling, and rehearsal template. External Supabase plan confirmation pending. | 2026-12-23 |
