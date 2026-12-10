"""
events.py — Notification event publishing, validation, sanitization, and deterministic idempotency.
Issue #307: Durable Notification Workflow
"""

import json
import logging
from datetime import datetime, timezone
from typing import Any, Dict, Optional

from prisma import Json
from prisma.errors import UniqueViolationError
from app.api.core.db import db
from app.services.notifications.constants import (
    EVENT_ORDER_CANCELLED,
    EVENT_ORDER_CREATED,
    EVENT_ORDER_DELIVERED,
    EVENT_ORDER_REFUNDED,
    EVENT_ORDER_SHIPPED,
    EVENT_ORDER_STATUS_CHANGED,
    EVENT_ORDER_SUBMITTED_FOR_REVIEW,
    EVENT_PAYMENT_FAILED,
    EVENT_PAYMENT_SUCCEEDED,
    EVENT_PRODUCTION_HANDOFF_SENT,
    EVENT_PROJECT_HELP_REQUESTED,
    EVENT_QUOTE_ACCEPTED,
    EVENT_QUOTE_REJECTED,
    EVENT_QUOTE_SENT,
    SUPPORTED_EVENT_TYPES,
)

logger = logging.getLogger("uvicorn")

SENSITIVE_KEY_PATTERNS = {
    "password",
    "passwordhash",
    "password_hash",
    "secret",
    "token",
    "jwt",
    "private_key",
    "api_key",
    "credit_card",
    "cvv",
    "webhook_secret",
    "raw_webhook",
    "raw_payload",
    "staff_notes",
    "internal_notes",
    "raw_dfm",
    "private_url",
}


def sanitize_payload(obj: Any) -> Any:
    """
    Recursively strips or redacts sensitive keys (passwords, tokens, credentials, staff-only notes, private URLs).
    Guarantees no sensitive data is leaked into payloads.
    """
    if isinstance(obj, dict):
        sanitized = {}
        for k, v in obj.items():
            k_lower = str(k).lower().replace("-", "_")
            if any(pattern in k_lower for pattern in SENSITIVE_KEY_PATTERNS):
                continue
            sanitized[k] = sanitize_payload(v)
        return sanitized
    elif isinstance(obj, list):
        return [sanitize_payload(item) for item in obj]
    elif isinstance(obj, (int, float, bool, str)) or obj is None:
        return obj
    elif isinstance(obj, (datetime,)):
        return obj.isoformat()
    else:
        # Best effort string conversion for custom objects
        return str(obj)


async def publish_event(
    *,
    event_type: str,
    entity_type: str,
    entity_id: str,
    payload: Dict[str, Any],
    idempotency_key: str,
    actor_user_id: Optional[str] = None,
    transaction: Optional[Any] = None,
) -> Any:
    """
    Publish a notification event into the outbox table.
    Enforces:
    - Event type validation against catalog
    - Payload JSON serializability and payloadVersion=1
    - Sanitization of sensitive data
    - Transactional persistence if transaction client provided
    - Idempotency: duplicate key is a safe, successful no-op returning existing record
    """
    if event_type not in SUPPORTED_EVENT_TYPES:
        raise ValueError(f"Unsupported event type: '{event_type}'. Must be one of {SUPPORTED_EVENT_TYPES}")

    if not idempotency_key or not idempotency_key.strip():
        raise ValueError("idempotency_key cannot be empty")

    client = transaction if transaction is not None else db

    # Check for existing event first to prevent PostgreSQL transaction-abort states
    existing = await client.notificationevent.find_unique(where={"idempotencyKey": idempotency_key})
    if existing:
        logger.info(f"Notification event already exists for idempotency key '{idempotency_key}'. Returning existing.")
        return existing

    # Sanitize and version payload
    cleaned_payload = sanitize_payload(payload)
    if "payloadVersion" not in cleaned_payload:
        cleaned_payload["payloadVersion"] = 1

    # Verify JSON serializability
    try:
        json_str = json.dumps(cleaned_payload)
    except (TypeError, ValueError) as err:
        raise ValueError(f"Payload for event '{event_type}' is not JSON serializable: {err}")

    try:
        event = await client.notificationevent.create(
            data={
                "eventType": event_type,
                "entityType": entity_type,
                "entityId": entity_id,
                "actorUserId": actor_user_id,
                "payloadJson": Json(cleaned_payload),
                "idempotencyKey": idempotency_key,
            }
        )
        logger.info(f"Published notification event {event.id} ({event_type}) with key {idempotency_key}")
        return event
    except UniqueViolationError:
        # Concurrency race: another worker created it simultaneously
        existing = await client.notificationevent.find_unique(where={"idempotencyKey": idempotency_key})
        if existing:
            return existing
        raise


async def publish_order_event(
    *,
    order_id: str,
    event_type: str,
    payload: Dict[str, Any],
    transition_id: Optional[str] = None,
    actor_user_id: Optional[str] = None,
    transaction: Optional[Any] = None,
) -> Any:
    """Helper to publish order events with deterministic idempotency keys."""
    if event_type == EVENT_ORDER_CREATED:
        key = f"order.created:{order_id}"
    elif event_type == EVENT_ORDER_SUBMITTED_FOR_REVIEW:
        key = f"order.submitted_for_review:{order_id}"
    elif event_type in (EVENT_ORDER_SHIPPED, EVENT_ORDER_DELIVERED, EVENT_ORDER_CANCELLED, EVENT_ORDER_REFUNDED):
        suffix = f":{transition_id}" if transition_id else ""
        key = f"{event_type}:{order_id}{suffix}"
    elif event_type == EVENT_ORDER_STATUS_CHANGED:
        old_status = payload.get("oldStatus", "unknown")
        new_status = payload.get("newStatus", "unknown")
        suffix = f":{transition_id}" if transition_id else ""
        key = f"order.status_changed:{order_id}:{old_status}:{new_status}{suffix}"
    else:
        suffix = f":{transition_id}" if transition_id else ""
        key = f"{event_type}:{order_id}{suffix}"

    return await publish_event(
        event_type=event_type,
        entity_type="order",
        entity_id=order_id,
        payload=payload,
        idempotency_key=key,
        actor_user_id=actor_user_id,
        transaction=transaction,
    )


async def publish_payment_event(
    *,
    payment_id: str,
    event_type: str,
    provider_event_id: Optional[str],
    payload: Dict[str, Any],
    actor_user_id: Optional[str] = None,
    transaction: Optional[Any] = None,
) -> Any:
    """Helper to publish payment events with deterministic idempotency keys."""
    key_identifier = provider_event_id.strip() if provider_event_id and provider_event_id.strip() else payment_id
    key = f"{event_type}:{key_identifier}"
    return await publish_event(
        event_type=event_type,
        entity_type="payment",
        entity_id=payment_id,
        payload=payload,
        idempotency_key=key,
        actor_user_id=actor_user_id,
        transaction=transaction,
    )


async def publish_quote_event(
    *,
    quote_id: str,
    event_type: str,
    payload: Dict[str, Any],
    group_id: Optional[str] = None,
    send_generation: Optional[Any] = None,
    transition_id: Optional[str] = None,
    actor_user_id: Optional[str] = None,
    transaction: Optional[Any] = None,
) -> Any:
    """Helper to publish quote events with deterministic idempotency keys."""
    target_key = group_id or quote_id
    if event_type == EVENT_QUOTE_SENT:
        gen = str(send_generation) if send_generation is not None else "1"
        key = f"quote.sent:{target_key}:{gen}"
    elif event_type in (EVENT_QUOTE_ACCEPTED, EVENT_QUOTE_REJECTED):
        trans = str(transition_id) if transition_id else "1"
        key = f"{event_type}:{target_key}:{trans}"
    else:
        suffix = f":{transition_id}" if transition_id else ""
        key = f"{event_type}:{target_key}{suffix}"

    return await publish_event(
        event_type=event_type,
        entity_type="quote",
        entity_id=quote_id,
        payload=payload,
        idempotency_key=key,
        actor_user_id=actor_user_id,
        transaction=transaction,
    )


async def publish_project_help_event(
    *,
    project_id: str,
    request_id: Optional[str],
    payload: Dict[str, Any],
    actor_user_id: Optional[str] = None,
    transaction: Optional[Any] = None,
) -> Any:
    """Helper to publish project help requested events."""
    rid = str(request_id) if request_id else "1"
    key = f"project.help_requested:{project_id}:{rid}"
    return await publish_event(
        event_type=EVENT_PROJECT_HELP_REQUESTED,
        entity_type="project",
        entity_id=project_id,
        payload=payload,
        idempotency_key=key,
        actor_user_id=actor_user_id,
        transaction=transaction,
    )


async def publish_production_handoff_event(
    *,
    order_id: str,
    sent_to_production_at: Any,
    payload: Dict[str, Any],
    actor_user_id: Optional[str] = None,
    transaction: Optional[Any] = None,
) -> Any:
    """Helper to publish production handoff events."""
    ts_str = sent_to_production_at.isoformat() if hasattr(sent_to_production_at, "isoformat") else str(sent_to_production_at)
    key = f"production.handoff_sent:{order_id}:{ts_str}"
    return await publish_event(
        event_type=EVENT_PRODUCTION_HANDOFF_SENT,
        entity_type="order",
        entity_id=order_id,
        payload=payload,
        idempotency_key=key,
        actor_user_id=actor_user_id,
        transaction=transaction,
    )


async def publish_review_event(
    *,
    event_type: str,
    entity_type: str,
    entity_id: str,
    payload: Dict[str, Any],
    review_id: Optional[str] = None,
    actor_user_id: Optional[str] = None,
    transaction: Optional[Any] = None,
) -> Any:
    """Helper to publish manual review, DFM failure, and slicer review events."""
    rid = str(review_id) if review_id else "1"
    key = f"{event_type}:{entity_id}:{rid}"
    return await publish_event(
        event_type=event_type,
        entity_type=entity_type,
        entity_id=entity_id,
        payload=payload,
        idempotency_key=key,
        actor_user_id=actor_user_id,
        transaction=transaction,
    )
