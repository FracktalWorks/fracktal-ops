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
import time
import uuid
import typing
import inspect
from fastapi.concurrency import run_in_threadpool
from app.services.file_sizes import add_file_sizes
from app.services.checkout_mode import review_before_payment, online_payments_enabled
from app.services.status_labels import order_status_label, delivery_method_label, is_pickup
from app.services.money import format_rupees
from app.services.file_links import StoredFileUrl
from app.services.local_time import format_ist_date
from app.services.project_lifecycle import settle_project_after_order
from app.services.project_names import project_display_name
import re
from typing import List, Optional
from pydantic import BaseModel, EmailStr, Field
from fastapi import APIRouter, HTTPException, Query, status, Depends, Request, Response
from app.api.core.db import db
from app.api.routes.auth import get_current_user_optional, require_role, get_current_user
from app.services.money import to_paise, rupees_of, DEFAULT_GST_RATE, compute_shipping_price, calculate_order_delivery_cost
from app.services.shipping import shipping_rates
from app.services.team_alerts import alert_team
from app.services.workflow_service import allowed_next_order_statuses
from app.services.production_gate import (
    can_override_unpaid,
    expire_stale_pending_payments,
    has_pending_payment,
    has_succeeded_payment,
    is_paid,
    production_block_reason,
)
from app.services.email_claims import email_claim_window, is_guest_order_owner, sole_account_for_email
from app.services.quote_claims import claimed_scope
from app.services.guest_security import mask_order_response
from app.services.workflow_service import validate_order_transition
from datetime import datetime, timezone
from prisma import Json
from prisma.enums import OrderStatus, QuoteStatus
from prisma.errors import UniqueViolationError
from app.services.order_drafts import (
    has_parts, prices_expired_at, draft_expired_at, close_draft, close_expired_drafts,
    closed_draft_ids, DraftNotOpen, REASON_DISCARDED, DRAFT_CLOSED_ACTION,
)
from app.services.review_stage import review_stage, is_unprintable, order_needs_staff_quote
from app.services.dfm_findings import summarize as summarize_dfm
from app.services.file_names import resolve_file_names
from app.api.core.errors import server_error
from app.services.customer_snapshot import (
    email_match_filter,
    normalize_customer_email,
    same_email,
    build_order_customer_snapshot,
    resolve_order_customer_identity,
)

router = APIRouter()


async def _is_only_account_for_email(current_user: dict, email: typing.Optional[str]) -> bool:
    """True when the caller's own account has this email (any case) and no
    other account does. Accounts that differ only by letter case could be
    made before emails were normalised; neither of them owns the address."""
    wanted = normalize_customer_email(email)
    if not wanted or normalize_customer_email(current_user.get("email")) != wanted:
        return False
    return await sole_account_for_email(db, current_user)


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
    # Only what checkout offers. A free string let "express" through: it
    # mapped to an Express order, but only "courier" is charged for, so the
    # delivery cost was 0.
    method: typing.Literal["pickup", "courier"] = "pickup"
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
    expectedDeliveryCostPaise: Optional[int] = None


class ShippingEstimateRequest(BaseModel):
    orderId: Optional[str] = None
    deliveryMethod: typing.Literal["pickup", "courier"] = "courier"
    cart: List[ConfirmOrderItemPayload] = Field(default_factory=list)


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


async def _resolve_checkout_shipping(
    delivery_method: str,
    *,
    existing_order: typing.Any = None,
    cart_items: Optional[List[ConfirmOrderItemPayload]] = None,
) -> float:
    """Compute authoritative delivery cost using the server's weight rules."""
    if delivery_method != "courier":
        return 0.0
    if existing_order is not None:
        total_weight_grams = _sum_existing_order_weight_grams(existing_order.items or [])
    elif cart_items:
        cart_quote_lines = await db.quotelineitem.find_many(
            where={"id": {"in": [item.quoteLineId for item in cart_items]}}
        )
        total_weight_grams = _sum_cart_weight_grams(cart_items, cart_quote_lines)
    else:
        total_weight_grams = 0.0
    return compute_shipping_price(total_weight_grams, **await shipping_rates())


def _not_a_draft(order: typing.Any) -> HTTPException:
    """Checkout of an order that is no longer a draft (#574)."""
    if str(getattr(order, "status", "")) == "cancelled":
        detail = (f"Order {order.orderNumber} was closed before checkout. "
                  "Open your project and confirm the parts again.")
    else:
        detail = f"Order {order.orderNumber} has already been placed. Open My Orders to see it."
    return HTTPException(status.HTTP_409_CONFLICT, detail)


@router.post("/checkout/shipping-estimate")
async def estimate_checkout_shipping(
    body: ShippingEstimateRequest,
    current_user: Optional[dict] = Depends(get_current_user_optional),
):
    """Return the authoritative server-calculated shipping cost for checkout."""
    existing_order = None
    if body.orderId:
        existing_order = await db.order.find_unique(
            where={"id": body.orderId},
            include={"items": {"include": {"quoteLine": True}}},
        )
        if not existing_order:
            raise HTTPException(status_code=404, detail="Order not found")
        if existing_order.userId:
            if not current_user:
                raise HTTPException(
                    status.HTTP_401_UNAUTHORIZED,
                    "This order belongs to a registered user. Please log in.",
                )
            # Anyone but staff must own the order (#571: a legacy 'user'-role
            # token passed the old role == "customer" check).
            if current_user.get("role") not in ("admin", "internal") and existing_order.userId != current_user.get("id"):
                raise HTTPException(
                    status.HTTP_403_FORBIDDEN,
                    "You do not have permission to view shipping for this order.",
                )

    delivery_cost = round(
        await _resolve_checkout_shipping(
            body.deliveryMethod,
            existing_order=existing_order,
            cart_items=body.cart,
        ),
        2,
    )
    return {
        "deliveryMethod": body.deliveryMethod,
        "deliveryCost": delivery_cost,
        "deliveryCostPaise": to_paise(delivery_cost),
        "estimatedDays": 7 if body.deliveryMethod == "courier" else 3,
    }


# ──────────────────────────────────────────────────────────────────────────────
# POST /api/customers/confirm-order  — customer confirms their configured part
# ──────────────────────────────────────────────────────────────────────────────


async def _resolve_existing_project_id(project_id: Optional[str]) -> Optional[str]:
    """Return project_id only if it exists in DB; otherwise log and return None.

    Prevents stale or local-only client project IDs (e.g. after a failed
    POST /api/projects/) from triggering a 500 ForeignKeyViolationError on
    orders_projectId_fkey when checkout updates an existing draft order.
    New orders need no call: create_order_from_quote_lines makes the same
    check before it writes projectId.
    """
    if not project_id:
        return None
    existing_project = await db.project.find_unique(where={"id": project_id})
    if not existing_project:
        logger.warning(f"Ignoring unknown projectId '{project_id}' during order write (no matching project row).")
        return None
    return project_id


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
        # Anyone but staff may link only their own account (#571: a legacy
        # 'user'-role token could create orders in another user's history).
        if current_user.get("role") not in ("admin", "internal") and current_user.get("id") != body.userId:
            raise HTTPException(status.HTTP_403_FORBIDDEN, "Cannot create an order for a different user.")

    try:
        from app.services.orders import create_order_from_quote_lines

        # create_order_from_quote_lines checks that the project exists before
        # it writes projectId, so a stale id needs no lookup here.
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


async def _submits_for_review(body: "CheckoutRequest", existing_order: typing.Any) -> bool:
    """Does this checkout submit the order for engineer review (no payment
    now)? A draft keeps the mode it was made in; a new order follows the
    current setting (services/checkout_mode.py)."""
    if body.orderId:
        return getattr(existing_order, "reviewBeforePayment", False) is True
    return await review_before_payment()


@router.post("/checkout", status_code=status.HTTP_201_CREATED)
async def place_order(
    body: CheckoutRequest,
    request: Request,
    current_user: Optional[dict] = Depends(get_current_user_optional),
):
    """
    If orderId is provided, updates the existing confirmed order to order_placed.
    Otherwise creates a new order (legacy flow).
    """
    try:
        # A password bcrypt can't take is refused before anything is placed.
        if body.password:
            from app.api.routes.auth import check_password_fits
            check_password_fits(body.password)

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
                # Anyone but staff must own the order (#571).
                if current_user.get("role") not in ("admin", "internal") and existing_order.userId != current_user.get("id"):
                    raise HTTPException(status.HTTP_403_FORBIDDEN, "You do not have permission to checkout this order.")
            # Only a draft is checked out. Nothing checked status before: a
            # placed, paid or closed order could be checked out again, and a
            # closed draft (#574) has no quote lines left, so its price expiry
            # would no longer stop it. Checked again under the lock below.
            if str(getattr(existing_order, "status", "")) != "model_confirmed":
                raise _not_a_draft(existing_order)

        # Real, weight-based delivery cost (money.py's compute_shipping_price)
        # from the items actually in this order, the same figure
        # /checkout/shipping-estimate showed. Checked before anything is
        # written (#571): a stale estimate returns 409 with no side effects
        # (it used to create or update the Customer row first).
        delivery_cost = await _resolve_checkout_shipping(
            body.delivery.method,
            existing_order=existing_order,
            cart_items=body.cart,
        )
        if body.expectedDeliveryCostPaise is not None and to_paise(delivery_cost) != body.expectedDeliveryCostPaise:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=f"Shipping charge changed to ₹{delivery_cost:.2f}. Please review the updated total and try again.",
            )

        is_staff = bool(current_user and current_user.get("role") in ("admin", "internal"))
        # Read once: the Pay Later check below and the payment mapping in
        # step 3 must agree even if an admin flips the setting mid-request.
        submit_for_review = await _submits_for_review(body, existing_order)

        # Pay Later is credit, and credit is a staff decision per order (#479,
        # owner decision 2026-12-14): staff send such an order to production
        # with a logged reason. Checkout no longer offers it (the payment
        # picker was removed), so only a direct API call could ask for it.
        # Refused here, before anything is written (#571). A review
        # submission is stored as pay_later by the server itself, below.
        if (
            str(body.payment.method).strip().lower() == "pay_later"
            and not is_staff
            and not submit_for_review
        ):
            raise HTTPException(
                status.HTTP_400_BAD_REQUEST,
                "Pay Later isn't available at checkout. Choose bank transfer, or contact us about credit terms.",
            )

        # ── 2. Safe Customer & Snapshot Handling (Issue #448) ─────────────────
        normalized_email = normalize_customer_email(body.customer.email)

        # Authenticated checkout protection: a logged-in customer may not submit
        # a different email address to alter or claim another customer's profile.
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
                    where={"email": email_match_filter(normalized_email)}
                )
                if inspect.isawaitable(res):
                    find_res = await res
            if find_res is None and hasattr(db.customer, "find_unique"):
                res_uniq = db.customer.find_unique(where={"email": normalized_email})
                if inspect.isawaitable(res_uniq):
                    find_res = await res_uniq
            # The filter only narrows; the exact normalised address decides.
            if find_res is not None and not same_email(getattr(find_res, "email", None), normalized_email):
                find_res = None
            existing_customer = find_res

        if existing_customer:
            customer = existing_customer
            if current_user and (is_staff or await _is_only_account_for_email(current_user, existing_customer.email)):
                # An authenticated user is checking out under their own email;
                # they are authorized to update their own Customer profile.
                # Not when another account has the address in another case.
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
        # delivery_cost was computed and checked in step 1b, before any write.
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
        # submit_for_review was read once, before the Pay Later check.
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
                    f"The prices in this order expired on {format_ist_date(expired)}. "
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
        # body.projectId once checked; a new order's own projectId is checked
        # by create_order_from_quote_lines.
        valid_project_id: Optional[str] = None
        if body.orderId and existing_order:
            # Update confirmed order → order_placed
            # Recompute subtotal from the persisted OrderItems when loaded so
            # checkout never relies on a stale confirm-time subtotal (#645).
            existing_items = getattr(existing_order, "items", None)
            if (
                isinstance(existing_items, list)
                and len(existing_items) > 0
                and all(isinstance(getattr(it, "totalPrice", None), (int, float)) for it in existing_items)
            ):
                subtotal = round(sum(float(getattr(it, "totalPrice", 0.0)) for it in existing_items), 2)
            else:
                subtotal = round(float(existing_order.subtotal or 0.0), 2)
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
            valid_project_id = await _resolve_existing_project_id(body.projectId)
            if body.projectName:
                update_data["projectName"] = body.projectName
            if valid_project_id:
                update_data["projectId"] = valid_project_id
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

            # Under the row lock, the same lock closing a draft takes (#574):
            # a draft closed after it was read above is never revived.
            from app.services.payments.service import _lock_order
            async with db.tx() as tx:
                await _lock_order(tx, body.orderId)
                locked = await tx.order.find_unique(where={"id": body.orderId})
                if locked is None or str(getattr(locked, "status", "")) != "model_confirmed":
                    raise _not_a_draft(existing_order)
                order = await tx.order.update(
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

            existing_user_for_email = [
                u for u in await db.user.find_many(where={"email": email_match_filter(customer.email)}, take=10)
                if same_email(u.email, customer.email)
            ]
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
                # The response carries a session for the new account: a sign-in.
                from app.api.routes.auth import log_sign_in
                await log_sign_in(request, new_user, method="checkout")

        # ── 5. Move the ordered parts out of the project ─────────────────────
        # They live on the order now. The project becomes 'ordered' only when
        # nothing is left in it; parts still with our engineers keep it open
        # (this used to set the WHOLE project 'ordered', hiding those parts
        # from the engineers' queue -- see services/project_lifecycle.py).
        # Never the raw body.projectId: a stale one would reach
        # settle_project_after_order and the response.
        resolved_project_id = valid_project_id or getattr(order, 'projectId', None)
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
                        "Our team checks your order and sends you one quote, usually "
                        "within 1 business day; parts that already have a price keep it. "
                        "Nothing is charged now; you pay only after you accept the quote.\n\n"
                        f"Follow your submission here: {frontend_url}/order/{order.id}\n\n"
                        "— Fracktal Works"
                    )
                else:
                    try:
                        from app.services.invoice import generate_invoice_pdf, order_summary_filename

                        order_for_invoice = order if getattr(order, "items", None) is not None else (
                            await db.order.find_unique(where={"id": order.id}, include={"items": True})
                        )
                        invoice_pdf_bytes = generate_invoice_pdf(order_for_invoice)
                        invoice_attachment = [(order_summary_filename(order), invoice_pdf_bytes, "pdf")]
                    except Exception as invoice_err:
                        logger.error(
                            f"Order {order.orderNumber} placed, but invoice PDF generation failed: {invoice_err}"
                        )
                    subject = f"Order received — {order.orderNumber}"
                    body = (
                        f"Hi {order_recipient_name or 'there'},\n\n"
                        f"Your order {order.orderNumber} has been placed.\n\n"
                        f"Subtotal: {format_rupees(subtotal)}\n"
                        f"GST: {format_rupees(tax_amount)}\n"
                        f"Delivery: {format_rupees(delivery_cost)}\n"
                        f"Total: {format_rupees(total_amount)}\n\n"
                        f"Delivery method: {delivery_method_label(delivery_method_enum)}\n\n"
                        f"Track your order here: {frontend_url}/order/{order.id}\n\n"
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

        # ── 7. Tell the team inbox (order_alert_email; best effort) ─────────
        await alert_team(order.id, "review" if submit_for_review else "placed")

        return {
            "message":     "Order placed successfully",
            "orderId":     order.id,
            "orderNumber": order.orderNumber,
            # A guest gets back what they typed (the order's own snapshot),
            # never the stored Customer row: that row may be someone else's,
            # found by the email alone, and is deliberately not overwritten.
            "customerId":  customer.id if current_user else None,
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
            } if current_user else {
                "id":      None,
                "name":    order_snapshot["billingName"],
                "email":   order_snapshot["contactEmail"],
                "phone":   order_snapshot["contactPhone"],
                "company": order_snapshot["billingCompany"],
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


class CustomerSearchItem(BaseModel):
    id: str
    name: str
    email: str
    company: Optional[str] = None
    phone: Optional[str] = None


class CustomerSearchResponse(BaseModel):
    customers: List[CustomerSearchItem]
    total: int


# ──────────────────────────────────────────────────────────────────────────────
# GET /api/customers/search  — lightweight staff customer search (#627)
# ──────────────────────────────────────────────────────────────────────────────
# Declared BEFORE GET /{customer_id} so FastAPI does not match "search" as {customer_id}.

@router.get(
    "/search",
    dependencies=[Depends(require_role(["admin", "internal"]))],
    response_model=CustomerSearchResponse,
)
async def search_customers(
    q: Optional[str] = Query(None, max_length=120),
    limit: int = Query(10, ge=1, le=20),
):
    """Search customers case-insensitively by name, company, or email."""
    query = q.strip() if isinstance(q, str) else ""
    if len(query) < 2:
        return {"customers": [], "total": 0}

    try:
        where: typing.Any = {
            "OR": [
                {"name": {"contains": query, "mode": "insensitive"}},
                {"company": {"contains": query, "mode": "insensitive"}},
                {"email": {"contains": query, "mode": "insensitive"}},
            ]
        }
        customers = await db.customer.find_many(
            where=where,
            order={"name": "asc"},
            take=limit,
        )
        total = await db.customer.count(where=where)
        return {
            "customers": [
                {
                    "id": c.id,
                    "name": c.name,
                    "email": c.email,
                    "company": getattr(c, "company", None),
                    "phone": getattr(c, "phone", None),
                }
                for c in customers
            ],
            "total": total,
        }
    except Exception:
        raise server_error(500, "Failed to search customers")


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
    return {
        "reviewBeforePayment": await review_before_payment(),
        # Off while payments are paused: the customer pages hide every Pay
        # button and say our team will contact them with payment details.
        "onlinePaymentsEnabled": await online_payments_enabled(),
    }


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
        # By email only for quotes made since the account (email_claims.py),
        # or quotes the account claimed from their email's link
        # (quote_claims.py). Either way the address must still match, and,
        # as in _assert_quote_owner, never through an order or project that
        # belongs to an account: those are matched by userId above.
        order_unlinked = {"OR": [{"orderId": None}, {"order": {"is": {"userId": None}}}]}
        project_unlinked = {"OR": [{"projectId": None}, {"project": {"is": {"userId": None}}}]}
        email_matches: typing.List[typing.Dict[str, typing.Any]] = [
            {
                "customer": {"is": {"email": email_match_filter(caller_email)}},
                "AND": [order_unlinked, project_unlinked],
            },
            {"order": {"is": {"userId": None, "customer": {"is": {"email": email_match_filter(caller_email)}}}}},
            {
                "project": {"is": {"userId": None, "customerEmail": email_match_filter(caller_email)}},
                "AND": [order_unlinked],
            },
        ]
        # And only when no other account has the address in another letter
        # case (#683): one query for the whole list, not one per quote.
        by_email = bool(caller_email) and await sole_account_for_email(db, current_user)
        claim_window = email_claim_window(current_user)
        if by_email and claim_window:
            for match in email_matches:
                ownership_conditions.append({"createdAt": claim_window, **match})
        claimed = await claimed_scope(db, caller_id) if by_email else None
        if claimed:
            for match in email_matches:
                ownership_conditions.append({**claimed, **match})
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
            from app.api.routes.quotes import _quote_totals, _totals_view

            # include_snapshot: without it _quote_totals returns no "snapshot",
            # and a quote's discount and Additional Services never reached
            # My Quotes (#559 review).
            group_totals = await _quote_totals([_totals_view(i) for i in group], include_snapshot=True)
            revalidated = group_totals.get("snapshot")
            if revalidated is not None:
                d["calculatedPrice"] = revalidated["discountedSubtotal"]
                d["quantity"] = 1
                d["taxAmount"] = revalidated["taxAmount"]
                d["shippingPrice"] = revalidated["shippingPrice"]
                d["totalAmount"] = revalidated["totalAmount"]
                d["discountPercent"] = revalidated["discountPercent"]
                d["discountAmount"] = revalidated["discountAmount"]
                d["customServicesSubtotal"] = revalidated["customServicesSubtotal"]
                if len(group) > 1:
                    d["fileName"] = f"Project ({len(group)} files)"
            elif len(group) > 1:
                # One card per multi-file quote: the page computes
                # calculatedPrice x quantity + tax + shipping, so the card
                # carries the group's line total with quantity 1, its summed
                # GST, and shipping once. A one-line quote keeps its real unit
                # price and quantity.
                d["calculatedPrice"] = group_totals["subtotal"]
                d["quantity"] = 1
                d["taxAmount"] = group_totals["taxAmount"]
                d["shippingPrice"] = group_totals["shippingPrice"]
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

# Statuses a multi-status filter may name: every order status except the
# pre-checkout draft, which has its own single-status view.
_LISTABLE_ORDER_STATUSES = frozenset({
    "placed", "confirmed", "quote_approved", "pending_payment", "paid", "in_production",
    "quality_check", "ready", "shipped", "delivered", "cancelled", "refunded",
})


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

    Pre-checkout orders: a customer's Continue click creates an Order in
    'model_confirmed' before any checkout or payment. Those are not placed
    orders, so with no status_filter they are excluded from both the list
    and `total` (internal Orders list, dashboard counts, customer My Orders).
    Pass status_filter=model_confirmed to get them ("Awaiting checkout").
    """
    try:
        is_staff = bool(current_user and current_user.get("role") in ("admin", "internal"))
        # Once per request (#683), for the email filter and every row's mask.
        sole_account = bool(current_user) and not is_staff and await sole_account_for_email(db, current_user)

        where: typing.Any = {}
        requested: typing.Set[str] = {status_filter} if status_filter else set()
        if status_filter and "," in status_filter:
            # Several statuses at once (the staff Today page asks for every
            # open order, so delivered/cancelled ones can't crowd it out of
            # the row limit). Pre-checkout drafts keep their own filter.
            wanted = [s.strip() for s in status_filter.split(",") if s.strip()]
            unknown = [s for s in wanted if s not in _LISTABLE_ORDER_STATUSES]
            if unknown or not wanted:
                raise HTTPException(status.HTTP_400_BAD_REQUEST, f"Unknown order status: {', '.join(unknown) or status_filter}")
            where["status"] = {"in": wanted}
            requested = set(wanted)
        elif status_filter:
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
            # And only for the one account with the address in any letter case.
            claim_window = email_claim_window(current_user)
            if caller_email and claim_window and sole_account:
                ownership_conditions.append({
                    "userId": None,
                    "createdAt": claim_window,
                    "customer": {"is": {"email": email_match_filter(caller_email)}},
                })
                ownership_conditions.append({
                    "userId": None,
                    "createdAt": claim_window,
                    "contactEmail": email_match_filter(caller_email),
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

        # A closed draft (#574) was never an order: it stays out of the lists.
        # Staff still find it under the Cancelled filter (owner, 2026-12-14).
        # A closed draft is stored as cancelled, so any filter that asks for
        # cancelled orders (alone or in a comma list) hides it the same way.
        asks_cancelled = "cancelled" in requested
        if (not status_filter or asks_cancelled) and not (is_staff and asks_cancelled):
            hidden = await closed_draft_ids(db)
            if hidden:
                where["AND"] = [*where.get("AND", []), {"id": {"not_in": hidden}}]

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
                # A draft whose prices expired closes now (#574), so nobody is
                # shown a total we no longer stand behind. The retention job
                # closes the ones nobody opens. If closing fails, the draft
                # stays listed with its "prices expired" label.
                expired_ids = [o.id for o in orders if draft_expired_at(o, expiry_by_order.get(o.id, []))]
                if expired_ids:
                    try:
                        closed = set(await close_expired_drafts(order_ids=expired_ids, client=db))
                    except Exception as close_err:
                        logger.error(f"Closing expired drafts failed: {close_err}")
                        closed = set()
                    orders = [o for o in orders if o.id not in closed]
                    total = max(total - len(closed), 0)
        # Submitted orders: needs a quote / quote sent / quote rejected, so
        # staff and customers see the hand-off without email (review_stage.py).
        lines_by_order: dict = {}
        review_ids = [o.id for o in orders if getattr(o, "reviewBeforePayment", False) is True and o.status == "placed"]
        if review_ids:
            for line in await db.quotelineitem.find_many(where={"orderId": {"in": review_ids}}):
                lines_by_order.setdefault(line.orderId, []).append(line)
        orders_dicts = [
            _serialize_order_summary(
                o,
                lines_by_order,
                status_filter=status_filter,
                expiry_by_order=expiry_by_order,
                is_staff=is_staff,
                current_user=current_user,
                sole_account=sole_account,
            )
            for o in orders
        ]
        return {"orders": orders_dicts, "total": total}
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Failed to fetch orders: {e}")
        raise server_error(500, "Failed to fetch orders")


def _serialize_order_summary(
    o: typing.Any,
    lines_by_order: dict,
    *,
    status_filter: Optional[str] = None,
    expiry_by_order: Optional[dict] = None,
    is_staff: bool = False,
    current_user: Optional[dict] = None,
    sole_account: bool = False,
) -> dict:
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
    for item_dict in (o_dict.get("items") or []):
        item_dict["cannotPrint"] = is_unprintable(item_dict)
    o_dict["reviewStage"] = review_stage(o, lines_by_order.get(o.id, []))
    if is_staff:
        # The order page's own rule (production_gate.py), so the staff Today
        # page can list orders ready for production without a second copy of
        # it in the browser. Staff only: it names the payment method.
        o_dict["productionBlockedReason"] = (
            None if getattr(o, "sentToProductionAt", None) else production_block_reason(o)
        )
    if status_filter == "model_confirmed" and expiry_by_order is not None:
        expired = prices_expired_at(expiry_by_order.get(o.id, []))
        o_dict["pricesExpiredAt"] = expired.isoformat() if expired else None
    if o.userId is None and not is_staff and not is_guest_order_owner(o, current_user, sole_account=sole_account):
        o_dict = mask_order_response(o_dict)
    return o_dict


# ──────────────────────────────────────────────────────────────────────────────
# GET /api/customers/orders/needs-quote  — canonical staff needs-quote orders
# ──────────────────────────────────────────────────────────────────────────────

@router.get("/orders/needs-quote", dependencies=[Depends(require_role(["admin", "internal"]))])
async def list_needs_quote_orders():
    """Return the complete, deduplicated set of submitted orders needing a staff quote.

    Canonical rule: reviewBeforePayment is True, status == "placed", and
    reviewStage is "needs_quote" or "quote_rejected" (never capped by list_orders
    or quote-line pagination limits, and includes orders with zero quote lines).
    """
    try:
        where: typing.Any = {
            "reviewBeforePayment": True,
            "status": "placed",
        }
        hidden = await closed_draft_ids(db)
        if hidden:
            where["id"] = {"not_in": hidden}

        orders = await db.order.find_many(
            where=where,
            order={"createdAt": "desc"},
            include={"customer": True, "items": True},
        )
        lines_by_order: dict = {}
        order_ids = [o.id for o in orders]
        if order_ids:
            for line in await db.quotelineitem.find_many(where={"orderId": {"in": order_ids}}):
                lines_by_order.setdefault(line.orderId, []).append(line)

        seen_ids: set = set()
        orders_dicts = []
        for o in orders:
            if o.id in seen_ids:
                continue
            seen_ids.add(o.id)
            order_lines = lines_by_order.get(o.id, [])
            if not order_needs_staff_quote(o, order_lines):
                continue
            orders_dicts.append(
                _serialize_order_summary(o, lines_by_order, is_staff=True)
            )
        return {"orders": orders_dicts, "count": len(orders_dicts)}
    except Exception as e:
        logger.error(f"Failed to fetch needs-quote orders: {e}")
        raise server_error(500, "Failed to fetch needs-quote orders")


# ──────────────────────────────────────────────────────────────────────────────
# GET /api/customers/orders/{order_id}  — single order detail
# ──────────────────────────────────────────────────────────────────────────────

def _customer_safe_quote_lines(order: typing.Any, o_dict: typing.Dict[str, typing.Any]) -> None:
    """Show a customer the order's quote lines the way GET /api/quotes/{id}
    does: through quotes.py's customer serialiser (no cost breakdown, staff
    notes or engine/slicer/config snapshots) and never a draft, which is
    staff work in progress. Rebuilt from the Prisma rows, not o_dict, so the
    serialiser sees the same objects it does in quotes.py."""
    from app.api.routes.quotes import _serialize_line_item

    def is_draft(line: typing.Any) -> bool:
        return getattr(line, "status", None) == "draft"

    def view(line: typing.Any) -> typing.Optional[typing.Dict[str, typing.Any]]:
        if line is None or is_draft(line):
            return None
        d = _serialize_line_item(line, for_customer=True)
        # The included UploadedFile row (storage URL, geometry hash,
        # retention bookkeeping) is for the staff quote builder only.
        d.pop("uploadedFile", None)
        return d

    o_dict["quoteLineItems"] = [
        v for v in (view(q) for q in (getattr(order, "quoteLineItems", None) or [])) if v is not None
    ]
    lines_by_item = {getattr(it, "id", None): getattr(it, "quoteLine", None) for it in (getattr(order, "items", None) or [])}
    for item_dict in o_dict.get("items") or []:
        if not isinstance(item_dict, dict):
            continue
        line = lines_by_item.get(item_dict.get("id"))
        if line is not None and is_draft(line):
            # get_order derived rotation and DFM findings from the raw line;
            # for a draft the item shows as if it had no line at all.
            item_dict["quoteLine"] = None
            item_dict["quoteLineId"] = None
            item_dict["rotationXDeg"] = item_dict["rotationYDeg"] = item_dict["rotationZDeg"] = None
            item_dict.pop("dfmFindings", None)
        elif "quoteLine" in item_dict:
            item_dict["quoteLine"] = view(line)


@router.get("/orders/{order_id}")
async def get_order(order_id: str, current_user: Optional[dict] = Depends(get_current_user_optional)):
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
                # The priced upload's measured size, for the staff quote
                # builder (it showed "Size not measured" on sliced parts).
                "items": {"include": {"quoteLine": {"include": {"uploadedFile": True}}}},
                "quoteLineItems": True,
                "adjustments": True,
            },
        )
        if not order:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="We couldn't find this order.",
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
        raw_adjustments = getattr(order, "adjustments", None) or []
        o_dict["adjustments"] = [
            {
                "id": getattr(adj, "id", None) if not isinstance(adj, dict) else adj.get("id"),
                "type": getattr(adj, "type", "service") if not isinstance(adj, dict) else adj.get("type", "service"),
                "description": getattr(adj, "description", "") if not isinstance(adj, dict) else adj.get("description", ""),
                "amount": rupees_of(adj, "amount") if not isinstance(adj, dict) else float(adj.get("amount") or 0.0),
                "taxable": bool(getattr(adj, "taxable", True) if not isinstance(adj, dict) else adj.get("taxable", True)),
            }
            for adj in raw_adjustments
        ]
        # Surface the CUSTOMER's original orientation (from the linked
        # QuoteLineItem.configJson, if any) directly on each order item so
        # internal's re-analyze can reproduce the same slice instead of
        # always re-slicing in the raw upload orientation. Flattened onto
        # the item rather than left nested in quoteLine.configJson so the
        # frontend doesn't need to know that internal shape.
        # The stored size of each part's file (file_sizes.py): a large direct
        # upload has no quote line to carry it, and the staff builder and the
        # customer's pages must not preview or download it whole.
        await add_file_sizes(db, o_dict.get("items") or [], "folderPath")
        for item_dict in (o_dict.get("items") or []):
            item_dict["cannotPrint"] = is_unprintable(item_dict)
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
        # The order page shows this instead of offering a Send to Production
        # the server would refuse (found 2026-10-23, FW-1A16767E387).
        # Nothing to wait for once it has been sent.
        quote_lines = getattr(order, "quoteLineItems", None) or []
        sent_quote_lines = [q for q in quote_lines if getattr(q, "sentAt", None) is not None]
        has_declineable_quote = any(
            str(getattr(q, "status", "")) in ("sent", "viewed", "accepted")
            for q in sent_quote_lines
        )
        order_status_str = str(getattr(order, "status", ""))
        # Paid means orders.paidAt (#503), written with the succeeded payment,
        # so this needs no payment-row lookup.
        paid = is_paid(order)
        o_dict["hasSucceededPayment"] = paid
        o_dict["quoteBacked"] = len(sent_quote_lines) > 0
        o_dict["canDeclineQuote"] = (
            order_status_str in ("placed", "quote_approved", "pending_payment")
            and not paid
            and has_declineable_quote
        )
        blocked_reason = None if order.sentToProductionAt else production_block_reason(order)
        o_dict["productionBlockedReason"] = blocked_reason
        # What staff may move this order to next (#377, #535); the status menu
        # offers only these, and PATCH .../status enforces the same rule.
        o_dict["allowedNextStatuses"] = allowed_next_order_statuses(
            order.status, production_blocked=blocked_reason is not None,
            pickup=str(getattr(order, "deliveryMethod", "") or "") == "pickup",
            sent=bool(getattr(order, "sentToProductionAt", None)),
        )
        o_dict["paymentRecord"] = await _latest_payment_record(order.id)
        if is_staff:
            # Staff may send it before payment, with a reason (#479), and the
            # page shows who did and why once they have.
            o_dict["productionOverrideAllowed"] = blocked_reason is not None and can_override_unpaid(order)
            o_dict["productionOverride"] = await _unpaid_production_override(order.id) if order.sentToProductionAt else None
            from app.services.payments.service import get_payment_reconciliation
            try:
                o_dict["paymentReconciliation"] = await get_payment_reconciliation(order.id, client=db)
            except Exception as e:
                logger.warning(f"Could not load payment reconciliation for order {order.id}: {e}")
                o_dict["paymentReconciliation"] = []
        if not is_staff:
            _customer_safe_quote_lines(order, o_dict)
        if order.userId is None and not is_staff and not is_guest_order_owner(
            order, current_user, sole_account=bool(current_user) and await sole_account_for_email(db, current_user),
        ):
            return mask_order_response(o_dict)
        return o_dict
    except HTTPException:
        raise
    except Exception:
        raise server_error(500, "Failed to fetch order")


# ──────────────────────────────────────────────────────────────────────────────
# GET /api/customers/orders/{order_id}/invoice  — download order invoice PDF
# ──────────────────────────────────────────────────────────────────────────────

# Statuses eligible for downloading an order summary PDF.
# Excludes pre-checkout drafts (draft, model_confirmed), pending_payment, cancelled, and refunded.
# Note: unpaid `placed` (e.g. pay_later / review) and `quote_approved` are currently included
# pending product confirmation on whether unpaid orders should be downloadable.
ORDER_SUMMARY_ELIGIBLE_STATUSES = {
    "placed",
    "quote_approved",
    "paid",
    "confirmed",
    "in_production",
    "quality_check",
    "ready",
    "shipped",
    "delivered",
}


@router.get("/orders/{order_id}/invoice")
async def get_order_invoice(
    order_id: str,
    current_user: Optional[dict] = Depends(get_current_user_optional),
):
    """Generate and return an order summary PDF for an eligible order.

    Ownership & authorization check:
    - Requires an authenticated caller (401 Unauthorized otherwise), including for guest orders.
    - Staff (internal or admin) -> allowed for any eligible order.
    - Customer -> allowed only when order.userId matches current_user.id (403 Forbidden otherwise,
      including for unlinked guest orders).
    - Order status must be in ORDER_SUMMARY_ELIGIBLE_STATUSES (409 Conflict otherwise).
    """
    try:
        if not current_user:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Authentication required to download this order summary.",
            )

        t_lookup = time.monotonic()
        order = await db.order.find_unique(
            where={"id": order_id},
            include={
                "customer": True,
                "items": True,
                "adjustments": True,
            },
        )
        lookup_ms = (time.monotonic() - t_lookup) * 1000.0
        if not order:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="We couldn't find this order.",
            )

        is_staff = bool(current_user.get("role") in ("admin", "internal"))
        if not is_staff:
            if not order.userId or current_user.get("id") != order.userId:
                raise HTTPException(
                    status_code=status.HTTP_403_FORBIDDEN,
                    detail="You do not have permission to download this order summary.",
                )

        order_status = str(getattr(order, "status", "") or "")
        if order_status not in ORDER_SUMMARY_ELIGIBLE_STATUSES:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=f"Order summary is not available for orders in '{order_status}' status.",
            )

        from app.services.invoice import generate_invoice_pdf, order_summary_filename

        t_pdf = time.monotonic()
        try:
            pdf_bytes = await run_in_threadpool(generate_invoice_pdf, order)
        except Exception as invoice_err:
            logger.error(f"Failed to generate order summary PDF for order {order_id}: {invoice_err}")
            raise server_error(500, "Failed to generate order summary PDF")
        pdf_ms = (time.monotonic() - t_pdf) * 1000.0

        if not pdf_bytes or not isinstance(pdf_bytes, bytes):
            logger.error(f"Order summary generator returned invalid payload for order {order_id}")
            raise server_error(500, "Failed to generate order summary PDF")

        logger.info(
            f"Generated order summary PDF for order {order_id} "
            f"(lookup={lookup_ms:.1f}ms, pdf={pdf_ms:.1f}ms, bytes={len(pdf_bytes)})"
        )

        filename = order_summary_filename(order)

        return Response(
            content=pdf_bytes,
            media_type="application/pdf",
            headers={
                "Content-Disposition": f'attachment; filename="{filename}"',
                "Content-Type": "application/pdf",
            },
        )
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Failed to fetch order summary {order_id}: {e}")
        raise server_error(500, "Failed to download order summary")


# ──────────────────────────────────────────────────────────────────────────────
# POST /api/customers/orders/{order_id}/discard  — drop an unplaced draft (#574)
# ──────────────────────────────────────────────────────────────────────────────

@router.post("/orders/{order_id}/discard")
async def discard_draft_order(order_id: str, current_user: Optional[dict] = Depends(get_current_user_optional)):
    """The customer drops a draft they never checked out ("Awaiting checkout").

    Same ownership rule as removing a part (CRIT-10): a guest draft by its
    UUID, one linked to an account only by that user or staff. Only a draft
    (model_confirmed) can be discarded; anything checked out is a 409. It is
    cancelled with the reason logged, its parts are freed to order again,
    and no email is sent (owner decision, 2026-12-12).
    """
    try:
        uuid.UUID(order_id)
    except ValueError:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Order not found.")
    order = await db.order.find_unique(where={"id": order_id})
    if not order:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Order not found.")
    is_staff = bool(current_user and current_user.get("role") in ("admin", "internal"))
    if order.userId and not is_staff and (not current_user or current_user.get("id") != order.userId):
        raise HTTPException(status.HTTP_403_FORBIDDEN, "You do not have permission to modify this order.")
    discarded = {"orderId": order_id, "orderNumber": order.orderNumber, "status": "cancelled"}

    async def closed_already() -> bool:
        # Already closed (it expired, or another tab discarded it): the
        # customer's wish is met, so this is not an error.
        current = await db.order.find_unique(where={"id": order_id})
        if current is None or str(current.status) != "cancelled":
            return False
        return await db.activitylog.find_first(
            where={"orderId": order_id, "action": DRAFT_CLOSED_ACTION}
        ) is not None

    not_a_draft = HTTPException(
        status.HTTP_409_CONFLICT,
        f"Order {order.orderNumber} has already been checked out, so it can't be discarded.",
    )
    if str(order.status) != "model_confirmed":
        if await closed_already():
            return discarded
        raise not_a_draft
    try:
        await close_draft(order_id, reason=REASON_DISCARDED, actor_id=(current_user or {}).get("id"), client=db)
    except DraftNotOpen:
        if await closed_already():
            return discarded
        raise not_a_draft
    except Exception:
        raise server_error(500, "Failed to discard the order")
    return discarded


# ──────────────────────────────────────────────────────────────────────────────
# DELETE /api/customers/orders/{order_id}/items/{item_id}  — remove item from order
# ──────────────────────────────────────────────────────────────────────────────

@router.delete("/orders/{order_id}/items/{item_id}")
async def remove_item_from_order(order_id: str, item_id: str, current_user: Optional[dict] = Depends(get_current_user_optional)):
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
                detail="We couldn't find this order.",
            )

        if order.userId:
            is_staff = bool(current_user and current_user.get("role") in ("admin", "internal"))
            if not is_staff and (not current_user or current_user.get("id") != order.userId):
                raise HTTPException(status.HTTP_403_FORBIDDEN, "You do not have permission to modify this order.")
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
        # Never leave an empty order behind (#402: four empty Rs 0 orders
        # in production). The last part can't be removed. Counted under the
        # order row lock, so two removals at once can't both pass the check.
        # A whole draft is dropped with Discard instead (#574).
        from app.services.payments.service import _lock_order
        last_part = HTTPException(
            status.HTTP_409_CONFLICT,
            "This is the only part in the order, so it can't be removed. "
            "To drop the whole order, discard it from My Orders.",
        )
        if len(order.items or []) <= 1:
            raise last_part
        async with db.tx() as tx:
            await _lock_order(tx, order_id)
            # Checked again under the lock: checkout or a payment may have
            # moved the order on since it was read above (#576 review).
            locked = await tx.order.find_unique(where={"id": order_id})
            if locked is None or str(getattr(locked, "status", "")) != "model_confirmed":
                raise HTTPException(
                    status.HTTP_409_CONFLICT,
                    f"Order {order.orderNumber} has been placed; parts can no longer be removed from it.",
                )
            if await tx.orderitem.count(where={"orderId": order_id}) <= 1:
                raise last_part
            removed = next((it for it in (order.items or []) if it.id == item_id), None)
            line_id = getattr(removed, "quoteLineId", None)
            await tx.orderitem.delete(where={"id": item_id})
            # Its quote line goes back to draft and off this order (#574), as
            # a review resubmission releases a draft's lines: it no longer
            # shows on the order, and the part can be ordered again.
            if isinstance(line_id, str) and line_id:
                line = await tx.quotelineitem.find_unique(where={"id": line_id})
                if line is not None and getattr(line, "orderId", None) == order_id:
                    await tx.quotelineitem.update(
                        where={"id": line_id},
                        data=typing.cast(typing.Any, {"status": "draft", "order": {"disconnect": True}}),
                    )

            # Recalculate totals under the same lock (#402 review): done
            # after the commit, a removal running at the same moment could
            # write its older totals last, still counting a deleted part,
            # and checkout charges the stored total.
            remaining_items = await tx.orderitem.find_many(
                where={"orderId": order_id},
                include={"quoteLine": True},
            )
            printable_items = [it for it in remaining_items if not is_unprintable(it)]
            new_subtotal = round(sum((item.totalPrice or 0.0) for item in printable_items), 2)
            new_delivery_cost = calculate_order_delivery_cost(order, printable_items, **await shipping_rates())
            new_tax = round(new_subtotal * DEFAULT_GST_RATE, 2)
            new_total = round(new_subtotal + new_delivery_cost + new_tax, 2)

            # Update order with new totals — including the integer-paise
            # counterparts and recalculated deliveryCost/deliveryCostPaise.
            await tx.order.update(
                where={"id": order_id},
                data=typing.cast(typing.Any, {
                    "subtotal": new_subtotal,
                    "subtotalPaise": to_paise(new_subtotal),
                    "taxAmount": new_tax,
                    "taxAmountPaise": to_paise(new_tax),
                    "deliveryCost": new_delivery_cost,
                    "deliveryCostPaise": to_paise(new_delivery_cost),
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
# PATCH /api/customers/orders/{order_id}/items/{item_id} — review & price item
# ──────────────────────────────────────────────────────────────────────────────

class OrderItemReviewUpdate(BaseModel):
    unitPrice: Optional[float] = Field(default=None, ge=0)
    cannotPrint: Optional[bool] = None
    note: Optional[str] = Field(default=None, max_length=2000)


@router.patch("/orders/{order_id}/items/{item_id}", dependencies=[Depends(require_role(["admin", "internal"]))])
async def update_order_item_review(
    order_id: str,
    item_id: str,
    body: OrderItemReviewUpdate,
    current_user: Optional[dict] = Depends(get_current_user_optional),
):
    """Internal review action on an order item:
    1. Price the item by setting unitPrice (recalculates order subtotal/tax/total).
    2. Mark the item as unprintable (cannotPrint=True) with a note/description why it cannot be printed.
    """
    try:
        order = await db.order.find_unique(where={"id": order_id}, include={"items": True, "quoteLineItems": True})
        if not order:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="We couldn't find this order.")

        # Guard 1: Cannot change prices on paid or fulfilling orders
        PAID_OR_LOCKED_STATUSES = {
            "paid", "confirmed", "in_production", "quality_check", "ready", "shipped", "delivered", "cancelled", "refunded"
        }
        order_status = str(getattr(order, "status", "") or "placed")
        order_number = getattr(order, "orderNumber", None) or order_id
        # Paid means orders.paidAt (#503); a captured payment flagged for a
        # refund (#489) leaves it unset and must not block staff re-quoting.
        already_paid = order_status in PAID_OR_LOCKED_STATUSES or is_paid(order)

        if already_paid:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=f"Prices on order {order_number} can't change now. Order status: {order_status_label(order_status)}."
            )

        # Guard 2: Once a price is declared to the customer (quote_sent or quote_approved),
        # it is locked against modification until recalled or revised.
        quote_lines = getattr(order, "quoteLineItems", None) or []
        current_stage = review_stage(order, quote_lines)
        if current_stage == "quote_sent" or order_status == "quote_approved":
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=f"Cannot change price: quote has already been declared to the customer. Recall the quote to make price revisions."
            )

        target_item = next((item for item in (order.items or []) if item.id == item_id), None)
        if not target_item:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"Item '{item_id}' not found in order '{order_id}'.")

        item_update: typing.Dict[str, typing.Any] = {}

        if body.cannotPrint is True:
            note = (body.note or "").strip()
            item_update["reviewReason"] = "cannot_print"
            item_update["operatorNotes"] = note or None
            # When marked unprintable, zero out its price so customer is not charged for broken parts
            item_update["unitPrice"] = 0.0
            item_update["totalPrice"] = 0.0
            item_update["unitPricePaise"] = 0
            item_update["totalPricePaise"] = 0
        elif body.cannotPrint is False:
            item_update["reviewReason"] = None
            item_update["operatorNotes"] = None

        if body.cannotPrint is not True and body.unitPrice is not None:
            unit_price = round(float(body.unitPrice), 2)
            total_price = round(unit_price * target_item.quantity, 2)
            item_update["unitPrice"] = unit_price
            item_update["totalPrice"] = total_price
            item_update["unitPricePaise"] = to_paise(unit_price)
            item_update["totalPricePaise"] = to_paise(total_price)

        if item_update:
            await db.orderitem.update(
                where={"id": item_id},
                data=typing.cast(typing.Any, item_update)
            )

        # Recalculate order bill whenever an item price changes or is zeroed out by cannotPrint
        if "unitPrice" in item_update:
            all_items = await db.orderitem.find_many(where={"orderId": order_id}, include={"quoteLine": True})
            # A Cannot Print part costs nothing and ships nothing: delivery
            # follows the printable parts' weight, like checkout (#480).
            printable = [it for it in all_items if not is_unprintable(it)]
            new_subtotal = round(sum((it.totalPrice or 0.0) for it in printable), 2)
            new_tax = round(new_subtotal * DEFAULT_GST_RATE, 2)
            delivery_cost = calculate_order_delivery_cost(order, printable, **await shipping_rates())
            new_total = round(new_subtotal + delivery_cost + new_tax, 2)

            await db.order.update(
                where={"id": order_id},
                data=typing.cast(typing.Any, {
                    "subtotal": new_subtotal,
                    "subtotalPaise": to_paise(new_subtotal),
                    "taxAmount": new_tax,
                    "taxAmountPaise": to_paise(new_tax),
                    "deliveryCost": delivery_cost,
                    "deliveryCostPaise": to_paise(delivery_cost),
                    "totalAmount": new_total,
                    "totalAmountPaise": to_paise(new_total),
                })
            )

        actor_id = current_user.get("id") if current_user else None
        if body.cannotPrint is True:
            await db.activitylog.create(
                data=typing.cast(typing.Any, {
                    "orderId": order_id,
                    "action": "item_marked_unprintable",
                    "userId": actor_id,
                    "details": Json({
                        "itemId": item_id,
                        "fileName": target_item.fileName,
                        "note": body.note,
                    })
                })
            )
        elif body.unitPrice is not None:
            await db.activitylog.create(
                data=typing.cast(typing.Any, {
                    "orderId": order_id,
                    "action": "item_price_updated",
                    "userId": actor_id,
                    "details": Json({
                        "itemId": item_id,
                        "fileName": target_item.fileName,
                        "unitPrice": body.unitPrice,
                    })
                })
            )

        updated_item = await db.orderitem.find_unique(where={"id": item_id})
        updated_order = await db.order.find_unique(where={"id": order_id})
        item_dict = (
            updated_item.model_dump()
            if hasattr(updated_item, "model_dump")
            else updated_item.dict()
            if updated_item
            else None
        )
        if item_dict is not None:
            item_dict["cannotPrint"] = is_unprintable(item_dict)
        return {
            "success": True,
            "item": item_dict,
            "order": {
                "id": updated_order.id,
                "subtotal": updated_order.subtotal,
                "taxAmount": updated_order.taxAmount,
                "totalAmount": updated_order.totalAmount,
            } if updated_order else None
        }
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Failed to update order item {item_id}: {e}")
        raise server_error(500, "Failed to update order item")


def unprintable_note(item: typing.Any) -> str:
    """Extracts the clean engineer feedback or note from an unprintable item."""
    if not item:
        return "Did not meet manufacturing specifications."
    op_notes = (getattr(item, "operatorNotes", None) if not isinstance(item, dict) else item.get("operatorNotes")) or ""
    op_notes = op_notes.strip()
    if op_notes:
        if op_notes.lower().startswith("cannot be printed:"):
            return op_notes[len("cannot be printed:"):].strip()
        return op_notes
    note = (getattr(item, "note", None) if not isinstance(item, dict) else item.get("note")) or ""
    note = note.strip()
    if note:
        return note
    review_reason = (getattr(item, "reviewReason", None) if not isinstance(item, dict) else item.get("reviewReason")) or ""
    review_reason = review_reason.strip()
    if review_reason and review_reason not in ("cannot_print", "unprintable"):
        if review_reason.lower().startswith("cannot be printed:"):
            return review_reason[len("cannot be printed:"):].strip()
        return review_reason
    return "Did not meet manufacturing specifications."


# ──────────────────────────────────────────────────────────────────────────────
# POST /api/customers/orders/{order_id}/send-quote — 1-click send reviewed quote
# ──────────────────────────────────────────────────────────────────────────────

@router.post("/orders/{order_id}/send-quote", dependencies=[Depends(require_role(["admin", "internal"]))])
async def send_order_quote(
    order_id: str,
    current_user: Optional[dict] = Depends(get_current_user_optional),
):
    """Staff send the reviewed quote to the customer in 1 click.
    Creates or updates the QuoteLineItems with sentAt, sets reviewStage to 'quote_sent',
    and notifies the customer that their quote is ready for acceptance and payment.
    """
    try:
        order = await db.order.find_unique(where={"id": order_id}, include={"items": True, "customer": True})
        if not order:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="We couldn't find this order.")

        # Status check: order must be awaiting review (status == 'placed') and not already paid / in-production / terminal
        PAID_OR_TERMINAL_STATUSES = {
            "paid", "confirmed", "in_production", "quality_check", "ready", "shipped", "delivered",
            "cancelled", "refunded", "quote_approved", "pending_payment"
        }
        order_status = str(getattr(order, "status", "") or "placed")
        order_number = getattr(order, "orderNumber", None) or order_id
        # Paid means orders.paidAt (#503); a captured payment flagged for a
        # refund (#489) leaves it unset and must not block staff re-quoting.
        already_paid = order_status in PAID_OR_TERMINAL_STATUSES or is_paid(order)

        if order_status != "placed" or already_paid:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=f"Cannot send quote for order {order_number}: order is in '{order_status}' status and is not awaiting review."
            )

        if not order.items:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Order has no items.")

        unpriced = [
            item for item in order.items
            if not is_unprintable(item) and (item.unitPrice is None or item.unitPrice <= 0)
        ]
        if unpriced:
            unpriced_names = ", ".join(item.fileName or item.id for item in unpriced[:3])
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"Please price all parts before sending the quote ({unpriced_names} still unpriced)."
            )

        printable_items = [item for item in order.items if not is_unprintable(item) and (item.totalPrice or 0) > 0]
        if not printable_items:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="All items in this order are marked as Cannot Print. Cancel the order instead of sending an empty quote."
            )

        excluded = [
            {
                "fileName": item.fileName,
                "folderPath": item.folderPath,
                "reason": unprintable_note(item),
            }
            for item in order.items if is_unprintable(item)
        ]

        now = datetime.now(timezone.utc)
        actor_id = current_user.get("id") if current_user else None
        group_id = str(uuid.uuid4())

        async with db.tx() as tx:
            # Cancel any previous active quote lines (draft, sent, viewed) for this order.
            # Decided lines (accepted, rejected) are preserved untouched as history.
            await tx.quotelineitem.update_many(
                where={"orderId": order_id, "status": {"in": [QuoteStatus.draft, QuoteStatus.sent, QuoteStatus.viewed]}},
                data=typing.cast(typing.Any, {"status": QuoteStatus.cancelled, "statusUpdatedAt": now, "statusActorId": actor_id}),
            )

            # Create a new QuoteLineItem for each printable item
            for item in printable_items:
                quote_data = {
                    "quoteGroupId": group_id,
                    "orderId": order_id,
                    "customerId": getattr(order, "customerId", None),
                    "quantity": item.quantity,
                    "calculatedPrice": item.unitPrice,
                    "calculatedPricePaise": to_paise(item.unitPrice),
                    "taxAmount": round(item.totalPrice * DEFAULT_GST_RATE, 2),
                    "taxAmountPaise": to_paise(round(item.totalPrice * DEFAULT_GST_RATE, 2)),
                    "shippingPrice": 0.0,
                    "shippingPricePaise": 0,
                    "folderPath": item.folderPath,
                    "color": item.color,
                    "status": QuoteStatus.sent,
                    "sentAt": now,
                    "sentById": actor_id,
                    "statusUpdatedAt": now,
                    "statusActorId": actor_id,
                }

                # Preserve existing configJson (slicer settings, orientation, infill, etc.) if item had a quote line
                merged_config = {}
                if item.quoteLineId:
                    existing_line = await tx.quotelineitem.find_unique(where={"id": item.quoteLineId})
                    if existing_line:
                        raw_cfg = getattr(existing_line, "configJson", None)
                        if isinstance(raw_cfg, dict):
                            merged_config = dict(raw_cfg)
                        elif isinstance(raw_cfg, str):
                            try:
                                import json as _json
                                merged_config = _json.loads(raw_cfg)
                            except Exception:
                                merged_config = {}

                if excluded:
                    merged_config["excludedParts"] = excluded
                else:
                    merged_config.pop("excludedParts", None)
                merged_config["priceSource"] = "manual"
                merged_config.pop("quoteGroupSnapshot", None)
                if current_user and current_user.get("email"):
                    merged_config["pricedBy"] = current_user.get("email")

                new_quote_data = dict(quote_data)
                new_quote_data["configJson"] = Json(merged_config)
                new_line = await tx.quotelineitem.create(data=typing.cast(typing.Any, new_quote_data))
                await tx.orderitem.update(where={"id": item.id}, data={"quoteLineId": new_line.id})

            await tx.activitylog.create(
                data=typing.cast(typing.Any, {
                    "orderId": order_id,
                    "action": "quote_sent",
                    "userId": actor_id,
                    "details": Json({
                        "quoteGroupId": group_id,
                        "itemCount": len(printable_items),
                        "totalAmount": order.totalAmount,
                        "sentBy": current_user.get("email") if current_user else None,
                    })
                })
            )

        # Notify customer via email (best-effort)
        identity = resolve_order_customer_identity(order)
        recipient_email = identity.get("email") or (order.customer.email if order.customer else None)
        recipient_name = identity.get("name") or (order.customer.name if order.customer else "there")
        if recipient_email:
            try:
                import os as _os
                from app.services.email import send_email_async
                from app.services.email_identity import support_identity
                _from_addr, _from_name, _reply_to = await support_identity()
                frontend_url = _os.environ.get("FRONTEND_URL", "http://localhost:5173")
                total_display = f"₹{rupees_of(order, 'totalAmount'):,.2f}"

                body = (
                    f"Hi {recipient_name},\n\n"
                    f"Our team has reviewed your parts and prepared a quote for Order {order.orderNumber}.\n\n"
                    f"Quote Summary:\n"
                    f"• Total Amount: {total_display}\n"
                    f"• Parts Priced: {len(printable_items)}\n"
                )
                if excluded:
                    body += f"• Parts Excluded: {len(excluded)} (see notes on your order tracking page)\n"

                if await online_payments_enabled():
                    body += (
                        f"\nPlease review and accept your quote to proceed to payment:\n"
                        f"{frontend_url}/order/{order.id}\n\n"
                        f"— Fracktal Works"
                    )
                else:
                    # Online payment is off: no payment step follows acceptance.
                    body += (
                        f"\nReview your quote and accept or decline it here:\n"
                        f"{frontend_url}/order/{order.id}\n\n"
                        f"Once you accept, our team will send you payment details.\n\n"
                        f"— Fracktal Works"
                    )

                await send_email_async(
                    to=recipient_email,
                    subject=f"Your quote for Order {order.orderNumber} is ready",
                    body=body,
                    from_address=_from_addr,
                    from_name=_from_name,
                    reply_to=_reply_to,
                )
                logger.info(f"Sent quote ready email for order {order.orderNumber} to {recipient_email}")
            except Exception as e:
                logger.error(f"Failed to send quote notification email for order {order.orderNumber}: {e}")

        return {
            "success": True,
            "message": f"Quote for order {order.orderNumber} sent to customer.",
            "quoteGroupId": group_id,
            "reviewStage": "quote_sent",
        }
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Failed to send quote for order {order_id}: {e}")
        raise server_error(500, "Failed to send quote to customer")


# ──────────────────────────────────────────────────────────────────────────────
# POST /api/customers/orders/{order_id}/approve-quote — accept / approve quote
# ──────────────────────────────────────────────────────────────────────────────

# How a customer agreed when staff approve on their behalf (#487). Kept on
# the activity log, so there is a record of who agreed to what, and how.
AGREED_VIA = ("phone", "email", "whatsapp", "in_person", "other")


class ApproveQuoteBody(BaseModel):
    agreedVia: Optional[typing.Literal["phone", "email", "whatsapp", "in_person", "other"]] = None
    note: Optional[str] = Field(default=None, max_length=500)


@router.post("/orders/{order_id}/approve-quote")
async def approve_order_quote(
    order_id: str,
    body: Optional[ApproveQuoteBody] = None,
    current_user: dict = Depends(get_current_user),
):
    """Approve the quote for an order.
    Requires an authenticated user (customer who owns the order, or internal staff).
    Transitions active staff quote lines to 'accepted', recalculates order pricing,
    and transitions the order to 'quote_approved', unlocking customer payment.
    """
    try:
        order = await db.order.find_unique(where={"id": order_id}, include={"items": True, "customer": True})
        if not order:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="We couldn't find this order.")

        # Permission check: staff can always approve; customer can only approve their own order
        user_role = current_user.get("role") or ""
        user_id = str(current_user.get("id") or current_user.get("sub") or "")

        is_staff = user_role in ("internal", "admin")
        is_owner = is_staff or (bool(order.userId) and str(order.userId) == user_id)
        if not is_owner:
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Not authorized to approve this quote.")

        # Idempotent retry: if already quote_approved, return success without duplicating records
        if str(getattr(order, "status", "") or "") == "quote_approved":
            return {
                "success": True,
                "message": f"Quote for order {order.orderNumber} approved.",
                "status": "quote_approved",
            }

        # Status transition check: validate against allowed order lifecycle transitions
        from app.services.workflow_service import validate_order_transition
        try:
            validate_order_transition(OrderStatus(order.status), OrderStatus.quote_approved)
        except ValueError as e:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"This quote can no longer be accepted. Order status: {order_status_label(order.status)}. Refresh the page.",
            )

        # Guard: Prevent approving an order with ₹0 subtotal or unpriced/unprintable-only parts
        order_items = order.items or []
        printable_items = [it for it in order_items if not is_unprintable(it)]
        if order_items:
            if not printable_items:
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail="Cannot approve an order with no printable parts. Cancel the order instead of approving an empty quote."
                )

            unpriced_items = [it for it in printable_items if (it.totalPrice or 0) <= 0]
            if unpriced_items:
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail=f"Order has {len(unpriced_items)} unpriced printable part(s). All printable parts must be priced before approving."
                )

            order_subtotal = (order.subtotal or 0) or sum((it.totalPrice or 0) for it in printable_items)
            order_total = (order.totalAmount or 0) or order_subtotal
            if order_subtotal <= 0 or order_total <= 0:
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail="Cannot approve an order with ₹0 subtotal. Parts must have a valid price."
                )

        # Look for active staff quote lines in sent/viewed state
        sent_lines = await db.quotelineitem.find_many(
            where={"orderId": order_id, "status": {"in": [QuoteStatus.sent, QuoteStatus.viewed]}}
        )
        # Filter to active lines referenced by current order items if set, to prevent double-counting historical lines
        active_item_line_ids = {getattr(it, "quoteLineId", None) for it in order_items if getattr(it, "quoteLineId", None)}
        if active_item_line_ids:
            filtered_lines = [l for l in sent_lines if l.id in active_item_line_ids]
            if filtered_lines:
                sent_lines = filtered_lines

        if not sent_lines and not is_staff:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Cannot approve order without a staff-created quote. No active quote lines found."
            )

        if not sent_lines and not order_items:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Cannot approve an order with no items.",
            )

        # Staff approve on the customer's behalf: say how the customer agreed.
        # Checked after the order checks, so a staff member fixes those first.
        agreed_via = body.agreedVia if body else None
        agreed_note = (body.note or "").strip() if body and body.note else ""
        if is_staff:
            if not agreed_via:
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail="Say how the customer agreed: phone, email, WhatsApp, in person or other.",
                )
            if agreed_via == "other" and not agreed_note:
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail="Add a note saying how the customer agreed.",
                )

        actor_id = user_id
        now = datetime.now(timezone.utc)
        from app.api.routes.quotes import _sync_order_pricing_from_quotes, _accept_lines

        if sent_lines:
            # Validate quote line transitions and invariants
            from app.services.workflow_service import validate_quote_transition, validate_quote_invariants
            for line in sent_lines:
                try:
                    validate_quote_transition(QuoteStatus(line.status), QuoteStatus.accepted, user_role == "customer")
                    validate_quote_invariants(
                        {"calculatedPrice": getattr(line, "calculatedPrice", None)},
                        QuoteStatus.accepted
                    )
                except (ValueError, KeyError) as e:
                    raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(e))

        approval_details: typing.Dict[str, typing.Any] = {
            "approvedBy": "staff" if is_staff else "customer",
            "actorEmail": current_user.get("email"),
        }
        if is_staff:
            approval_details["agreedVia"] = agreed_via
            if agreed_note:
                approval_details["note"] = agreed_note

        # One transaction (#487): the order is claimed with a conditional
        # status update first, so a double click or a retry can't create a
        # second set of lines; the lines, the activity log and the re-priced
        # order then commit together, or not at all.
        async with db.tx() as tx:
            claimed = await tx.order.update_many(
                where={"id": order_id, "status": order.status},
                data=typing.cast(typing.Any, {"status": OrderStatus.quote_approved}),
            )
            if claimed != 1:
                raise HTTPException(
                    status_code=status.HTTP_409_CONFLICT,
                    detail="This order changed while it was being approved. Refresh the page and try again.",
                )

            if sent_lines:
                await _accept_lines(tx, sent_lines, actor_id, now)
                accepted = sent_lines
            else:
                # Staff offline approval ("Mark Approved (Customer Agreed)"
                # before a formal quote was sent): accepted lines with
                # sentAt=None, so nothing pretends a quote was sent, and no
                # customer quote email.
                excluded = [
                    {
                        "fileName": item.fileName,
                        "folderPath": item.folderPath,
                        "reason": unprintable_note(item),
                    }
                    for item in order_items if is_unprintable(item)
                ]
                group_id = str(uuid.uuid4())
                approval_details["offlineApproval"] = True
                approval_details["quoteGroupId"] = group_id
                accepted = []

                await tx.quotelineitem.update_many(
                    where={"orderId": order_id, "status": QuoteStatus.draft},
                    data=typing.cast(typing.Any, {"status": QuoteStatus.cancelled, "statusUpdatedAt": now, "statusActorId": actor_id}),
                )

                for item in printable_items:
                    merged_config = {}
                    if getattr(item, "quoteLineId", None):
                        existing_line = await tx.quotelineitem.find_unique(where={"id": item.quoteLineId})
                        if existing_line:
                            raw_cfg = getattr(existing_line, "configJson", None)
                            if isinstance(raw_cfg, dict):
                                merged_config = dict(raw_cfg)
                            elif isinstance(raw_cfg, str):
                                try:
                                    import json as _json
                                    merged_config = _json.loads(raw_cfg)
                                except Exception:
                                    merged_config = {}

                    if excluded:
                        merged_config["excludedParts"] = excluded
                    else:
                        merged_config.pop("excludedParts", None)
                    merged_config["priceSource"] = "manual"
                    merged_config.pop("quoteGroupSnapshot", None)
                    merged_config["approvedOffline"] = True
                    merged_config["agreedVia"] = agreed_via
                    if current_user.get("email"):
                        merged_config["pricedBy"] = current_user.get("email")

                    line_tax = round((item.totalPrice or 0.0) * DEFAULT_GST_RATE, 2)
                    new_line = await tx.quotelineitem.create(
                        data=typing.cast(typing.Any, {
                            "quoteGroupId": group_id,
                            "orderId": order_id,
                            "customerId": getattr(order, "customerId", None),
                            "quantity": item.quantity,
                            "calculatedPrice": item.unitPrice,
                            "calculatedPricePaise": to_paise(item.unitPrice),
                            "taxAmount": line_tax,
                            "taxAmountPaise": to_paise(line_tax),
                            "shippingPrice": 0.0,
                            "shippingPricePaise": 0,
                            "folderPath": item.folderPath,
                            "color": item.color,
                            "status": QuoteStatus.accepted,
                            "sentAt": None,
                            "statusUpdatedAt": now,
                            "statusActorId": actor_id,
                            "configJson": Json(merged_config),
                        })
                    )
                    accepted.append(new_line)
                    await tx.orderitem.update(where={"id": item.id}, data={"quoteLineId": new_line.id})

            await tx.activitylog.create(
                data=typing.cast(typing.Any, {
                    "orderId": order_id,
                    "action": "quote_approved",
                    "userId": user_id,
                    "details": Json(approval_details),
                })
            )
            await _sync_order_pricing_from_quotes(
                order_id, new_status="quote_approved", accepted_lines=accepted, client=tx,
            )

        await alert_team(order_id, "accepted", by_staff=current_user.get("role") in ("internal", "admin"))
        return {
            "success": True,
            "message": f"Quote for order {order.orderNumber} approved.",
            "status": "quote_approved",
        }
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Failed to approve quote for order {order_id}: {e}")
        raise server_error(500, "Failed to approve quote")


# ──────────────────────────────────────────────────────────────────────────────
# POST /api/customers/orders/{order_id}/reject-quote — decline / reject quote
# ──────────────────────────────────────────────────────────────────────────────

class RejectOrderQuotePayload(BaseModel):
    reasonCode: str
    reason: Optional[str] = None


@router.post("/orders/{order_id}/reject-quote")
async def reject_order_quote(
    order_id: str,
    payload: RejectOrderQuotePayload,
    current_user: dict = Depends(get_current_user),
):
    """Decline / reject the quote for an order.
    Requires an authenticated user (customer who owns the order, or internal staff).
    Validates the rejection reason, checks local DB and live payment-gateway state
    so a captured payment can never be treated as unpaid, transitions active/accepted
    staff quote lines to 'rejected', records the rejection in activity_logs, and
    returns review-before-payment orders to 'placed' ('quote_rejected') or cancels
    standalone quote-created orders.
    """
    try:
        order = await db.order.find_unique(where={"id": order_id}, include={"items": True, "customer": True})
        if not order:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="We couldn't find this order.")

        # Permission check: staff can always decline; customer can only decline their own order
        user_role = current_user.get("role") or ""
        user_id = str(current_user.get("id") or current_user.get("sub") or "")

        is_staff = user_role in ("internal", "admin")
        is_owner = is_staff or (bool(order.userId) and str(order.userId) == user_id)
        if not is_owner:
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Not authorized to decline this quote.")

        PAID_OR_LOCKED_STATUSES = {
            "paid", "confirmed", "in_production", "quality_check", "ready", "shipped", "delivered"
        }
        order_status = str(getattr(order, "status", "") or "placed")
        order_number = getattr(order, "orderNumber", None) or order_id
        # Paid means orders.paidAt (#503). A captured payment flagged for a
        # refund (an old checkout paid after a re-quote, #489) leaves it unset,
        # so the customer can still decline the current quote.
        already_paid = order_status in PAID_OR_LOCKED_STATUSES or is_paid(order)

        if already_paid:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=f"This quote can no longer be declined. Order {order_number} status: {order_status_label(order_status)}. Refresh the page."
            )

        from app.services.workflow_service import (
            validate_quote_transition,
            resolve_quote_decline_order_status,
        )
        try:
            target_order_status = resolve_quote_decline_order_status(
                OrderStatus(order_status),
                getattr(order, "reviewBeforePayment", False) is True,
            )
        except ValueError as e:
            raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(e))

        from app.services.payments import verify_no_captured_payment
        await verify_no_captured_payment(order_id, db_client=db, close_for_decline=True)

        from app.services.quote_rejection import validate_rejection, record_rejection
        try:
            code, label, text = validate_rejection(payload.reasonCode, payload.reason)
        except (ValueError, KeyError) as e:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(e))

        candidate_lines = await db.quotelineitem.find_many(
            where={
                "orderId": order_id,
                "status": {"in": [QuoteStatus.sent, QuoteStatus.viewed, QuoteStatus.accepted]},
            }
        )
        # Only staff-sent quotes (sent/viewed, or accepted lines that carry sentAt)
        # are declineable; ordinary self-checkout orders have accepted lines with
        # sentAt=None and must never be treated as custom quotes.
        sent_lines = [
            line for line in candidate_lines
            if str(getattr(line, "status", "")) in ("sent", "viewed")
            or (
                str(getattr(line, "status", "")) == "accepted"
                and getattr(line, "sentAt", None) is not None
            )
        ]
        if not sent_lines:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Cannot decline quote: this order has no active custom quote."
            )

        for line in sent_lines:
            try:
                validate_quote_transition(
                    QuoteStatus(line.status),
                    QuoteStatus.rejected,
                    user_role == "customer",
                    allow_accepted_decline=(str(getattr(line, "status", "")) == "accepted"),
                )
            except (ValueError, KeyError) as e:
                raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(e))

        actor_id = user_id
        now = datetime.now(timezone.utc)
        target_order_status_str = str(getattr(target_order_status, "value", target_order_status))

        async with db.tx() as tx:
            # Re-checked inside the transaction. Paid means orders.paidAt (#503):
            # a capture flagged for a refund (#489) keeps a succeeded payment row
            # but leaves the order unpaid, so it must not block the decline.
            tx_order = await tx.order.find_unique(where={"id": order_id})
            if tx_order is not None and is_paid(tx_order):
                raise HTTPException(
                    status_code=status.HTTP_409_CONFLICT,
                    detail=f"Cannot decline quote for order {order_number}: payment has already been completed.",
                )

            if target_order_status_str != order_status:
                moved = await tx.order.update_many(
                    where={"id": order_id, "status": typing.cast(typing.Any, order_status)},
                    data=typing.cast(typing.Any, {"status": target_order_status}),
                )
                if isinstance(moved, int) and moved == 0:
                    raise HTTPException(
                        status_code=status.HTTP_409_CONFLICT,
                        detail=f"Order {order_number} changed while you were viewing it. Refresh the page and try again.",
                    )

            for line in sent_lines:
                await tx.quotelineitem.update(
                    where={"id": line.id},
                    data={"status": QuoteStatus.rejected, "statusActorId": actor_id, "statusUpdatedAt": now}
                )

            await tx.payment.update_many(
                where={"orderId": order_id, "status": "pending"},
                data={"status": "failed"},
            )

            await tx.activitylog.create(
                data=typing.cast(
                    typing.Any,
                    {
                        "orderId": order_id,
                        "action": "quote_declined",
                        "userId": actor_id,
                        "details": Json({
                            "quoteLineIds": [line.id for line in sent_lines],
                            "quoteGroupId": sent_lines[0].quoteGroupId if sent_lines and getattr(sent_lines[0], "quoteGroupId", None) else None,
                            "reasonCode": code,
                            "previousOrderStatus": order_status,
                            "targetOrderStatus": target_order_status_str,
                        }),
                    },
                )
            )

        await record_rejection(
            sent_lines,
            reason_code=code,
            label=label,
            text=text,
            actor_id=actor_id,
            by_customer=not is_staff,
            group_id=sent_lines[0].quoteGroupId if sent_lines and getattr(sent_lines[0], "quoteGroupId", None) else None,
        )

        return {
            "success": True,
            "message": f"Quote for order {order_number} declined.",
            "reviewStage": "quote_rejected" if target_order_status_str == "placed" else None,
            "status": target_order_status_str,
        }
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Failed to decline quote for order {order_id}: {e}")
        raise server_error(500, "Failed to decline quote")


# ──────────────────────────────────────────────────────────────────────────────
# POST /api/customers/orders/{order_id}/recall-quote — recall declared quote
# ──────────────────────────────────────────────────────────────────────────────

@router.post("/orders/{order_id}/recall-quote", dependencies=[Depends(require_role(["admin", "internal"]))])
async def recall_order_quote(
    order_id: str,
    current_user: Optional[dict] = Depends(get_current_user_optional),
):
    """Recall a declared quote from the customer to adjust pricing or part notes.
    Cancels the quote's lines (sent, viewed, or accepted but unpaid) and returns
    the order to review/pricing mode ('needs_quote').
    Cannot be recalled if the order is already paid or in production.
    """
    try:
        order = await db.order.find_unique(where={"id": order_id}, include={"quoteLineItems": True})
        if not order:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="We couldn't find this order.")

        PAID_OR_LOCKED_STATUSES = {
            "paid", "confirmed", "in_production", "quality_check", "ready", "shipped", "delivered"
        }
        order_status = str(getattr(order, "status", "") or "placed")
        order_number = getattr(order, "orderNumber", None) or order_id
        # Paid means orders.paidAt (#503); a captured payment flagged for a
        # refund (#489) leaves it unset and must not block staff re-quoting.
        already_paid = order_status in PAID_OR_LOCKED_STATUSES or is_paid(order)

        if already_paid:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=f"The quote on order {order_number} can't be recalled now. Order status: {order_status_label(order_status)}."
            )

        from app.services.payments import verify_no_captured_payment
        from app.services.payments.service import _lock_order

        await verify_no_captured_payment(order_id, db_client=db)

        # Only a checkout still in flight blocks a recall. One abandoned
        # longer than PENDING_PAYMENT_TTL_MINUTES doesn't, so the order isn't
        # stuck in pending_payment (#481); a late payment on it is flagged
        # for staff by the webhook.
        has_pending = await has_pending_payment(order_id)

        if has_pending:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=f"Cannot recall quote for order {order_number}: a payment is currently pending or checkout is in flight."
            )

        now = datetime.now(timezone.utc)
        actor_id = current_user.get("id") if current_user else None

        async with db.tx() as tx:
            await _lock_order(tx, order_id)
            tx_order = await tx.order.find_unique(where={"id": order_id})
            if not tx_order:
                raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="We couldn't find this order.")
            tx_status = str(getattr(tx_order, "status", "") or "placed")
            if tx_status in PAID_OR_LOCKED_STATUSES or is_paid(tx_order):
                raise HTTPException(
                    status_code=status.HTTP_409_CONFLICT,
                    detail=f"Cannot recall quote for order {order_number}: order is already {tx_status}."
                )

            # Preserve lock order: order -> lines -> payments (#509).
            # If a live pending payment exists, raising 409 below rolls back this tx.
            # Accepted lines too: the order is unpaid (checked above), and a
            # recalled quote left "accepted" showed the customer "Approved"
            # with nothing to do (flow audit, 2026-12-23).
            await tx.quotelineitem.update_many(
                where={"orderId": order_id, "status": {"in": [QuoteStatus.sent, QuoteStatus.viewed, QuoteStatus.accepted]}},
                data=typing.cast(typing.Any, {"status": QuoteStatus.cancelled, "statusUpdatedAt": now}),
            )

            stale_closed = await expire_stale_pending_payments(order_id, client=tx, now=now)
            if await has_pending_payment(order_id, client=tx, now=now):
                raise HTTPException(
                    status_code=status.HTTP_409_CONFLICT,
                    detail=f"Cannot recall quote for order {order_number}: a payment is currently pending or checkout is in flight."
                )

            # Atomically return quote_approved -> placed; if a concurrent checkout
            # claimed quote_approved -> pending_payment, update_many matches 0 rows
            # and rolls back this transaction with HTTP 409.
            if tx_status in ("quote_approved", "pending_payment"):
                moved = await tx.order.update_many(
                    where={"id": order_id, "status": tx_status},
                    data=typing.cast(typing.Any, {"status": OrderStatus.placed}),
                )
                if not moved:
                    raise HTTPException(
                        status_code=status.HTTP_409_CONFLICT,
                        detail=f"Cannot recall quote for order {order_number}: a payment is currently pending or checkout is in flight."
                    )

            await tx.activitylog.create(
                data=typing.cast(typing.Any, {
                    "orderId": order_id,
                    "action": "quote_recalled",
                    "userId": actor_id,
                    "details": Json({
                        "recalledBy": current_user.get("email") if current_user else None,
                        "previousStatus": tx_status,
                        "expiredCheckouts": stale_closed,
                    })
                })
            )

        return {
            "success": True,
            "message": f"Quote for order {order.orderNumber} has been recalled for revision.",
            "reviewStage": "needs_quote",
            "status": "placed",
        }
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Failed to recall quote for order {order_id}: {e}")
        raise server_error(500, "Failed to recall quote")


# ──────────────────────────────────────────────────────────────────────────────
# PATCH /api/customers/orders/{order_id}/status  — update order status
# ──────────────────────────────────────────────────────────────────────────────

class OrderStatusUpdate(BaseModel):
    status: str   # model_confirmed | placed | quote_approved | confirmed | in_production | quality_check | ready | shipped | delivered | pending_payment | paid | cancelled | refunded
    # The courier's tracking number, given with "shipped": a delivery order
    # can't be marked shipped without one (#320), and the staff page had no
    # other way to enter it.
    trackingNumber: Optional[str] = Field(default=None, max_length=100)
    note: Optional[str] = Field(default=None, max_length=2000)


@router.patch("/orders/{order_id}/status", dependencies=[Depends(require_role(["admin", "internal"]))])
async def update_order_status(order_id: str, body: OrderStatusUpdate, current_user: dict = Depends(get_current_user)):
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
                detail="We couldn't find this order.",
            )

        if existing.status == body.status:
            return {"message": f"Order status is already '{body.status}'", "order": existing}

        # The lifecycle is enforced, not just suggested (#377, #535): staff move an
        # order only along services/workflow_service.py's transitions, and an
        # order blocked by production_block_reason() cannot enter confirmed/in_production.
        # Paid means orders.paidAt (#503), so this needs no payment-row lookup.
        # Same rule as get_order's menu: nothing to wait for once it was sent.
        blocked_reason = None if getattr(existing, "sentToProductionAt", None) else production_block_reason(existing)
        allowed = allowed_next_order_statuses(
            existing.status, production_blocked=blocked_reason is not None,
            pickup=str(getattr(existing, "deliveryMethod", "") or "") == "pickup",
            sent=bool(getattr(existing, "sentToProductionAt", None)),
        )
        if body.status not in allowed:
            allowed_msg = f"Allowed next: {', '.join(allowed)}." if allowed else "This order is closed."
            base_detail = f"An order can't move from '{existing.status}' to '{body.status}'. {allowed_msg}"
            detail = (
                f"{blocked_reason} {base_detail}"
                if (blocked_reason and body.status in ("confirmed", "in_production"))
                else base_detail
            )
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=detail,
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

        # Conditional on the status we validated against: a concurrent payment or production send must not be overwritten.
        changed = await db.order.update_many(
            where={"id": order_id, "status": existing.status},
            data=typing.cast(typing.Any, update_data),
        )
        if changed != 1:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="This order changed while you were editing it. Refresh and try again.",
            )
        order = await db.order.find_unique(
            where={"id": order_id},
            include={"customer": True, "items": True},
        )
        # db.order.find_unique() is typed Optional[Order]; guard here so every
        # subsequent use of order.orderNumber / order.id / order.customer
        # is seen as non-None by the type checker (Pyrefly CRIT fix).
        if not order:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="We couldn't find this order.",
            )

        # Audit log for status change preserving customer notes
        try:
            log_details = {"newStatus": body.status, "oldStatus": existing.status}
            if body.note and body.note.strip():
                log_details["note"] = body.note.strip()
            if body.trackingNumber and body.trackingNumber.strip():
                log_details["trackingNumber"] = body.trackingNumber.strip()

            await db.activitylog.create(
                data=typing.cast(typing.Any, {
                    "orderId": order_id,
                    "action": "status_updated",
                    "userId": current_user.get("id"),
                    "details": Json(log_details),
                })
            )
        except Exception as log_err:
            logger.warning(f"Failed to record activity log for status update: {log_err}")

        # The order's own contact copy (#448), not today's profile.
        identity = resolve_order_customer_identity(order)
        if identity["email"]:
            try:
                import os as _os
                from app.services.email import send_email_async
                from app.services.email_identity import support_identity
                _from_addr, _from_name, _reply_to = await support_identity()
                
                frontend_url = _os.environ.get("FRONTEND_URL", "http://localhost:5173")
                display_status = order_status_label(body.status, pickup=is_pickup(getattr(order, "deliveryMethod", None)))

                if body.status == "cancelled":
                    # Collect strictly unprintable items using canonical helper
                    unprintable_items = [it for it in (getattr(order, "items", None) or []) if is_unprintable(it)]

                    # Check payment state
                    is_paid = existing.status in ("paid", "confirmed", "in_production", "quality_check", "ready", "shipped", "delivered")
                    if not is_paid:
                        try:
                            is_paid = await has_succeeded_payment(order_id)
                        except Exception:
                            # Unknown: don't tell a customer who paid that
                            # they won't be charged.
                            is_paid = None

                    if unprintable_items:
                        notes_formatted = "\n\n".join(
                            f"• {getattr(it, 'fileName', None) or 'Part'}:\n  Engineer Feedback: {unprintable_note(it)}"
                            for it in unprintable_items
                        )
                        if is_paid is None:
                            payment_clause = "your order has been cancelled. Our team will contact you about any payment you made."
                        elif is_paid:
                            payment_clause = "your order has been cancelled and a full refund will be processed to your original payment method."
                        else:
                            payment_clause = "your order has been cancelled and you will not be charged."
                        email_subject = f"Order Cancelled — {order.orderNumber} (Manufacturing Feasibility Review)"
                        email_body = (
                            f"Hi {identity['name'] or 'there'},\n\n"
                            f"Thank you for your order ({order.orderNumber}) with Fracktal Works.\n\n"
                            f"During our engineering review, our technical team determined that one or more parts "
                            f"in your order cannot be manufactured reliably as currently designed:\n\n"
                            f"{notes_formatted}\n\n"
                            f"How to fix your CAD model:\n"
                            f"• Wall Thickness: Ensure all walls meet the minimum recommended thickness for your chosen manufacturing process and material.\n"
                            f"• Watertight Geometry: Verify that your 3D mesh is fully manifold (watertight) with no holes, inverted normals, or self-intersecting faces.\n"
                            f"• Fragile Features: Thicken or support thin pins, tall delicate posts, or steep unsupported overhangs before exporting.\n\n"
                            f"Because these parts cannot be produced to our quality standards, {payment_clause}\n\n"
                            f"Next Steps & Fixes:\n"
                            f"You can view your full order and engineer review notes here:\n"
                            f"{frontend_url}/order/{order.id}\n\n"
                            f"We encourage you to update your CAD design and upload the revised 3D file on our website at any time. "
                            f"If you'd like advice on modifying your design or have questions about the feedback, simply reply to this email "
                            f"{f'or contact us at {_reply_to} ' if _reply_to else ''}— our engineering team is here to help.\n\n"
                            f"Best regards,\n"
                            f"The Fracktal Works Team"
                        )
                    else:
                        status_note = body.note.strip() if body.note else None
                        general_note = f"\n\nReason: {status_note}" if status_note else ""
                        email_subject = f"Order Cancelled — {order.orderNumber}"
                        email_body = (
                            f"Hi {identity['name'] or 'there'},\n\n"
                            f"The status of your order {order.orderNumber} has been updated to: Cancelled.{general_note}\n\n"
                            f"You can view your order details here: {frontend_url}/order/{order.id}\n\n"
                            f"If this cancellation was unexpected or if you need assistance, please reply directly to this email{f' or contact {_reply_to}' if _reply_to else ''}.\n\n"
                            f"— Fracktal Works"
                        )
                else:
                    email_subject = f"Order update — {order.orderNumber}: {display_status}"
                    email_body = (
                        f"Hi {identity['name'] or 'there'},\n\n"
                        f"The status of your order {order.orderNumber} has been updated to: {display_status}.\n\n"
                        f"Track your order here: {frontend_url}/order/{order.id}\n\n"
                        "— Fracktal Works"
                    )

                await send_email_async(
                    to=identity["email"],
                    subject=email_subject,
                    body=email_body,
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


def _duplicate_reference_message(method: str, reference: str, existing: typing.Any) -> str:
    """Why a manual payment reference was refused: it is already recorded."""
    order = getattr(existing, "order", None) if existing else None
    where = f"order {order.orderNumber}" if order and getattr(order, "orderNumber", None) else "another order"
    # Name the method it was recorded under, not the one being typed now: the
    # check spans every manual method, so they can differ.
    gateway = getattr(existing, "gateway", None) if existing else None
    if isinstance(gateway, str) and gateway.startswith("manual:"):
        method = gateway.removeprefix("manual:")
    return (f"Reference {reference} is already recorded as a {method.replace('_', ' ')} payment on {where}. "
            "Check the reference: one payment can only be recorded once.")


class ManualPayment(BaseModel):
    method: typing.Literal["bank_transfer", "upi", "cash", "cheque"]
    reference: str = Field(..., min_length=3, max_length=100)
    amount: float = Field(..., gt=0)


def _check_manual_payment(order: typing.Any, body: "ManualPayment") -> typing.Tuple[bool, int]:
    """Can this payment be recorded on the order as it is now? Returns
    (keep_status, amount in paise) or raises the HTTP error to send."""
    from app.services.money import paise_of, to_paise
    if is_paid(order):
        raise HTTPException(status.HTTP_409_CONFLICT, f"Order {order.orderNumber} is already paid.")
    current_status = str(getattr(order.status, "value", order.status))
    if current_status in ("cancelled", "refunded"):
        raise HTTPException(status.HTTP_409_CONFLICT, f"An order in '{order.status}' can't be marked paid.")
    # An unpaid order already at Confirmed (#545: it got there before #535 was
    # fixed) records its payment and stays at Confirmed, which comes after
    # Paid. Without this, nothing could unblock it. Likewise an order already
    # sent to production before payment, with a reason (#479): its money
    # arrives while it is in production or later, and it keeps that status.
    # Not pending_payment: an order sent from there before #479 stayed at
    # pending_payment, and moving it on to paid is what unsticks it.
    keep_status = current_status == "confirmed" or (
        getattr(order, "sentToProductionAt", None) is not None and current_status != "pending_payment"
    )
    if not keep_status:
        try:
            validate_order_transition(order.status, OrderStatus.paid)
        except ValueError:
            raise HTTPException(status.HTTP_409_CONFLICT, f"An order in '{order.status}' can't be marked paid.")
    # The same paise total the card gateway charges (#449 M2).
    expected = paise_of(order, "totalAmount")
    received = to_paise(body.amount)
    if received != expected:
        raise HTTPException(
            status.HTTP_400_BAD_REQUEST,
            f"Amount Rs {body.amount:,.2f} doesn't match the order total Rs {(expected or 0) / 100:,.2f}. "
            "Record the full payment once it has all arrived.",
        )
    return keep_status, typing.cast(int, received)


@router.post("/orders/{order_id}/payments/manual", dependencies=[Depends(require_role(["admin", "internal"]))])
async def record_manual_payment(order_id: str, body: ManualPayment, current_user: dict = Depends(get_current_user)):
    """Staff record a payment received outside the gateway (bank transfer,
    cash, a UPI transfer to the account...). Replaces picking "Paid" from the
    status menu, which marked an order paid with no amount, no reference and
    no record of who did it, and so let it go to production. The amount must
    be the order total; the Payment row and an ActivityLog entry (who, how,
    reference) are written with the status change and paidAt, in one
    transaction. A reference already recorded on any order is refused: one
    bank transfer can't pay for two orders (#449 M5)."""
    from datetime import datetime, timezone
    from app.services.payments.service import _lock_order
    order = await db.order.find_unique(where={"id": order_id})
    if not order:
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"Order '{order_id}' not found.")
    # Checked here for a quick answer, and again under the order lock below.
    keep_status, received = _check_manual_payment(order, body)
    reference = body.reference.strip()
    gateway = f"manual:{body.method}"
    # One bank/UPI/cheque reference pays one order (#449 M5): payments is
    # unique on (gateway, intentId). Cash has no real reference ("cash" on
    # every order is fine), so its intentId is scoped to the order; the order
    # page shows the reference from the activity log, not from intentId.
    intent_id = f"cash:{order.id}:{reference}" if body.method == "cash" else reference
    # Checked first so the message can name the order it is already on; the
    # unique index catches a race. Broader than the index on purpose: the
    # same UTR typed under another manual method, or in other letter case,
    # is still the same money.
    already = None
    if body.method != "cash":
        already = await db.payment.find_first(
            where={
                "AND": [{"gateway": {"startswith": "manual:"}}, {"gateway": {"not": "manual:cash"}}],
                "intentId": {"equals": reference, "mode": "insensitive"},
            },
            include={"order": True},
        )
    if already:
        raise HTTPException(status.HTTP_409_CONFLICT, _duplicate_reference_message(body.method, reference, already))
    try:
        async with db.tx() as tx:
            # Lock the order and check again (#549): two staff recording at
            # once, a gateway capture (handle_webhook takes the same lock),
            # a cancellation or a re-price may have landed since the read
            # above. The second of two recordings then sees the order paid.
            await _lock_order(tx, order.id)
            current = await tx.order.find_unique(where={"id": order.id})
            if not current:
                raise HTTPException(status.HTTP_404_NOT_FOUND, f"Order '{order_id}' not found.")
            keep_status, received = _check_manual_payment(current, body)
            payment = await tx.payment.create(data=typing.cast(typing.Any, {
                "order": {"connect": {"id": order.id}},
                "gateway": gateway,
                "intentId": intent_id,
                "amount": received,
                "status": "succeeded",
            }))
            paid_data: typing.Dict[str, typing.Any] = {"paidAt": datetime.now(timezone.utc)}
            if not keep_status:
                paid_data["status"] = "paid"
            await tx.order.update(where={"id": order.id}, data=typing.cast(typing.Any, paid_data))
            await tx.activitylog.create(data=typing.cast(typing.Any, {
                "action": "payment_recorded",
                "orderId": order.id,
                "userId": current_user.get("id"),
                "details": Json({
                    "method": body.method, "reference": reference, "amountPaise": received,
                    "paymentId": payment.id, "by": current_user.get("name") or current_user.get("email"),
                }),
            }))
    except UniqueViolationError:
        raise HTTPException(status.HTTP_409_CONFLICT, _duplicate_reference_message(body.method, reference, None))
    logger.info(f"Order {order.orderNumber}: {body.method} payment {reference} recorded by {current_user.get('email')}")
    kept = str(getattr(current.status, "value", current.status))
    return {"orderId": order.id, "status": kept if keep_status else "paid", "paymentId": payment.id}


class ResolveReconciliation(BaseModel):
    note: str = Field(..., min_length=3, max_length=500)


@router.post(
    "/orders/{order_id}/payment-reconciliation/{flag_id}/resolve",
    dependencies=[Depends(require_role(["admin", "internal"]))],
)
async def resolve_payment_reconciliation_flag(
    order_id: str, flag_id: str, body: ResolveReconciliation, current_user: dict = Depends(get_current_user),
):
    """Staff mark a payment reconciliation flag resolved (#550), after
    refunding or reconciling the money in the gateway dashboard. Records who,
    when and the note; moves no money (refunds stay in the dashboard, owner
    decision 2026-12-12). Returns the order's flags as the order page shows them."""
    import uuid
    from app.services.payments.service import (
        ReconciliationAlreadyResolved, ReconciliationFlagNotFound,
        get_payment_reconciliation, resolve_payment_reconciliation,
    )
    note = body.note.strip()
    if len(note) < 3:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Add a note saying how it was resolved (at least 3 characters).")
    try:
        uuid.UUID(order_id)
        uuid.UUID(flag_id)
    except ValueError:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Payment reconciliation flag not found.")
    try:
        await resolve_payment_reconciliation(
            order_id, flag_id, note=note,
            actor_id=current_user.get("id"),
            actor_name=current_user.get("name") or current_user.get("email"),
        )
    except ReconciliationFlagNotFound:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Payment reconciliation flag not found.")
    except ReconciliationAlreadyResolved:
        raise HTTPException(status.HTTP_409_CONFLICT, "This payment issue is already marked resolved.")
    logger.info(f"Order {order_id}: payment reconciliation flag {flag_id} resolved by {current_user.get('email')}")
    return {"orderId": order_id, "paymentReconciliation": await get_payment_reconciliation(order_id, client=db)}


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


async def _unpaid_production_override(order_id: str) -> typing.Optional[dict]:
    """Who sent this order to production before payment, and why (#479)."""
    try:
        log = await db.activitylog.find_first(
            where={"orderId": order_id, "action": "sent_to_production"}, order={"createdAt": "desc"},
        )
    except Exception as e:
        logger.warning(f"Could not load the production handoff for order {order_id}: {e}")
        return None
    details = getattr(log, "details", None) if log else None
    if not isinstance(details, dict) or not details.get("unpaidOverrideReason"):
        return None
    return {
        "reason": details.get("unpaidOverrideReason"), "by": details.get("by"),
        "at": log.createdAt.isoformat() if getattr(log, "createdAt", None) else None,
    }


class SendToProduction(BaseModel):
    # Only for an unpaid bank transfer / Pay Later order that skipped review
    # (production_gate.can_override_unpaid): why it goes before the money is
    # in, e.g. "Acme Ltd, net-30 terms agreed by Pavan". Logged (#479).
    overrideReason: typing.Optional[str] = Field(None, max_length=500)


# Long enough to say who agreed it and why, not just "ok".
_MIN_OVERRIDE_REASON = 10


@router.post("/orders/{order_id}/send-to-production", dependencies=[Depends(require_role(["admin", "internal"]))])
async def send_order_to_production(
    order_id: str,
    body: typing.Optional[SendToProduction] = None,
    current_user: dict = Depends(get_current_user),
):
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

    # The same rule the order page shows (services/production_gate.py).
    # Card/UPI (Pavan 2026-09-09) and review orders: paid first, no override.
    # Bank transfer / Pay Later that skipped review (#479, 2026-12-12): paid
    # first (a recorded payment), or staff send it anyway with a reason,
    # which is logged with who sent it.
    override_reason: typing.Optional[str] = None
    blocked = production_block_reason(order)
    if blocked:
        reason = ((body.overrideReason if body else None) or "").strip()
        if not reason or not can_override_unpaid(order):
            raise HTTPException(status.HTTP_400_BAD_REQUEST, blocked)
        if len(reason) < _MIN_OVERRIDE_REASON:
            raise HTTPException(
                status.HTTP_400_BAD_REQUEST,
                f"Say why it goes before payment (at least {_MIN_OVERRIDE_REASON} characters), "
                "e.g. who agreed credit terms.",
            )
        override_reason = reason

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
    # pending_payment: only an offline order sent with a reason gets here
    # unpaid (#479; an unpaid card/UPI order is refused above). Left at
    # pending_payment it could only be cancelled from the status menu.
    if order.status in ("model_confirmed", "placed", "quote_approved", "confirmed", "paid", "pending_payment"):
        update_data["status"] = "in_production"
    sender = current_user.get("name") or current_user.get("email") or current_user.get("id")
    async with db.tx() as tx:
        # Only if nobody sent it meanwhile: two clicks at once send it once.
        sent = await tx.order.update_many(
            # Conditional on the status we validated against: a concurrent payment or production send must not be overwritten.
            where={"id": order_id, "sentToProductionAt": None, "status": order.status},
            data=typing.cast(typing.Any, update_data),
        )
        if sent:
            details: typing.Dict[str, typing.Any] = {"by": sender, "fromStatus": str(order.status)}
            if override_reason:
                details["unpaidOverrideReason"] = override_reason
            await tx.activitylog.create(data=typing.cast(typing.Any, {
                "action": "sent_to_production",
                "orderId": order.id,
                "userId": current_user.get("id"),
                "details": Json(details),
            }))
    if not sent:
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            f"Order {order.orderNumber} changed while you were sending it: it was sent to production "
            "or its status changed. Refresh and try again.",
        )
    if override_reason:
        logger.warning(
            f"Order {order.orderNumber} sent to production UNPAID ({order.paymentMethod}) by "
            f"{current_user.get('email')}: {override_reason}"
        )
    else:
        logger.info(f"Order {order.orderNumber} sent to production by {current_user.get('email')}")

    emailed = await _email_production_handoff(order, current_user, override_reason=override_reason)
    return {
        "message": f"Order {order.orderNumber} is in production.",
        "emailed": emailed,
        "sentToProductionAt": update_data["sentToProductionAt"].isoformat(),
    }


# Already in production or past it, or no longer an order.
_NOT_SENDABLE = ("in_production", "quality_check", "ready", "shipped", "delivered", "cancelled", "refunded")


async def _email_production_handoff(
    order: typing.Any, current_user: dict, *, override_reason: typing.Optional[str] = None,
) -> bool:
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
    # for from the handoff email alone. An unpaid order reaches here only
    # when staff sent it anyway with a reason (#479), which the email repeats.
    # Paid or not comes from paidAt: the status has moved on by now (#449 H2).
    paid = is_paid(order)
    paid_on = f" on {format_ist_date(order.paidAt)}" if getattr(order, "paidAt", None) else ""
    payment_status_line = f"Payment status: {'PAID' + paid_on if paid else 'NOT PAID'}"
    if not paid and override_reason:
        sender = current_user.get("name") or current_user.get("email") or "staff"
        method = str(getattr(order.paymentMethod, "value", order.paymentMethod) or "").replace("_", " ")
        payment_status_line += f" ({method}). Sent before payment by {sender}: {override_reason}"

    identity = resolve_order_customer_identity(order)
    cust_name = identity["name"] or "N/A"
    cust_email = identity["email"] or "N/A"
    cust_phone = identity["phone"]
    cust_company = identity["company"]
    cust_address = identity["formatted_address"]

    invoice_attachment = None
    try:
        from app.services.invoice import generate_invoice_pdf, order_summary_filename

        invoice_pdf_bytes = generate_invoice_pdf(order)
        invoice_attachment = [(order_summary_filename(order), invoice_pdf_bytes, "pdf")]
    except Exception as invoice_err:
        # Best-effort, same spirit as the order-confirmation email's own
        # invoice generation -- a PDF failure must never block the actual
        # handoff, just means this one email goes out without it.
        logger.error(f"Send-to-production for order {order.orderNumber}: invoice PDF generation failed: {invoice_err}")

    printable_items = [it for it in order.items if not is_unprintable(it)]

    lines = [
        f"Order {order.orderNumber} — {len(printable_items)} part(s), ready for production.",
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
    for item in printable_items:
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
