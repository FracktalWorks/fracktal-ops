# Production Database Runbook: Issue #204 (PrecisionOption "High" Correction)

This runbook documents the exact steps an authorized operator must take to verify and correct the `PrecisionOption` layer height bug (Issue #204) against the live production database.

**IMPORTANT NOTE:**
Real production execution must be performed by an authorized operator using the correct production connection and credentials. The agent environment is not authorized to connect to production and will not commit or expose live credentials.

## Problem Summary
The "High" precision option was originally seeded with `layerHeightMm = 0.12`. The codebase was updated so new seeds use `0.15mm`, but the seeder is upsert-only and does not overwrite existing rows. As a result, the live production database may still be using `0.12mm` for High precision, which negatively impacts slicing fidelity and pricing classification.

## Pre-Requisites
- Access to the production database credentials or connection string.
- Python 3.11+ environment with dependencies installed (`uv sync`).
- The project cloned and checked out to the main branch containing the script `apps/backend/scripts/fix_high_precision_204.py`.

## Step 1: Pre-check Query (Manual SQL)
Before running the script, you can manually inspect the live database to verify the current state:

```sql
SELECT id, label, "layerHeightMm" 
FROM precision_options 
WHERE label = 'High';
```
*Expected Output if broken:* `layerHeightMm` will be `0.12`.
*Expected Output if already fixed:* `layerHeightMm` will be `0.15`.

## Step 2: Run the Idempotent Update Script
The codebase includes a safe, targeted Python script that connects to the database via Prisma and applies the correction *only* if the value is exactly `0.12`.

Execute the following from your secure production environment terminal:

```bash
# 1. Export the live production database URL
export DATABASE_URL="postgresql://<user>:<password>@<host>:<port>/<dbname>?sslmode=require"

# 2. Change to the backend directory
cd apps/backend

# 3. Run the targeted fix script
uv run python scripts/fix_high_precision_204.py
```

### Script Safety Behavior:
- **Missing Row:** Prints "PrecisionOption 'High' not found" and exits safely.
- **Already Correct (0.15):** Prints "High precision is already correct at 0.15mm" and exits safely.
- **Needs Fix (0.12):** Updates row to `0.15` and prints success.
- **Unexpected Value (e.g. 0.10):** Prints a warning and leaves the row unmodified to prevent overriding custom manual configurations.

## Step 3: Post-check Query (Manual SQL)
Verify the update succeeded by re-running the SQL query:

```sql
SELECT id, label, "layerHeightMm" 
FROM precision_options 
WHERE label = 'High';
```
*Expected Output:* `layerHeightMm` is exactly `0.15`.

## Step 4: Live Validation
To guarantee the full flow is working on production:
1. Log into the Fracktal Ops portal.
2. Upload a test 3D model.
3. In the quote builder, select a machine, material, and **High** precision.
4. Verify the quote completes successfully.
5. (Optional Admin Step) Verify the internal slicing logs for the generated part pass `0.15` as the layer height parameter to CuraEngine.

## Rollback Guidance
If the update needs to be reverted for any reason, the script does not have an automatic rollback (as 0.15 is the permanently correct value). To manually rollback to 0.12, an operator can run:

```sql
UPDATE precision_options 
SET "layerHeightMm" = 0.12 
WHERE label = 'High';
```
