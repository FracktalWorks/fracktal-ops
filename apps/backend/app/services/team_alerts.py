"""New-order alerts to the team inbox (launch, 2026-12-23).

Nobody on the team was emailed when an order came in; staff found new work
only on the dashboard. Each time a customer places an order, submits parts
for review, or accepts a quote, this emails the addresses in the
`order_alert_email` app setting (Settings page; comma-separated, e.g. the
sales/orders inbox), with the customer's contact details and a link to the
order, so follow-up starts from there.

Best effort by design: a missing setting or a mail failure is logged and
never undoes or blocks what the customer just did. The durable notification
workflow (#466, #307) replaces this when it lands.
"""
from __future__ import annotations

import logging
import os
from typing import List, Literal, Optional

from app.api.core.db import db
from app.services.status_labels import delivery_method_label
from app.services.money import format_rupees

logger = logging.getLogger(__name__)

ORDER_ALERT_KEY = "order_alert_email"

AlertEvent = Literal["placed", "review", "accepted"]

_HEADLINES = {
    "placed": ("New order", "A customer placed an order.", "Check the order, then record the payment when it arrives."),
    "review": ("New order for review", "A customer submitted parts for review.",
               "Build and send the quote (Today page → Needs a quote)."),
    "accepted": ("Quote accepted", "A customer accepted their quote.",
                 "Follow up for payment, then send it to production."),
}


# How each payment method reads to the team: with online payment paused,
# most orders are paid by hand and recorded on the order page.
_PAYMENT_LABELS = {
    "pay_later": "not paid yet (record it on the order page when it arrives)",
    "bank_transfer": "bank transfer (record it on the order page when it arrives)",
    "upi": "UPI",
    "card": "card",
}


def _recipients(value: Optional[str]) -> List[str]:
    return [a.strip() for a in (value or "").replace(";", ",").split(",") if "@" in a.strip()]


def _money(rupees: Optional[float]) -> str:
    return format_rupees(rupees)


async def alert_team(order_id: str, event: AlertEvent, *, by_staff: bool = False) -> bool:
    """Email the team inbox about this order. True if an email was sent.
    by_staff: a staff member accepted the quote for the customer."""
    try:
        from app.api.routes.app_settings import get_app_setting
        from app.services.email import send_email_async
        from app.services.email_identity import support_identity

        from app.api.routes.app_settings import KNOWN_APP_SETTINGS
        description = KNOWN_APP_SETTINGS[ORDER_ALERT_KEY][0]
        to = _recipients(await get_app_setting(ORDER_ALERT_KEY, default="", description=description))
        if not to:
            logger.warning(f"Order {order_id}: no {ORDER_ALERT_KEY} set, so the team was not emailed ({event})")
            return False

        order = await db.order.find_unique(where={"id": order_id}, include={"customer": True, "items": True})
        if not order:
            logger.error(f"Team alert: order {order_id} not found ({event})")
            return False

        title, what, next_step = _HEADLINES[event]
        if event == "accepted" and by_staff:
            what = "A staff member accepted the quote for the customer."
        customer = getattr(order, "customer", None)
        name = getattr(order, "billingName", None) or getattr(customer, "name", None) or "—"
        company = getattr(customer, "company", None)
        email = getattr(order, "contactEmail", None) or getattr(customer, "email", None) or "—"
        phone = getattr(order, "contactPhone", None) or getattr(customer, "phone", None) or "—"
        parts = len(getattr(order, "items", None) or [])
        delivery = delivery_method_label(getattr(order, "deliveryMethod", None))
        method = str(getattr(getattr(order, "paymentMethod", None), "value", getattr(order, "paymentMethod", "")) or "")
        payment = _PAYMENT_LABELS.get(method, method or "—")
        total = "to be quoted" if event == "review" else _money(getattr(order, "totalAmount", 0.0))
        frontend_url = os.environ.get("FRONTEND_URL", "http://localhost:5173").rstrip("/")

        body = (
            f"{what}\n\n"
            f"Order: {order.orderNumber}\n"
            f"Customer: {name}{f' ({company})' if company else ''}\n"
            f"Email: {email}\n"
            f"Phone: {phone}\n"
            f"Parts: {parts}\n"
            f"Total: {total}\n"
            f"Delivery: {delivery}\n"
            f"Payment: {payment}\n\n"
            f"Next: {next_step}\n\n"
            f"Open the order: {frontend_url}/dashboard/orders/{order.id}\n"
        )
        from_address, from_name, reply_to = await support_identity()
        sent = False
        for address in to:
            sent = bool(await send_email_async(
                to=address,
                subject=f"{title}: {order.orderNumber} ({name})",
                body=body,
                from_address=from_address,
                from_name=from_name,
                # Replying reaches the customer directly.
                reply_to=email if "@" in email else reply_to,
            )) or sent
        return sent
    except Exception as e:  # never block the customer's action
        logger.error(f"Team alert for order {order_id} ({event}) failed: {e}")
        return False
