# Personal Data Retention & Data Governance Runbook (Issue #449 - L6 & Issue #213)

**Authoritative Policy Document & Operational Guide**  
**Issue:** #449 (Finding L6) and #213 (Data Retention Policy)  
**Last Updated:** 2026-10-29  
**Status:** Canonical Operations Runbook  

---

## 1. Scope & Personal Data Inventory

Personal Data (PII) is stored across multiple models in Fracktal OPS:
- **`Customer`**: Name, email, phone number, physical delivery address, city, state, pincode, company.
- **`User`**: Account email, name, phone, password hash, role.
- **`Order`**: Immutable customer snapshot captured at checkout (`billingName`, `billingCompany`, `contactEmail`, `contactPhone`, `deliveryLine1`, `deliveryLine2`, `deliveryCity`, `deliveryState`, `deliveryPincode`, `deliveryCountry`).
- **`Project`**: Customer email, project name, customer notes.
- **`UploadedFile`**: Original filename (often contains personal/confidential client names) and file storage URL.
- **`ActivityLog`**: User ID, actor name, customer email in event details JSON.

---

## 2. Retention Schedules

| Data Category | Target Entities | Retention Period | Deletion / Anonymization Policy | Legal / Compliance Rationale |
| :--- | :--- | :---: | :--- | :--- |
| **Abandoned Quotes** | `quote_line_items`, `uploaded_files` | **35 Days** | Files purged from GCS via `RetentionService`; quote lines flagged expired. | Storage cost & confidentiality; 30-day quote guarantee + 5-day grace. |
| **Delivered Orders (STL Files)** | `uploaded_files`, GCS objects | **21 Days** post delivery | Physical STL geometry files deleted from GCS; metadata retained. | Manufacturing completion window; customer re-order window. |
| **Cancelled / Refunded Orders** | `orders`, `payments`, `uploaded_files` | **90 Days** post cancellation | Files purged; payment and financial audit records preserved. | Chargeback and payment dispute dispute window (90 days). |
| **Financial & Tax Records (Invoices)** | `orders`, `order_items`, `invoices` | **7 Years** (84 Months) | **IMMUTABLE — NEVER DELETED.** Immutable snapshots and generated invoices preserved. | Indian GST compliance & Companies Act statutory requirements. |
| **Audit Logs** | `activity_logs`, `engine_config_audits` | **365 Days** | Hard-deleted via scheduled archive worker. | Security auditability. |

---

## 3. Preservation Invariants

1. **Tax Invariance:** Never delete or anonymize an order that has reached `paid`, `in_production`, `shipped`, or `delivered` within the statutory 7-year retention period.
2. **Snapshot Invariance:** Immutable order snapshots (`order.billingName`, `order.contactEmail`, etc. captured in PR #453) are legal documents matching issued tax invoices. They must not be modified or wiped by user profile changes.
3. **No Request-Path Deletions:** Retention deletions and anonymization must run exclusively in scheduled background batch jobs, never during user request processing.

---

## 4. Execution & Dry-Run Procedures

The retention cleanup worker is executed via `scripts/run_retention_job.py` or scheduled cron.

### 4.1 Dry-Run (Read-Only Audit)
```bash
# Performs all scans, reports eligible rows and files, but makes zero mutations:
uv run python scripts/run_retention_job.py --dry-run
```

### 4.2 Production Run (Requires Explicit Confirmation)
```bash
# Requires explicit confirm flag:
uv run python scripts/run_retention_job.py --execute --confirm
```

---

## 5. Failure Monitoring & Alarms

- All retention runs log structured events to Sentry and Cloud Logging under logger `retention.worker`.
- A run that encounters consecutive GCS or database deletion errors halts immediately to prevent partial data loss and triggers a high-severity alert.

