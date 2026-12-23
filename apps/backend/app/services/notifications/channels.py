"""
channels.py — Delivery adapters for email, in-app, and Slack channels.
Issue #307: Durable Notification Workflow
"""

import logging
import os
from typing import Any, Dict, List, Optional, Tuple

import httpx

from app.api.core.db import db
from app.services.email import send_email_async
from app.services.email_identity import no_reply_identity, support_identity
from app.services.notifications.constants import (
    EVENT_ORDER_CREATED,
    EVENT_ORDER_SUBMITTED_FOR_REVIEW,
    EVENT_PAYMENT_SUCCEEDED,
    STATUS_DELIVERED,
    STATUS_LOGGED_ONLY,
    STATUS_SENT,
    STATUS_SKIPPED,
)

logger = logging.getLogger("uvicorn")


async def deliver_email(
    *,
    to_email: str,
    subject: str,
    body: str,
    event_type: str,
    payload: Dict[str, Any],
    is_customer_facing: bool,
    sender_override: Optional[Tuple[str, str, str]] = None,
) -> Tuple[str, Optional[str]]:
    """
    Delivers an email notification using the existing email service.
    Returns:
      (status, error_or_reason)
      - ("sent", None) if delivered via SMTP
      - ("logged_only", reason) when no provider is set up to send: EMAIL_PROVIDER=log,
        or EMAIL_PROVIDER unset without SMTP_HOST (production today). No sentAt.
    A provider that is chosen but incomplete raises EmailDeliveryUnavailable instead.
    Raises Exception on error for dispatcher retry handling.
    """
    if not to_email or "@" not in to_email:
        raise ValueError(f"Invalid email recipient destination: '{to_email}'")

    # Resolve sender identity
    from_addr: Optional[str] = None
    from_name: Optional[str] = None
    reply_to: Optional[str] = None

    if sender_override:
        from_addr, from_name, reply_to = sender_override
    elif is_customer_facing:
        from_addr, from_name, reply_to = await support_identity()
    else:
        from_addr, from_name, reply_to = await no_reply_identity()

    # Determine if invoice attachment is required
    attachments = None
    if event_type in (EVENT_ORDER_CREATED, EVENT_PAYMENT_SUCCEEDED) and not payload.get("reviewBeforePayment", False):
        order_id = payload.get("orderId")
        if order_id:
            try:
                from app.services.invoice import generate_invoice_pdf
                order = await db.order.find_unique(where={"id": order_id}, include={"items": True})
                if order and order.items:
                    pdf_bytes = generate_invoice_pdf(
                        order,
                        customer_name=payload.get("customerName"),
                        customer_email=to_email,
                    )
                    attachments = [(f"invoice-{order.orderNumber}.pdf", pdf_bytes, "pdf")]
            except Exception as inv_err:
                # Invoice generation failure must not fail email delivery
                logger.warning(f"Failed to generate invoice for order '{order_id}': {inv_err}. Sending email without attachment.")

    # Call existing send_email_async
    sent_result = await send_email_async(
        to=to_email,
        subject=subject,
        body=body,
        attachments=attachments,
        from_address=from_addr,
        from_name=from_name,
        reply_to=reply_to,
    )

    if sent_result is True:
        return STATUS_SENT, None
    forced_provider = os.environ.get("EMAIL_PROVIDER", "").strip().lower()
    if forced_provider == "log":
        return STATUS_LOGGED_ONLY, "Intentional log-only delivery (EMAIL_PROVIDER=log)"
    return STATUS_LOGGED_ONLY, "Email logged only: no email provider is configured (local dev fallback)"


async def deliver_in_app(
    *,
    notification_id: str,
    user_id: str,
) -> Tuple[str, Optional[str]]:
    """
    In-app notifications are persisted in the Notification table.
    Delivery is complete as soon as the record is saved.
    """
    if not user_id:
        return STATUS_SKIPPED, "No recipient user ID for in-app delivery"
    return STATUS_DELIVERED, None


async def deliver_slack(
    *,
    title: str,
    body: str,
    action_url: Optional[str] = None,
    event_type: str = "",
) -> Tuple[str, Optional[str]]:
    """
    Delivers an internal alert to a Slack incoming webhook if configured.
    If webhook URL is not configured, marks status as 'skipped'.
    Never fakes delivery.
    """
    webhook_url = os.environ.get("SLACK_WEBHOOK_URL")
    if not webhook_url or not webhook_url.strip():
        return STATUS_SKIPPED, "Slack webhook URL not configured in environment"

    slack_payload = {
        "text": f"*{title}*\n{body}" + (f"\n<{action_url}|View details>" if action_url else ""),
    }

    try:
        async with httpx.AsyncClient(timeout=10.0) as client:
            resp = await client.post(webhook_url, json=slack_payload)
            if resp.status_code == 200:
                return STATUS_SENT, None
            else:
                resp.raise_for_status()
                return STATUS_SENT, None
    except Exception as err:
        logger.error(f"Failed to deliver Slack notification: {err}")
        raise
