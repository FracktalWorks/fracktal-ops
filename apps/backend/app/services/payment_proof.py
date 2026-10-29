"""
Payment Proof & Verification Service (Issue #449 - H2 & M5)
===========================================================

Centralized, authoritative payment verification for Fracktal OPS.

Rules enforced:
1. "Paid" means a succeeded Payment row in the database, not an order's status.
   Payment must NEVER be inferred solely from OrderStatus values such as 'paid',
   'confirmed', 'in_production', or 'delivered'.
2. Setting 'paidAt' on Order happens exactly once when the first valid successful
   payment is recorded (webhook or manual), and is never overwritten.
3. Duplicate payment references across different orders or duplicate recordings on
   the same order are rejected with HTTP 409 Conflict.
4. Gateway and reference values are normalized (trimmed, lowercase gateway) before
   checking and persisting.
"""

from datetime import datetime, timezone
from typing import Any, Optional

from fastapi import HTTPException, status

from app.api.core.db import db


def normalize_gateway(gateway: str) -> str:
    """Normalize gateway identifier: trimmed and lowercased."""
    return gateway.strip().lower()


def normalize_reference(reference: str) -> str:
    """Normalize payment reference/intent identifier: trimmed."""
    return reference.strip()


async def has_succeeded_payment(order_id: str) -> bool:
    """True if and only if there is a Payment record in 'succeeded' status for this order.
    Failed, refunded, or pending payments do NOT qualify."""
    return await db.payment.find_first(where={"orderId": order_id, "status": "succeeded"}) is not None


async def get_succeeded_payment(order_id: str) -> Optional[Any]:
    """Retrieve the primary succeeded Payment record for this order, if one exists."""
    return await db.payment.find_first(
        where={"orderId": order_id, "status": "succeeded"},
        order={"createdAt": "asc"},
    )


async def check_reference_uniqueness(gateway: str, reference: str, order_id: str) -> None:
    """Validate that (gateway, reference) is not already used in the database.
    Rejects reuse on a different order or repeated submission on the same order with 409."""
    gw_norm = normalize_gateway(gateway)
    ref_norm = normalize_reference(reference)

    existing = await db.payment.find_first(
        where={
            "gateway": gw_norm,
            "intentId": ref_norm,
        }
    )
    if existing:
        if existing.orderId == order_id:
            raise HTTPException(
                status.HTTP_409_CONFLICT,
                f"Payment reference '{reference}' has already been recorded for this order.",
            )
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            f"Payment reference '{reference}' has already been used for another order.",
        )


async def record_order_paid_at(order_id: str, paid_at: Optional[datetime] = None) -> Optional[datetime]:
    """Idempotently set 'paidAt' on an Order.
    If paidAt is already set on the order, returns the existing timestamp without overwriting.
    If unset, sets paidAt to the given timestamp (or current UTC time)."""
    order = await db.order.find_unique(where={"id": order_id})
    if not order:
        return None

    if getattr(order, "paidAt", None):
        return order.paidAt

    stamp = paid_at or datetime.now(timezone.utc)
    try:
        updated = await db.order.update(
            where={"id": order_id},
            data={"paidAt": stamp},
        )
        return updated.paidAt if updated else stamp
    except Exception:
        # If schema does not have paidAt column in legacy environments, fail gracefully
        return stamp

