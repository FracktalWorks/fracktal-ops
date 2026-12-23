"""
notifications.py — Notification API endpoints and internal worker triggers.
Issue #307: Durable Notification Workflow
"""

import logging
import hmac
import os
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Depends, Header, HTTPException, Query, Request, status
from pydantic import BaseModel

from app.api.core.db import db
from app.api.routes.auth import get_current_user, get_current_user_optional
from app.services.notifications.dispatcher import (
    EventNotFoundError,
    EventNotReplayableError,
    get_dead_letter_deliveries,
    process_event,
    process_pending_deliveries,
    process_pending_events,
    replay_failed_event,
    requeue_misconfigured_email_dead_letters,
)

logger = logging.getLogger("uvicorn")

router = APIRouter()
internal_router = APIRouter()


# ──────────────────────────────────────────────────────────────────────────────
# Pydantic Schemas
# ──────────────────────────────────────────────────────────────────────────────

class NotificationItemResponse(BaseModel):
    id: str
    eventType: str
    category: str
    title: str
    body: str
    actionUrl: Optional[str] = None
    entityType: Optional[str] = None
    entityId: Optional[str] = None
    readAt: Optional[str] = None
    createdAt: str
    expiresAt: Optional[str] = None


class NotificationListResponse(BaseModel):
    items: List[NotificationItemResponse]
    nextCursor: Optional[str] = None


class UnreadCountResponse(BaseModel):
    count: int


class ReadAllResponse(BaseModel):
    updated: int


# ──────────────────────────────────────────────────────────────────────────────
# Helpers
# ──────────────────────────────────────────────────────────────────────────────

def _build_user_visibility_filter(current_user: dict) -> Dict[str, Any]:
    """
    Builds Prisma where filter ensuring strict server-side tenant isolation.
    - Regular customers only see notifications addressed to their userId, or email-only
      guest notifications created AFTER the customer account was created (prevents email leakage).
    - Staff / admins see role-appropriate notifications (addressed to them or system alerts).
    """
    from app.services.email_claims import email_claim_window

    user_id = current_user.get("id")
    raw_email = current_user.get("email")
    email = raw_email.strip().lower() if raw_email else None
    role = str(current_user.get("role", "customer"))

    if role in ("admin", "internal"):
        conditions = []
        if user_id:
            conditions.append({"recipientUserId": user_id})
        if email:
            # Email-only notifications. A notification addressed to a user
            # (recipientUserId set) belongs to that user even when its email is
            # a staff address: an order's contact email is whatever the
            # customer typed at checkout (#520 review).
            conditions.append({
                "recipientUserId": None,
                "recipientEmail": {"equals": email, "mode": "insensitive"},
            })
        conditions.append({"AND": [{"recipientUserId": None}, {"recipientEmail": None}]})
        return {"OR": conditions}
    else:
        # Customer isolation
        conditions = []
        if user_id:
            conditions.append({"recipientUserId": user_id})
        if email:
            window = email_claim_window(current_user)
            if window:
                conditions.append({
                    "recipientUserId": None,
                    "recipientEmail": {"equals": email, "mode": "insensitive"},
                    "createdAt": window,
                })
        return {"OR": conditions} if conditions else {"id": "none"}


def _non_expired_filter(now: Optional[datetime] = None) -> Dict[str, Any]:
    """Excludes notifications whose expiresAt timestamp has passed."""
    cutoff = now or datetime.now(timezone.utc)
    return {
        "OR": [
            {"expiresAt": None},
            {"expiresAt": {"gt": cutoff}},
        ]
    }


def _is_notification_visible_to_user(notif: Any, current_user: dict) -> bool:
    """
    Mirrors _build_user_visibility_filter for a single Notification record.
    Applies strict ownership checks for every role (including admin/internal).
    """
    from app.services.email_claims import may_claim_by_email

    role = str(current_user.get("role", "customer"))
    user_id = current_user.get("id")
    raw_email = current_user.get("email")
    email = raw_email.strip().lower() if raw_email else None
    # Not stripped: the list filter compares the stored value as-is (equals,
    # case-insensitive), and the two must agree or a row could pass this check
    # and then match nothing in the update.
    notif_email = notif.recipientEmail.lower() if getattr(notif, "recipientEmail", None) else None

    is_user_owner = bool(notif.recipientUserId and user_id and notif.recipientUserId == user_id)
    if role in ("admin", "internal"):
        is_email_owner = bool(not notif.recipientUserId and notif_email and email and notif_email == email)
        is_unassigned_system = notif.recipientUserId is None and notif.recipientEmail is None
        return is_user_owner or is_email_owner or is_unassigned_system

    is_email_owner = bool(
        not notif.recipientUserId
        and notif_email
        and email
        and notif_email == email
        and may_claim_by_email(current_user, notif.createdAt)
    )
    return is_user_owner or is_email_owner


def _serialize_notification(notif: Any) -> NotificationItemResponse:
    return NotificationItemResponse(
        id=notif.id,
        eventType=notif.eventType,
        category=notif.category,
        title=notif.title,
        body=notif.body,
        actionUrl=notif.actionUrl,
        entityType=notif.entityType,
        entityId=notif.entityId,
        readAt=notif.readAt.isoformat() if getattr(notif, "readAt", None) else None,
        createdAt=notif.createdAt.isoformat() if getattr(notif, "createdAt", None) else "",
        expiresAt=notif.expiresAt.isoformat() if getattr(notif, "expiresAt", None) else None,
    )


# ──────────────────────────────────────────────────────────────────────────────
# Customer & In-App Notification Endpoints
# ──────────────────────────────────────────────────────────────────────────────

@router.get("", response_model=NotificationListResponse)
async def list_notifications(
    unread_only: bool = Query(False, description="Filter for unread notifications only"),
    category: Optional[str] = Query(None, description="Optional category filter (order, quote, etc.)"),
    limit: int = Query(20, ge=1, le=100),
    cursor: Optional[str] = Query(None, description="Cursor for pagination (id of last item)"),
    current_user: dict = Depends(get_current_user),
):
    """
    List durable notifications visible to the caller (newest first).
    Role-isolated server-side.
    """
    base_filter = _build_user_visibility_filter(current_user)
    where_conditions: List[Dict[str, Any]] = [base_filter, _non_expired_filter()]

    if unread_only:
        where_conditions.append({"readAt": None})

    if category:
        where_conditions.append({"category": category})

    # Stable cursor pagination (deterministic tie-breaking when timestamps are equal)
    if cursor:
        cursor_notif = await db.notification.find_unique(where={"id": cursor})
        if cursor_notif:
            where_conditions.append({
                "OR": [
                    {"createdAt": {"lt": cursor_notif.createdAt}},
                    {
                        "AND": [
                            {"createdAt": cursor_notif.createdAt},
                            {"id": {"lt": cursor_notif.id}},
                        ]
                    },
                ]
            })

    where_clause: Dict[str, Any] = {"AND": where_conditions} if len(where_conditions) > 1 else where_conditions[0]

    # Fetch limit + 1 to detect nextCursor
    notifications = await db.notification.find_many(
        where=where_clause,
        order=[{"createdAt": "desc"}, {"id": "desc"}],
        take=limit + 1,
    )

    has_more = len(notifications) > limit
    items_to_return = notifications[:limit]
    next_cursor = items_to_return[-1].id if has_more and items_to_return else None

    return NotificationListResponse(
        items=[_serialize_notification(n) for n in items_to_return],
        nextCursor=next_cursor,
    )


@router.get("/unread-count", response_model=UnreadCountResponse)
async def get_unread_count(
    request: Request,
    current_user: Optional[dict] = Depends(get_current_user_optional),
):
    """
    Returns unread count using indexed queries. Returns 0 for guests.
    """
    if not current_user:
        return UnreadCountResponse(count=0)

    base_filter = _build_user_visibility_filter(current_user)
    where_clause = {
        "AND": [
            base_filter,
            _non_expired_filter(),
            {"readAt": None},
        ]
    }

    count = await db.notification.count(where=where_clause)
    return UnreadCountResponse(count=count)


@router.patch("/{notification_id}/read", response_model=NotificationItemResponse)
async def mark_notification_as_read(
    notification_id: str,
    current_user: dict = Depends(get_current_user),
):
    """
    Marks a single notification as read.
    Enforces ownership/visibility check for all roles: returns 404 if notification
    is missing or not visible to the caller.
    """
    notif = await db.notification.find_unique(where={"id": notification_id})
    if not notif or not _is_notification_visible_to_user(notif, current_user):
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Notification not found")

    if not notif.readAt:
        read_at = datetime.now(timezone.utc)
        visibility_filter = _build_user_visibility_filter(current_user)
        updated_count = await db.notification.update_many(
            where={
                "AND": [
                    {"id": notification_id},
                    visibility_filter,
                    {"readAt": None},
                ]
            },
            data={"readAt": read_at},
        )
        if updated_count == 0:
            refreshed = await db.notification.find_unique(where={"id": notification_id})
            if not refreshed or not _is_notification_visible_to_user(refreshed, current_user):
                raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Notification not found")
            notif = refreshed
        else:
            notif = await db.notification.find_unique(where={"id": notification_id}) or notif

    return _serialize_notification(notif)


@router.post("/read-all", response_model=ReadAllResponse)
async def mark_all_notifications_as_read(
    current_user: dict = Depends(get_current_user),
):
    """
    Marks all visible unread notifications as read.
    """
    base_filter = _build_user_visibility_filter(current_user)
    where_clause = {
        "AND": [
            base_filter,
            _non_expired_filter(),
            {"readAt": None},
        ]
    }

    updated_count = await db.notification.update_many(
        where=where_clause,
        data={"readAt": datetime.now(timezone.utc)},
    )

    return ReadAllResponse(updated=updated_count)


# ──────────────────────────────────────────────────────────────────────────────
# Worker & Internal Ops Endpoints
# ──────────────────────────────────────────────────────────────────────────────

def _has_valid_worker_token(
    request: Request,
    x_internal_service_token: Optional[str],
) -> bool:
    configured_token = os.environ.get("INTERNAL_SERVICE_TOKEN")
    if not configured_token:
        return False
    if x_internal_service_token and hmac.compare_digest(x_internal_service_token, configured_token):
        return True
    auth_header = request.headers.get("Authorization", "")
    if auth_header.startswith("Bearer "):
        token = auth_header[7:].strip()
        if hmac.compare_digest(token, configured_token):
            return True
    return False


async def require_internal_worker_auth(
    request: Request,
    x_internal_service_token: Optional[str] = Header(None, alias="X-Internal-Service-Token"),
    current_user: Optional[dict] = Depends(get_current_user_optional),
) -> None:
    """
    Secures internal worker endpoints via:
    1. Matching X-Internal-Service-Token header against INTERNAL_SERVICE_TOKEN env
    2. OR authenticated User with role 'admin' or 'internal'
    """
    if _has_valid_worker_token(request, x_internal_service_token):
        return

    if current_user and str(current_user.get("role")) in ("admin", "internal"):
        return

    raise HTTPException(
        status_code=status.HTTP_403_FORBIDDEN,
        detail="Unauthorized access to internal notification worker endpoint",
    )


async def require_admin_or_worker_auth(
    request: Request,
    x_internal_service_token: Optional[str] = Header(None, alias="X-Internal-Service-Token"),
    current_user: Optional[dict] = Depends(get_current_user_optional),
) -> None:
    """Restricts bulk requeue to internal service token or admin users."""
    if _has_valid_worker_token(request, x_internal_service_token):
        return

    if current_user and str(current_user.get("role")) == "admin":
        return

    raise HTTPException(
        status_code=status.HTTP_403_FORBIDDEN,
        detail="Admin or internal service token required for bulk notification requeue",
    )


@internal_router.post("/process/{event_id}", dependencies=[Depends(require_internal_worker_auth)])
async def trigger_process_event(event_id: str):
    """Trigger processing of a specific notification event."""
    result = await process_event(event_id)
    return {"status": "ok", "result": result}


@internal_router.post("/process-pending", dependencies=[Depends(require_internal_worker_auth)])
async def trigger_process_pending():
    """Trigger claiming and processing of pending notification events and retries."""
    event_results = await process_pending_events(batch_size=20)
    delivery_results = await process_pending_deliveries(batch_size=30)
    return {
        "status": "ok",
        "events": event_results,
        "deliveries": delivery_results,
    }


@internal_router.get("/dead-letters", dependencies=[Depends(require_internal_worker_auth)])
async def list_dead_letters(
    limit: int = Query(50, ge=1, le=200),
    offset: int = Query(0, ge=0),
):
    """Internal query to view dead-lettered deliveries for observability."""
    return await get_dead_letter_deliveries(limit=limit, offset=offset)


@internal_router.post("/requeue-misconfigured", dependencies=[Depends(require_admin_or_worker_auth)])
async def requeue_misconfigured_deliveries(
    batch_size: int = Query(50, ge=1, le=200),
    max_age_days: Optional[int] = Query(None, ge=1, le=365),
    dry_run: bool = Query(False),
):
    """Safely requeue bounded batches of dead-lettered email deliveries caused
    by EmailDeliveryUnavailable provider misconfiguration (#521)."""
    return await requeue_misconfigured_email_dead_letters(
        batch_size=batch_size,
        max_age_days=max_age_days,
        dry_run=dry_run,
    )


@internal_router.post("/dead-letters/{event_id}/replay", dependencies=[Depends(require_internal_worker_auth)])
async def replay_dead_letter_event(event_id: str):
    """Staff-only replay of an eligible failed terminal notification event (#543)."""
    try:
        return await replay_failed_event(event_id)
    except EventNotFoundError as err:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(err))
    except EventNotReplayableError as err:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(err))
