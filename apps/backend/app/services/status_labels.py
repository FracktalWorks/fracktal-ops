"""Customer-facing names for order statuses and delivery methods.

Raw enum values (``quote_approved``, ``standard``) never reach a customer:
emails and error messages use these words instead, matching the order page
(apps/frontend/src/lib/orderStatusCopy.ts).
"""

from __future__ import annotations

import typing

_ORDER_STATUS_LABELS: dict[str, str] = {
    "placed": "Order received",
    "confirmed": "Confirmed",
    "model_confirmed": "Parts confirmed",
    "quote_approved": "Quote accepted",
    "pending_payment": "Awaiting payment",
    "paid": "Payment received",
    "in_production": "In production",
    "quality_check": "Quality check",
    "ready": "Ready to ship",
    "shipped": "Shipped",
    "delivered": "Delivered",
    "cancelled": "Cancelled",
    "refunded": "Refunded",
}


def _value(raw: typing.Any) -> str:
    """Enum member or plain string -> its value ('OrderStatus.paid' -> 'paid')."""
    text = str(getattr(raw, "value", raw) or "")
    return text.split(".")[-1]


def is_pickup(delivery_method: typing.Any) -> bool:
    return _value(delivery_method) == "pickup"


def order_status_label(status: typing.Any, *, pickup: bool = False) -> str:
    key = _value(status)
    if key == "ready" and pickup:
        return "Ready for pickup"
    return _ORDER_STATUS_LABELS.get(key, key.replace("_", " ").capitalize())


def delivery_method_label(method: typing.Any) -> str:
    key = _value(method)
    if key == "pickup":
        return "Pickup from our workshop"
    if key == "express":
        return "Express courier"
    if key in ("standard", "courier"):
        return "Courier"
    return "—" if not key else key.capitalize()
