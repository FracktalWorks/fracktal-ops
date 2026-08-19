"""
payments.py — payment-intent creation + Razorpay webhook receiver.

Two routers (mounted separately in main.py under different prefixes,
matching docs/contracts/orders.md §5's documented shape):
  POST /api/orders/{order_id}/payment-intent
  POST /api/webhooks/payment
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
    current_user: Optional[dict] = Depends(get_current_user_optional),
):
    """
    Creates a Razorpay payment intent for an existing Order. Ownership
    check mirrors GET /api/customers/orders/{order_id} (CRIT-11): a guest
    order (no userId) stays reachable by UUID alone; once linked to a
    registered user, only that user or staff may pay it.
    """
    order = await db.order.find_unique(where={"id": order_id})
    if not order:
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"Order '{order_id}' not found.")
    if order.userId:
        is_staff = bool(current_user and current_user.get("role") in ("admin", "internal"))
        if not is_staff and (not current_user or current_user.get("id") != order.userId):
            raise HTTPException(status.HTTP_403_FORBIDDEN, "You do not have permission to pay this order.")

    return await payments_service.create_payment_intent(order_id)


@webhook_router.post("/payment")
async def razorpay_webhook(request: Request):
    """
    Razorpay calls this directly -- no auth dependency, verified instead
    by the signature header. Must read raw bytes before any JSON parsing,
    since the signature is computed over the exact raw payload.
    """
    raw_body = await request.body()
    signature = request.headers.get("X-Razorpay-Signature", "")
    await payments_service.handle_webhook(raw_body, signature)
    return {"status": "ok"}
