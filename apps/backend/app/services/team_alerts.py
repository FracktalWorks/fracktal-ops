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

logger = logging.getLogger(__name__)

ORDER_ALERT_KEY = "order_alert_email"
ORDER_ALERT_DESCRIPTION = (
    "Who is emailed when a customer places an order, submits parts for review or "
    "accepts a quote (comma-separated addresses, e.g. the sales inbox). Empty = no alert."
)

AlertEvent = Literal["placed", "review", "accepted"]

_HEADLINES = {
    "placed": ("New order", "A customer placed an order.", "Check the order, then record the payment when it arrives."),
    "review": ("New order for review", "A customer submitted parts for review.",
               "Build and send the quote (Today page → Needs a quote)."),
    "accepted": ("Quote accepted", "A customer accepted their quote.",
                 "Follow up for payment, then send it to production."),
}


def _recipients(value: Optional[str]) -> List[str]:
    return [a.strip() for a in (value or "").replace(";", ",").split(",") if "@" in a.strip()]


def _money(rupees: Optional[float]) -> str:
    return f"Rs.{float(rupees or 0.0):.2f}"


async def alert_team(order_id: str, event: AlertEvent) -> bool:
    """Email the team inbox about this order. True if an email was sent."""
    try:
        from app.api.routes.app_settings import get_app_setting
        from app.services.email import send_email_async
        from app.services.email_identity import support_identity

        to = _recipients(await get_app_setting(ORDER_ALERT_KEY, default="", description=ORDER_ALERT_DESCRIPTION))
        if not to:
            logger.warning(f"Order {order_id}: no {ORDER_ALERT_KEY} set, so the team was not emailed ({event})")
            return False

        order = await db.order.find_unique(where={"id": order_id}, include={"customer": True, "items": True})
        if not order:
            logger.error(f"Team alert: order {order_id} not found ({event})")
            return False

        title, what, next_step = _HEADLINES[event]
        customer = getattr(order, "customer", None)
        name = getattr(order, "billingName", None) or getattr(customer, "name", None) or "—"
        company = getattr(customer, "company", None)
        email = getattr(order, "contactEmail", None) or getattr(customer, "email", None) or "—"
        phone = getattr(order, "contactPhone", None) or getattr(customer, "phone", None) or "—"
        parts = len(getattr(order, "items", None) or [])
        delivery = str(getattr(order, "deliveryMethod", "") or "—")
        payment = str(getattr(order, "paymentMethod", "") or "—")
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
