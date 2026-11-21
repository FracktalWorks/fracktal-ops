"""
payments.py — payment-intent creation + per-provider webhook receiver.

Two routers (mounted separately in main.py under different prefixes,
matching docs/contracts/orders.md §5's documented shape):
  POST /api/orders/{order_id}/payment-intent
  POST /api/webhooks/payment/{provider}

The webhook route is deliberately one function with a {provider} path
segment rather than a single unparameterized URL that guesses the
gateway from the payload -- each gateway still gets its own explicit,
stable URL to configure on its own dashboard, and fully trusts only its
own signature scheme (app.services.payments.get_provider resolves the
named provider, whose parse_webhook does the actual verification); this
is just avoiding one near-duplicate route function per gateway.
"""

from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Request, status

from app.api.core.db import db
from app.api.routes.auth import get_current_user_optional
from app.services import payments as payments_service

intent_router = APIRouter()
webhook_router = APIRouter()


@intent_router.post("/{order_id}/payment-intent")
async def create_order_payment_intent(
    order_id: str,
    request: Request,
    current_user: Optional[dict] = Depends(get_current_user_optional),
):
    """
    Creates a payment intent (via whichever provider PAYMENT_PROVIDER
    currently names) for an existing Order. Ownership & verification check (Security Issue #478):
    - registered order: owner or staff only.
    - guest order: staff, logged-in matching customer, or verified guest session.
    """
    order = await db.order.find_unique(where={"id": order_id}, include={"customer": True})
    if not order:
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"Order '{order_id}' not found.")
    is_staff = bool(current_user and current_user.get("role") in ("admin", "internal"))
    if order.userId:
        if not is_staff and (not current_user or current_user.get("id") != order.userId):
            raise HTTPException(status.HTTP_403_FORBIDDEN, "You do not have permission to pay this order.")
    else:
        is_authorized = False
        if is_staff:
            is_authorized = True
        elif current_user and current_user.get("role") == "customer":
            caller_email = (current_user.get("email") or "").strip().lower()
            o_email = (getattr(order.customer, "email", None) or getattr(order, "contactEmail", None) or "").strip().lower()
            if caller_email and o_email and caller_email == o_email:
                is_authorized = True
        if not is_authorized and request:
            from app.services.guest_security import is_order_verified_for_request
            is_authorized = is_order_verified_for_request(order_id, request, required_scope="order:view")
        if not is_authorized:
            raise HTTPException(status.HTTP_403_FORBIDDEN, "Verification required to pay this guest order.")
    # After the ownership check, so a non-owner gets 403 and learns nothing
    # about the order's payment state.
    if order.status != "pending_payment":
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            "Order is no longer pending payment."
        )

    return await payments_service.create_payment_intent(order_id)


@webhook_router.post("/payment/{provider}")
async def payment_webhook(provider: str, request: Request):
    """
    The named gateway calls this directly -- no auth dependency, verified
    instead by that provider's own signature scheme. Must read raw bytes
    before any JSON parsing, since every gateway's signature is computed
    over the exact raw payload.
    """
    raw_body = await request.body()
    await payments_service.handle_webhook(provider, raw_body, request.headers)
    return {"status": "ok"}
