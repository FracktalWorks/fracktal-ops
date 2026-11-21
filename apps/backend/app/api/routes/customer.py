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
import inspect
from app.services.checkout_mode import review_before_payment
from app.services.file_links import StoredFileUrl
from app.services.project_lifecycle import settle_project_after_order
from app.services.project_names import project_display_name
from typing import List, Optional
from pydantic import BaseModel, EmailStr, Field
from fastapi import APIRouter, HTTPException, status, Depends, Request
from app.api.core.db import db
from app.api.routes.auth import get_current_user_optional, require_role, get_current_user
from app.services.money import to_paise, DEFAULT_GST_RATE, compute_shipping_price
from app.services.workflow_service import allowed_next_order_statuses
from app.services.production_gate import has_succeeded_payment, production_block_reason
from app.services.email_claims import email_claim_window, may_claim_by_email
from app.services.guest_security import (
    mask_order_response,
    create_guest_verify_token,
    verify_guest_verify_token,
    create_guest_session_token,
    verify_guest_session_token,
    is_order_verified_for_request,
    check_verify_request_rate_limit,
    check_confirm_attempt_rate_limit,
    GUEST_SESSION_TOKEN_TTL,
)
from app.services.workflow_service import validate_order_transition
from prisma import Json
from prisma.enums import OrderStatus
from app.services.order_drafts import has_parts, prices_expired_at
from app.services.review_stage import review_stage
from app.services.dfm_findings import summarize as summarize_dfm
from app.services.file_names import resolve_file_names
from app.api.core.errors import server_error
from app.services.customer_snapshot import (
    normalize_customer_email,
    build_order_customer_snapshot,
    resolve_order_customer_identity,
)

router = APIRouter()


def order_display_name(order: typing.Any) -> str:
    """The project name to show on an order: the stored one if the customer
    named it, else one built from its parts -- never empty or "Project 7"."""
    items = getattr(order, "items", None) or []
    return project_display_name(
        getattr(order, "projectName", None),
        [getattr(i, "fileName", None) for i in items],
        getattr(order, "createdAt", None),
    )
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
    # EmailStr, not str -- was accepting any string at all server-side (the
    # only real validation was client-side JS in CheckoutPage.tsx, trivially
    # bypassed by any direct API call). A garbage email here silently breaks
    # every downstream notification for that order with no way to recover
    # it. Found live 2026-09-02; EmailStr was already imported in this file
    # and used elsewhere (auth.py) but never actually applied here.
    email: EmailStr
    phone: str
    company: Optional[str] = None


class DeliveryInfo(BaseModel):
    method: str = "pickup"          # "pickup" | "courier"
    address: Optional[AddressInfo] = None


class PaymentInfo(BaseModel):
    method: str = "bank_transfer"   # "bank_transfer" | "upi" | "pay_later"


class ConfirmOrderItemPayload(BaseModel):
    """Single part the customer just configured."""
    quoteLineId: str
    quantity: int = 1
    ignoreDfm: bool = False
    overrideReason: Optional[str] = None
    # "Ask an engineer about this part" (#379): the customer's question,
    # shown to staff on the order item.
    customerNote: Optional[str] = Field(None, max_length=1000)


class ReviewItemPayload(BaseModel):
    """A part that could not be priced automatically, submitted for review."""
    fileUrl: StoredFileUrl
    fileName: str = Field(..., min_length=1, max_length=255)
    quantity: int = Field(1, ge=1, le=999)
    materialName: Optional[str] = Field(None, max_length=200)
    color: Optional[str] = Field(None, max_length=100)
    infillPercent: Optional[int] = Field(None, ge=0, le=100)
    reason: Optional[str] = Field(None, max_length=1500)


class ConfirmOrderRequest(BaseModel):
    """Payload when a customer clicks 'Confirm Order' on the configurator."""
    userId: Optional[str] = None
    projectName: Optional[str] = None
    projectId: Optional[str] = None
    items: List[ConfirmOrderItemPayload] = []
    # Review before payment only: parts with no automatic price.
    reviewItems: List[ReviewItemPayload] = []
    createNewOrder: bool = False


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


def _sum_existing_order_weight_grams(order_items) -> float:
    """Total pre-print weight (grams) across an existing Order's items, via
    each OrderItem's linked QuoteLineItem.filamentGrams -- OrderItem itself
    has no pre-print weight field, only the post-print actualMaterialGrams.
    A missing link or missing weight contributes 0, not an error: a
    data-quality gap here should undercharge shipping, never block
    checkout. Pure/plain-data so it's directly unit-testable without
    mocking the DB client."""
    return sum(
        (oi.quoteLine.filamentGrams or 0.0) * oi.quantity
        for oi in order_items
        if oi.quoteLine
    )


def _sum_cart_weight_grams(cart_items, quote_lines) -> float:
    """Same as _sum_existing_order_weight_grams, for the pre-creation cart
    path -- cart_items carry the checkout-time quantity (ConfirmOrderItemPayload),
    quote_lines the already-fetched QuoteLineItem rows for those ids."""
    weights_by_id = {ql.id: (ql.filamentGrams or 0.0) for ql in quote_lines}
    return sum(
        weights_by_id.get(item.quoteLineId, 0.0) * item.quantity
        for item in cart_items
    )


# ──────────────────────────────────────────────────────────────────────────────
# POST /api/customers/confirm-order  — customer confirms their configured part
# ──────────────────────────────────────────────────────────────────────────────


@router.post("/confirm-order", status_code=status.HTTP_201_CREATED)
async def confirm_order(
    body: ConfirmOrderRequest,
    current_user: Optional[dict] = Depends(get_current_user_optional),
):
    """
    Create an Order with status='model_confirmed' and attach OrderItems.
    This is called when the customer clicks "Confirm Order" on the configurator.
    The order stays 'model_confirmed' until the customer completes checkout --
    distinct from 'quote_approved' (customer approved a staff quote) and
    'confirmed' (staff confirmed a placed order), #321.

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
    # Review before payment (services/checkout_mode.py): every part goes to
    # our engineers in one order -- flagged and unpriced ones included.
    for_review = await review_before_payment()
    if body.reviewItems and not for_review:
        raise HTTPException(
            status.HTTP_400_BAD_REQUEST,
            "Parts without a price can't be ordered directly. Send them for manual review.",
        )
    if not body.items and not body.reviewItems:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="No items provided. Configure at least one part before confirming.",
        )

    any_override_requested = any(item.ignoreDfm for item in body.items)
    if any_override_requested:
        if not current_user or current_user.get("role") not in ["internal", "admin"]:
            raise HTTPException(status.HTTP_403_FORBIDDEN, "Only internal staff can override DFM checks.")
        override_reasons = [item.overrideReason for item in body.items if item.ignoreDfm and item.overrideReason]
        if not override_reasons:
            raise HTTPException(status.HTTP_400_BAD_REQUEST, "An override reason is required to bypass DFM.")

    if body.userId:
        if not current_user:
            raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Guests cannot link orders to a user account.")
        if current_user.get("role") == "customer" and current_user.get("id") != body.userId:
            raise HTTPException(status.HTTP_403_FORBIDDEN, "Cannot create an order for a different user.")

    try:
        from app.services.orders import create_order_from_quote_lines

        result = await create_order_from_quote_lines(
            [item.quoteLineId for item in body.items],
            project_id=body.projectId,
            user_id=body.userId,
            project_name=body.projectName,
            allow_dfm_override=any_override_requested,
            dfm_override_reason=(
                next((item.overrideReason for item in body.items if item.ignoreDfm and item.overrideReason), None)
            ),
            reuse_confirmed_order_for_project=not body.createNewOrder,
            for_review=for_review,
            review_items=[i.model_dump() for i in body.reviewItems],
            customer_notes={i.quoteLineId: i.customerNote.strip() for i in body.items if i.customerNote and i.customerNote.strip()},
        )
        order_updated = result["order"]

        return {
            "message":     "Order confirmed",
            "orderId":     result["orderId"],
            "orderNumber": result["orderNumber"],
            "status":      "model_confirmed",
            "subtotal":    result["subtotal"],
            "taxAmount":   result["taxAmount"],
            "totalAmount": result["totalAmount"],
            "items":       [{"id": i.id, "fileName": i.fileName, "quantity": i.quantity, "totalPrice": i.totalPrice} for i in (order_updated.items or [])],
        }

    except HTTPException:
        raise
    except Exception:
        import traceback
        traceback.print_exc()
        raise server_error(500, "Failed to confirm order")


# ──────────────────────────────────────────────────────────────────────────────
# POST /api/customers/checkout  — the main "Place Order" endpoint
# ──────────────────────────────────────────────────────────────────────────────


@router.post("/checkout", status_code=status.HTTP_201_CREATED)
async def place_order(
    body: CheckoutRequest,
    current_user: Optional[dict] = Depends(get_current_user_optional),
):
    """
    If orderId is provided, updates the existing confirmed order to order_placed.
    Otherwise creates a new order (legacy flow).
    """
    try:
        # ── 1. Check existing order ownership (CRIT-8) ────────────────────────
        existing_order = None
        if body.orderId:
            # items/quoteLine included for the real weight-based shipping
            # calculation below (step 3) -- OrderItem itself has no
            # pre-print weight field, only the linked QuoteLineItem does.
            existing_order = await db.order.find_unique(
                where={"id": body.orderId},
                include={"items": {"include": {"quoteLine": True}}},
            )
            if not existing_order:
                raise HTTPException(status_code=404, detail="Order not found")
            if existing_order.userId:
                if not current_user:
                    raise HTTPException(status.HTTP_401_UNAUTHORIZED, "This order belongs to a registered user. Please log in.")
                if current_user.get("role") == "customer" and existing_order.userId != current_user.get("id"):
                    raise HTTPException(status.HTTP_403_FORBIDDEN, "You do not have permission to checkout this order.")

        # ── 2. Safe Customer & Snapshot Handling (Issue #448) ─────────────────
        normalized_email = normalize_customer_email(body.customer.email)

        # Authenticated checkout protection: a logged-in customer may not submit
        # a different email address to alter or claim another customer's profile.
        is_staff = bool(current_user and current_user.get("role") in ("admin", "internal"))
        if current_user and not is_staff:
            caller_email = normalize_customer_email(current_user.get("email") or "")
            if caller_email and normalized_email != caller_email:
                raise HTTPException(
                    status_code=status.HTTP_403_FORBIDDEN,
                    detail="Logged-in users cannot check out under a different email address.",
                )

        existing_customer = None
        if hasattr(db, "customer"):
            find_res = None
            if hasattr(db.customer, "find_first"):
                res = db.customer.find_first(
                    where={"email": {"equals": normalized_email, "mode": "insensitive"}}
                )
                if inspect.isawaitable(res):
                    find_res = await res
            if find_res is None and hasattr(db.customer, "find_unique"):
                res_uniq = db.customer.find_unique(where={"email": normalized_email})
                if inspect.isawaitable(res_uniq):
                    find_res = await res_uniq
            existing_customer = find_res

        if existing_customer:
            customer = existing_customer
            if current_user:
                # An authenticated user is checking out under their own email;
                # they are authorized to update their own Customer profile.
                customer = await db.customer.update(
                    where={"id": existing_customer.id},
                    data={
                        "name":    body.customer.fullName.strip() if body.customer.fullName else existing_customer.name,
                        "phone":   body.customer.phone.strip() if body.customer.phone else existing_customer.phone,
                        "company": body.customer.company.strip() if body.customer.company else existing_customer.company,
                        "address":  body.delivery.address.line1.strip() if body.delivery.address and body.delivery.address.line1 else existing_customer.address,
                        "city":     body.delivery.address.city.strip() if body.delivery.address and body.delivery.address.city else existing_customer.city,
                        "state":    body.delivery.address.state.strip() if body.delivery.address and body.delivery.address.state else existing_customer.state,
                        "pincode":  body.delivery.address.postalCode.strip() if body.delivery.address and body.delivery.address.postalCode else existing_customer.pincode,
                    },
                )
            else:
                # Unauthenticated guest checkout: DO NOT overwrite existing Customer profile!
                # The guest-submitted details will be stored exclusively on the immutable Order snapshot.
                pass
        else:
            customer = await db.customer.create(
                data=typing.cast(typing.Any, {
                    "name":    body.customer.fullName.strip() if body.customer.fullName else "",
                    "email":   normalized_email,
                    "phone":   body.customer.phone.strip() if body.customer.phone else None,
                    "company": body.customer.company.strip() if body.customer.company else None,
                    "address":  body.delivery.address.line1.strip() if body.delivery.address and body.delivery.address.line1 else None,
                    "city":     body.delivery.address.city.strip() if body.delivery.address and body.delivery.address.city else None,
                    "state":    body.delivery.address.state.strip() if body.delivery.address and body.delivery.address.state else None,
                    "pincode":  body.delivery.address.postalCode.strip() if body.delivery.address and body.delivery.address.postalCode else None,
                })
            )

        if not customer:
            raise HTTPException(status_code=500, detail="Failed to create or update customer")

        # Build immutable customer and delivery snapshot for the order
        order_snapshot = build_order_customer_snapshot(
            customer_input=body.customer,
            delivery_input=body.delivery,
            normalized_email=normalized_email,
        )

        # ── 3. Map enums / shared delivery figures ──────────────────────────────
        # Real, weight-based delivery cost (money.py's compute_shipping_price,
        # the exact same formula pricing_engine.py already shows the customer
        # per-part during configuration) instead of an unrelated flat ₹150 --
        # three disconnected shipping numbers were found live across this
        # codebase (here, quotes.py's QuoteLineItemCreate default, and
        # InternalQuoteBuilder.tsx), only pricing_engine.py's was ever
        # calibrated. Weight comes from whichever items are actually in
        # THIS order -- correct whether that's 1 part or N, since each
        # order still gets exactly one real shipment regardless of how many
        # parts it contains.
        if body.delivery.method == "courier":
            if existing_order:
                total_weight_grams = _sum_existing_order_weight_grams(existing_order.items)
            elif body.cart:
                cart_quote_lines = await db.quotelineitem.find_many(
                    where={"id": {"in": [item.quoteLineId for item in body.cart]}}
                )
                total_weight_grams = _sum_cart_weight_grams(body.cart, cart_quote_lines)
            else:
                total_weight_grams = 0.0
            delivery_cost = compute_shipping_price(total_weight_grams)
        else:
            delivery_cost = 0.0
        estimated_days = 7 if body.delivery.method == "courier" else 3
        delivery_method_enum = DELIVERY_MAP.get(body.delivery.method, "pickup")
        payment_method_enum  = PAYMENT_MAP.get(body.payment.method, "bank_transfer")
        # card/upi go through Razorpay -- the order starts pending_payment
        # and only advances to paid via the webhook (payments.py). Bank
        # transfer/pay later stay on the existing manual-confirmation
        # flow, created at "placed" exactly as before this change.
        from app.services.payments import is_gateway_method
        # A review order is submitted, not paid: staff quote it, the customer
        # accepts and pays that quote (services/checkout_mode.py).
        submit_for_review = (getattr(existing_order, "reviewBeforePayment", False) is True) if body.orderId else await review_before_payment()
        if submit_for_review:
            payment_method_enum = "pay_later"

        # A draft checked out later than its quotes are valid (#397). Review
        # submissions are exempt: our engineers set the final price anyway.
        if existing_order is not None:
            if not has_parts(existing_order):
                raise HTTPException(
                    status.HTTP_400_BAD_REQUEST,
                    "This order has no parts left. Go back to your project and confirm the parts again.",
                )
            expired = None if submit_for_review else prices_expired_at(
                getattr(item, "quoteLine", None) for item in existing_order.items
            )
            if expired:
                raise HTTPException(
                    status.HTTP_409_CONFLICT,
                    f"The prices in this order expired on {expired:%d %b %Y}. "
                    "Open your project and press Calculate to get current prices, then confirm again.",
                )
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
        if not is_gateway_method(payment_method_enum) and not submit_for_review:
            from app.services.config import get_config
            pay_later_config = await get_config()
            pay_later_enabled = float(pay_later_config.get("settings", {}).get("PAY_LATER_ENABLED", 1.0)) >= 1.0
            if not pay_later_enabled:
                raise HTTPException(
                    status.HTTP_400_BAD_REQUEST,
                    "Bank transfer / pay-later checkout is currently unavailable. Please pay by card or UPI.",
                )

        # ── 4. Update existing confirmed order or create new ──────────────────
        if body.orderId and existing_order:
            # Update confirmed order → order_placed
            # Guard against a null subtotal: a freshly-confirmed order created by
            # confirm_order before checkout has no subtotal written yet (the DB column
            # allows null); multiplying None by DEFAULT_GST_RATE raises a TypeError
            # that crashes the whole checkout before `order` is ever assigned, making
            # every subsequent order.id / order.orderNumber reference blow up too.
            subtotal     = existing_order.subtotal or 0.0
            tax_amount   = round(subtotal * DEFAULT_GST_RATE, 2)
            total_amount = round(subtotal + tax_amount + delivery_cost, 2)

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
                # Payments charge totalAmountPaise first: without these, a courier
                # order kept the confirm-time paise total and was charged without
                # its delivery cost (found in the 2026-10-15 prod DB audit).
                "deliveryCostPaise": to_paise(delivery_cost),
                "subtotalPaise":     to_paise(subtotal),
                "taxAmountPaise":    to_paise(tax_amount),
                "totalAmountPaise":  to_paise(total_amount),
                # The customer's order notes go to notes; trackingNumber is the
                # shipment's (2026-10-16 DB review: notes were written there).
                "notes": body.notes[:500] if body.notes else None,
                **order_snapshot,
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

            from app.services.workflow_service import validate_order_invariants
            try:
                validate_order_invariants(
                    update_data,
                    initial_order_status,
                    customer_data={
                        "name": customer.name,
                        "email": customer.email,
                        "phone": customer.phone,
                        "address": customer.address,
                        "city": customer.city,
                        "state": customer.state,
                        "pincode": customer.pincode,
                    }
                )
            except ValueError as val_err:
                raise HTTPException(
                    status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                    detail=str(val_err),
                )

            order = await db.order.update(
                where={"id": body.orderId},
                data=update_data,
                include={"customer": True, "items": True}
            )
        else:
            # Legacy flow: create a new order directly from the cart's
            # quote lines. Previously had its own inline copy of exactly
            # the check-then-create logic create_order_from_quote_lines
            # (app/services/orders.py) already implements for confirm_order
            # and quotes.py's accept-transition -- expiry/already-consumed/
            # DFM-gate validation, OrderItem field resolution, marking each
            # QuoteLineItem accepted and linking it to the order. Being a
            # separate copy meant this path never got the 5246a515 race
            # fix (OrderItem.quoteLineId's @unique constraint + a clean 409
            # on conflict, instead of a raw 500 when two concurrent
            # checkouts try to consume the same quote line). Delegating
            # here closes that gap and removes the duplication. Found/
            # fixed 2026-08-20.
            #
            # One intentional behavior change from unifying: DFM-override
            # permission/reason checks now run eagerly up front (matching
            # confirm_order's own pattern) rather than lazily per-item
            # inside the old loop, and a single override reason applies to
            # every failing item in one call rather than each item's own
            # reason -- exactly confirm_order's existing semantics, which
            # this flow previously diverged from for no reason anyone
            # intended.
            if not body.cart:
                raise HTTPException(
                    status.HTTP_400_BAD_REQUEST,
                    "No items provided. Add at least one item to your cart before checking out.",
                )

            any_override_requested = any(item.ignoreDfm for item in body.cart)
            if any_override_requested:
                if not current_user or current_user.get("role") not in ["internal", "admin"]:
                    raise HTTPException(status.HTTP_403_FORBIDDEN, "Only internal staff can override DFM checks.")
                override_reasons = [item.overrideReason for item in body.cart if item.ignoreDfm and item.overrideReason]
                if not override_reasons:
                    raise HTTPException(status.HTTP_400_BAD_REQUEST, "An override reason is required to bypass DFM.")

            from app.services.orders import create_order_from_quote_lines

            result = await create_order_from_quote_lines(
                [item.quoteLineId for item in body.cart],
                project_id=body.projectId,
                # Links the order to the logged-in customer's own userId so
                # it shows up in their order history (/orders/all scopes
                # by userId for a logged-in JWT). Previously left unset
                # here, so any order placed through this direct cart
                # checkout (as opposed to the confirm-order flow, which
                # does set it) was invisible to its own owner.
                user_id=current_user["id"] if current_user else None,
                project_name=body.projectName,
                allow_dfm_override=any_override_requested,
                dfm_override_reason=(
                    next((item.overrideReason for item in body.cart if item.ignoreDfm and item.overrideReason), None)
                ),
                customer_id=customer.id,
                delivery_method=delivery_method_enum,
                delivery_cost=delivery_cost,
                estimated_days=estimated_days,
                payment_method=payment_method_enum,
                initial_status=initial_order_status,
                notes=body.notes[:500] if body.notes else None,
                # This flow always wants its own fresh order (it knows the
                # real delivery/payment choice at creation time) rather
                # than merging into a stale "confirmed" order from an
                # earlier, separate confirm-order step.
                reuse_confirmed_order_for_project=False,
                for_review=submit_for_review,
                customer_snapshot=order_snapshot,
            )
            order        = result["order"]
            subtotal     = result["subtotal"]
            tax_amount   = result["taxAmount"]
            total_amount = result["totalAmount"]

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
                # Include customer + items so the reassigned `order` stays
                # complete: without include, order.orderNumber is still present
                # (it's a scalar) but order.items becomes None, breaking the
                # invoice-fetch check at line 556 that guards on
                # `getattr(order, "items", None) is not None`.
                linked_order = await db.order.update(
                    where={"id": order.id},
                    data={"user": {"connect": {"id": new_user.id}}},
                    include={"customer": True, "items": True},
                )
                if not linked_order:
                    # Extremely unlikely (the row was just created), but
                    # db.order.update() is typed Optional[Order] and we
                    # must keep `order` narrowed to non-None for everything
                    # below (steps 5 & 6 use order.id / order.orderNumber).
                    raise HTTPException(
                        status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                        detail="Failed to link order to new account.",
                    )
                order = linked_order
                account_created = True
                new_account_user = new_user

        # ── 5. Move the ordered parts out of the project ─────────────────────
        # They live on the order now. The project becomes 'ordered' only when
        # nothing is left in it; parts still with our engineers keep it open
        # (this used to set the WHOLE project 'ordered', hiding those parts
        # from the engineers' queue -- see services/project_lifecycle.py).
        resolved_project_id = body.projectId or getattr(order, 'projectId', None)
        if resolved_project_id:
            try:
                await settle_project_after_order(resolved_project_id, order)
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
        identity = resolve_order_customer_identity(order)
        order_recipient_email = identity["email"] or customer.email
        order_recipient_name = identity["name"] or customer.name
        if order_recipient_email:
            try:
                import os as _os
                from app.services.email import send_email_async
                from app.services.email_identity import support_identity
                _from_addr, _from_name, _reply_to = await support_identity()
                frontend_url = _os.environ.get("FRONTEND_URL", "http://localhost:5173")
                invoice_attachment = None
                if submit_for_review:
                    part_count = await db.orderitem.count(where={"orderId": order.id})
                    subject = f"Received for review — {order.orderNumber}"
                    body = (
                        f"Hi {order_recipient_name or 'there'},\n\n"
                        f"We've received your {part_count} part{'s' if part_count != 1 else ''} "
                        f"for review (reference {order.orderNumber}).\n\n"
                        "Each part is checked by hand and you will get one quote, usually "
                        "within 1 business day. Nothing is charged now; you pay only after "
                        "you accept the quote.\n\n"
                        f"Follow your submission here: {frontend_url}/order/{order.id}\n\n"
                        "— Fracktal Works"
                    )
                else:
                    try:
                        from app.services.invoice import generate_invoice_pdf

                        order_for_invoice = order if getattr(order, "items", None) is not None else (
                            await db.order.find_unique(where={"id": order.id}, include={"items": True})
                        )
                        invoice_pdf_bytes = generate_invoice_pdf(order_for_invoice)
                        invoice_attachment = [(f"invoice-{order.orderNumber}.pdf", invoice_pdf_bytes, "pdf")]
                    except Exception as invoice_err:
                        logger.error(
                            f"Order {order.orderNumber} placed, but invoice PDF generation failed: {invoice_err}"
                        )
                    subject = f"Order confirmed — {order.orderNumber}"
                    guest_track_param = ""
                    if not getattr(order, "userId", None):
                        order_cust_email = order_recipient_email or getattr(customer, "email", "")
                        if order_cust_email:
                            guest_track_param = f"?guestToken={create_guest_verify_token(order.id, order_cust_email)}"
                    body = (
                        f"Hi {order_recipient_name or 'there'},\n\n"
                        f"Your order {order.orderNumber} has been placed.\n\n"
                        f"Subtotal: Rs.{subtotal:.2f}\n"
                        f"Tax: Rs.{tax_amount:.2f}\n"
                        f"Delivery: Rs.{delivery_cost:.2f}\n"
                        f"Total: Rs.{total_amount:.2f}\n\n"
                        f"Delivery method: {delivery_method_enum}\n\n"
                        f"Track your order here: {frontend_url}/order/{order.id}{guest_track_param}\n\n"
                        "— Fracktal Works"
                    )

                await send_email_async(
                    to=order_recipient_email,
                    subject=subject,
                    body=body,
                    attachments=invoice_attachment,
                    from_address=_from_addr,
                    from_name=_from_name,
                    reply_to=_reply_to,
                )
            except Exception as e:
                logger.error(f"Order {order.orderNumber} placed, but confirmation email failed: {e}")

        guest_session_token = None
        if not getattr(order, "userId", None):
            order_cust_email = getattr(customer, "email", "") or ""
            if order_cust_email:
                guest_session_token = create_guest_session_token(order.id, order_cust_email)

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
            "guestSessionToken": guest_session_token,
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
    except Exception:
        import traceback
        traceback.print_exc()
        raise server_error(500, "Failed to place order")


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
    except Exception:
        raise server_error(500, "Failed to fetch customers")


# ──────────────────────────────────────────────────────────────────────────────
# GET /api/customers/quotes  — the logged-in customer's own quotes
# ──────────────────────────────────────────────────────────────────────────────
# Registered BEFORE GET /{customer_id} below deliberately -- that route is a
# single dynamic path segment and would otherwise swallow this exact literal
# path (customer_id="quotes") and 403 it (admin/internal only) before this
# route is ever reached, since FastAPI matches in registration order.

@router.get("/checkout-mode")
async def checkout_mode():
    """Whether checkout submits orders for engineer review (no payment) or
    takes payment for automatically priced parts. Public: the customer page
    needs it before login."""
    return {"reviewBeforePayment": await review_before_payment()}


@router.get("/quotes")
async def list_my_quotes(current_user: dict = Depends(get_current_user)):
    """
    Real fix for issue #156 / docs/ORDER-QUOTE-FLOW-AUDIT-2026-09-02.md's
    Finding 1 ("sent quote doesn't show up in My Quotes"): the customer-
    facing single-quote page (/quote/{id} -> GET /api/quotes/{item_id})
    and its Approve/Reject/Pay actions have existed and worked since
    2026-08-14 (quotes.py's get_quote_line_item/_assert_quote_owner) --
    the actual gap was that nothing ever LISTED a customer's own quotes,
    so that page was reachable only via a direct link (the "quote is
    ready" email), never discoverable from the portal itself.

    Deliberately NOT built by inferring quote status from an Order's own
    `quoteLineItems` relation (the approach a since-superseded PR took) --
    every QuoteLineItem consumed into ANY order (including a plain direct
    checkout that never touched internal staff) gets status "accepted" at
    that moment (orders.py's create_order_from_quote_lines, unconditional
    for every caller), and a merely-"sent" quote has no `orderId` at all
    until it's accepted -- so reading through an Order's relation can
    never actually surface a pending "please review this quote" state,
    and would mislabel every ordinary order as an internally-approved one.
    Querying QuoteLineItem directly, by the customer's own identity, is
    the only way to see the real state.

    Same ownership rule as quotes.py's _assert_quote_owner (Customer-email
    match, or Project.userId match -- User and Customer are deliberately
    decoupled, no stored relation) and the same "draft is not a customer-
    visible state" rule as GET /api/quotes/{item_id} -- a draft is an
    internal work-in-progress, never meant to be shown to the customer
    it's for.
    """
    from app.api.routes.quotes import _serialize_line_item

    try:
        caller_id = current_user.get("id") or current_user.get("sub")
        caller_email = (current_user.get("email") or "").strip().lower()

        ownership_conditions: typing.List[typing.Any] = []
        if caller_id:
            ownership_conditions.append({"project": {"is": {"userId": str(caller_id)}}})
            ownership_conditions.append({"order": {"is": {"userId": str(caller_id)}}})
        # By email only for quotes made since the account (email_claims.py).
        claim_window = email_claim_window(current_user)
        if caller_email and claim_window:
            ownership_conditions.append({
                "createdAt": claim_window,
                "customer": {"is": {"email": {"equals": caller_email, "mode": "insensitive"}}},
            })
            ownership_conditions.append({
                "createdAt": claim_window,
                "order": {"is": {"customer": {"is": {"email": {"equals": caller_email, "mode": "insensitive"}}}}},
            })
            ownership_conditions.append({
                "createdAt": claim_window,
                "project": {"is": {"customerEmail": {"equals": caller_email, "mode": "insensitive"}}},
            })
        if not ownership_conditions:
            return {"quotes": []}

        # Gate on sentAt being set, not on status. Status alone cannot distinguish
        # a staff-sent quote from a self-checkout line: create_order_from_quote_lines
        # sets status="accepted" on EVERY consumed line, including direct self-checkout
        # lines that staff never touched. sentAt is set once and only by the
        # /send endpoint -- a null sentAt means staff never formally sent this line.
        where: typing.Any = {
            "sentAt": {"not": None},
            "OR": ownership_conditions,
        }
        items = await db.quotelineitem.find_many(
            where=where,
            order={"createdAt": "desc"},
            include={
                "customer": True,
                "order": {"include": {"items": True}},
                "project": True,
                "material": True,
                "process": True,
            },
        )
        # Display names: NEVER via a basename/geometryHash lookup over all
        # UploadedFile rows -- with content-addressed dedupe, rows from
        # different customers share one fileUrl and the last row would win,
        # showing this customer another customer's original file name.
        # resolve_file_names uses the name snapshotted on the quote line, or
        # an unambiguous name for its own fileUrl, in one bounded query.
        file_names = await resolve_file_names(db, items)

        # Group quotes by quoteGroupId or id if missing
        grouped_items: typing.Dict[str, typing.List[typing.Any]] = {}
        for item in items:
            gid = getattr(item, "quoteGroupId", None) or item.id
            if gid not in grouped_items:
                grouped_items[gid] = []
            grouped_items[gid].append(item)

        quotes_out = []
        for gid, group in grouped_items.items():
            first_item = group[0]
            # _serialize_line_item has no return annotation; Pyrefly infers
            # `dict[str, <Prisma-type>] | None` (early `return None` branch).
            # Annotating as Dict[str, Any] + wrapping in dict() gives us a
            # plain mutable copy with a wide value type, clearing all six
            # write-site errors below without touching any logic.
            d: typing.Dict[str, typing.Any] = dict(_serialize_line_item(first_item, for_customer=True) or {})
            if file_names.get(first_item.id):
                d["fileName"] = file_names[first_item.id]
            if getattr(first_item, "order", None) and getattr(first_item.order, "items", None):
                matched = next((it for it in first_item.order.items if getattr(it, "quoteLineId", None) == first_item.id), None)
                if not matched and first_item.order.items:
                    matched = first_item.order.items[0]
                if matched:
                    if not d.get("fileName") and matched.fileName:
                        d["fileName"] = matched.fileName
                    if matched.infillLabel:
                        d["infillLabel"] = matched.infillLabel
                    if matched.precisionLabel:
                        d["precisionLabel"] = matched.precisionLabel
                    if not d.get("process") and matched.processName:
                        d["process"] = {"name": matched.processName}
            if not d.get("process"):
                d["process"] = {"name": "FDM"}
                
            # The card links to /quote/<id>, which loads the whole group.
            d["id"] = gid
            if len(group) > 1:
                # One card per multi-file quote: the page computes
                # calculatedPrice x quantity + tax + shipping, so the card
                # carries the group's line total with quantity 1, its summed
                # GST, and shipping once. A one-line quote keeps its real unit
                # price and quantity.
                d["calculatedPrice"] = sum((getattr(i, "calculatedPrice", 0) or 0) * (getattr(i, "quantity", 1) or 1) for i in group)
                d["quantity"] = 1
                d["taxAmount"] = sum(getattr(i, "taxAmount", 0) or 0 for i in group)
                d["shippingPrice"] = max((getattr(i, "shippingPrice", 0) or 0 for i in group), default=0.0)
                d["fileName"] = f"Project ({len(group)} files)"
                
            quotes_out.append(d)

        # Sort the output again just in case grouping altered the order (dict iteration order)
        quotes_out.sort(key=lambda x: x.get("createdAt", ""), reverse=True)
        return {"quotes": quotes_out}
    except Exception as e:
        logger.error(f"Failed to fetch customer quotes: {e}")
        raise server_error(500, "Failed to fetch quotes")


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
    except Exception:
        raise server_error(500, "Failed to fetch customer")


# ──────────────────────────────────────────────────────────────────────────────
# GET /api/customers/orders/all  — list all orders (admin)
# ──────────────────────────────────────────────────────────────────────────────

@router.get("/orders/all")
async def list_orders(
    status_filter: Optional[str] = None,
    ids: Optional[str] = None,
    limit: int = 50,
    offset: int = 0,
    request: Request = None,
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

    Pre-checkout orders: a customer's Continue click creates an Order in
    'model_confirmed' before any checkout or payment. Those are not placed
    orders, so with no status_filter they are excluded from both the list
    and `total` (internal Orders list, dashboard counts, customer My Orders).
    Pass status_filter=model_confirmed to get them ("Awaiting checkout").
    """
    try:
        is_staff = bool(current_user and current_user.get("role") in ("admin", "internal"))

        where: typing.Any = {}
        if status_filter:
            where["status"] = status_filter
        else:
            where["status"] = {"not": "model_confirmed"}

        if is_staff:
            pass
        elif current_user:
            caller_email = normalize_customer_email(current_user.get("email") or "")
            ownership_conditions: typing.List[typing.Any] = [{"userId": current_user["id"]}]
            # A guest order by email only if placed since the account existed:
            # a new account with someone else's address saw all their orders.
            claim_window = email_claim_window(current_user)
            if caller_email and claim_window:
                ownership_conditions.append({
                    "userId": None,
                    "createdAt": claim_window,
                    "customer": {"is": {"email": {"equals": caller_email, "mode": "insensitive"}}},
                })
                ownership_conditions.append({
                    "userId": None,
                    "createdAt": claim_window,
                    "contactEmail": {"equals": caller_email, "mode": "insensitive"},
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
        # "Awaiting checkout" drafts (#397): an empty draft is never shown;
        # one whose quoted prices have expired is labelled so the customer
        # re-prices it instead of checking out a stale total.
        expiry_by_order: dict = {}
        if status_filter == "model_confirmed":
            orders = [o for o in orders if has_parts(o)]
            if orders:
                lines = await db.quotelineitem.find_many(where={"orderId": {"in": [o.id for o in orders]}})
                for line in lines:
                    expiry_by_order.setdefault(line.orderId, []).append(line)
        # Submitted orders: needs a quote / quote sent / quote rejected, so
        # staff and customers see the hand-off without email (review_stage.py).
        lines_by_order: dict = {}
        review_ids = [o.id for o in orders if getattr(o, "reviewBeforePayment", False) is True and o.status == "placed"]
        if review_ids:
            for line in await db.quotelineitem.find_many(where={"orderId": {"in": review_ids}}):
                lines_by_order.setdefault(line.orderId, []).append(line)
        orders_dicts = []
        for o in orders:
            o_dict = o.model_dump() if hasattr(o, "model_dump") else o.dict()
            identity = resolve_order_customer_identity(o)
            # Ensure snapshot fields are accessible on o_dict with legacy fallback
            for k, v in {
                "billingName": identity["name"],
                "billingCompany": identity["company"],
                "contactEmail": identity["email"],
                "contactPhone": identity["phone"],
                "deliveryLine1": identity["line1"],
                "deliveryLine2": identity["line2"],
                "deliveryCity": identity["city"],
                "deliveryState": identity["state"],
                "deliveryPincode": identity["pincode"],
                "deliveryCountry": identity["country"],
            }.items():
                if o_dict.get(k) is None and v is not None:
                    o_dict[k] = v
            if o_dict.get("customer") is None and (identity["name"] or identity["email"]):
                o_dict["customer"] = {
                    "id": getattr(o, "customerId", None) or "",
                    "name": identity["name"] or "",
                    "email": identity["email"] or "",
                    "phone": identity["phone"] or "",
                    "company": identity["company"] or "",
                    "address": identity["line1"] or "",
                    "city": identity["city"] or "",
                    "state": identity["state"] or "",
                    "pincode": identity["pincode"] or "",
                }
            o_dict["placedAt"] = o_dict.get("createdAt")
            o_dict["projectName"] = order_display_name(o)
            o_dict["reviewStage"] = review_stage(o, lines_by_order.get(o.id, []))
            if status_filter == "model_confirmed":
                expired = prices_expired_at(expiry_by_order.get(o.id, []))
                o_dict["pricesExpiredAt"] = expired.isoformat() if expired else None
            if o.userId is None and not is_staff:
                is_authorized_order = False
                if current_user and current_user.get("role") == "customer":
                    caller_email = normalize_customer_email(current_user.get("email") or "")
                    o_email = normalize_customer_email(identity.get("email") or getattr(o.customer, "email", None) or "")
                    if caller_email and o_email and caller_email == o_email and may_claim_by_email(current_user, o.createdAt):
                        is_authorized_order = True
                if not is_authorized_order and request:
                    is_authorized_order = is_order_verified_for_request(o.id, request, required_scope="order:view")
                if not is_authorized_order:
                    o_dict = mask_order_response(o_dict)
            orders_dicts.append(o_dict)
        return {"orders": orders_dicts, "total": total}
    except Exception as e:
        logger.error(f"Failed to fetch orders: {e}")
        raise server_error(500, "Failed to fetch orders")


# ──────────────────────────────────────────────────────────────────────────────
# GET /api/customers/orders/{order_id}  — single order detail
# ──────────────────────────────────────────────────────────────────────────────

@router.get("/orders/{order_id}")
async def get_order(
    order_id: str,
    request: Request = None,
    current_user: Optional[dict] = Depends(get_current_user_optional),
):
    """Fetch one order by UUID including customer info and line items.

    Ownership & verification check (Security Issue #478):
    - Authenticated registered user owns order or is staff -> full unredacted order.
    - Verified guest session token matching order ID -> full unredacted order.
    - Unverified guest caller -> sanitized order with masked PII and stripped
      file paths (folderPath=None) with guestVerificationRequired=True.
    """
    try:
        order = await db.order.find_unique(
            where={"id": order_id},
            include={
                "customer": True,
                # The priced upload's measured size, for the staff quote
                # builder (it showed "Size not measured" on sliced parts).
                "items": {"include": {"quoteLine": {"include": {"uploadedFile": True}}}},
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
        o_dict = order.model_dump() if hasattr(order, "model_dump") else order.dict()
        identity = resolve_order_customer_identity(order)
        for k, v in {
            "billingName": identity["name"],
            "billingCompany": identity["company"],
            "contactEmail": identity["email"],
            "contactPhone": identity["phone"],
            "deliveryLine1": identity["line1"],
            "deliveryLine2": identity["line2"],
            "deliveryCity": identity["city"],
            "deliveryState": identity["state"],
            "deliveryPincode": identity["pincode"],
            "deliveryCountry": identity["country"],
        }.items():
            if o_dict.get(k) is None and v is not None:
                o_dict[k] = v
        if o_dict.get("customer") is None and (identity["name"] or identity["email"]):
            o_dict["customer"] = {
                "id": getattr(order, "customerId", None) or "",
                "name": identity["name"] or "",
                "email": identity["email"] or "",
                "phone": identity["phone"] or "",
                "company": identity["company"] or "",
                "address": identity["line1"] or "",
                "city": identity["city"] or "",
                "state": identity["state"] or "",
                "pincode": identity["pincode"] or "",
            }
        o_dict["placedAt"] = o_dict.get("createdAt")
        o_dict["projectName"] = order_display_name(order)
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
            # The measurements staff review a part by (overhang %, thinnest
            # wall vs its limit, open edges...), not the raw analysis: that
            # carries per-face index lists, thousands of numbers per part
            # that no page reads and that made this response ~130 KB.
            if quote_line:
                item_dict["dfmFindings"] = summarize_dfm(quote_line.pop("dfmAnalysisJson", None))
        for quote_dict in (o_dict.get("quoteLineItems") or []):
            quote_dict.pop("dfmAnalysisJson", None)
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
        # The latest quote rejection on this order, for staff to act on
        # (revise and resend, or cancel) -- services/quote_rejection.py, #376.
        o_dict["quoteRejection"] = None
        try:
            log = await db.activitylog.find_first(
                where={"orderId": order.id, "action": "quote_rejected"}, order={"createdAt": "desc"},
            )
            if log and isinstance(log.details, dict):
                o_dict["quoteRejection"] = {
                    "reasonLabel": log.details.get("reasonLabel"),
                    "reason": log.details.get("reason") or None,
                    "by": log.details.get("by"),
                    "at": log.createdAt.isoformat() if getattr(log, "createdAt", None) else None,
                }
        except Exception as e:
            logger.warning(f"Could not load quote rejection for order {order.id}: {e}")
        o_dict["reviewStage"] = review_stage(order, order.quoteLineItems or [])
        # What staff may move this order to next (#377); the status menu
        # offers only these, and PATCH .../status enforces the same rule.
        o_dict["allowedNextStatuses"] = allowed_next_order_statuses(
            order.status, getattr(order, "reviewBeforePayment", False) is True
        )
        # The order page shows this instead of offering a Send to Production
        # the server would refuse (found 2026-10-23, FW-1A16767E387).
        # Nothing to wait for once it has been sent.
        o_dict["productionBlockedReason"] = None if order.sentToProductionAt else production_block_reason(
            order, paid=await has_succeeded_payment(order.id)
        )
        o_dict["paymentRecord"] = await _latest_payment_record(order.id)

        # Ownership and verification check for guest orders (Issue #478)
        if not order.userId:
            is_authorized = False
            if is_staff:
                is_authorized = True
            elif current_user and current_user.get("role") == "customer":
                caller_email = normalize_customer_email(current_user.get("email") or "")
                o_email = normalize_customer_email(identity.get("email") or getattr(order.customer, "email", None) or "")
                if caller_email and o_email and caller_email == o_email and may_claim_by_email(current_user, order.createdAt):
                    is_authorized = True
            if not is_authorized and request:
                is_authorized = is_order_verified_for_request(order_id, request, required_scope="order:view")

            if not is_authorized:
                return mask_order_response(o_dict)

            o_dict["guestVerificationRequired"] = False
            for item_dict in (o_dict.get("items") or []):
                if item_dict.get("folderPath"):
                    fp = item_dict["folderPath"]
                    sep = "&" if "?" in fp else "?"
                    if "order_id=" not in fp:
                        item_dict["folderPath"] = f"{fp}{sep}order_id={order.id}"

        return o_dict
    except HTTPException:
        raise
    except Exception:
        raise server_error(500, "Failed to fetch order")


class GuestVerifyRequest(BaseModel):
    email: EmailStr


class GuestVerifyConfirm(BaseModel):
    token: str


@router.post("/orders/{order_id}/guest-verify/request")
async def request_guest_order_verification(
    order_id: str,
    body: GuestVerifyRequest,
    request: Request,
):
    """Initiates verification for a guest order by sending a magic link to the customer email."""
    await check_verify_request_rate_limit(request, order_id)
    order = await db.order.find_unique(where={"id": order_id}, include={"customer": True})
    generic_response = {"message": "If this order matches your details, a verification email has been sent."}

    if not order or order.userId is not None:
        return generic_response

    identity = resolve_order_customer_identity(order)
    order_email = normalize_customer_email(identity.get("email") or getattr(order.customer, "email", None) or "")
    provided_email = normalize_customer_email(body.email)

    if order_email and provided_email == order_email:
        token = create_guest_verify_token(order.id, order_email)
        import os
        frontend_url = os.getenv("FRONTEND_URL", "http://localhost:5173").rstrip("/")
        verify_url = f"{frontend_url}/order/{order.id}?guestToken={token}"

        try:
            from app.services.email import send_email_async
            from app.services.email_identity import no_reply_identity

            from_addr, from_name, reply_to = await no_reply_identity()
            order_recipient_name = identity.get("name") or getattr(order.customer, "name", "")

            await send_email_async(
                to=order_email,
                subject=f"Verify access to your Fracktal Works order {order.orderNumber}",
                body=(
                    f"Hi {order_recipient_name or 'there'},\n\n"
                    f"A request was received to access your order {order.orderNumber}.\n\n"
                    f"Click the link below to verify your email and access your full order details and CAD downloads:\n\n"
                    f"{verify_url}\n\n"
                    f"This link will expire in 15 minutes.\n\n"
                    f"If you did not request this, you can safely ignore this email.\n\n"
                    f"— Fracktal Works"
                ),
                from_address=from_addr,
                from_name=from_name,
                reply_to=reply_to,
            )
        except Exception as e:
            logger.error(f"Failed to send guest verification email for order {order.id}: {e}")

    return generic_response


@router.post("/orders/{order_id}/guest-verify/confirm")
async def confirm_guest_order_verification(
    order_id: str,
    body: GuestVerifyConfirm,
    request: Request,
):
    """Validates a verification token and establishes a verified guest session."""
    await check_confirm_attempt_rate_limit(request, order_id)
    payload = verify_guest_verify_token(body.token, order_id)
    session_token = create_guest_session_token(
        order_id=order_id,
        email=payload.get("em", ""),
        scopes=["order:view", "order:download", "quote:action"],
    )
    return {
        "sessionToken": session_token,
        "orderId": order_id,
        "expiresIn": GUEST_SESSION_TOKEN_TTL,
    }


# ──────────────────────────────────────────────────────────────────────────────
# DELETE /api/customers/orders/{order_id}/items/{item_id}  — remove item from order
# ──────────────────────────────────────────────────────────────────────────────

@router.delete("/orders/{order_id}/items/{item_id}")
async def remove_item_from_order(
    order_id: str,
    item_id: str,
    request: Request = None,
    current_user: Optional[dict] = Depends(get_current_user_optional),
):
    """Remove a specific item from an order and recalculate totals.

    Ownership & verification check (Security Issue #478):
    - Registered orders can only be modified by their owner or staff.
    - Guest orders require staff role or verified guest session authorization.
    """
    try:
        # Check if order exists
        order = await db.order.find_unique(
            where={"id": order_id},
            include={"items": True, "customer": True}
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
            is_authorized = False
            if is_staff:
                is_authorized = True
            elif current_user and current_user.get("role") == "customer":
                caller_email = normalize_customer_email(current_user.get("email") or "")
                identity = resolve_order_customer_identity(order)
                o_email = normalize_customer_email(identity.get("email") or getattr(order.customer, "email", None) or "")
                if caller_email and o_email and caller_email == o_email and may_claim_by_email(current_user, order.createdAt):
                    is_authorized = True
            if not is_authorized and request:
                is_authorized = is_order_verified_for_request(order_id, request, required_scope="order:view")
            if not is_authorized:
                raise HTTPException(status.HTTP_403_FORBIDDEN, "Verification required to modify this guest order.")
        # Only while the customer is still at checkout (its one caller). Any
        # stage was allowed: a part could be taken off a paid order, lowering
        # its total below what was paid and dropping it from the factory's
        # list (2026-10-26 audit).
        if order.status != "model_confirmed":
            raise HTTPException(
                status.HTTP_409_CONFLICT,
                f"Order {order.orderNumber} has been placed; parts can no longer be removed from it.",
            )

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
        
        new_subtotal = round(sum(item.totalPrice for item in remaining_items), 2)
        new_tax = round(new_subtotal * DEFAULT_GST_RATE, 2)
        new_total = round(new_subtotal + order.deliveryCost + new_tax, 2)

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
    except Exception:
        raise server_error(500, "Failed to remove item")


# ──────────────────────────────────────────────────────────────────────────────
# PATCH /api/customers/orders/{order_id}/status  — update order status
# ──────────────────────────────────────────────────────────────────────────────

class OrderStatusUpdate(BaseModel):
    status: str   # model_confirmed | placed | quote_approved | confirmed | in_production | quality_check | ready | shipped | delivered | pending_payment | paid | cancelled | refunded
    # The courier's tracking number, given with "shipped": a delivery order
    # can't be marked shipped without one (#320), and the staff page had no
    # other way to enter it.
    trackingNumber: Optional[str] = Field(default=None, max_length=100)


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
        "model_confirmed", "placed", "quote_approved", "confirmed", "in_production", "quality_check", "ready", "shipped", "delivered",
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

        if existing.status == body.status:
            return {"message": f"Order status is already '{body.status}'", "order": existing}

        # The lifecycle is enforced, not just suggested (#377): staff move an
        # order only along services/workflow_service.py's transitions, and a
        # review-before-payment order reaches the factory only after payment.
        allowed = allowed_next_order_statuses(
            existing.status, getattr(existing, "reviewBeforePayment", False) is True
        )
        if body.status not in allowed:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=(
                    f"An order can't move from '{existing.status}' to '{body.status}'. "
                    + (f"Allowed next: {', '.join(allowed)}." if allowed else "This order is closed.")
                ),
            )

        update_data = {"status": typing.cast(typing.Any, body.status)}
        if body.trackingNumber and body.trackingNumber.strip():
            update_data["trackingNumber"] = body.trackingNumber.strip()
        if body.status == "delivered" and getattr(existing, "deliveredAt", None) is None:
            from datetime import datetime, timezone
            update_data["deliveredAt"] = datetime.now(timezone.utc)

        merged_order_data = {
            "id": existing.id,
            "status": existing.status,
            "customerId": getattr(existing, "customerId", None) or (getattr(existing.customer, "id", None) if getattr(existing, "customer", None) else None) or ("cust_attached" if getattr(existing, "customer", None) else None),
            "deliveryMethod": getattr(existing, "deliveryMethod", None),
            "trackingNumber": getattr(existing, "trackingNumber", None),
            "deliveredAt": getattr(existing, "deliveredAt", None),
            **update_data,
        }
        from app.services.workflow_service import validate_order_invariants
        try:
            validate_order_invariants(merged_order_data, body.status)
        except ValueError as e:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=str(e),
            )

        order = await db.order.update(
            where={"id": order_id},
            data=update_data,
            include={"customer": True},
        )
        # db.order.update() is typed Optional[Order]; guard here so every
        # subsequent use of order.orderNumber / order.id / order.customer
        # is seen as non-None by the type checker (Pyrefly CRIT fix).
        if not order:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"Order '{order_id}' not found.",
            )

        # The order's own contact copy (#448), not today's profile.
        identity = resolve_order_customer_identity(order)
        if identity["email"]:
            try:
                import os as _os
                from app.services.email import send_email_async
                from app.services.email_identity import support_identity
                _from_addr, _from_name, _reply_to = await support_identity()
                
                frontend_url = _os.environ.get("FRONTEND_URL", "http://localhost:5173")
                display_status = body.status.replace("_", " ").title()
                
                await send_email_async(
                    to=identity["email"],
                    subject=f"Order Update — {order.orderNumber} is now {display_status}",
                    body=(
                        f"Hi {identity['name'] or 'there'},\n\n"
                        f"The status of your order {order.orderNumber} has been updated to: {display_status}.\n\n"
                        f"Track your order here: {frontend_url}/order/{order.id}\n\n"
                        "— Fracktal Works"
                    ),
                    from_address=_from_addr,
                    from_name=_from_name,
                    reply_to=_reply_to,
                )
            except Exception as email_err:
                logger.error(f"Failed to send status update email for order {order.orderNumber}: {email_err}")

        return {"message": f"Order status updated to '{body.status}'", "order": order}
    except HTTPException:
        raise
    except Exception:
        raise server_error(500, "Failed to update order status")


# ──────────────────────────────────────────────────────────────────────────────
# POST /api/customers/orders/{order_id}/send-to-production
# ──────────────────────────────────────────────────────────────────────────────
# The previously-undesigned handoff (TEAM-TASKS.md: "nothing anywhere
# describes internal staff sending a job's STL + config to Fracktory's
# actual production side" — confirmed absent from every architecture doc,
# including TARGET-ARCHITECTURE.md, on a direct re-check 2026-08-11).
# Founder's call: manual button trigger, email to an admin-configurable
# recipient (AppSetting "production_handoff_email").
#
# 2026-10-24 (Pavan): the portal is the handoff. The button moves the order
# to In Production and records who sent it; the factory works from Orders ->
# In Production, where every part's file, settings and orientation are. The
# email is an extra notification, sent only when a recipient is set. It used
# to be required: with no recipient the button refused, and with a recipient
# but no SMTP it reported success while nothing reached the factory.


class ManualPayment(BaseModel):
    method: typing.Literal["bank_transfer", "upi", "cash", "cheque"]
    reference: str = Field(..., min_length=3, max_length=100)
    amount: float = Field(..., gt=0)


@router.post("/orders/{order_id}/payments/manual", dependencies=[Depends(require_role(["admin", "internal"]))])
async def record_manual_payment(order_id: str, body: ManualPayment, current_user: dict = Depends(get_current_user)):
    """Staff record a payment received outside the gateway (bank transfer,
    cash, a UPI transfer to the account...). Replaces picking "Paid" from the
    status menu, which marked an order paid with no amount, no reference and
    no record of who did it, and so let it go to production. The amount must
    be the order total; the Payment row and an ActivityLog entry (who, how,
    reference) are written with the status change, in one transaction."""
    from app.services.money import to_paise
    order = await db.order.find_unique(where={"id": order_id})
    if not order:
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"Order '{order_id}' not found.")
    if order.status == "paid":
        raise HTTPException(status.HTTP_409_CONFLICT, f"Order {order.orderNumber} is already paid.")
    try:
        validate_order_transition(order.status, OrderStatus.paid)
    except ValueError:
        raise HTTPException(status.HTTP_409_CONFLICT, f"An order in '{order.status}' can't be marked paid.")
    expected = to_paise(order.totalAmount)
    received = to_paise(body.amount)
    if received != expected:
        raise HTTPException(
            status.HTTP_400_BAD_REQUEST,
            f"Amount Rs {body.amount:,.2f} doesn't match the order total Rs {order.totalAmount:,.2f}. "
            "Record the full payment once it has all arrived.",
        )
    reference = body.reference.strip()
    async with db.tx() as tx:
        payment = await tx.payment.create(data=typing.cast(typing.Any, {
            "order": {"connect": {"id": order.id}},
            "gateway": f"manual:{body.method}",
            "intentId": reference,
            "amount": received,
            "status": "succeeded",
        }))
        await tx.order.update(where={"id": order.id}, data={"status": typing.cast(typing.Any, "paid")})
        await tx.activitylog.create(data=typing.cast(typing.Any, {
            "action": "payment_recorded",
            "orderId": order.id,
            "userId": current_user.get("id"),
            "details": Json({
                "method": body.method, "reference": reference, "amountPaise": received,
                "paymentId": payment.id, "by": current_user.get("name") or current_user.get("email"),
            }),
        }))
    logger.info(f"Order {order.orderNumber}: {body.method} payment {reference} recorded by {current_user.get('email')}")
    return {"orderId": order.id, "status": "paid", "paymentId": payment.id}


async def _latest_payment_record(order_id: str) -> typing.Optional[dict]:
    """The last payment staff recorded by hand on this order, for the order page."""
    try:
        log = await db.activitylog.find_first(
            where={"orderId": order_id, "action": "payment_recorded"}, order={"createdAt": "desc"},
        )
    except Exception as e:
        logger.warning(f"Could not load the payment record for order {order_id}: {e}")
        return None
    if not log or not isinstance(log.details, dict):
        return None
    d = log.details
    return {
        "method": d.get("method"), "reference": d.get("reference"),
        "amount": (d.get("amountPaise") or 0) / 100, "by": d.get("by"),
        "at": log.createdAt.isoformat() if getattr(log, "createdAt", None) else None,
    }


@router.post("/orders/{order_id}/send-to-production", dependencies=[Depends(require_role(["admin", "internal"]))])
async def send_order_to_production(order_id: str, current_user: dict = Depends(get_current_user)):
    from datetime import datetime

    order = await db.order.find_unique(where={"id": order_id}, include={"items": True, "customer": True})
    if not order:
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"Order '{order_id}' not found.")
    if not order.items:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "This order has no items to send.")
    if order.sentToProductionAt:
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            f"Order {order.orderNumber} was already sent to production on "
            f"{order.sentToProductionAt:%d %b %Y, %H:%M} UTC.",
        )
    if order.status in _NOT_SENDABLE:
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            f"Order {order.orderNumber} is {order.status.replace('_', ' ')}: it can't be sent to production.",
        )

    # Hard gate, per Pavan 2026-09-09: a card/UPI order must show a real
    # "paid" status (set only by the Razorpay/Pine Labs webhook, never by
    # this route) before production can be handed the job -- no manual
    # override. bank_transfer/pay_later stay on the pre-existing flagged-
    # note behavior below: those methods have no automated payment status
    # at all, so gating them the same way would make the button permanently
    # unusable for a manual-confirmation order.
    # The same rule the order page shows (services/production_gate.py).
    blocked = production_block_reason(order, paid=await has_succeeded_payment(order.id))
    if blocked:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, blocked)

    update_data: typing.Dict[str, typing.Any] = {"sentToProductionAt": datetime.utcnow()}
    # "paid" included alongside "placed"/"confirmed" -- a card/UPI order's
    # real lifecycle is pending_payment -> paid (set directly by the
    # payment webhook, see place_order's initial_order_status), so it
    # never passes through "placed"/"confirmed" at all. Without this, a
    # paid order sent to production stayed stuck at status="paid" forever
    # -- confirmed live via a real test during PR #163's review (issue
    # #169), since OrderPage.tsx's own stepper already (correctly) treats
    # "paid" as equivalent to "placed" for display, but the backend never
    # advanced it past that point.
    if order.status in ("model_confirmed", "placed", "quote_approved", "confirmed", "paid"):
        update_data["status"] = "in_production"
    sender = current_user.get("name") or current_user.get("email") or current_user.get("id")
    async with db.tx() as tx:
        # Only if nobody sent it meanwhile: two clicks at once send it once.
        sent = await tx.order.update_many(
            where={"id": order_id, "sentToProductionAt": None}, data=typing.cast(typing.Any, update_data),
        )
        if sent:
            await tx.activitylog.create(data=typing.cast(typing.Any, {
                "action": "sent_to_production",
                "orderId": order.id,
                "userId": current_user.get("id"),
                "details": Json({"by": sender, "fromStatus": str(order.status)}),
            }))
    if not sent:
        raise HTTPException(status.HTTP_409_CONFLICT, f"Order {order.orderNumber} was already sent to production.")
    logger.info(f"Order {order.orderNumber} sent to production by {current_user.get('email')}")

    emailed = await _email_production_handoff(order, current_user)
    return {
        "message": f"Order {order.orderNumber} is in production.",
        "emailed": emailed,
        "sentToProductionAt": update_data["sentToProductionAt"].isoformat(),
    }


# Already in production or past it, or no longer an order.
_NOT_SENDABLE = ("in_production", "quality_check", "ready", "shipped", "delivered", "cancelled", "refunded")


async def _email_production_handoff(order: typing.Any, current_user: dict) -> bool:
    """The optional email copy of a handoff: True only if it really went out.
    Never raises: the order is already in production by now."""
    from app.api.routes.app_settings import get_app_setting
    from app.services.email import send_email_async

    try:
        recipient = await get_app_setting(
            "production_handoff_email",
            default="",
            description="Optional: also email each \"Send to Production\" handoff here.",
        )
    except Exception as e:
        logger.warning(f"Order {order.orderNumber}: could not read production_handoff_email: {e}")
        return False
    if not recipient:
        return False

    # Payment status text + invoice attachment -- previously this email
    # carried neither: just part specs, no proof of payment and nothing
    # attached, so Fracktory had no way to confirm a job was actually paid
    # for from the handoff email alone. Gateway methods are now hard-gated
    # above; this line is purely informational for bank_transfer/pay_later,
    # which have no automated status to gate on.
    payment_status_line = f"Payment status: {order.status.upper()}"
    if order.status != "paid" and order.paymentMethod in ("bank_transfer", "pay_later"):
        payment_status_line += f" (manual {order.paymentMethod.replace('_', ' ')} — confirm payment separately before assuming this is settled)"

    identity = resolve_order_customer_identity(order)
    cust_name = identity["name"] or "N/A"
    cust_email = identity["email"] or "N/A"
    cust_phone = identity["phone"]
    cust_company = identity["company"]
    cust_address = identity["formatted_address"]

    invoice_attachment = None
    try:
        from app.services.invoice import generate_invoice_pdf

        invoice_pdf_bytes = generate_invoice_pdf(order)
        invoice_attachment = [(f"invoice-{order.orderNumber}.pdf", invoice_pdf_bytes, "pdf")]
    except Exception as invoice_err:
        # Best-effort, same spirit as the order-confirmation email's own
        # invoice generation -- a PDF failure must never block the actual
        # handoff, just means this one email goes out without it.
        logger.error(f"Send-to-production for order {order.orderNumber}: invoice PDF generation failed: {invoice_err}")

    lines = [
        f"Order {order.orderNumber} — {len(order.items)} part(s), ready for production.",
        "",
        f"Customer: {cust_name} ({cust_email})",
    ]
    if cust_company:
        lines.append(f"Company: {cust_company}")
    if cust_phone:
        lines.append(f"Phone: {cust_phone}")
    lines.append(f"Delivery: {order.deliveryMethod}, {order.estimatedDays} day(s)")
    # Orders store standard/express/pickup ("courier" is only the checkout
    # form's word for delivery), so this never matched.
    if cust_address and order.deliveryMethod != "pickup":
        lines.append(f"Delivery Address: {cust_address}")
    lines.append(payment_status_line)
    lines.append("")
    lines.append("Parts:")
    for item in order.items:
        # OrderItem doesn't carry the real STL file directly — it's linked
        # via quoteLineId -> QuoteLineItem.geometryHash, resolved back to
        # the real uploaded file's URL here so production has something to
        # actually open, not just a filename label.
        file_url = None
        if item.quoteLineId:
            quote = await db.quotelineitem.find_unique(where={"id": item.quoteLineId})
            if quote and quote.folderPath:
                # folderPath == the fileUrl of the exact upload that was priced.
                file_url = quote.folderPath
            elif quote and getattr(quote, "uploadedFileId", None):
                # Direct FK lookup — deterministic, never crosses customer boundaries.
                # Replaces the old find_first(geometryHash) fallback that was
                # non-deterministic when two customers uploaded geometry-identical
                # STLs (pre-launch audit 2026-09-18).
                uploaded = await db.uploadedfile.find_unique(where={"id": quote.uploadedFileId})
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

    # Sent as the actual internal staff member handling this order, not a
    # generic system mailbox -- per Pavan 2026-09-09: Fracktory should be
    # able to see (and reply to) whoever really sent the job, not a
    # no-reply-style alias. current_user["email"] is the real account
    # email of whoever is logged in and clicked the button (populated by
    # get_current_user() from the User row, not user input), so there's
    # nothing to configure here — it's always exactly the person who did it.
    sender_email = current_user.get("email")
    sender_name = current_user.get("name") or sender_email

    try:
        return bool(await send_email_async(
            to=recipient,
            subject=f"[Production] Order {order.orderNumber} ready",
            body="\n".join(lines),
            attachments=invoice_attachment,
            from_address=sender_email,
            from_name=sender_name,
            reply_to=sender_email,
        ))
    except Exception as e:
        logger.error(f"Order {order.orderNumber}: production handoff email to {recipient} failed: {e}")
        return False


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
    except Exception:
        raise server_error(500, "Failed to capture order item actuals")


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
    except Exception:
        raise server_error(500, "Failed to generate calibration report")
