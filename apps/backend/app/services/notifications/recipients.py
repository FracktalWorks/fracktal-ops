"""
recipients.py — Recipient resolution across orders, quotes, payments, projects, and staff roles.
Issue #307: Durable Notification Workflow
"""

import logging
import os
from dataclasses import dataclass
from typing import Any, List, Optional

from app.api.core.db import db
from app.services.notifications.constants import (
    CUSTOMER_FACING_EVENTS,
    EVENT_ORDER_CANCELLED,
    EVENT_ORDER_CREATED,
    EVENT_ORDER_DELIVERED,
    EVENT_ORDER_REFUNDED,
    EVENT_ORDER_SHIPPED,
    EVENT_ORDER_STATUS_CHANGED,
    EVENT_ORDER_SUBMITTED_FOR_REVIEW,
    EVENT_PAYMENT_FAILED,
    EVENT_PAYMENT_SUCCEEDED,
    EVENT_PRODUCTION_HANDOFF_FAILED,
    EVENT_PRODUCTION_HANDOFF_SENT,
    EVENT_PROJECT_HELP_REQUESTED,
    EVENT_QUOTE_ACCEPTED,
    EVENT_QUOTE_REJECTED,
    EVENT_QUOTE_SENT,
    INTERNAL_ONLY_EVENTS,
)

logger = logging.getLogger("uvicorn")


@dataclass
class ResolvedRecipient:
    email: Optional[str] = None
    user_id: Optional[str] = None
    name: Optional[str] = None
    role: str = "customer"  # "customer", "admin", "internal", "support", "production"
    is_internal: bool = False


async def get_internal_staff_recipients(include_in_app: bool = True) -> List[ResolvedRecipient]:
    """
    Resolves active admin and internal users who should receive internal operational notifications.
    """
    staff_recipients: List[ResolvedRecipient] = []
    try:
        users = await db.user.find_many(
            where={
                "role": {"in": ["admin", "internal"]},
            }
        )
        for u in users:
            staff_recipients.append(
                ResolvedRecipient(
                    email=u.email,
                    user_id=u.id if include_in_app else None,
                    name=u.name or "Operations Team",
                    role=str(u.role),
                    is_internal=True,
                )
            )
    except Exception as err:
        logger.error(f"Failed to query internal staff users: {err}")

    # Fallback to configured admin/support email if no staff users in DB
    if not staff_recipients:
        fallback_email = os.environ.get("ADMIN_EMAIL") or os.environ.get("SUPPORT_EMAIL")
        if fallback_email:
            staff_recipients.append(
                ResolvedRecipient(
                    email=fallback_email,
                    user_id=None,
                    name="Operations Staff",
                    role="internal",
                    is_internal=True,
                )
            )

    return staff_recipients


async def resolve_order_customer_recipient(order_id: str) -> Optional[ResolvedRecipient]:
    """
    Resolves the customer recipient for an order.
    Enforces Issue #448 and #307 Precedence:
    Email:
      1. Order.contactEmail (immutable snapshot)
      2. Customer.email (business record)
      3. Verified User.email (only if userId linked and verified)
    Name:
      1. Order.billingName (immutable snapshot)
      2. Customer.name
      3. User.name
    """
    try:
        order = await db.order.find_unique(
            where={"id": order_id},
            include={"customer": True, "user": True},
        )
        if not order:
            logger.warning(f"Order '{order_id}' not found when resolving recipients.")
            return None

        # Snapshot precedence for email
        contact_email = getattr(order, "contactEmail", None)
        customer_email = order.customer.email if getattr(order, "customer", None) and order.customer.email else None
        user_email = order.user.email if getattr(order, "user", None) and order.user.email else None

        resolved_email = (contact_email or customer_email or user_email or "").strip()
        if not resolved_email:
            logger.warning(f"Order '{order_id}' has no resolvable email address.")
            return None

        # Snapshot precedence for display name
        billing_name = getattr(order, "billingName", None)
        customer_name = order.customer.name if getattr(order, "customer", None) and order.customer.name else None
        user_name = order.user.name if getattr(order, "user", None) and order.user.name else None

        resolved_name = (billing_name or customer_name or user_name or "Valued Customer").strip()

        # Only link recipientUserId if an authentic User record exists
        user_id = order.userId if getattr(order, "user", None) is not None else None

        return ResolvedRecipient(
            email=resolved_email,
            user_id=user_id,
            name=resolved_name,
            role="customer",
            is_internal=False,
        )
    except Exception as err:
        logger.error(f"Error resolving order recipient for order '{order_id}': {err}")
        return None


async def resolve_quote_customer_recipient(quote_id: str) -> Optional[ResolvedRecipient]:
    """
    Resolves customer recipient for a quote line item.
    Checks Customer, linked Order snapshot, or Project guest contact.
    """
    try:
        quote = await db.quotelineitem.find_unique(
            where={"id": quote_id},
            include={"customer": True, "order": True, "project": True},
        )
        if not quote:
            logger.warning(f"Quote '{quote_id}' not found when resolving recipients.")
            return None

        resolved_email = None
        resolved_name = None
        user_id = None

        if quote.customer and quote.customer.email:
            resolved_email = quote.customer.email
            resolved_name = quote.customer.name
        elif quote.order:
            # Fall back to order recipient logic
            return await resolve_order_customer_recipient(quote.order.id)
        elif quote.project and quote.project.customerEmail:
            resolved_email = quote.project.customerEmail
            resolved_name = quote.project.customerName
            user_id = quote.project.userId

        if not resolved_email:
            return None

        return ResolvedRecipient(
            email=resolved_email.strip(),
            user_id=user_id,
            name=(resolved_name or "Valued Customer").strip(),
            role="customer",
            is_internal=False,
        )
    except Exception as err:
        logger.error(f"Error resolving quote recipient for quote '{quote_id}': {err}")
        return None


async def resolve_project_customer_recipient(project_id: str) -> Optional[ResolvedRecipient]:
    """
    Resolves customer recipient for a Project.
    """
    try:
        project = await db.project.find_unique(
            where={"id": project_id},
            include={"user": True},
        )
        if not project:
            logger.warning(f"Project '{project_id}' not found when resolving recipients.")
            return None

        resolved_email = project.customerEmail or (project.user.email if project.user else None)
        if not resolved_email:
            return None

        resolved_name = project.customerName or (project.user.name if project.user else "Valued Customer")
        user_id = project.userId if project.user else None

        return ResolvedRecipient(
            email=resolved_email.strip(),
            user_id=user_id,
            name=resolved_name.strip(),
            role="customer",
            is_internal=False,
        )
    except Exception as err:
        logger.error(f"Error resolving project recipient for project '{project_id}': {err}")
        return None


async def resolve_recipients(
    event_type: str,
    entity_type: str,
    entity_id: str,
    payload: dict,
) -> List[ResolvedRecipient]:
    """
    Authoritative recipient resolution for any notification event.
    Returns:
    - Customer recipient for customer-facing events (if resolvable)
    - Staff/internal recipients for operational and alert events
    """
    recipients: List[ResolvedRecipient] = []

    # 1. Customer Recipient Resolution
    if event_type in CUSTOMER_FACING_EVENTS:
        customer_recipient = None
        if entity_type == "order":
            customer_recipient = await resolve_order_customer_recipient(entity_id)
        elif entity_type == "payment":
            order_id = payload.get("orderId")
            if order_id:
                customer_recipient = await resolve_order_customer_recipient(order_id)
            else:
                # Look up payment row
                payment = await db.payment.find_unique(where={"id": entity_id})
                if payment and payment.orderId:
                    customer_recipient = await resolve_order_customer_recipient(payment.orderId)
        elif entity_type == "quote":
            customer_recipient = await resolve_quote_customer_recipient(entity_id)
        elif entity_type == "project":
            customer_recipient = await resolve_project_customer_recipient(entity_id)

        if customer_recipient:
            recipients.append(customer_recipient)

    # 2. Internal / Staff Recipient Resolution
    # Certain business events require notifying internal staff:
    needs_staff = (
        event_type in INTERNAL_ONLY_EVENTS
        or event_type in (
            EVENT_ORDER_CREATED,
            EVENT_ORDER_SUBMITTED_FOR_REVIEW,
            EVENT_PAYMENT_FAILED,
            EVENT_QUOTE_ACCEPTED,
            EVENT_PROJECT_HELP_REQUESTED,
        )
    )

    if needs_staff:
        staff_list = await get_internal_staff_recipients(include_in_app=True)

        # For production handoff, also check production_handoff_email
        if event_type in (EVENT_PRODUCTION_HANDOFF_SENT, EVENT_PRODUCTION_HANDOFF_FAILED):
            try:
                from app.api.routes.app_settings import get_app_setting
                prod_email = await get_app_setting("production_handoff_email", default="")
                if prod_email and prod_email.strip():
                    staff_list.append(
                        ResolvedRecipient(
                            email=prod_email.strip(),
                            user_id=None,
                            name="Production Team",
                            role="production",
                            is_internal=True,
                        )
                    )
            except Exception as e:
                logger.warning(f"Could not read production_handoff_email setting: {e}")

        recipients.extend(staff_list)

    return recipients
