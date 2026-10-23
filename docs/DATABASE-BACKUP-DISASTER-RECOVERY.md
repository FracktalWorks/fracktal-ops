# Database backup and disaster recovery: Cloud SQL

**Applies to:** the production database behind `apps/backend` (the only service with a database).
**Rewritten:** 2026-10-23 for Cloud SQL, replacing the Supabase version. The backup settings below were read from the live instance that day.
**Owner:** whoever is on call for production. Every step that creates, restores or deletes an instance is a human step; agents only read.

## 1. What we run

| | |
|---|---|
| Instance | `calm-segment-184114:asia-south1:fracktal-ops-db`, PostgreSQL 17, `db-f1-micro`, 10 GB, **zonal** (one zone, no failover replica) |
| Databases | `postgres` (production) · `fracktal_staging` (staging, role `staging_app`, no access to production tables) |
| Logins | `postgres` (admin, secret `fracktal-ops-db-password`) · `fracktal_readonly` (SELECT only, secret `fracktal-ops-db-readonly-password`) · the backend reads its URL from secret `fracktal-ops-db-url` (Cloud SQL socket) |
| Automated backups | daily, window starting **18:00 UTC**, **7 kept** |
| Point-in-time recovery | **on**, 7 days of transaction logs |
| Deletion protection | **on** (the instance can't be deleted until it's turned off) |
| Reached from | Cloud Run (socket), CI (Cloud SQL Auth Proxy), people (proxy on their laptop; see `docs/GCP-CLOUD-RUN-DEPLOY.md`) |

Check the live settings any time (read-only):

```bash
gcloud sql instances describe fracktal-ops-db --project calm-segment-184114 \
  --format="yaml(settings.backupConfiguration,settings.deletionProtectionEnabled,settings.availabilityType)"
gcloud sql backups list --instance fracktal-ops-db --project calm-segment-184114 --limit 7
```

### Recovery objectives

| | Target | Why it's realistic |
|---|---|---|
| RPO (data we can lose) | minutes | point-in-time recovery replays transaction logs to any second in the last 7 days |
| RTO (time to recover) | about 1 hour | creating an instance from a backup or point in time takes roughly 10–30 minutes on this size, plus verification and cutover; measure it in each rehearsal (§5) and record it in §7 |

The staging database lives on the same instance, so a restore brings it back too. Staging data is disposable; don't spend time on it during an incident.

## 2. What the database backup does not cover

1. **Uploaded 3D files** live in the GCS bucket `calm-segment-184114-uploads`, not in Postgres. It has a 7-day soft delete and no versioning. After a restore, `uploaded_files` rows newer than the restore point have no row, and files deleted after it may 404. Recover deleted objects within 7 days with `gcloud storage restore`.
2. **Payments made after the restore point.** Reconcile them from the payment gateway dashboard (Razorpay / Pine Labs) for the window between the restore point and recovery, and re-create the missing `payments` and order status changes.
3. **Secrets and config:** Cloud Run environment variables and Secret Manager, GitHub repository secrets. They're unaffected by a database restore. If the instance name changes, update them (§4.4).

## 3. Decide which situation you're in

| What happened | Go to |
|---|---|
| Bad data: rows deleted or overwritten by a bug, a script or a person; the instance itself is fine | §4.1: copy the good rows back from a point-in-time clone |
| The instance is broken or gone, or the data is wrong everywhere | §4.2 or §4.3: build a new instance, verify it, cut over |
| Zone outage (the instance is zonal) | wait for Google's recovery, or §4.3 into another zone if it's long |

Before anything else: **stop the writes that are causing damage.** Scale the backend to zero if needed (`gcloud run services update backend --max-instances=0 …`), and say so in the team channel with the time you noticed.

## 4. Procedures

All of these create a **new** instance. Never restore over `fracktal-ops-db` in place unless it is already lost: an in-place restore overwrites every row, including the ones that were fine.

### 4.1 Bad data, instance fine: copy rows back from a point-in-time clone

1. **Clone at a moment before the damage** (UTC):
   ```bash
   gcloud sql instances clone fracktal-ops-db fracktal-ops-db-pitr-$(date +%Y%m%d%H%M) \
     --point-in-time "2026-10-23T05:00:00Z" --project calm-segment-184114
   ```
2. **Open a proxy to the clone** on a spare port, and export only the affected tables or rows:
   ```bash
   cloud-sql-proxy --gcloud-auth --port 5437 calm-segment-184114:asia-south1:<clone-name> &
   pg_dump "postgresql://postgres:<pw>@127.0.0.1:5437/postgres" --data-only --table=public.orders > orders.sql
   ```
3. **Load the rows into production** inside a transaction. Use a staging-table plus `INSERT … ON CONFLICT DO NOTHING` (or `UPDATE … FROM`), never a blind `TRUNCATE`.
4. **Delete the clone** when done (§5, last step). It costs money while it exists.

### 4.2 Build a new instance from a point in time (preferred)

```bash
gcloud sql instances clone fracktal-ops-db fracktal-ops-db-restored \
  --point-in-time "<last good moment, UTC>" --project calm-segment-184114
```
Then verify (§4.5) and cut over (§4.4).

### 4.3 Build a new instance from a daily backup

Use this when the point in time is older than 7 days, or point-in-time recovery fails.

```bash
gcloud sql backups list --instance fracktal-ops-db --project calm-segment-184114
gcloud sql instances create fracktal-ops-db-restored --database-version=POSTGRES_17 \
  --tier=db-f1-micro --region=asia-south1 --project calm-segment-184114
gcloud sql backups restore <BACKUP_ID> --restore-instance=fracktal-ops-db-restored \
  --backup-instance=fracktal-ops-db --project calm-segment-184114
```
Then verify (§4.5) and cut over (§4.4).

### 4.4 Cut over to the new instance

1. Turn on backups, point-in-time recovery and deletion protection on the new instance (they aren't copied):
   ```bash
   gcloud sql instances patch fracktal-ops-db-restored --backup-start-time=18:00 \
     --enable-point-in-time-recovery --retained-backups-count=7 --deletion-protection
   ```
2. Add a new version of secret `fracktal-ops-db-url` with the new instance's socket path. Redeploy the backend with `--set-cloudsql-instances=calm-segment-184114:asia-south1:fracktal-ops-db-restored`.
3. Update CI: `.github/workflows/deploy.yml` starts the proxy for `fracktal-ops-db` by name. Change it to the new name, or the next deploy can't reach the database.
4. Check `/health` reports `"database":"connected"`, and the uptime check goes green.
5. Reconcile payments (§2.2) and recent uploads (§2.1).

### 4.5 Verify a restored database

```bash
cd apps/backend
uv run prisma migrate status   # with DATABASE_URL/DIRECT_URL pointing at the restored instance through the proxy
uv run python scripts/verify_db_restore.py --target-url "$TARGET_DIRECT_URL" --confirm-remote --json > restore_verification_report.json
```
`verify_db_restore.py` checks:
- the connection;
- that every committed migration is applied;
- that every core table exists;
- that the catalog (materials, processes, engine settings) isn't empty;
- that no order items, payments, quote lines or project items are orphaned.

If the restore point is older than the latest migration, run `uv run prisma migrate deploy` against the restored instance before verifying.

## 5. Restore rehearsal (quarterly)

A backup nobody has restored is a guess. Rehearse every quarter, and after any change to the instance or the backup settings.

1. Pick a recent moment and clone it (§4.2) as `fracktal-ops-db-rehearsal-<date>`. Note the time the command started and finished.
2. Open a proxy to the clone and run §4.5 against it.
3. Spot-check: the newest order before the chosen moment is there with its items and totals.
4. Record the result in §7: date, who, the restore point, how long the clone took, and whether the verification passed.
5. **Delete the rehearsal instance** (it was created without deletion protection):
   ```bash
   gcloud sql instances delete fracktal-ops-db-rehearsal-<date> --project calm-segment-184114
   ```

Never point any service at a rehearsal instance, and never copy its data to a laptop: it holds real customer data.

## 6. Stop the rehearsal or recovery if

- `verify_db_restore.py` fails twice on the same check: stop and investigate before cutting over.
- The clone is still running after 60 minutes: ask Google Cloud support while continuing on a daily backup (§4.3) in parallel.
- You're about to run an in-place restore on `fracktal-ops-db`: stop and get a second person to confirm.

## 7. Rehearsal and incident log

| Date | Who | What | Restore point | Clone time | Verification | Next due |
|---|---|---|---|---|---|---|
| 2026-09-23 | DevOps | Supabase-era runbook written | n/a | n/a | n/a | n/a |
| 2026-09-28 | Pavan | Point-in-time recovery and deletion protection turned on (#206) | n/a | n/a | n/a | n/a |
| 2026-10-23 | Claude | Runbook rewritten for Cloud SQL; settings verified live | n/a | n/a | n/a | **first rehearsal due now** |
