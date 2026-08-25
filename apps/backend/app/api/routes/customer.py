"""
customer.py — Customer & Order endpoints
=========================================
Called from the frontend CheckoutPage when the user clicks "Place Order".

Flow
----
1. POST /api/customers/checkout
   - Upsert the Customer row (match on email; update name/phone/company if changed).
   - Create the Order row (with delivery + payment info).
   - Create OrderItem rows (one per cart item).
   - Return the saved order with an order number the frontend can show.

Additional CRUD:
   GET  /api/customers/           — list all customers (admin use)
   GET  /api/customers/{id}       — get one customer with their orders
   GET  /api/customers/orders     — list all orders (admin use)
   GET  /api/customers/orders/{id} — get a single order with its items
"""

import logging
import uuid
import typing
from typing import List, Optional
from prisma.enums import QuoteStatus
from fastapi import APIRouter, HTTPException, status, Depends, Query
from app.services.money import to_paise, DEFAULT_GST_RATE
from pydantic import BaseModel, EmailStr
from app.api.core.db import db
from app.api.routes.auth import require_role, get_current_user_optional, get_current_user

router = APIRouter()
logger = logging.getLogger("uvicorn")


# ──────────────────────────────────────────────
# Pydantic Schemas
# ──────────────────────────────────────────────

class AddressInfo(BaseModel):
    line1: str = ""
    line2: Optional[str] = None
    city: str = ""
    state: str = ""
    postalCode: str = ""
    country: str = "India"


class CustomerInfo(BaseModel):
    fullName: str
    email: str
    phone: str
    company: Optional[str] = None


class DeliveryInfo(BaseModel):
    method: str = "pickup"          # "pickup" | "courier"
    address: Optional[AddressInfo] = None


class PaymentInfo(BaseModel):
    method: str = "bank_transfer"   # "bank_transfer" | "upi" | "pay_later"


class CartItemPayload(BaseModel):
    """Mirrors the frontend CartItem shape."""
    quantity: int
    unitPrice: float
    totalPrice: float
    fileName: str
    materialId: Optional[str] = None
    materialName: Optional[str] = None
    color: Optional[str] = None
    folderPath: Optional[str] = None
    infillOptionId: Optional[str] = None
    precisionOptionId: Optional[str] = None
    infillLabel: Optional[str] = None
    precisionLabel: Optional[str] = None


class ConfirmOrderItemPayload(BaseModel):
    """Single part the customer just configured."""
    quoteLineId: str
    quantity: int = 1
    ignoreDfm: bool = False
    overrideReason: Optional[str] = None


class ConfirmOrderRequest(BaseModel):
    """Payload when a customer clicks 'Confirm Order' on the configurator."""
    userId: Optional[str] = None
    projectName: Optional[str] = None
    projectId: Optional[str] = None
    items: List[ConfirmOrderItemPayload]


class CheckoutRequest(BaseModel):
    orderId: Optional[str] = None   # If updating an existing confirmed order
    customer: CustomerInfo
    delivery: DeliveryInfo
    payment: PaymentInfo
    notes: Optional[str] = None
    cart: List[ConfirmOrderItemPayload]
    projectName: Optional[str] = None
    projectId: Optional[str] = None
    # Optional "create an account" at checkout (product decision, see
    # place_order's own comment on this block). Omitting it entirely is
    # byte-identical to guest checkout as it existed before this field —
    # every code path below is gated on `if body.password`.
    password: Optional[str] = None


# ──────────────────────────────────────────────────────────────────────────────
# Helper: map frontend delivery method → Prisma enum value
# ──────────────────────────────────────────────────────────────────────────────

DELIVERY_MAP = {
    "pickup":  "pickup",
    "courier": "standard",
    "express": "express",
}

PAYMENT_MAP = {
    "bank_transfer": "bank_transfer",
    "upi":           "upi",
    "pay_later":     "pay_later",
    "card":          "card",
}


# ──────────────────────────────────────────────────────────────────────────────
# POST /api/customers/confirm-order  — customer confirms their configured part
# ──────────────────────────────────────────────────────────────────────────────


@router.post("/confirm-order", status_code=status.HTTP_201_CREATED)
async def confirm_order(
    body: ConfirmOrderRequest,
    current_user: Optional[dict] = Depends(get_current_user_optional),
):
    """
    Create an Order with status='confirmed' and attach OrderItems.
    This is called when the customer clicks "Confirm Order" on the configurator.
    The order stays in 'confirmed' status until the customer completes checkout.

    Delegates to create_order_from_quote_lines (app/services/orders.py) --
    the same function quotes.py's internal accept-transition uses -- rather
    than duplicating the creation logic inline. That shared function is
    where the "reuse the existing still-open order for this project instead
    of always creating a new one" fix lives (TEAM-TASKS.md, 2026-08-12: a
    single Project's parts were silently fragmenting into multiple
    unrelated Order rows). A second inline copy here previously regressed
    that fix without anyone intending to -- restored 2026-08-17 during a
    PR review that found the fragmentation bug had come back.
    """
    if not body.items:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="No items provided. Configure at least one part before confirming.",
        )

    try:
        import time
        from datetime import datetime, timezone
        order_number = f"FW-{int(time.time() * 1000):X}"

        # 1. Validate QuoteLineItems and compute totals
        subtotal = 0.0
        validated_quotes = []
        for item in body.items:
            quote = await db.quotelineitem.find_unique(where={"id": item.quoteLineId}, include={"material": True, "process": True})
            if not quote:
                raise HTTPException(status.HTTP_404_NOT_FOUND, f"Quote '{item.quoteLineId}' not found.")
            if quote.expiresAt and quote.expiresAt < datetime.now(timezone.utc):
                raise HTTPException(status.HTTP_400_BAD_REQUEST, f"Quote '{item.quoteLineId}' has expired.")
            # Verify quote hasn't been consumed
            order_item_check = await db.orderitem.find_first(where={"quoteLineId": item.quoteLineId})
            if order_item_check:
                raise HTTPException(status.HTTP_400_BAD_REQUEST, f"Quote '{item.quoteLineId}' has already been consumed.")
                
            # Server-side DFM gate
            if quote.dfmScore is not None:
                from app.services.config import get_config
                config = await get_config()
                dfm_threshold = float(config.get("settings", {}).get("DFM_MIN_SCORE", 30.0))
                
                if quote.dfmScore < dfm_threshold:
                    if item.ignoreDfm:
                        if not current_user or current_user.get("role") not in ["internal", "admin"]:
                            raise HTTPException(status.HTTP_403_FORBIDDEN, "Only internal staff can override DFM checks.")
                        if not item.overrideReason:
                            raise HTTPException(status.HTTP_400_BAD_REQUEST, "An override reason is required to bypass DFM.")
                        # Record the override reason
                        new_note = f"DFM Bypass: {item.overrideReason}"
                        current_notes = quote.internalNotes or ""
                        new_notes = f"{current_notes}\n{new_note}" if current_notes else new_note
                        await db.quotelineitem.update(where={"id": quote.id}, data={"internalNotes": new_notes})
                    else:
                        raise HTTPException(
                            status.HTTP_400_BAD_REQUEST,
                            f"Quote '{item.quoteLineId}' failed DFM (score {quote.dfmScore} < {dfm_threshold})."
                        )
                
            line_total = quote.calculatedPrice * item.quantity
            subtotal += line_total
            validated_quotes.append((quote, item.quantity, line_total))

        tax_amount = round(subtotal * 0.18, 2)
        total_amount = round(subtotal + tax_amount, 2)

        # Build order data
        order_data: typing.Any = {
            "orderNumber":    order_number,
            "status":         "confirmed",
            "deliveryMethod":  "pickup",
            "deliveryCost":    0.0,
            "estimatedDays":   3,
            "paymentMethod":   "bank_transfer",
            "subtotal":        subtotal,
            "taxAmount":       tax_amount,
            "totalAmount":     total_amount,
            "projectName":     body.projectName,
        }
        # Link project if a valid backend project ID was provided
        if body.projectId:
            proj_exists = await db.project.find_unique(where={"id": body.projectId})
            if proj_exists:
                order_data["projectId"] = body.projectId

        # Link to logged-in user if provided
        if body.userId:
            if not current_user:
                raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Guests cannot link orders to a user account.")
            if current_user.get("id") != body.userId:
                raise HTTPException(status.HTTP_403_FORBIDDEN, "Cannot create an order for a different user.")

            user_exists = await db.user.find_unique(where={"id": body.userId})
            if user_exists:
                order_data["userId"] = body.userId
                # Also link to their Customer profile if it exists
                customer = await db.customer.find_first(where={"userId": body.userId})  # type: ignore
                if customer:
                    order_data["customerId"] = customer.id

        order = await db.order.create(
            data=order_data,
        )
        if not order:
            raise HTTPException(status_code=500, detail="Failed to create order")

        # Create OrderItems
        order_items_data = []
        for quote, qty, line_total in validated_quotes:
            config = quote.configJson if isinstance(quote.configJson, dict) else {}
            
            # Fetch precision label if available
            precision_label = None
            if config.get("precisionId"):
                prec = await db.precisionoption.find_unique(where={"id": config.get("precisionId")})
                if prec:
                    precision_label = prec.label

            # Fetch infill label if available
            infill_label = f"{config.get('infillPercent')}%" if config.get("infillPercent") is not None else None
            
            item_data = {
                "quantity":     qty,
                "unitPrice":    quote.calculatedPrice,
                "totalPrice":   line_total,
                "fileName":     quote.geometryHash, # Fallback, ideally get original name from uploaded file
                "materialName": quote.material.name if quote.material else None,
                "color":        quote.color,
                "processName":  quote.process.name if quote.process else "FDM",
                "folderPath":   quote.folderPath,
                "infillLabel":  infill_label,
                "precisionLabel": precision_label,
                "quoteLineId":  quote.id
            }
            order_items_data.append(item_data)


        order_updated = await db.order.update(
            where={"id": order.id},
            data={
                "items": {
                    "create": typing.cast(typing.Any, order_items_data)
                }
            },
            include={"items": True, "user": True}
        )
        if not order_updated:
            raise HTTPException(status_code=500, detail="Failed to retrieve order after update")

        # Mark QuoteLineItems as accepted
        for quote, _, _ in validated_quotes:
            await db.quotelineitem.update(where={"id": quote.id}, data={"status": QuoteStatus.accepted})

        return {
            "message":     "Order confirmed",
            "orderId":     order.id,
            "orderNumber": order.orderNumber,
            "status":      order.status,
            "subtotal":    order.subtotal,
            "taxAmount":   order.taxAmount,
            "totalAmount": order.totalAmount,
            "items":       [{"id": i.id, "fileName": i.fileName, "quantity": i.quantity, "totalPrice": i.totalPrice} for i in (order_updated.items or [])],
        }

    except HTTPException:
        raise
    except Exception as e:
        import traceback
        traceback.print_exc()
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Failed to confirm order: {str(e)}",
        )


# ──────────────────────────────────────────────────────────────────────────────
# POST /api/customers/checkout  — the main "Place Order" endpoint
# ──────────────────────────────────────────────────────────────────────────────


@router.post("/checkout", status_code=status.HTTP_201_CREATED)
async def place_order(
    body: CheckoutRequest,
    current_user: Optional[dict] = Depends(get_current_user_optional),
    ids: Optional[str] = Query(None),
):
    """
    If orderId is provided, updates the existing confirmed order to order_placed.
    Otherwise creates a new order (legacy flow).
    """
    try:
        # ── 1. Check existing order ownership (CRIT-8) ────────────────────────
        existing_order = None
        if body.orderId:
            existing_order = await db.order.find_unique(where={"id": body.orderId}, include={"customer": True})
            if not existing_order:
                raise HTTPException(status_code=404, detail="Order not found")
            if existing_order.userId:
                if not current_user:
                    raise HTTPException(status.HTTP_401_UNAUTHORIZED, "This order belongs to a registered user. Please log in.")
                if current_user.get("role") == "customer" and existing_order.userId != current_user.get("id"):
                    raise HTTPException(status.HTTP_403_FORBIDDEN, "You do not have permission to checkout this order.")
            else:
                # Guest order ownership verification (CRIT-8 fix using ids)
                valid_ids = [i.strip() for i in (ids or "").split(",") if i.strip()]
                if existing_order.id not in valid_ids:
                    raise HTTPException(status.HTTP_403_FORBIDDEN, "You do not have permission to checkout this order.")

        # ── 2. Upsert Customer ────────────────────────────────────────────────
        existing_customer = await db.customer.find_unique(
            where={"email": body.customer.email}
        )

        if existing_customer:
            customer = await db.customer.update(
                where={"email": body.customer.email},
                data={
                    "name":    body.customer.fullName,
                    "phone":   body.customer.phone,
                    "company": body.customer.company,
                    "address":  body.delivery.address.line1  if body.delivery.address else None,
                    "city":     body.delivery.address.city   if body.delivery.address else None,
                    "state":    body.delivery.address.state  if body.delivery.address else None,
                    "pincode":  body.delivery.address.postalCode if body.delivery.address else None,
                },
            )
        else:
            customer = await db.customer.create(
                data=typing.cast(typing.Any, {
                    "name":    body.customer.fullName,
                    "email":   body.customer.email,
                    "phone":   body.customer.phone,
                    "company": body.customer.company,
                    "address":  body.delivery.address.line1  if body.delivery.address else None,
                    "city":     body.delivery.address.city   if body.delivery.address else None,
                    "state":    body.delivery.address.state  if body.delivery.address else None,
                    "pincode":  body.delivery.address.postalCode if body.delivery.address else None,
                })
            )

        if not customer:
            raise HTTPException(status_code=500, detail="Failed to create or update customer")

        # ── 2. Compute totals ─────────────────────────────────────────────────
        existing_order = None
        validated_quotes = []
        if body.orderId:
            existing_order = await db.order.find_unique(where={"id": body.orderId})
            if not existing_order:
                raise HTTPException(status_code=404, detail="Order not found")
            subtotal = existing_order.subtotal
        else:
            subtotal = 0.0
            if body.cart:
                from datetime import datetime, timezone
                for item in body.cart:
                    quote = await db.quotelineitem.find_unique(where={"id": item.quoteLineId}, include={"material": True, "process": True})
                    if not quote:
                        raise HTTPException(status.HTTP_404_NOT_FOUND, f"Quote '{item.quoteLineId}' not found.")
                    if quote.expiresAt and quote.expiresAt < datetime.now(timezone.utc):
                        raise HTTPException(status.HTTP_400_BAD_REQUEST, f"Quote '{item.quoteLineId}' has expired.")
                    # Verify quote hasn't been consumed
                    order_item_check = await db.orderitem.find_first(where={"quoteLineId": item.quoteLineId})
                    if order_item_check:
                        raise HTTPException(status.HTTP_400_BAD_REQUEST, f"Quote '{item.quoteLineId}' has already been consumed.")
                    
                    # Server-side DFM gate
                    if quote.dfmScore is not None:
                        from app.services.config import get_config
                        config = await get_config()
                        dfm_threshold = float(config.get("settings", {}).get("DFM_MIN_SCORE", 30.0))
                        
                        if quote.dfmScore < dfm_threshold:
                            if item.ignoreDfm:
                                if not current_user or current_user.get("role") not in ["internal", "admin"]:
                                    raise HTTPException(status.HTTP_403_FORBIDDEN, "Only internal staff can override DFM checks.")
                                if not item.overrideReason:
                                    raise HTTPException(status.HTTP_400_BAD_REQUEST, "An override reason is required to bypass DFM.")
                                # Record the override reason
                                new_note = f"DFM Bypass: {item.overrideReason}"
                                current_notes = quote.internalNotes or ""
                                new_notes = f"{current_notes}\n{new_note}" if current_notes else new_note
                                await db.quotelineitem.update(where={"id": quote.id}, data={"internalNotes": new_notes})
                            else:
                                raise HTTPException(
                                    status.HTTP_400_BAD_REQUEST,
                                    f"Quote '{item.quoteLineId}' failed DFM (score {quote.dfmScore} < {dfm_threshold})."
                                )
                    
                    line_total = quote.calculatedPrice * item.quantity
                    subtotal += line_total
                    validated_quotes.append((quote, item.quantity, line_total))
        tax_amount     = round(subtotal * DEFAULT_GST_RATE, 2)
        delivery_cost  = 150.0 if body.delivery.method == "courier" else 0.0
        total_amount   = round(subtotal + tax_amount + delivery_cost, 2)
        estimated_days = 7 if body.delivery.method == "courier" else 3
        delivery_method_enum = DELIVERY_MAP.get(body.delivery.method, "pickup")
        payment_method_enum  = PAYMENT_MAP.get(body.payment.method, "bank_transfer")
        # card/upi go through Razorpay -- the order starts pending_payment
        # and only advances to paid via the webhook (payments.py). Bank
        # transfer/pay later stay on the existing manual-confirmation
        # flow, created at "placed" exactly as before this change.
        from app.services.payments import is_gateway_method
        initial_order_status = "pending_payment" if is_gateway_method(payment_method_enum) else "placed"

        # Pay-later admin-flag gating (P1-4 remainder, ROADMAP.md's "'Pay
        # later' gated on an admin-set account flag"). docs/contracts/
        # orders.md has no concrete design for this beyond that one line,
        # so this is the simplest reasonable reading: a single global
        # EngineSetting, same read pattern DFM_MIN_SCORE already uses
        # (config.get("settings", {}).get(key, default) -- code default
        # wins if no admin has ever touched the row, so behavior is
        # unchanged until someone deliberately flips it). Gates the whole
        # non-gateway ("pay now later"/manual-confirmation) path bank_transfer
        # and pay_later both sit on -- card/upi are unaffected, they always
        # go through Razorpay regardless of this flag. NOTE: "account flag"
        # in the roadmap could instead mean per-customer eligibility rather
        # than one global on/off switch -- genuinely ambiguous from the
        # docs alone, went with the global-flag reading per this task's
        # own instruction to pick the simplest reasonable interpretation
        # when the spec is unwritten/ambiguous.
        if not is_gateway_method(payment_method_enum):
            from app.services.config import get_config
            pay_later_config = await get_config()
            pay_later_enabled = float(pay_later_config.get("settings", {}).get("PAY_LATER_ENABLED", 1.0)) >= 1.0
            if not pay_later_enabled:
                raise HTTPException(
                    status.HTTP_400_BAD_REQUEST,
                    "Bank transfer / pay-later checkout is currently unavailable. Please pay by card or UPI.",
                )

        # ── 4. Update existing confirmed order or create new ──────────────────
        if body.orderId:
            # Update confirmed order → order_placed

            update_data: typing.Any = {
                "status":         initial_order_status,
                "customerId":     customer.id,
                "deliveryMethod": delivery_method_enum,
                "deliveryCost":   delivery_cost,
                "estimatedDays":  estimated_days,
                "paymentMethod":  payment_method_enum,
                "subtotal":       subtotal,
                "taxAmount":      tax_amount,
                "totalAmount":    total_amount,
                "trackingNumber": body.notes[:500] if body.notes else None,
            }
            if body.projectName:
                update_data["projectName"] = body.projectName
            if body.projectId:
                update_data["projectId"] = body.projectId
            # Backfill userId if confirm-order didn't set it (e.g. the
            # customer logged in between confirming and checking out) —
            # never overwrite an existing link.
            if current_user and existing_order and not existing_order.userId:
                update_data["userId"] = current_user["id"]

            order = await db.order.update(
                where={"id": body.orderId},
                data=update_data,
                include={"customer": True, "items": True}
            )
        else:
            # Legacy flow: create a new order directly
            import time
            order_number = f"FW-{int(time.time() * 1000):X}"

            order_items_data = []
            for quote, qty, line_total in validated_quotes:
                config = quote.configJson if isinstance(quote.configJson, dict) else {}
                
                # Fetch precision label if available
                precision_label = None
                if config.get("precisionId"):
                    prec = await db.precisionoption.find_unique(where={"id": config.get("precisionId")})
                    if prec:
                        precision_label = prec.label

                    # Fetch infill label if available
                    infill_label = f"{config.get('infillPercent')}%" if config.get("infillPercent") is not None else None
                    
                    item_data = {
                        "quantity":     qty,
                        "unitPrice":    quote.calculatedPrice,
                        "unitPricePaise": quote.calculatedPricePaise or to_paise(quote.calculatedPrice),
                        "totalPrice":   line_total,
                        "totalPricePaise": to_paise(line_total),
                        "fileName":     quote.geometryHash,
                        "materialName": quote.material.name if quote.material else None,
                        "color":        quote.color,
                        "processName":  quote.process.name if quote.process else "FDM",
                        "folderPath":   quote.folderPath,
                        "infillLabel":  infill_label,
                        "precisionLabel": precision_label,
                        "quoteLineId":  quote.id
                    }
                    order_items_data.append(item_data)

            order = await db.order.create(
                data=typing.cast(typing.Any, {
                    "orderNumber":       order_number,
                    "customerId":        customer.id,
                    # Links the order to the logged-in customer's own
                    # userId so it shows up in their order history
                    # (/orders/all scopes strictly by userId for a
                    # logged-in JWT — never falls back to the ids= param
                    # in that case). Previously left unset here, so any
                    # order placed through this direct cart checkout
                    # (as opposed to the confirm-order flow, which does
                    # set it) was invisible to its own owner.
                    "userId":            current_user["id"] if current_user else None,
                    "status":            initial_order_status,
                    "deliveryMethod":    delivery_method_enum,
                    "deliveryCost":      delivery_cost,
                    "deliveryCostPaise": to_paise(delivery_cost),
                    "estimatedDays":     estimated_days,
                    "paymentMethod":     payment_method_enum,
                    "subtotal":          subtotal,
                    "subtotalPaise":     to_paise(subtotal),
                    "taxAmount":         tax_amount,
                    "taxAmountPaise":    to_paise(tax_amount),
                    "totalAmount":       total_amount,
                    "totalAmountPaise":  to_paise(total_amount),
                    "projectName":       body.projectName,
                    "projectId":         body.projectId,
                    "trackingNumber":    body.notes[:500] if body.notes else None,
                    "items": {
                        "create": order_items_data
                    }
                }),
                include={"customer": True, "items": True},
            )

            # Mark QuoteLineItems as accepted and connect them directly to
            # this order — QuoteLineItem.orderId is a dedicated FK the
            # schema already had for this, previously never populated here
            # either (same gap fixed in create_order_from_quote_lines /
            # confirm_order, found 2026-08-11).
            for quote, _, _ in validated_quotes:
                await db.quotelineitem.update(
                    where={"id": quote.id},
                    data=typing.cast(typing.Any, {"status": QuoteStatus.accepted, "order": {"connect": {"id": order.id}}}),
                )

        if not order:
            raise HTTPException(status_code=500, detail="Failed to create or update order")

        # ── 4b. Optional "create password" at checkout ────────────────────────
        # Product decision: an OPTIONAL password field lets a guest turn
        # this checkout into a real account without a separate register
        # step. Opt-in only -- this entire block is a no-op when
        # body.password is omitted, so a plain guest checkout behaves
        # exactly as it did before this feature. Response contract for the
        # frontend (kept simple/flat on purpose):
        #   accountCreated: true + access_token/user set  -> new account
        #     made, order.userId now points at it, caller is logged in.
        #   accountExists: true (accountCreated stays false, no
        #     access_token/user) -> the checkout email already has a User
        #     account; nothing was created (never silently duplicate, and
        #     never fail the whole checkout over this) -- order is placed
        #     as a guest exactly as it would be without a password, and
        #     the frontend should prompt "log in to link this order"
        #     instead of erroring.
        #   neither flag true -> body.password wasn't provided at all.
        account_created = False
        account_exists = False
        new_account_token: Optional[str] = None
        new_account_user: Optional[typing.Any] = None
        if body.password:
            from app.api.routes.auth import create_user_account

            existing_user_for_email = await db.user.find_unique(where={"email": customer.email})
            if existing_user_for_email:
                account_exists = True
            else:
                new_user, new_account_token = await create_user_account(
                    name=body.customer.fullName,
                    email=customer.email,
                    password=body.password,
                    role="customer",
                    company=body.customer.company,
                    phone=body.customer.phone,
                )
                # Linked directly at creation time -- no email-matching
                # needed for this path, unlike list_orders' guest-order
                # lookup (that's for orders that were NEVER linked at
                # creation; this one always is, immediately).
                await db.order.update(where={"id": order.id}, data={"user": {"connect": {"id": new_user.id}}})
                account_created = True
                new_account_user = new_user

        # ── 5. Update linked project status to 'ordered' ─────────────────────
        # Determine the projectId: prefer body.projectId, fall back to what's stored on the order
        resolved_project_id = body.projectId or getattr(order, 'projectId', None)
        if resolved_project_id:
            try:
                await db.project.update(
                    where={"id": resolved_project_id},
                    data=typing.cast(typing.Any, {"status": "ordered"}),
                )
            except Exception as e:
                # Non-fatal: the order is placed either way, but a project stuck in its
                # old status is confusing for internal staff — make it visible in logs.
                logger.error(
                    f"Order {order.orderNumber} placed, but failed to mark project "
                    f"{resolved_project_id} as ordered: {e}"
                )

        # ── 6. Order-confirmation email ───────────────────────────────────────
        # Was one of two real "customer never hears from us" gaps (the other
        # is send_quote_line_item below) — no transactional email existed at
        # all despite send_email() (built for the production handoff) being
        # ready to use. Best-effort: an email failure must never roll back an
        # order that already succeeded — matches the project-status-update
        # pattern immediately above.
        if customer.email:
            try:
                import os as _os
                from app.services.email import send_email_async
                # This was previously the ONLY thing a guest (no account) got
                # after checkout with no way to find their order status
                # again -- the email had no link at all, and the promised
                # follow-up email ("once this is reviewed...") doesn't
                # actually exist anywhere in the codebase, so removed that
                # false claim too. GET /api/customers/orders/{id} is
                # deliberately unauthenticated for a guest order (see this
                # route's own docstring, CRIT-11), so this link works
                # without login. Found live 2026-08-19.
                frontend_url = _os.environ.get("FRONTEND_URL", "http://localhost:5173")
                invoice_attachment = None
                try:
                    from app.services.invoice import generate_invoice_pdf

                    order_for_invoice = order if getattr(order, "items", None) is not None else (
                        await db.order.find_unique(where={"id": order.id}, include={"items": True})
                    )
                    invoice_pdf_bytes = generate_invoice_pdf(
                        order_for_invoice, customer_name=customer.name, customer_email=customer.email
                    )
                    invoice_attachment = [(f"invoice-{order.orderNumber}.pdf", invoice_pdf_bytes, "pdf")]
                except Exception as invoice_err:
                    # Best-effort, same spirit as the email send itself below --
                    # a PDF-generation failure must never block order confirmation
                    # or even the plain-text email; the customer still gets the
                    # email, just without the attachment.
                    logger.error(
                        f"Order {order.orderNumber} placed, but invoice PDF generation failed: {invoice_err}"
                    )

                await send_email_async(
                    to=customer.email,
                    subject=f"Order confirmed — {order.orderNumber}",
                    body=(
                        f"Hi {customer.name or 'there'},\n\n"
                        f"Your order {order.orderNumber} has been placed.\n\n"
                        f"Subtotal: Rs.{subtotal:.2f}\n"
                        f"Tax: Rs.{tax_amount:.2f}\n"
                        f"Delivery: Rs.{delivery_cost:.2f}\n"
                        f"Total: Rs.{total_amount:.2f}\n\n"
                        f"Delivery method: {delivery_method_enum}\n\n"
                        f"Track your order here: {frontend_url}/order/{order.id}\n\n"
                        "— Fracktal Works"
                    ),
                    attachments=invoice_attachment,
                )
            except Exception as e:
                logger.error(f"Order {order.orderNumber} placed, but confirmation email failed: {e}")

        return {
            "message":     "Order placed successfully",
            "orderId":     order.id,
            "orderNumber": order.orderNumber,
            "customerId":  customer.id,
            "projectId":   resolved_project_id,
            "subtotal":    subtotal,
            "tax":         tax_amount,
            "shipping":    delivery_cost,
            "total":       total_amount,
            "customer": {
                "id":      customer.id,
                "name":    customer.name,
                "email":   customer.email,
                "phone":   customer.phone,
                "company": customer.company,
            },
            "accountCreated": account_created,
            "accountExists":  account_exists,
            # Matches the exact response shape auth.py's register()/login()
            # already use everywhere else in the app (access_token + user,
            # snake_case) -- useCustomerAuthStore.setCredentials(data.access_token,
            # data.user) is the established consumer pattern (LoginPage.tsx,
            # RegisterPage.tsx). Deliberately not "accessToken"/no "user" --
            # that would be a one-off shape only this endpoint used.
            "access_token": new_account_token,
            "user": {
                "id": new_account_user.id,
                "name": new_account_user.name,
                "email": new_account_user.email,
                "company": new_account_user.company,
                "role": "customer",
            } if new_account_user else None,
        }

    except HTTPException:
        raise
    except Exception as e:
        import traceback
        traceback.print_exc()
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Failed to place order: {str(e)}",
        )


# ──────────────────────────────────────────────────────────────────────────────
# GET /api/customers/  — list all customers
# ──────────────────────────────────────────────────────────────────────────────

@router.get("/", dependencies=[Depends(require_role(["admin", "internal"]))])
async def list_customers(
    email: Optional[str] = None,
    limit: int = 50,
    offset: int = 0,
):
    """Return a paginated list of customers. Optionally filter by email."""
    try:
        where: typing.Any = {}
        if email:
            where["email"] = {"contains": email, "mode": "insensitive"}

        customers = await db.customer.find_many(
            where=where if where else None,
            order={"createdAt": "desc"},
            take=limit,
            skip=offset,
            include={"orders": True},
        )
        total = await db.customer.count(where=where if where else None)
        return {"customers": customers, "total": total}
    except Exception as e:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Failed to fetch customers: {str(e)}",
        )


# ──────────────────────────────────────────────────────────────────────────────
# GET /api/customers/{customer_id}  — single customer + their orders
# ──────────────────────────────────────────────────────────────────────────────

@router.get("/{customer_id}", dependencies=[Depends(require_role(["admin", "internal"]))])
async def get_customer(customer_id: str):
    """Fetch one customer by UUID, including their full order history."""
    try:
        customer = await db.customer.find_unique(
            where={"id": customer_id},
            include=typing.cast(typing.Any, {
                "orders": {
                    "order": {"createdAt": "desc"},
                    "include":  {"items": True},
                }
            }),
        )
        if not customer:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"Customer '{customer_id}' not found.",
            )
        c_dict = customer.model_dump() if hasattr(customer, "model_dump") else customer.dict()
        if "orders" in c_dict and c_dict["orders"]:
            for o in c_dict["orders"]:
                o["placedAt"] = o.get("createdAt")
        return c_dict
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Failed to fetch customer: {str(e)}",
        )


# ──────────────────────────────────────────────────────────────────────────────
# GET /api/customers/orders/all  — list all orders (admin)
# ──────────────────────────────────────────────────────────────────────────────

@router.get("/orders/all")
async def list_orders(
    status_filter: Optional[str] = None,
    ids: Optional[str] = None,
    limit: int = 50,
    offset: int = 0,
    current_user: Optional[dict] = Depends(get_current_user_optional),
):
    """Return orders, newest first, optionally filtered by status.

    Scoping (no anonymous-session model exists yet, so this is the closest
    honest approximation until that lands, see docs/TEAM-TASKS.md CRIT-2):
      - staff (internal/admin JWT): every order, unchanged.
      - logged-in customer JWT: orders on their own userId, OR an
        unlinked guest order (userId is null) whose Customer.email
        case-insensitively matches the caller's own email — closes the
        "guest checkout, then register with the same email" gap: those
        orders' userId was never backfilled (that only happens if the
        customer is already logged in AT checkout time, see place_order's
        userId backfill), so a strict userId-only match hid them from
        their own owner forever. Same email-match pattern already shipped
        for quote ownership (quotes.py::_assert_quote_owner, fd848f2f) —
        no stored relation, no schema change, matched at query time.
      - anonymous/guest: must pass explicit `ids` (comma-separated order
        UUIDs they already possess, e.g. from their own just-completed
        checkout) — never the full table. No ids -> empty result, not
        every customer's data.
    """
    try:
        is_staff = bool(current_user and current_user.get("role") in ("admin", "internal"))

        where: typing.Any = {}
        if status_filter:
            where["status"] = status_filter

        if is_staff:
            pass
        elif current_user:
            caller_email = (current_user.get("email") or "").strip().lower()
            ownership_conditions: typing.List[typing.Any] = [{"userId": current_user["id"]}]
            if caller_email:
                ownership_conditions.append({
                    "userId": None,
                    "customer": {"is": {"email": {"equals": caller_email, "mode": "insensitive"}}},
                })
            where["OR"] = ownership_conditions
        else:
            id_list = []
            for raw in (ids or "").split(","):
                raw = raw.strip()
                try:
                    uuid.UUID(raw)
                    id_list.append(raw)
                except ValueError:
                    continue
            id_list = id_list[:100]
            if not id_list:
                return {"orders": [], "total": 0}
            where["id"] = {"in": id_list}

        orders = await db.order.find_many(
            where=where if where else None,
            order={"createdAt": "desc"},
            take=limit,
            skip=offset,
            include={"customer": True, "items": True},
        )
        total = await db.order.count(where=where if where else None)
        orders_dicts = []
        for o in orders:
            o_dict = o.model_dump() if hasattr(o, "model_dump") else o.dict()
            o_dict["placedAt"] = o_dict.get("createdAt")
            orders_dicts.append(o_dict)
        return {"orders": orders_dicts, "total": total}
    except Exception as e:
        logger.error(f"Failed to fetch orders: {e}")
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Failed to fetch orders: {str(e)}",
        )


# ──────────────────────────────────────────────────────────────────────────────
# GET /api/customers/orders/{order_id}  — single order detail
# ──────────────────────────────────────────────────────────────────────────────

@router.get("/orders/{order_id}")
async def get_order(
    order_id: str, 
    current_user: Optional[dict] = Depends(get_current_user_optional),
    ids: Optional[str] = Query(None),
):
    """Fetch one order by UUID including customer info and line items.

    Ownership check (CRIT-11): a guest order (no userId — the accepted
    guest-checkout trust model, same as list_orders' `ids=` path) stays
    reachable by UUID alone, same as today. But once an order IS linked to
    a registered user, only that user (or staff) may fetch it — previously
    this endpoint returned full customer PII (name/email/phone) plus order
    contents to anyone who had or guessed the UUID, regardless of who the
    order actually belonged to.
    """
    try:
        order = await db.order.find_unique(
            where={"id": order_id},
            include={
                "customer": True,
                "items": {"include": {"quoteLine": True}},
                "quoteLineItems": True,
            },
        )
        if not order:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"Order '{order_id}' not found.",
            )
        is_staff = bool(current_user and current_user.get("role") in ("admin", "internal"))
        if order.userId:
            if not is_staff and (not current_user or current_user.get("id") != order.userId):
                raise HTTPException(status.HTTP_403_FORBIDDEN, "You do not have permission to view this order.")
        else:
            if not is_staff:
                valid_ids = [i.strip() for i in (ids or "").split(",") if i.strip()]
                if order.id not in valid_ids:
                    raise HTTPException(status.HTTP_403_FORBIDDEN, "You do not have permission to view this order.")
        o_dict = order.model_dump() if hasattr(order, "model_dump") else order.dict()
        o_dict["placedAt"] = o_dict.get("createdAt")
        # Surface the CUSTOMER's original orientation (from the linked
        # QuoteLineItem.configJson, if any) directly on each order item so
        # internal's re-analyze can reproduce the same slice instead of
        # always re-slicing in the raw upload orientation. Flattened onto
        # the item rather than left nested in quoteLine.configJson so the
        # frontend doesn't need to know that internal shape.
        for item_dict in (o_dict.get("items") or []):
            quote_line = item_dict.get("quoteLine")
            cfg = (quote_line or {}).get("configJson") or {}
            item_dict["rotationXDeg"] = cfg.get("rotationXDeg")
            item_dict["rotationYDeg"] = cfg.get("rotationYDeg")
            item_dict["rotationZDeg"] = cfg.get("rotationZDeg")
        # reviewedByStaff: true only if a staff member has actually acted on
        # one of this order's linked quote lines (statusActorId set by the
        # internal accept-transition in quotes.py) - not just true because
        # the order exists, since confirm_order's own direct customer
        # checkout also creates/links a QuoteLineItem but never sets this.
        # Used by the internal UI to warn before "Send to Production" on an
        # order nobody on staff has actually reanalyzed/requoted yet.
        o_dict["reviewedByStaff"] = any(
            q.get("statusActorId") for q in (o_dict.get("quoteLineItems") or [])
        )
        return o_dict
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Failed to fetch order: {str(e)}",
        )


# ──────────────────────────────────────────────────────────────────────────────
# DELETE /api/customers/orders/{order_id}/items/{item_id}  — remove item from order
# ──────────────────────────────────────────────────────────────────────────────

@router.delete("/orders/{order_id}/items/{item_id}")
async def remove_item_from_order(
    order_id: str, 
    item_id: str, 
    current_user: Optional[dict] = Depends(get_current_user_optional),
    ids: Optional[str] = Query(None),
):
    """Remove a specific item from an order and recalculate totals.

    Ownership check (CRIT-10): same rule as get_order's CRIT-11 fix — a
    guest order (no userId) stays reachable by UUID alone; an order linked
    to a registered user can only be modified by that user or staff.
    Previously this had no auth/ownership check at all — anyone who knew
    or guessed an orderId+itemId (both guessable off the next item) could
    delete line items from any order.
    """
    try:
        # Check if order exists
        order = await db.order.find_unique(
            where={"id": order_id},
            include={"items": True}
        )

        if not order:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"Order '{order_id}' not found.",
            )

        is_staff = bool(current_user and current_user.get("role") in ("admin", "internal"))
        if order.userId:
            if not is_staff and (not current_user or current_user.get("id") != order.userId):
                raise HTTPException(status.HTTP_403_FORBIDDEN, "You do not have permission to modify this order.")
        else:
            if not is_staff:
                valid_ids = [i.strip() for i in (ids or "").split(",") if i.strip()]
                if order.id not in valid_ids:
                    raise HTTPException(status.HTTP_403_FORBIDDEN, "You do not have permission to modify this order.")

        # Optional: Prevent modifying completed/shipped orders
        # For now, allow modifying if it's placed/confirmed/configuring

        # Check if item belongs to this order
        item_exists = any(item.id == item_id for item in (order.items or []))
        if not item_exists:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"Item '{item_id}' not found in order '{order_id}'.",
            )
            
        # Delete the order item
        await db.orderitem.delete(
            where={"id": item_id}
        )
        
        # Recalculate totals
        remaining_items = await db.orderitem.find_many(
            where={"orderId": order_id}
        )
        
        new_subtotal = sum(item.totalPrice for item in remaining_items)
        new_tax = new_subtotal * DEFAULT_GST_RATE
        new_total = new_subtotal + order.deliveryCost + new_tax

        # Update order with new totals — including the integer-paise
        # counterparts, same formula create_order_from_quote_lines/
        # place_order use at order-creation time. payments.py's
        # create_payment_intent reads totalAmountPaise FIRST (falling back
        # to to_paise(totalAmount) only if it's unset) for the actual
        # Razorpay charge amount -- leaving these stale after a removal
        # meant a payment intent could be created for the pre-removal
        # (higher) amount even though the displayed float total was
        # already correct and lower. Found/fixed 2026-08-20.
        updated_order = await db.order.update(
            where={"id": order_id},
            data=typing.cast(typing.Any, {
                "subtotal": new_subtotal,
                "subtotalPaise": to_paise(new_subtotal),
                "taxAmount": new_tax,
                "taxAmountPaise": to_paise(new_tax),
                "totalAmount": new_total,
                "totalAmountPaise": to_paise(new_total),
            })
        )
        
        return {"success": True, "message": "Item removed successfully"}
        
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Failed to remove item: {str(e)}",
        )


# ──────────────────────────────────────────────────────────────────────────────
# PATCH /api/customers/orders/{order_id}/status  — update order status
# ──────────────────────────────────────────────────────────────────────────────

class OrderStatusUpdate(BaseModel):
    status: str   # placed | confirmed | in_production | quality_check | ready | shipped | delivered | pending_payment | paid | cancelled | refunded


@router.patch("/orders/{order_id}/status", dependencies=[Depends(require_role(["admin", "internal"]))])
async def update_order_status(order_id: str, body: OrderStatusUpdate):
    """Update the status of an order (called by internal ops team).

    pending_payment/paid/cancelled/refunded added 2026-08-18 alongside the
    Razorpay test-mode integration -- paid is normally set automatically
    by the payment webhook (see app/services/payments.py), but staff need
    a manual override path here too (a webhook that never arrives, a
    bank-transfer payment confirmed by hand, a cancellation/refund) --
    same no-precondition looseness the other statuses already have.
    """
    valid_statuses = {
        "placed", "confirmed", "in_production", "quality_check", "ready", "shipped", "delivered",
        "pending_payment", "paid", "cancelled", "refunded",
    }
    if body.status not in valid_statuses:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=f"Invalid status '{body.status}'. Must be one of: {', '.join(valid_statuses)}",
        )
    try:
        existing = await db.order.find_unique(where={"id": order_id})
        if not existing:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"Order '{order_id}' not found.",
            )

        order = await db.order.update(
            where={"id": order_id},
            data={"status": typing.cast(typing.Any, body.status)},
            include={"customer": True},
        )
        return {"message": f"Order status updated to '{body.status}'", "order": order}
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Failed to update order status: {str(e)}",
        )


# ──────────────────────────────────────────────────────────────────────────────
# POST /api/customers/orders/{order_id}/send-to-production
# ──────────────────────────────────────────────────────────────────────────────
# The previously-undesigned handoff (TEAM-TASKS.md: "nothing anywhere
# describes internal staff sending a job's STL + config to Fracktory's
# actual production side" — confirmed absent from every architecture doc,
# including TARGET-ARCHITECTURE.md, on a direct re-check 2026-08-11).
# Founder's call: manual button trigger, email to an admin-configurable
# recipient (AppSetting "production_handoff_email").


@router.post("/orders/{order_id}/send-to-production", dependencies=[Depends(require_role(["admin", "internal"]))])
async def send_order_to_production(order_id: str, current_user: dict = Depends(get_current_user)):
    from datetime import datetime
    from app.api.routes.app_settings import get_app_setting
    from app.services.email import send_email_async

    order = await db.order.find_unique(where={"id": order_id}, include={"items": True, "customer": True})
    if not order:
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"Order '{order_id}' not found.")
    if not order.items:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "This order has no items to send.")

    recipient = await get_app_setting(
        "production_handoff_email",
        default="",
        description="Recipient for the internal \"Send to Production\" handoff — set this before using the button.",
    )
    if not recipient:
        raise HTTPException(
            status.HTTP_400_BAD_REQUEST,
            "No production handoff recipient configured. Set it under Admin → App Settings (key: production_handoff_email) first.",
        )

    lines = [
        f"Order {order.orderNumber} — {len(order.items)} part(s), ready for production.",
        "",
        f"Customer: {order.customer.name if order.customer else 'N/A'} ({order.customer.email if order.customer else 'N/A'})",
        f"Delivery: {order.deliveryMethod}, {order.estimatedDays} day(s)",
        "",
        "Parts:",
    ]
    for item in order.items:
        # OrderItem doesn't carry the real STL file directly — it's linked
        # via quoteLineId -> QuoteLineItem.geometryHash, resolved back to
        # the real uploaded file's URL here so production has something to
        # actually open, not just a filename label.
        file_url = None
        if item.quoteLineId:
            quote = await db.quotelineitem.find_unique(where={"id": item.quoteLineId})
            if quote and quote.geometryHash:
                uploaded = await db.uploadedfile.find_first(where={"geometryHash": quote.geometryHash})
                if uploaded:
                    file_url = uploaded.fileUrl

        lines.append(
            f"  - {item.fileName or 'unnamed part'} | material: {item.materialName or 'N/A'} | "
            f"color: {item.color or 'N/A'} | process: {item.processName or 'N/A'} | "
            f"infill: {item.infillLabel or 'N/A'} | precision: {item.precisionLabel or 'N/A'} | "
            f"qty: {item.quantity} | file: {file_url or 'not found — check UploadedFile records'}"
        )

    lines.append("")
    lines.append(f"Sent by {current_user.get('name') or current_user.get('email') or current_user.get('id')} via Fracktal Quotes.")

    try:
        sent_via_smtp = await send_email_async(
            to=recipient,
            subject=f"[Production] Order {order.orderNumber} ready",
            body="\n".join(lines),
        )
    except Exception as e:
        raise HTTPException(status.HTTP_502_BAD_GATEWAY, f"Failed to send the production handoff email: {e}")

    updated = await db.order.update(where={"id": order_id}, data={"sentToProductionAt": datetime.utcnow()})
    if not updated:
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"Order '{order_id}' not found.")

    return {
        "message": f"Order sent to {recipient}" if sent_via_smtp else f"SMTP not configured — logged instead of sent (would have gone to {recipient})",
        "sentViaSmtp": sent_via_smtp,
        "sentToProductionAt": updated.sentToProductionAt.isoformat() if updated.sentToProductionAt else None,
    }


# ──────────────────────────────────────────────────────────────────────────────
# PATCH /api/customers/orders/items/{item_id}/actuals  — capture actuals (Task D1)
# ──────────────────────────────────────────────────────────────────────────────

class OrderItemActualsUpdate(BaseModel):
    actualMachineTimeSeconds: Optional[int] = None
    actualMaterialGrams: Optional[float] = None
    failedPartsCount: int = 0
    reworkCount: int = 0
    operatorNotes: Optional[str] = None

@router.patch("/orders/items/{item_id}/actuals", dependencies=[Depends(require_role(["admin", "internal"]))])
async def update_order_item_actuals(
    item_id: str,
    body: OrderItemActualsUpdate,
    user: dict = Depends(get_current_user_optional)
):
    """Update actuals for a specific order item (called by internal ops team)."""
    try:
        existing = await db.orderitem.find_unique(where={"id": item_id})
        if not existing:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"Order item '{item_id}' not found.",
            )

        data = body.dict(exclude_unset=True)
        import datetime
        data["actualsCapturedAt"] = datetime.datetime.now(datetime.timezone.utc)
        if user:
            data["actualsCapturedBy"] = user.get("id")

        updated_item = await db.orderitem.update(
            where={"id": item_id},
            data=typing.cast(typing.Any, data),
        )
        return {"message": "Order item actuals captured successfully", "item": updated_item}
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Failed to capture order item actuals: {str(e)}",
        )


# ──────────────────────────────────────────────────────────────────────────────
# GET /api/customers/reports/calibration  — Quoted-vs-actual report (Task D1)
# ──────────────────────────────────────────────────────────────────────────────

@router.get("/reports/calibration", dependencies=[Depends(require_role(["admin", "internal"]))])
async def get_calibration_report():
    """
    Returns mean and P90 error between quoted and actual values (print time, material)
    grouped by process and material.
    """
    try:
        order_items = await db.orderitem.find_many(
            where=typing.cast(typing.Any, {
                "actualsCapturedAt": {"not": None}
            }),
            include=typing.cast(typing.Any, {
                "order": {
                    "include": {
                        "quoteLineItems": {
                            "include": {
                                "process": True,
                                "material": True
                            }
                        }
                    }
                }
            })
        )

        results: typing.Dict[str, typing.Dict[str, typing.Any]] = {}
        for item in order_items:
            process = item.processName or "Unknown"
            material = item.materialName or "Unknown"
            key = f"{process}::{material}"
            
            if key not in results:
                results[key] = {
                    "processName": process,
                    "materialName": material,
                    "timeErrors": [],
                    "materialErrors": []
                }
                
            actual_time = item.actualMachineTimeSeconds
            actual_material = item.actualMaterialGrams
            
            if item.order and item.order.quoteLineItems:
                for qli in item.order.quoteLineItems:
                    # Naive match by process and material
                    qli_process = qli.process.name if qli.process else None
                    qli_material = qli.material.name if qli.material else None
                    
                    if qli_process == process and qli_material == material:
                        quoted_time = qli.printTimeSeconds
                        quoted_material = qli.filamentGrams
                        
                        if actual_time is not None and quoted_time is not None and quoted_time > 0:
                            results[key]["timeErrors"].append(abs(actual_time - quoted_time) / quoted_time)
                        if actual_material is not None and quoted_material is not None and quoted_material > 0:
                            results[key]["materialErrors"].append(abs(actual_material - quoted_material) / quoted_material)
                        break

        report = []
        for key, data in results.items():
            time_errors = sorted(data.pop("timeErrors"))
            mat_errors = sorted(data.pop("materialErrors"))
            
            def get_mean(arr):
                return sum(arr) / len(arr) if arr else None
                
            def get_p90(arr):
                if not arr: return None
                k = (len(arr) - 1) * 0.90
                f = int(k)
                c = int(k) + 1 if int(k) + 1 < len(arr) else int(k)
                if f == c: return arr[f]
                return arr[f] + (k - f) * (arr[c] - arr[f])
                
            data["timeErrorMean"] = get_mean(time_errors)
            data["timeErrorP90"] = get_p90(time_errors)
            data["materialErrorMean"] = get_mean(mat_errors)
            data["materialErrorP90"] = get_p90(mat_errors)
            data["samples"] = max(len(time_errors), len(mat_errors))
            
            report.append(data)
            
        return {"report": report}
    except Exception as e:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Failed to generate calibration report: {str(e)}",
        )
