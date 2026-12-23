"""
dispatcher.py — Durable notification event claim, resolution, delivery, retries, and dead-letter handling.
Issue #307: Durable Notification Workflow
"""

import dataclasses
import inspect
import json
import logging
import uuid
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional

from prisma.errors import UniqueViolationError

from app.api.core.db import db
from app.services.notifications.channels import (
    deliver_email,
    deliver_in_app,
    deliver_slack,
)
from app.services.notifications.constants import (
    CHANNEL_EMAIL,
    CHANNEL_IN_APP,
    CHANNEL_SLACK,
    MAX_DELIVERY_ATTEMPTS,
    MAX_EVENT_ATTEMPTS,
    STATUS_DEAD_LETTER,
    STATUS_DELIVERED,
    STATUS_FAILED,
    STATUS_LOGGED_ONLY,
    STATUS_PENDING,
    STATUS_PROCESSING,
    STATUS_SENT,
    STATUS_SKIPPED,
)
from app.services.notifications.preferences import resolve_channels_for_recipient
from app.services.notifications.recipients import ResolvedRecipient, resolve_recipients
from app.services.notifications.retry import (
    calculate_next_attempt_at,
    is_retryable_error,
    is_retryable_event_error,
)
from app.services.notifications.templates import render_notification

logger = logging.getLogger("uvicorn")


async def claim_events(batch_size: int = 10, worker_id: Optional[str] = None) -> List[Any]:
    """
    Safely claims pending, unprocessed, eligible events using atomic database updates.
    Enforces MAX_EVENT_ATTEMPTS, nextAttemptAt backoff, and stale locks (> 5 minutes).
    """
    worker = worker_id or f"worker-{uuid.uuid4().hex[:8]}"
    now = datetime.now(timezone.utc)
    stale_cutoff = now - timedelta(minutes=5)

    eligibility_filter: Dict[str, Any] = {
        "processedAt": None,
        "attemptCount": {"lt": MAX_EVENT_ATTEMPTS},
        "AND": [
            {
                "OR": [
                    {"nextAttemptAt": None},
                    {"nextAttemptAt": {"lte": now}},
                ]
            },
            {
                "OR": [
                    {"lockedAt": None},
                    {"lockedAt": {"lt": stale_cutoff}},
                ]
            },
        ],
    }

    candidates = await db.notificationevent.find_many(
        where=eligibility_filter,
        order={"createdAt": "asc"},
        take=batch_size,
    )

    claimed = []
    for cand in candidates:
        updated = await db.notificationevent.update_many(
            where={
                "id": cand.id,
                **eligibility_filter,
            },
            data={
                "lockedAt": now,
                "lockedBy": worker,
                "attemptCount": cand.attemptCount + 1,
            },
        )
        if updated > 0:
            # Re-fetch claimed record
            ev = await db.notificationevent.find_unique(where={"id": cand.id})
            if ev:
                claimed.append(ev)

    return claimed


async def execute_single_delivery(
    delivery: Any,
    rendered: Dict[str, Any],
    payload: Dict[str, Any],
    event_type: str,
    recipient: ResolvedRecipient,
    event_id: Optional[str] = None,
) -> str:
    """
    Executes a single delivery attempt across its specified channel.
    Updates the delivery status with success, failure, retry scheduling, or dead_letter.

    DB write failures before or after the channel send are contained at the
    per-delivery boundary so remaining deliveries in a batch still proceed.
    Note: for external transports without provider-side idempotency (e.g. SMTP),
    if the provider accepts a message and the subsequent DB confirmation fails,
    retrying after stale-lock expiry carries an unavoidable at-least-once
    duplicate risk.
    """
    channel = delivery.channel
    now = datetime.now(timezone.utc)
    evt_id = event_id or getattr(getattr(delivery, "notification", None), "eventId", None)

    # Mark as processing; if this fails, do not send or report success.
    try:
        await db.notificationdelivery.update(
            where={"id": delivery.id},
            data={"status": STATUS_PROCESSING, "lockedAt": now},
        )
    except Exception as db_err:
        logger.exception(
            f"Failed to mark delivery {delivery.id} (event={evt_id}, operation=mark_processing) "
            f"as processing; skipping send: {db_err}"
        )
        return STATUS_FAILED

    try:
        status_result: str = STATUS_FAILED
        error_or_reason: Optional[str] = None

        if channel == CHANNEL_EMAIL:
            status_result, error_or_reason = await deliver_email(
                to_email=delivery.destination,
                subject=rendered["subject"],
                body=rendered["body"],
                event_type=event_type,
                payload=payload,
                is_customer_facing=rendered.get("is_customer_facing", True),
            )
        elif channel == CHANNEL_IN_APP:
            status_result, error_or_reason = await deliver_in_app(
                notification_id=delivery.notificationId,
                user_id=delivery.destination,
            )
        elif channel == CHANNEL_SLACK:
            status_result, error_or_reason = await deliver_slack(
                title=rendered["title"],
                body=rendered["body"],
                action_url=rendered.get("action_url"),
                event_type=event_type,
            )
        else:
            status_result = STATUS_SKIPPED
            error_or_reason = f"Unsupported channel: {channel}"

    except Exception as exc:
        err_str = str(exc)
        logger.warning(f"Delivery {delivery.id} failed on {channel}: {err_str}")
        is_retry = is_retryable_error(exc)
        current_attempts = delivery.attemptCount + 1

        next_attempt = calculate_next_attempt_at(current_attempts, from_time=now) if is_retry else None
        final_status = STATUS_PENDING if (is_retry and next_attempt is not None) else STATUS_DEAD_LETTER

        if final_status == STATUS_DEAD_LETTER:
            logger.error(f"Delivery {delivery.id} ({channel} to {delivery.destination}) DEAD LETTERED: {err_str}")

        try:
            await db.notificationdelivery.update(
                where={"id": delivery.id},
                data={
                    "status": final_status,
                    "attemptCount": current_attempts,
                    "nextAttemptAt": next_attempt,
                    "lastError": err_str,
                    "lockedAt": None,
                    "lockedBy": None,
                },
            )
        except Exception as db_err:
            logger.exception(
                f"Failed to persist failure state for delivery {delivery.id} "
                f"(event={evt_id}, operation=persist_failure_state, intended_status={final_status}): {db_err}"
            )
            return STATUS_FAILED
        return final_status

    # Persist success / skip / logged_only outside the send try-block so a DB
    # confirmation failure is not misclassified as a channel send failure.
    update_data: Dict[str, Any] = {
        "status": status_result,
        "lastError": error_or_reason,
        "lockedAt": None,
        "lockedBy": None,
    }
    if status_result == STATUS_SENT and not getattr(delivery, "sentAt", None):
        update_data["sentAt"] = now
    elif status_result == STATUS_DELIVERED:
        update_data["deliveredAt"] = now

    try:
        await db.notificationdelivery.update(where={"id": delivery.id}, data=update_data)
    except Exception as db_err:
        logger.exception(
            f"Delivery {delivery.id} (event={evt_id}, operation=persist_delivery_result, "
            f"intended_status={status_result}) succeeded on {channel} but DB confirmation failed; "
            f"status remains unconfirmed (at-least-once duplicate risk on stale-lock retry): {db_err}"
        )
        return STATUS_FAILED

    logger.info(f"Delivery {delivery.id} ({channel} to {delivery.destination}) -> {status_result}")
    return status_result


def _decode_event_payload(event: Any) -> Dict[str, Any]:
    raw = getattr(event, "payloadJson", None)
    if isinstance(raw, dict):
        return raw
    decoded = json.loads(raw or "{}")
    # Valid JSON that isn't an object ("null", "[]", "42") would fail later on
    # payload.get(...); reject it here so the delivery dead-letters cleanly.
    if not isinstance(decoded, dict):
        raise ValueError(f"payloadJson is {type(decoded).__name__}, not an object")
    return decoded


def _match_notification_recipient(
    notif: Any,
    recipients: List[ResolvedRecipient],
) -> Optional[ResolvedRecipient]:
    """Match a persisted Notification row to the canonical ResolvedRecipient."""
    target_user_id = getattr(notif, "recipientUserId", None)
    if target_user_id:
        for rec in recipients:
            if rec.user_id == target_user_id:
                return rec
        return None

    target_email = (getattr(notif, "recipientEmail", None) or "").strip().lower()
    if not target_email:
        return None

    for rec in recipients:
        if rec.user_id is None and rec.email and rec.email.strip().lower() == target_email:
            return rec
    for rec in recipients:
        if rec.email and rec.email.strip().lower() == target_email:
            return rec
    # The customer's email may have changed since the first send (#543 item
    # 3). The delivery still goes to its stored destination; render it for
    # the one customer the event resolves to now, under the address it was
    # sent to. Never a staff recipient, and no guessing between customers.
    customers = [rec for rec in recipients if not rec.is_internal]
    if len(customers) == 1:
        return dataclasses.replace(customers[0], email=getattr(notif, "recipientEmail", None))
    return None


async def _dead_letter_unrecoverable_delivery(delivery: Any, reason: str) -> str:
    evt_id = getattr(getattr(delivery, "notification", None), "eventId", None)
    logger.error(f"Delivery {delivery.id} ({delivery.channel} to {delivery.destination}) DEAD LETTERED: {reason}")
    try:
        await db.notificationdelivery.update(
            where={"id": delivery.id},
            data={
                "status": STATUS_DEAD_LETTER,
                "attemptCount": delivery.attemptCount + 1,
                "nextAttemptAt": None,
                "lastError": reason,
                "lockedAt": None,
                "lockedBy": None,
            },
        )
    except Exception as db_err:
        logger.exception(
            f"Failed to persist dead-letter state for delivery {delivery.id} "
            f"(event={evt_id}, operation=dead_letter_delivery): {db_err}"
        )
        return STATUS_FAILED
    return STATUS_DEAD_LETTER


async def _retry_later_or_dead_letter(delivery: Any, reason: str) -> str:
    """A retry that couldn't be prepared (recipient lookup or rendering failed,
    possibly on a passing database error): count the attempt and try again with
    the delivery backoff, dead-lettering once MAX_DELIVERY_ATTEMPTS is reached.
    Without this the delivery either dead-lettered at once or, when the error
    escaped, stayed locked as pending with attemptCount unchanged and was
    claimed again every 5 minutes forever."""
    evt_id = getattr(getattr(delivery, "notification", None), "eventId", None)
    attempts = delivery.attemptCount + 1
    next_attempt = calculate_next_attempt_at(attempts, from_time=datetime.now(timezone.utc))
    if next_attempt is None:
        return await _dead_letter_unrecoverable_delivery(delivery, reason)
    logger.warning(
        f"Delivery {delivery.id} ({delivery.channel} to {delivery.destination}) retry not prepared "
        f"(attempt {attempts}/{MAX_DELIVERY_ATTEMPTS}), next at {next_attempt.isoformat()}: {reason}"
    )
    try:
        await db.notificationdelivery.update(
            where={"id": delivery.id},
            data={
                "status": STATUS_PENDING,
                "attemptCount": attempts,
                "nextAttemptAt": next_attempt,
                "lastError": reason,
                "lockedAt": None,
                "lockedBy": None,
            },
        )
    except Exception as db_err:
        logger.exception(
            f"Failed to persist retry schedule for delivery {delivery.id} "
            f"(event={evt_id}, operation=schedule_retry): {db_err}"
        )
        return STATUS_FAILED
    return STATUS_PENDING


async def process_event(event_id: str, worker_id: Optional[str] = None) -> Dict[str, Any]:
    """
    Processes a single notification event:
    1. Loads event payload and metadata
    2. Resolves recipients and channel preferences
    3. Idempotently creates user-visible Notification records
    4. Idempotently creates NotificationDelivery records
    5. Marks event as processed
    6. Dispatches deliveries independently
    """
    event = await db.notificationevent.find_unique(where={"id": event_id})
    if not event:
        raise ValueError(f"Notification event '{event_id}' not found")

    if isinstance(getattr(event, "processedAt", None), (datetime, str)):
        logger.info(f"Notification event {event.id} already processed; skipping dispatch.")
        return {"eventId": event.id, "alreadyProcessed": True, "recipientsCount": 0, "deliveriesCount": 0}

    # Immediate post-commit dispatch (worker_id is None) must atomically claim the
    # event so a concurrent scheduler run cannot dispatch the same deliveries twice.
    if worker_id is None and hasattr(db, "notificationevent") and hasattr(db.notificationevent, "update_many"):
        now = datetime.now(timezone.utc)
        stale_cutoff = now - timedelta(minutes=5)
        claim_res = db.notificationevent.update_many(
            where={
                "id": event_id,
                "processedAt": None,
                "OR": [
                    {"lockedAt": None},
                    {"lockedAt": {"lt": stale_cutoff}},
                ],
            },
            data={
                "lockedAt": now,
                "lockedBy": f"immediate-{uuid.uuid4().hex[:8]}",
            },
        )
        if inspect.isawaitable(claim_res):
            claimed_count = await claim_res
            if isinstance(claimed_count, int) and claimed_count == 0:
                logger.info(f"Notification event {event_id} already claimed or processed; skipping immediate dispatch.")
                return {"eventId": event.id, "alreadyProcessed": True, "recipientsCount": 0, "deliveriesCount": 0}

    payload = _decode_event_payload(event)
    event_type = event.eventType
    entity_type = event.entityType
    entity_id = event.entityId

    logger.info(f"Processing event {event.id} ({event_type}) for {entity_type} {entity_id}")

    # 1. Resolve recipients
    recipients = await resolve_recipients(event_type, entity_type, entity_id, payload)
    if not recipients:
        logger.info(f"No recipients resolved for event {event.id} ({event_type})")
        await db.notificationevent.update(
            where={"id": event.id},
            data={
                "processedAt": datetime.now(timezone.utc),
                "lastError": None,
                "nextAttemptAt": None,
                "lockedAt": None,
                "lockedBy": None,
            },
        )
        return {"eventId": event.id, "recipientsCount": 0, "deliveriesCount": 0}

    created_deliveries = []

    # 2. For each recipient, render content and create Notification + Deliveries
    for rec in recipients:
        rendered = render_notification(event_type, payload, rec)

        # Create or find existing Notification row for this event & recipient
        notification = None
        where_filter: dict[str, Any] = {"eventId": event.id}
        if rec.user_id:
            where_filter["recipientUserId"] = rec.user_id
        else:
            where_filter["recipientUserId"] = None
            if rec.email:
                where_filter["recipientEmail"] = rec.email

        existing_notifs = await db.notification.find_many(
            where=where_filter,
            take=1,
        )
        if existing_notifs:
            notification = existing_notifs[0]
        else:
            try:
                notification = await db.notification.create(
                    data={
                        "eventId": event.id,
                        "recipientUserId": rec.user_id,
                        "recipientEmail": rec.email,
                        "category": rendered["category"],
                        "eventType": event_type,
                        "title": rendered["title"],
                        "body": rendered["body"],
                        "actionUrl": rendered.get("action_url"),
                        "entityType": entity_type,
                        "entityId": entity_id,
                    }
                )
            except UniqueViolationError:
                existing_notifs = await db.notification.find_many(where=where_filter, take=1)
                if not existing_notifs:
                    raise
                notification = existing_notifs[0]

        # Resolve channels for this recipient
        channels = await resolve_channels_for_recipient(rec, event_type)

        for ch in channels:
            dest = rec.email if ch == CHANNEL_EMAIL else (rec.user_id if ch == CHANNEL_IN_APP else "internal-slack")
            if not dest:
                continue

            # Idempotent delivery creation using unique constraint
            delivery = await db.notificationdelivery.find_first(
                where={"notificationId": notification.id, "channel": ch}
            )
            if not delivery:
                try:
                    delivery = await db.notificationdelivery.create(
                        data={
                            "notificationId": notification.id,
                            "channel": ch,
                            "destination": dest,
                            "status": STATUS_PENDING,
                        }
                    )
                except UniqueViolationError:
                    delivery = await db.notificationdelivery.find_first(
                        where={"notificationId": notification.id, "channel": ch}
                    )

            if delivery:
                deliv_status = getattr(delivery, "status", None)
                if isinstance(deliv_status, str) and deliv_status != STATUS_PENDING:
                    continue
                created_deliveries.append((delivery, rendered, rec))

    # 3. Mark the event as processed (business event processing complete)
    await db.notificationevent.update(
        where={"id": event.id},
        data={
            "processedAt": datetime.now(timezone.utc),
            "lastError": None,
            "nextAttemptAt": None,
            "lockedAt": None,
            "lockedBy": None,
        },
    )

    # 4. Execute deliveries independently (claim each delivery atomically first)
    delivery_results = {}
    for deliv, rend, rec in created_deliveries:
        claim_now = datetime.now(timezone.utc)
        stale_cutoff = claim_now - timedelta(minutes=5)
        claimed_deliv = await db.notificationdelivery.update_many(
            where={
                "id": deliv.id,
                "status": STATUS_PENDING,
                "OR": [
                    {"lockedAt": None},
                    {"lockedAt": {"lt": stale_cutoff}},
                ],
            },
            data={
                "status": STATUS_PROCESSING,
                "lockedAt": claim_now,
                "lockedBy": worker_id or "immediate-dispatch",
            },
        )
        if isinstance(claimed_deliv, int) and claimed_deliv == 0:
            continue
        res = await execute_single_delivery(deliv, rend, payload, event_type, rec)
        delivery_results[deliv.id] = res

    return {
        "eventId": event.id,
        "recipientsCount": len(recipients),
        "deliveriesCount": len(created_deliveries),
        "results": delivery_results,
    }


async def process_pending_events(batch_size: int = 10, worker_id: Optional[str] = None) -> Dict[str, Any]:
    """
    Worker entrypoint to claim and process a batch of pending events.
    """
    worker = worker_id or f"worker-{uuid.uuid4().hex[:8]}"
    claimed = await claim_events(batch_size=batch_size, worker_id=worker)
    processed_count = 0
    errors = []

    for ev in claimed:
        try:
            await process_event(ev.id, worker_id=worker)
            processed_count += 1
        except Exception as err:
            err_str = str(err)
            now = datetime.now(timezone.utc)
            attempt_count = getattr(ev, "attemptCount", 1) or 1
            # Event failures are mostly database errors, which the delivery
            # rule would call permanent; see is_retryable_event_error.
            is_retry = is_retryable_event_error(err)
            next_attempt = (
                calculate_next_attempt_at(attempt_count, from_time=now, max_attempts=MAX_EVENT_ATTEMPTS)
                if is_retry
                else None
            )

            if next_attempt is not None:
                logger.warning(
                    f"Notification event {ev.id} failed (attempt {attempt_count}/{MAX_EVENT_ATTEMPTS}); "
                    f"scheduled next retry at {next_attempt.isoformat()}: {err_str}",
                    exc_info=True,
                )
                update_data: Dict[str, Any] = {
                    "lastError": err_str,
                    "nextAttemptAt": next_attempt,
                    "lockedAt": None,
                    "lockedBy": None,
                }
            else:
                logger.error(
                    f"Notification event {ev.id} ({getattr(ev, 'eventType', 'unknown')}) terminally failed "
                    f"after {attempt_count} attempt(s) and will not be retried: {err_str}",
                    exc_info=True,
                )
                update_data = {
                    "lastError": err_str,
                    "processedAt": now,
                    "nextAttemptAt": None,
                    "attemptCount": max(attempt_count, MAX_EVENT_ATTEMPTS),
                    "lockedAt": None,
                    "lockedBy": None,
                }

            error_entry: Dict[str, Any] = {"eventId": ev.id, "error": err_str}
            try:
                await db.notificationevent.update(
                    where={"id": ev.id},
                    data=update_data,
                )
            except Exception as update_err:
                logger.error(
                    f"Failed to record failure state for notification event {ev.id}: {update_err}",
                    exc_info=True,
                )
                error_entry["failureUpdateError"] = str(update_err)
            errors.append(error_entry)

    return {
        "claimed": len(claimed),
        "processed": processed_count,
        "errors": errors,
    }


async def process_pending_deliveries(batch_size: int = 20, worker_id: Optional[str] = None) -> Dict[str, Any]:
    """
    Worker entrypoint to retry deliveries in 'pending' status whose nextAttemptAt is due.
    """
    now = datetime.now(timezone.utc)
    stale_cutoff = now - timedelta(minutes=5)

    claimable_state: Dict[str, Any] = {
        "OR": [
            {
                "status": STATUS_PENDING,
                "OR": [
                    {"lockedAt": None},
                    {"lockedAt": {"lt": stale_cutoff}},
                ],
            },
            {
                "status": STATUS_PROCESSING,
                "lockedAt": {"lt": stale_cutoff},
            },
        ]
    }

    deliveries = await db.notificationdelivery.find_many(
        where={
            "attemptCount": {"lt": MAX_DELIVERY_ATTEMPTS},
            "AND": [
                claimable_state,
                {
                    "OR": [
                        {"nextAttemptAt": None},
                        {"nextAttemptAt": {"lte": now}},
                    ]
                },
            ],
        },
        include={"notification": {"include": {"event": True}}},
        take=batch_size,
    )

    attempted = 0
    results = {}

    for d in deliveries:
        if not d.notification:
            continue

        notif = d.notification
        evt_id = getattr(notif, "eventId", None)

        # Claim the row only as it was loaded (#543 item 1). An overlapping
        # run may have attempted and rescheduled it since: its attemptCount
        # moved on and its next try is in the future. Claiming it anyway sent
        # it again at once, ignoring the backoff, and wrote attemptCount from
        # this run's stale copy. Also recovers stale-locked 'processing' rows
        # left behind by a crash or a failed DB write on the failure path.
        try:
            claimed = await db.notificationdelivery.update_many(
                where={
                    "id": d.id,
                    "attemptCount": d.attemptCount,
                    "AND": [
                        claimable_state,
                        {"OR": [{"nextAttemptAt": None}, {"nextAttemptAt": {"lte": now}}]},
                    ],
                },
                data={"status": STATUS_PENDING, "lockedAt": now, "lockedBy": worker_id or "retry-worker"},
            )
        except Exception as db_err:
            logger.exception(
                f"Failed to claim delivery {d.id} (event={evt_id}, operation=claim_delivery): {db_err}"
            )
            continue
        if claimed == 0:
            continue

        event = getattr(notif, "event", None)
        if event is None and evt_id:
            try:
                event = await db.notificationevent.find_unique(where={"id": evt_id})
            except Exception as db_err:
                logger.exception(
                    f"Failed to load source event for delivery {d.id} (event={evt_id}, operation=load_event): {db_err}"
                )
                res = await _retry_later_or_dead_letter(
                    d, f"Could not load source NotificationEvent for notification '{notif.id}' retry: {db_err}"
                )
                results[d.id] = res
                attempted += 1
                continue

        if event is None:
            res = await _dead_letter_unrecoverable_delivery(
                d, f"Missing source NotificationEvent for notification '{notif.id}' retry"
            )
            results[d.id] = res
            attempted += 1
            continue

        try:
            payload = _decode_event_payload(event)
        except (ValueError, TypeError) as err:
            res = await _dead_letter_unrecoverable_delivery(
                d, f"Invalid event payloadJson for notification '{notif.id}' retry: {err}"
            )
            results[d.id] = res
            attempted += 1
            continue

        try:
            recipients = await resolve_recipients(event.eventType, event.entityType, event.entityId, payload)
            rec = _match_notification_recipient(notif, recipients)
            rendered = render_notification(event.eventType, payload, rec) if rec is not None else None
        except Exception as err:
            # Bad data fails the same way every time; anything else (a database
            # error in the lookup) gets the delivery backoff. Same split as events.
            reason = f"Could not prepare retry for notification '{notif.id}': {err}"
            if is_retryable_event_error(err):
                res = await _retry_later_or_dead_letter(d, reason)
            else:
                res = await _dead_letter_unrecoverable_delivery(d, reason)
            results[d.id] = res
            attempted += 1
            continue

        if rec is None:
            # Recipient entity was deleted or has no resolvable address; retry
            # with backoff and dead-letter at the attempt limit.
            res = await _retry_later_or_dead_letter(
                d, f"Unable to resolve recipient context for notification '{notif.id}' retry"
            )
            results[d.id] = res
            attempted += 1
            continue

        res = await execute_single_delivery(
            d,
            rendered,
            payload=payload,
            event_type=event.eventType,
            recipient=rec,
        )
        results[d.id] = res
        attempted += 1

    return {"attempted": attempted, "results": results}


_EXACT_MISCONFIGURED_ERRORS = [
    "EMAIL_PROVIDER=brevo is set but BREVO_API_KEY is missing.",
    "EMAIL_PROVIDER=smtp is set but SMTP_HOST is missing.",
    "Incomplete SMTP credentials: both SMTP_USER and SMTP_PASSWORD must be set together.",
    "EMAIL_PROVIDER is unset and SMTP_HOST is missing in Cloud Run environment.",
]

_MISCONFIGURED_ERROR_PREFIXES = (
    "Invalid SMTP_PORT value: ",
    "Unsupported EMAIL_PROVIDER=",
)


async def requeue_misconfigured_email_dead_letters(
    batch_size: int = 50,
    *,
    max_age_days: Optional[int] = None,
    dry_run: bool = False,
) -> Dict[str, Any]:
    """Safely requeue dead-lettered email deliveries caused by EmailDeliveryUnavailable
    provider misconfiguration (#521), filtering in the DB query so non-matching rows
    cannot stall batch pagination and intentional EMAIL_PROVIDER=log rows stay untouched."""
    now = datetime.now(timezone.utc)
    where_filter: Dict[str, Any] = {
        "channel": CHANNEL_EMAIL,
        "status": STATUS_DEAD_LETTER,
        "OR": [
            {"lastError": {"in": _EXACT_MISCONFIGURED_ERRORS}},
            *({"lastError": {"startswith": prefix}} for prefix in _MISCONFIGURED_ERROR_PREFIXES),
        ],
    }
    if max_age_days is not None:
        where_filter["createdAt"] = {"gte": now - timedelta(days=max_age_days)}

    candidates = await db.notificationdelivery.find_many(
        where=where_filter,
        order={"createdAt": "asc"},
        take=batch_size,
    )

    if dry_run:
        return {
            "scanned": len(candidates),
            "requeued": 0,
            "requeuedIds": [],
            "dryRun": True,
            "candidateIds": [d.id for d in candidates],
        }

    requeued_ids: List[str] = []
    for delivery in candidates:
        updated = await db.notificationdelivery.update_many(
            where={"id": delivery.id, "status": STATUS_DEAD_LETTER},
            data={
                "status": STATUS_PENDING,
                "sentAt": None,
                "nextAttemptAt": now,
                "attemptCount": 0,
                "lastError": None,
                "lockedAt": None,
                "lockedBy": None,
            },
        )
        if isinstance(updated, int) and updated > 0:
            requeued_ids.append(delivery.id)

    return {
        "scanned": len(candidates),
        "requeued": len(requeued_ids),
        "requeuedIds": requeued_ids,
        "dryRun": False,
    }


async def get_dead_letter_deliveries(limit: int = 50, offset: int = 0) -> Dict[str, Any]:
    """
    Internal query to retrieve dead-lettered notification deliveries and
    exhausted terminal notification events for observability.
    """
    total = await db.notificationdelivery.count(where={"status": STATUS_DEAD_LETTER})
    items = await db.notificationdelivery.find_many(
        where={"status": STATUS_DEAD_LETTER},
        include={"notification": True},
        order={"updatedAt": "desc"},
        take=limit,
        skip=offset,
    )

    failed_events_total = 0
    failed_events: List[Any] = []
    if hasattr(db, "notificationevent"):
        stale_cutoff = datetime.now(timezone.utc) - timedelta(minutes=5)
        ev_where: Dict[str, Any] = {
            "attemptCount": {"gte": MAX_EVENT_ATTEMPTS},
            "OR": [
                {"processedAt": {"not": None}, "lastError": {"not": None}},
                {"processedAt": None, "lockedAt": {"lt": stale_cutoff}},
            ],
        }
        cnt_res = db.notificationevent.count(where=ev_where)
        if inspect.isawaitable(cnt_res):
            failed_events_total = await cnt_res
        find_res = db.notificationevent.find_many(
            where=ev_where,
            # NotificationEvent has no updatedAt; newest first by creation.
            order={"createdAt": "desc"},
            take=limit,
            skip=offset,
        )
        if inspect.isawaitable(find_res):
            failed_events = await find_res

    return {
        "total": total,
        "limit": limit,
        "offset": offset,
        "items": [
            {
                "id": item.id,
                "notificationId": item.notificationId,
                "channel": item.channel,
                "destination": item.destination,
                "status": item.status,
                "attemptCount": item.attemptCount,
                "lastError": item.lastError,
                "createdAt": item.createdAt.isoformat() if item.createdAt else None,
                "updatedAt": item.updatedAt.isoformat() if item.updatedAt else None,
                "notification": {
                    "eventType": item.notification.eventType if item.notification else None,
                    "title": item.notification.title if item.notification else None,
                    "category": item.notification.category if item.notification else None,
                } if item.notification else None,
            }
            for item in items
        ],
        "failedEventsTotal": failed_events_total,
        "failedEvents": [
            {
                "id": ev.id,
                "eventType": ev.eventType,
                "entityType": ev.entityType,
                "entityId": ev.entityId,
                "attemptCount": ev.attemptCount,
                "lastError": ev.lastError,
                "processedAt": ev.processedAt.isoformat() if getattr(ev, "processedAt", None) else None,
            }
            for ev in failed_events
        ],
    }


class EventNotFoundError(Exception):
    """Raised when a notification event ID does not exist."""


class EventNotReplayableError(Exception):
    """Raised when a notification event is not an eligible failed terminal event."""


async def replay_failed_event(event_id: str) -> Dict[str, Any]:
    """
    Staff-only replay for a failed terminal notification event (#543):
    atomically claims/resets eligible failed terminal events and dispatches.
    """
    now = datetime.now(timezone.utc)
    stale_cutoff = now - timedelta(minutes=5)
    reset_count = await db.notificationevent.update_many(
        where={
            "id": event_id,
            "attemptCount": {"gte": MAX_EVENT_ATTEMPTS},
            "OR": [
                {"processedAt": {"not": None}, "lastError": {"not": None}},
                {
                    "processedAt": None,
                    "OR": [
                        {"lockedAt": None},
                        {"lockedAt": {"lt": stale_cutoff}},
                    ],
                },
            ],
        },
        data={
            "processedAt": None,
            "attemptCount": 0,
            "lastError": None,
            "nextAttemptAt": None,
            "lockedAt": None,
            "lockedBy": None,
        },
    )
    if reset_count != 1:
        event = await db.notificationevent.find_unique(where={"id": event_id})
        if not event:
            raise EventNotFoundError(f"Notification event '{event_id}' not found")
        raise EventNotReplayableError(
            f"Notification event '{event_id}' is not eligible for replay"
        )

    result = await process_event(event_id)
    return {"eventId": event_id, "replayed": True, "result": result}
