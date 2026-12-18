# Durable Notification Workflow Runbook & Architecture (Issue #307)

## Overview

The notification subsystem in `Fracktal-ops` implements a reliable, PostgreSQL-backed **transactional outbox** pattern with post-commit immediate execution.

Instead of performing ad-hoc network I/O (SMTP email delivery, Slack webhooks) synchronously inside business routes or using unpersisted `asyncio.create_task()` calls:
1. Business state transitions atomically commit a `NotificationEvent` record within the same PostgreSQL transaction (`async with db.tx() as tx:`).
2. Once the business transaction safely commits, the endpoint immediately attempts `await process_event(event.id)` in a non-fatal `try...except` block.
3. If immediate execution succeeds, email and in-app notifications are delivered within the same HTTP request cycle (no worker delay).
4. If immediate execution encounters transient network issues or timeouts, the event remains durable in PostgreSQL and is claimed and retried by the background worker with exponential backoff and dead-letter queueing.

```text
Business Transaction (PostgreSQL)
       ↓
Domain Record Updated (e.g. Order, Quote, Payment)
       ↓
NotificationEvent Created in Same Transaction
       ↓
Transaction Successfully Committed
       ↓
Immediate Post-Commit Dispatch (`await process_event(event.id)`)
       ↓
[Success] Deliveries Dispatched Immediately (sent / delivered)
       ↓
[Transient Failure / Timeout]
       ↓
Background Worker / Cloud Scheduler (`POST /internal/notifications/process-pending`)
       ↓
Row Claiming & Bounded Retries (1m, 5m, 30m) -> Exhausted -> Dead-letter
```

---

## 1. Post-Commit Immediate Execution & API Response Contracts

### Post-Commit Dispatch Pattern

To ensure business operations never roll back due to email/notification delivery issues:
- Events must be published *inside* the transaction if one exists (`transaction=tx`).
- `await process_event(event.id)` must occur *after* the transaction block exits:
  ```python
  async with db.tx() as tx:
      order = await tx.order.update(...)
      status_event = await publish_order_event(..., transaction=tx)

  # Outside db.tx() post-commit:
  if status_event:
      try:
          await process_event(status_event.id)
      except Exception as e:
          logger.error(f"Immediate dispatch for order event {status_event.id} failed: {e}")
  ```

### Quote API Response Contract

Endpoints returning quote email delivery status (`POST /api/quotes/{id}/send` and `POST /api/quotes/groups/{id}/send`) return explicit, unambiguous status fields:
- `emailQueued: bool`: Set to `true` when the event was successfully recorded in the durable outbox.
- `emailSent: bool`: Set to `true` **only** if the immediate delivery attempt succeeded with `STATUS_SENT` or `STATUS_DELIVERED`. If SMTP is unconfigured (`STATUS_LOGGED_ONLY`), transiently failing, or queued for retry (`STATUS_PENDING`), `emailSent` returns `false`.
- `recipientEmail: Optional[str]`: The resolved recipient email address.

---

## 2. Email Account Claim Boundaries & Tenant Isolation

### Preventing Notification Leakage to New Accounts

When guest users place orders or request quotes without an authenticated account, notifications are recorded with `recipientEmail` and `recipientUserId: None`.

To prevent attackers from registering an account with a victim's email and viewing historical guest notifications:
1. **Creation Time Boundary**: Customers can only view email-only notifications created *at or after* their account's `createdAt` timestamp (`createdAt >= account_created_at(current_user)`).
2. **Strict User Ownership**: Direct notifications (`recipientUserId` matching `current_user.id`) are always visible to the owning user. Notifications belonging to another `recipientUserId` can never be viewed or claimed.
3. **Case-Insensitive Normalization**: All email lookups and filters (`_build_user_visibility_filter`, `mark_notification_as_read`, `mark_all_notifications_as_read`) trim whitespace and match emails case-insensitively (`mode: "insensitive"`).
4. **Ownership Enforcement on Read**: Calling `PATCH /api/notifications/{id}/read` on a notification not owned by the caller returns `404 Not Found` (avoiding disclosure of other users' notification IDs).

---

## 3. Event Catalog

The event catalog defines 21 typed events:

| Event Type | Category | Visibility | Description |
|---|---|---|---|
| `order.created` | `order` | Customer & Staff | Order successfully placed and ready |
| `order.submitted_for_review` | `order` | Customer & Staff | Review-before-payment order submitted (no payment charged, no invoice attached) |
| `payment.succeeded` | `payment` | Customer & Staff | Payment capture confirmed by webhook or manual staff receipt |
| `payment.failed` | `payment` | Customer & Staff | Payment failed or declined |
| `quote.created` | `quote` | Customer & Staff | Quote drafted |
| `quote.sent` | `quote` | Customer | Quote sent to customer for review and approval |
| `quote.accepted` | `quote` | Customer & Staff | Quote approved/accepted |
| `quote.rejected` | `quote` | Staff | Customer or staff rejected quote with required reason code |
| `order.status_changed` | `order` | Customer & Staff | Generic fallback for order status updates |
| `order.shipped` | `order` | Customer & Staff | Order shipped with tracking details |
| `order.delivered` | `order` | Customer & Staff | Order delivered confirmation |
| `order.cancelled` | `order` | Customer & Staff | Order cancelled |
| `order.refunded` | `order` | Customer & Staff | Order refunded |
| `project.help_requested` | `project` | Customer & Staff | Customer requested help on a project / part |
| `production.handoff_sent` | `production` | Staff | Order successfully sent to production factory |
| `production.handoff_failed` | `production` | Staff | Production handoff dispatch failure |
| `manual_review.required` | `review` | Staff | Part requires engineer manual review |
| `dfm.failed` | `dfm` | Staff | DFM analysis failed |
| `dfm.manual_review` | `dfm` | Staff | DFM flagged part for human manual review |
| `slicer.failed` | `slicer` | Staff | Slicer service error |
| `slicer.manual_review` | `slicer` | Staff | Slicer complexity / timeout fallback |

---

## 4. Recipient Resolution Precedence

For orders, immutable order snapshot fields **strictly take precedence** over mutable customer records:

1. **Email Precedence**:
   1. `Order.contactEmail` (immutable order snapshot)
   2. `Customer.email` (fallback for historical / legacy orders)
   3. `User.email` (verified authenticated user)
2. **Customer Name Precedence**:
   1. `Order.billingName`
   2. `Customer.name`
   3. `User.name`

Staff recipients for internal events are resolved by querying users with `role IN ("admin", "internal")`, ensuring that customers never receive internal-only cost breakdowns, staff notes, or raw DFM logs.

---

## 5. Worker Operation & Scheduled Retry Setup

Normal deliveries run **immediately post-commit** inside the originating request (`await process_event(event.id)` in a non-fatal `try...except`). The scheduled worker is the **retry backstop** for deliveries that encountered transient failures or stale locks (>5 minutes).

### Worker Endpoints

- `POST /internal/notifications/process-pending`
  - Claims and processes up to 20 pending events and up to 30 eligible retry deliveries per invocation.
  - Request parameters: None (no query parameters or request body are accepted).
  - Authentication: Requires `X-Internal-Service-Token` header matching `INTERNAL_SERVICE_TOKEN`, or an authenticated user with `admin` or `internal` role. Constant-time comparison (`hmac.compare_digest`) prevents timing attacks.

- `POST /internal/notifications/process/{event_id}`
  - Processes a specific notification event immediately.
  - Idempotent: repeated calls on processed events safely return early.

- `GET /internal/notifications/dead-letters`
  - Returns a list of exhausted deliveries in `dead_letter` status and exhausted events (`failedEvents` with `processedAt != NULL`, `lastError != NULL`, and `attemptCount >= 4`) with error messages and attempt counts.

- `POST /internal/notifications/requeue-misconfigured`
  - Restricted to `admin` users or `INTERNAL_SERVICE_TOKEN` (`X-Internal-Service-Token` / Bearer).
  - Safely requeues bounded batches (`batch_size`, default 50, max 200) of `dead_letter` `email` deliveries whose `lastError` matches an `EmailDeliveryUnavailable` provider configuration error (filtered in the DB query so non-matching rows cannot stall pagination; `sentAt` cleared, `status` reset to `pending`, `attemptCount` reset to `0`, `nextAttemptAt` set to now), while leaving intentional `EMAIL_PROVIDER=log` and unrelated failures untouched. Supports optional `max_age_days` (`createdAt` cutoff, 1–365) and `dry_run=true` preview mode. Idempotent across repeated calls.

### Scheduled Retry Worker (Google Cloud Scheduler)

Use **Google Cloud Scheduler** (within GCP's 3-job free tier) to invoke `POST /internal/notifications/process-pending` every 5 minutes (`*/5 * * * *`), matching the 5-minute stale-lock threshold and `1m / 5m / 30m` retry backoff schedule.

- **Production endpoint:** `https://backend-317797157742.asia-south1.run.app/internal/notifications/process-pending`
- **Staging endpoint:** `https://backend-staging-317797157742.asia-south1.run.app/internal/notifications/process-pending`

#### Required Cloud Run & Scheduler Setup
1. **Configure `INTERNAL_SERVICE_TOKEN` on Cloud Run:**
   Generate a long random secret and set `INTERNAL_SERVICE_TOKEN` on both the `backend` (production) and `backend-staging` Cloud Run services (via Secret Manager / `--set-secrets` or `--update-env-vars`). Do not commit raw tokens to the repository.
2. **Create a Cloud Scheduler HTTP job with OIDC + service token authentication:**
   Grant `roles/run.invoker` to the scheduler service account on the target Cloud Run service, then create the job with OIDC authentication and the `X-Internal-Service-Token` header:
   ```bash
   gcloud scheduler jobs create http process-notifications-prod \
     --location="asia-south1" \
     --schedule="*/5 * * * *" \
     --uri="https://backend-317797157742.asia-south1.run.app/internal/notifications/process-pending" \
     --http-method=POST \
     --oidc-service-account-email="scheduler-invoker@calm-segment-184114.iam.gserviceaccount.com" \
     --oidc-token-audience="https://backend-317797157742.asia-south1.run.app" \
     --headers="X-Internal-Service-Token=${INTERNAL_SERVICE_TOKEN}"
   ```
   For staging (`backend-staging`), create a parallel job pointing at `https://backend-staging-317797157742.asia-south1.run.app/internal/notifications/process-pending` with its matching `oidc-token-audience` and staging `INTERNAL_SERVICE_TOKEN`.

---

## 6. Retry Schedule & Error Classification

Deliveries follow bounded exponential backoff:

| Attempt | Delay | Description |
|---|---|---|
| Attempt 1 | Immediate (0s) | First delivery attempt upon event claim |
| Attempt 2 | 60 seconds (1m) | First retry for transient failures |
| Attempt 3 | 300 seconds (5m) | Second retry |
| Attempt 4 | 1,800 seconds (30m) | Third retry |
| Exhausted (>4) | N/A | Status set to `dead_letter`, alert triggered |

### Event-Level Retries & Terminal Failures

`NotificationEvent` processing uses the same bounded schedule (`MAX_EVENT_ATTEMPTS = 4`, total attempts including the first claim, with `60s / 300s / 1800s` backoff via `nextAttemptAt`), independent of per-channel `NotificationDelivery` retries:
- `claim_events()` only claims unprocessed events (`processedAt IS NULL`) with `attemptCount < 4`, `nextAttemptAt` unset or due (`<= now`), and no active lock.
- Retryable processing failures record `lastError`, clear the lock, and schedule `nextAttemptAt`.
- Non-retryable (permanent) failures or exhausted attempts (`attemptCount >= 4`) clear `nextAttemptAt`, preserve `lastError`, set `processedAt` to the completion timestamp, set `attemptCount >= 4`, and log an error so operators can inspect terminal event failures via `GET /internal/notifications/dead-letters` without re-claiming them.

### Error Classification

- **Retryable Errors** (schedule next retry):
  - SMTP server disconnections, timeouts, connection errors (`smtplib.SMTPServerDisconnected`, `smtplib.SMTPConnectError`)
  - Temporary HTTP responses (429 Rate Limit, 500/502/503/504 Server Errors)
  - Network timeouts / DNS lookup temporary failures
- **Permanent Errors** (no retry, immediately marked `failed`):
  - Missing recipient or empty destination
  - Invalid destination format
  - Authentication / credential rejection
  - Unsupported channel

### Email Provider Selection & Result Handling

`get_email_provider()` in `apps/backend/app/services/email.py` selects the provider deterministically:
1. `EMAIL_PROVIDER=log` → `LogOnlyProvider` (explicit local/test mode: logs email with redaction, returns `sent=False`, recorded as `logged_only` without `sentAt`).
2. `EMAIL_PROVIDER=brevo` → `BrevoApiProvider` if `BREVO_API_KEY` is set; otherwise raises `EmailDeliveryUnavailable` (retryable, never converted to `logged_only`). **Brevo is never selected implicitly** merely because `BREVO_API_KEY` is present.
3. `EMAIL_PROVIDER=smtp` → `SmtpProvider` if `SMTP_HOST` (and complete SMTP credentials, if provided) is set (**production default**); otherwise raises `EmailDeliveryUnavailable` (retryable, never converted to `logged_only`). When `EMAIL_PROVIDER` is unset and `SMTP_HOST` is unset, local/test fallback uses `LogOnlyProvider`.
4. Any other unsupported `EMAIL_PROVIDER` value → raises `EmailDeliveryUnavailable` (retryable, never reported as sent or `logged_only`).

The email channel wraps `send_email_async`:
- `True` → Marked as `sent` with `sentAt` set
- `False` → Marked as `logged_only` **without** `sentAt` (only when `LogOnlyProvider` is active)
- `Exception` (including `EmailDeliveryUnavailable`) → Classified as retryable (`pending` with `nextAttemptAt`, then `dead_letter` after exhaustion) or permanent failure, with `sentAt` left unset

---

## 7. Environment Variables

| Variable | Required | Default | Description |
|---|---|---|---|
| `INTERNAL_SERVICE_TOKEN` | Yes (for worker) | `""` | Secret token required by `/internal/notifications/*` worker endpoints |
| `EMAIL_PROVIDER` | Optional | `""` (SMTP) | Explicit email provider (`smtp`, `brevo`, or `log`). SMTP is the default when unset. |
| `BREVO_API_KEY` | Only if `EMAIL_PROVIDER=brevo` | `""` | Brevo HTTP API key. Ignored unless `EMAIL_PROVIDER=brevo`. |
| `SLACK_WEBHOOK_URL` | Optional | `""` | Slack incoming webhook URL for internal operational alerts. If unset, Slack delivery is cleanly `skipped`. |
| `FRONTEND_URL` | Optional | `http://localhost:5173` | Base URL used to construct customer and staff action URLs. |
| `SMTP_HOST` | Optional | `""` | SMTP mail server hostname |
| `SMTP_PORT` | Optional | `587` | SMTP port |
| `SMTP_USER` | Optional | `""` | SMTP username |
| `SMTP_PASSWORD` | Optional | `""` | SMTP password |

---

## 8. Migration Rollout Plan

1. **Deploy Migration**:
   ```bash
   prisma migrate deploy
   ```
   Migration `20261203120000_durable_notifications` creates the tables (`notification_events`, `notifications`, `notification_deliveries`, `notification_preferences`) and indices without locking existing business tables.

2. **Deploy Backend**:
   Deploys updated routes with transactional event publication and worker endpoints.

3. **Enable Worker**:
   Enable the Cloud Scheduler job or worker runner targeting `POST /internal/notifications/process-pending`.

4. **Verify Rollout**:
   - Check `/internal/notifications/dead-letters` for zero unexpected failures.
   - To replay a failed terminal or stale crashed event (staff-only), call `POST /internal/notifications/dead-letters/{event_id}/replay`.
   - Verify unread badge in frontend navbar.
