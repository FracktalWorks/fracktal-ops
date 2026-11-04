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

## 5. Worker Operation & Cloud Scheduler Setup

The dispatcher can be executed via authenticated HTTP endpoints triggered by Cloud Tasks, Google Cloud Scheduler, or an internal cron:

### Worker Endpoints

- `POST /internal/notifications/process-pending`
  - Claims and processes pending events and eligible retry deliveries.
  - Query parameters:
    - `limit`: Max events to claim (default: 20)
    - `lock_owner`: Worker identifier (default: `worker-<pid>`)
  - Authentication: Requires `X-Internal-Service-Token` header matching `INTERNAL_SERVICE_TOKEN`, or an authenticated user with `admin` or `internal` role. Constant-time comparison (`hmac.compare_digest`) prevents timing attacks.

- `POST /internal/notifications/process/{event_id}`
  - Processes a specific notification event immediately.
  - Idempotent: repeated calls on processed events safely return early.

- `GET /internal/notifications/dead-letters`
  - Returns a list of exhausted deliveries in `dead_letter` status with error messages and attempt counts.

### Scheduled Cloud Tasks / Cloud Scheduler Setup

Set up a recurring Cloud Scheduler job:
```bash
gcloud scheduler jobs create http process-notifications \
  --schedule="* * * * *" \
  --uri="https://backend-service-url/internal/notifications/process-pending" \
  --http-method=POST \
  --headers="X-Internal-Service-Token=YOUR_INTERNAL_SERVICE_TOKEN"
```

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

### SMTP Result Handling

The email channel wraps `send_email_async`:
- `True` → Marked as `sent`
- `False` → Marked as `logged_only` (indicating SMTP is not configured or in log-only dev mode; **never** falsely reported as `sent`)
- `Exception` → Classified as retryable or permanent failure

---

## 7. Environment Variables

| Variable | Required | Default | Description |
|---|---|---|---|
| `INTERNAL_SERVICE_TOKEN` | Yes (for worker) | `""` | Secret token required by `/internal/notifications/*` worker endpoints |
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
   Migration `20261027160000_durable_notifications` creates the tables (`notification_events`, `notifications`, `notification_deliveries`, `notification_preferences`) and indices without locking existing business tables.

2. **Deploy Backend**:
   Deploys updated routes with transactional event publication and worker endpoints.

3. **Enable Worker**:
   Enable the Cloud Scheduler job or worker runner targeting `POST /internal/notifications/process-pending`.

4. **Verify Rollout**:
   - Check `/internal/notifications/dead-letters` for zero unexpected failures.
   - Verify unread badge in frontend navbar.
