"""
quotes.py — Internal Quote Line Items endpoints
================================================
Refactored to handle QuoteLineItem models directly without a parent Quote.
"""

import logging
from typing import List, Literal, Optional, Any, Union
from datetime import datetime
import uuid
from fastapi import APIRouter, HTTPException, status, Depends, Query, Request
from pydantic import BaseModel, BeforeValidator, Field
from app.services.email_claims import may_claim_by_email, sole_account_for_email
from app.services.quote_claims import QUOTE_CLAIMED_ACTION, claimed_through_link, quote_link
from app.services.account_tokens import quote_claim_tokens
from app.services.status_labels import order_status_label
from app.services.money import format_rupees
from app.services.customer_snapshot import normalize_customer_email, resolve_order_customer_identity
from app.services.file_links import StoredFileUrl, canonical_file_url
from app.api.core.db import db
from app.api.routes.auth import require_role, get_current_user, enforce_login_rate_limit
from app.services.money import to_paise, with_paise, DEFAULT_GST_RATE, calculate_order_delivery_cost
from app.services.shipping import shipping_rates
from app.services.team_alerts import alert_team
from app.services.quote_totals import (
    CustomLineItemInput,
    compute_quote_group_snapshot,
    customer_safe_snapshot,
    extract_quote_group_snapshot,
)
from app.services.production_gate import is_paid
from starlette.concurrency import run_in_threadpool
from app.services.storage_service import key_from_file_url, storage_service
from app.services.file_names import resolve_file_names, snapshot_file_name
from app.services.project_names import project_display_name
from types import SimpleNamespace
import typing
from prisma import Json
from prisma.enums import QuoteStatus, OrderStatus
import json
from app.services.workflow_service import validate_quote_transition, validate_quote_invariants, validate_order_transition
from app.services.quote_rejection import validate_rejection, record_rejection
from app.api.core.errors import server_error
from app.services.review_stage import review_stage
from app.services.reference_cache import get_active_materials
from app.services.resolve import resolve_by_id_or_label

router = APIRouter()
logger = logging.getLogger("uvicorn")

# Fields that feed calculatedPrice or describe the priced configuration --
# editing any of these on a quote that's already been shown to a customer
# (status "sent") must not silently change what they'll actually be
# charged if they accept. Once "accepted", the price is already frozen
# onto a real Order (orders.py's create_order_from_quote_lines copies
# calculatedPrice into Order/OrderItem at that moment, not a live
# reference) -- editing the QuoteLineItem afterward can't retroactively
# change what the customer owes, it can only leave a confusing mismatch
# next to the real order, so it's blocked outright instead.
_PRICE_AFFECTING_FIELDS = frozenset({
    "materialId", "processId", "machineId", "color", "quantity",
    "supportType", "supportDensity", "printTimeSeconds", "filamentGrams",
    "layers", "supportVolumeMm3", "infillVolumeMm3", "shellVolumeMm3",
    "materialCost", "materialCostPaise",
    "machineTimeCost", "machineTimeCostPaise",
    "supportCost", "supportCostPaise",
    "laborCost", "laborCostPaise",
    "calculatedPrice", "calculatedPricePaise",
    "taxAmount", "taxAmountPaise",
    "shippingPrice", "shippingPricePaise",
})

def is_valid_uuid(val: str) -> bool:
    try:
        uuid.UUID(str(val))
        return True
    except ValueError:
        return False


async def _material_id_for(ref: Optional[str], file_name: Optional[str]) -> Optional[str]:
    """The Material a quote line's materialId names, matched by id or by name
    the same way /pricing/calculate matches it (quote_calculation's
    _resolve_material), so a line sent as "PLA" links the PLA row it was
    priced with. Only a UUID used to be linked: a staff quote's parts were
    saved, sent and turned into an order with no material (Metorite 1559).

    Omitted or blank: no material, as before. A UUID of an existing but
    inactive material still links, as before. Anything else that matches
    nothing is a 422, never a line saved without its material."""
    if ref is None or not str(ref).strip():
        return None
    ref = str(ref).strip()
    match = resolve_by_id_or_label(await get_active_materials(), ref, label_attr="name")
    if match is None and is_valid_uuid(ref):
        match = await db.material.find_unique(where={"id": ref})
    if match is None:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=f"Material '{ref}' doesn't exist. Choose a material for {file_name or 'this part'}.",
        )
    return match.id

# Ownership helper — raise 403 unless current_user owns this quote via a
# Customer-email match or Project.userId. User and Customer are
# deliberately decoupled (no FK between them, see schema.prisma) — a
# customer-owned QuoteLineItem is matched by comparing the caller's JWT
# email against the linked Customer's email at check time, rather than
# through a stored relation.
#
# Email matches count only for quotes made since the account (email_claims.py),
# or for a quote the account claimed through its email's link (quote_claims.py).
# [DATA GOVERNANCE RISK]: Quote ownership relies on email matching (no User FK) —
# see schema.prisma's Customer model comment for the full explanation and
# the residual risk this creates if email-change support is ever added.
async def _email_claim_holds(item, current_user, user_id: str) -> bool:
    """An email match counts for a quote made since the account, or for one
    the account claimed through the quote email's link (quote_claims.py).
    Either way only for the one account with that email in any letter case
    (#683); worked out once per request, however many lines are checked."""
    if not await sole_account_for_email(db, current_user):
        return False
    if may_claim_by_email(current_user, item.createdAt):
        return True
    return await claimed_through_link(db, item, user_id)


async def _assert_quote_owner(item, current_user):
    """
    item: the QuoteLineItem row returned from db
    current_user: dict-like, expects current_user.get("id")/("sub") -> User.id,
    current_user.get("email"), and current_user.get("role")
    Raises HTTPException(403) if the caller is not the owner.
    """
    jwt_sub = None
    try:
        if current_user:
            raw_sub = current_user.get("id") or current_user.get("sub")
            if raw_sub:
                jwt_sub = str(raw_sub)
    except Exception:
        jwt_sub = None

    if not jwt_sub:
        raise HTTPException(status_code=403, detail="Not authorized to modify this quote")

    # If QuoteLineItem references an Order, check Order.userId or Order.customer.email
    if getattr(item, "orderId", None):
        order = await db.order.find_unique(where={"id": item.orderId}, include={"customer": True})
        if order:
            if order.userId:
                if str(order.userId) == jwt_sub:
                    return
                # Registered user order: ownership strictly bound to order.userId;
                # cannot be claimed by another user via email.
                raise HTTPException(status_code=403, detail="Not authorized to modify this quote")
            else:
                caller_email = (current_user.get("email") or "").strip().lower() if current_user else ""
                if (order.customer and order.customer.email and caller_email
                        and order.customer.email.strip().lower() == caller_email
                        and await _email_claim_holds(item, current_user, jwt_sub)):
                    return
                # A guest order: the caller may still own the project it came
                # from (checked next), as on main.

    # If QuoteLineItem references a Project, check Project.userId or Project.customerEmail
    if getattr(item, "projectId", None):
        project = await db.project.find_unique(where={"id": item.projectId})
        if project:
            if project.userId:
                if str(project.userId) == jwt_sub:
                    return
                # Registered user project: ownership strictly bound to project.userId;
                # cannot be claimed by another user via email.
                raise HTTPException(status_code=403, detail="Not authorized to modify this quote")
            else:
                caller_email = (current_user.get("email") or "").strip().lower() if current_user else ""
                if (project.customerEmail and caller_email and project.customerEmail.strip().lower() == caller_email
                        and await _email_claim_holds(item, current_user, jwt_sub)):
                    return

    # If QuoteLineItem references an unlinked Customer (no order, no project), match by email (case-insensitive)
    if getattr(item, "customerId", None):
        customer = await db.customer.find_unique(where={"id": item.customerId})
        caller_email = (current_user.get("email") or "").strip().lower() if current_user else ""
        if (customer and customer.email and caller_email and customer.email.strip().lower() == caller_email
                and await _email_claim_holds(item, current_user, jwt_sub)):
            return

    # No owner mapping → deny
    raise HTTPException(status_code=403, detail="Not authorized to modify this quote")


# Lines that never price the order: staff's unsent work, and quotes that are
# no longer live. A newer draft used to win the "latest line per file" pick.
_NOT_PRICING_THE_ORDER = ("draft", "cancelled", "rejected", "expired")


async def _sync_order_pricing_from_quotes(
    order_id: str,
    new_status: Optional[str] = None,
    accepted_lines: Optional[typing.List[typing.Any]] = None,
    client: typing.Any = None,
):
    """
    Recalculate order totals and OrderItem prices from the latest quote line items
    associated with this order.

    accepted_lines: the exact lines the customer just accepted (a whole quote
    group, #298). When given, they ARE the active revision and are priced
    as-is. The heuristic below (latest line per folderPath, capped at the
    order's item count) is only for single-line quotes without a group: it
    priced 1 of 2 files for an order with no items yet, so the order charged
    less than the quote page showed.

    client: a transaction (db.tx()) to run in, so accepting a quote and
    re-pricing its order commit together or not at all. Defaults to db.
    """
    client = client or db
    order = await client.order.find_unique(where={"id": order_id}, include={"items": True})
    if not order:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"Order '{order_id}' not found.")

    # A plain re-price (a staff PATCH or send) is only for an unpaid order
    # still awaiting its quote (#581). An accept passes new_status and is
    # gated by _order_ready_for_accept and the transition check below: it
    # may legitimately move a 'model_confirmed' order, or re-accept on one
    # already 'quote_approved', so it must not hit the 'placed'-only check.
    if new_status is None and not accepted_lines:
        _assert_order_open_for_quote(order, action="re-priced")

    quote_lines = accepted_lines or await client.quotelineitem.find_many(
        where={"orderId": order_id, "status": {"not_in": list(_NOT_PRICING_THE_ORDER)}},
        order={"createdAt": "desc"},
    )
    if not quote_lines:
        return

    order_items = order.items or []

    # An order can have multiple historical quotes/re-quotes over time.
    # When a staff-sent quote group exists, price that complete group as the
    # active revision so excluded parts or re-saved file paths never mix with
    # the customer's earlier self-checkout lines. Otherwise fall back to the
    # latest line per folderPath capped at order_items count.
    active_group_id = None
    if not accepted_lines:
        for ql in quote_lines:
            if getattr(ql, "sentAt", None) is not None and getattr(ql, "quoteGroupId", None):
                active_group_id = ql.quoteGroupId
                break

    if accepted_lines:
        active_quote_lines: typing.List[typing.Any] = list(accepted_lines)
    elif active_group_id is not None:
        active_quote_lines = [
            ql for ql in quote_lines if getattr(ql, "quoteGroupId", None) == active_group_id
        ]
    else:
        seen_keys: typing.Set[str] = set()
        active_quote_lines = []
        num_expected = max(1, len(order_items) if order_items else 1)
        for ql in quote_lines:
            key = ql.folderPath if ql.folderPath else f"quote_{len(active_quote_lines)}"
            if key not in seen_keys:
                seen_keys.add(key)
                active_quote_lines.append(ql)
            if len(active_quote_lines) >= num_expected:
                break

    subtotal = 0.0
    for ql in active_quote_lines:
        subtotal += (ql.calculatedPrice or 0.0) * (ql.quantity or 1)

    snapshot = extract_quote_group_snapshot(active_quote_lines)
    revalidated: typing.Optional[typing.Dict[str, typing.Any]] = None
    if snapshot is not None:
        base_delivery = calculate_order_delivery_cost(order, active_quote_lines, **await shipping_rates())
        revalidated = compute_quote_group_snapshot(
            active_quote_lines,
            custom_line_items=snapshot.get("customLineItems"),
            discount_percent=float(snapshot.get("discountPercent") or 0.0),
            discount_reason=snapshot.get("discountReason"),
            applicable_shipping=base_delivery,
        )
        subtotal = revalidated["discountedSubtotal"]
        tax = revalidated["taxAmount"]
        delivery_cost = revalidated["shippingPrice"]
        total = revalidated["totalAmount"]
    else:
        tax = round(subtotal * DEFAULT_GST_RATE, 2)
        # Shipping follows the accepted parts' weight, like checkout (#480).
        delivery_cost = calculate_order_delivery_cost(order, active_quote_lines, **await shipping_rates())
        total = round(subtotal + tax + delivery_cost, 2)

    order_update_data: typing.Dict[str, typing.Any] = {
        "subtotal": subtotal,
        "subtotalPaise": to_paise(subtotal),
        "taxAmount": tax,
        "taxAmountPaise": to_paise(tax),
        "deliveryCost": delivery_cost,
        "deliveryCostPaise": to_paise(delivery_cost),
        "totalAmount": total,
        "totalAmountPaise": to_paise(total),
    }
    if new_status:
        if getattr(order, "status", None):
            try:
                current_status = OrderStatus(order.status)
                if current_status != OrderStatus(new_status):
                    validate_order_transition(current_status, OrderStatus(new_status))
            except (ValueError, KeyError) as e:
                raise HTTPException(
                    status_code=status.HTTP_409_CONFLICT,
                    detail=f"Cannot transition order '{getattr(order, 'orderNumber', order_id)}' from '{order.status}' to '{new_status}'."
                )
        order_update_data["status"] = new_status

    await client.order.update(where={"id": order_id}, data=typing.cast(typing.Any, order_update_data))

    if hasattr(client, "orderadjustment"):
        from app.services.quote_totals import build_order_adjustments_from_snapshot
        del_adj = getattr(client.orderadjustment, "delete_many", None)
        if callable(del_adj):
            res = del_adj(where={"orderId": order_id})
            if hasattr(res, "__await__"):
                await res
        if revalidated is not None:
            # From the re-validated snapshot the order was just priced from,
            # not the stored one (stale after a line's price was edited), so
            # Parts + adjustments = Subtotal on the order page and invoice.
            create_adj = getattr(client.orderadjustment, "create", None)
            if callable(create_adj):
                for adj in build_order_adjustments_from_snapshot(revalidated):
                    res = create_adj(data=typing.cast(typing.Any, {"orderId": order_id, **adj}))
                    if hasattr(res, "__await__"):
                        await res

    if accepted_lines:
        order_items = await _drop_excluded_order_items(order_items, accepted_lines, client)

    # Also update OrderItems if matching
    for ql in active_quote_lines:
        line_total = round((ql.calculatedPrice or 0.0) * (ql.quantity or 1), 2)
        matched_item = None
        for oi in order_items:
            if oi.quoteLineId == ql.id:
                matched_item = oi
                break
        if not matched_item and order_items:
            for oi in order_items:
                if ql.folderPath and oi.folderPath and ql.folderPath == oi.folderPath:
                    matched_item = oi
                    break
        if not matched_item and len(order_items) == 1 and len(quote_lines) == 1:
            matched_item = order_items[0]

        if matched_item:
            await client.orderitem.update(
                where={"id": matched_item.id},
                data=typing.cast(typing.Any, {
                    "unitPrice": ql.calculatedPrice or 0.0,
                    "unitPricePaise": to_paise(ql.calculatedPrice or 0.0),
                    "totalPrice": line_total,
                    "totalPricePaise": to_paise(line_total),
                    "quoteLineId": ql.id,
                }),
            )

async def _drop_excluded_order_items(order_items: list, accepted_lines: list, client: typing.Any = None) -> list:
    """Take off the order the parts the accepted quote says are not included;
    returns the items that stay.

    Staff can leave a part out of a quote (e.g. a mesh too broken to print)
    with a reason the customer sees. It used to stay on the order at Rs 0 and
    go to the factory with the rest on Send to Production (found 2026-10-23).
    Only the parts the quote names (by file) are removed, never "whatever no
    accepted line matches": a re-saved (rotated) file has a new address and
    must not be dropped by mistake. The reason stays on the quote lines.
    """
    excluded = {
        canonical_file_url(p.get("folderPath"))
        for line in accepted_lines
        for p in excluded_parts(getattr(line, "configJson", None))
    } - {None}
    if not excluded:
        return order_items
    client = client or db
    kept = {canonical_file_url(getattr(line, "folderPath", None)) for line in accepted_lines}
    to_drop = [oi for oi in order_items
               if canonical_file_url(oi.folderPath) in excluded
               and canonical_file_url(oi.folderPath) not in kept]
    if order_items and len(to_drop) == len(order_items):
        # Never empty the order (#574). A sent quote always prices at least
        # one part, so this means its lines no longer match the order's
        # files. Refuse the accept: both callers run in a transaction, so
        # nothing is accepted, re-priced or removed, and the order is not
        # left payable for parts it no longer matches.
        logger.error(
            f"Order {order_items[0].orderId}: the accepted quote excludes every part on the order; "
            "accept refused. Check the quote against the order's files."
        )
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="This quote no longer matches the parts on the order, so it can't be accepted. "
                   "Please contact us and we'll send an updated quote.",
        )
    drop_ids = {oi.id for oi in to_drop}
    remaining = []
    for oi in order_items:
        if oi.id in drop_ids:
            await client.orderitem.delete(where={"id": oi.id})
            logger.info(f"Order {oi.orderId}: removed {oi.fileName or oi.id}, not included in the accepted quote")
        else:
            remaining.append(oi)
    return remaining



async def _order_ready_for_accept(order_id: str, current_user: dict, user_role: Optional[str]):
    """The order a quote line belongs to, checked before anything is written:
    it exists, a customer may only accept for their own registered order, and
    the order may move to quote_approved."""
    order = await db.order.find_unique(where={"id": order_id}, include={"items": True, "customer": True})
    if not order:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="The order for this quote was not found.")
    if user_role == "customer" and order.userId:
        caller = str(current_user.get("id") or current_user.get("sub") or "")
        if str(order.userId) != caller:
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN,
                                detail="You do not have permission to approve quotes for this order.")
    try:
        current = OrderStatus(order.status)
        if current != OrderStatus.quote_approved:
            validate_order_transition(current, OrderStatus.quote_approved)
    except (ValueError, KeyError):
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"This quote can no longer be accepted. Order status: {order_status_label(order.status)}. Refresh the page.",
        )
    return order


async def _accept_lines(tx: typing.Any, items: list, actor_id: Optional[str], now: datetime) -> None:
    """Mark the lines accepted, each only if its status is still the one we
    read: a second accept, or a staff cancel in between, changes it, and then
    nothing is written (#488)."""
    for item in items:
        changed = await tx.quotelineitem.update_many(
            where={"id": item.id, "status": item.status},
            data=typing.cast(typing.Any, {"status": QuoteStatus.accepted, "statusActorId": actor_id, "statusUpdatedAt": now}),
        )
        if changed != 1:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="This quote changed while you were accepting it. Refresh the page and try again.",
            )

def excluded_parts(config: typing.Any) -> typing.List[dict]:
    """The parts a quote leaves out of an order: [{fileName, folderPath, reason}]."""
    parts = (config or {}).get("excludedParts") if isinstance(config, dict) else None
    return [p for p in parts or [] if isinstance(p, dict) and p.get("folderPath") and p.get("reason")]


def _stamp_quote_config(config: Optional[dict], current_user: dict) -> Optional[dict]:
    """Server-set parts of a staff quote line's configJson.

    pricedBy: who typed a hand price (priceSource "manual"), from the login,
    never from the request -- every other price comes from a real slice, so
    a hand price is a named staff decision. excludedParts: kept only when
    each entry has a file and a reason (the customer is shown the reason).
    """
    if config is None:
        return None
    config = dict(config)
    config.pop("pricedBy", None)
    if config.get("priceSource") == "manual":
        config["pricedBy"] = {"id": current_user.get("id"), "name": current_user.get("name")}
    if "excludedParts" in config:
        config["excludedParts"] = [
            {
                "fileName": str(p.get("fileName") or "")[:255],
                "folderPath": canonical_file_url(p["folderPath"]),
                "reason": str(p["reason"]).strip()[:500],
            }
            for p in excluded_parts(config)
            if str(p["reason"]).strip()
        ]
    return config


# ──────────────────────────────────────────────
# Pydantic Schemas
# ──────────────────────────────────────────────

class CustomerContact(BaseModel):
    """An offline customer typed in by staff (#371)."""
    name: Optional[str] = Field(default=None, max_length=200)
    email: str = Field(..., min_length=3, max_length=320)
    company: Optional[str] = Field(default=None, max_length=200)
    phone: Optional[str] = Field(default=None, max_length=50)


# Slice figures arrive with decimals (a print time of 10387.4 s); the columns
# hold whole numbers. A strict int refused the whole quote with a 422, so
# Save & Send failed with nothing saved (2026-10-26).
WholeNumber = typing.Annotated[
    typing.Optional[int],
    BeforeValidator(lambda v: round(v) if isinstance(v, float) else v),
]


class QuoteLineItemCreate(BaseModel):
    id: Optional[str] = None
    quoteGroupId: Optional[str] = None
    customerId: Optional[str] = None
    orderId: Optional[str] = None
    projectId: Optional[str] = None
    # Validated here so a bad value is a 422, not a ValueError (500) at
    # QuoteStatus(...) below.
    status: Optional[Literal["draft", "sent", "accepted", "rejected"]] = "draft"
    materialId: Optional[str] = None
    processId: Optional[str] = None
    machineId: Optional[str] = None
    color: Optional[str] = None
    # Staff-only route, but a quantity below 1 would still flow into
    # orders.py as a zero/negative line_total if the quote were accepted
    # (#211). Pydantic rejects it with a 422 before anything is stored.
    quantity: int = Field(default=1, ge=1)
    supportType: str = "none"
    supportDensity: Optional[float] = None
    
    printTimeSeconds: WholeNumber = None
    filamentGrams: Optional[float] = None
    layers: WholeNumber = None
    supportVolumeMm3: Optional[float] = None
    infillVolumeMm3: Optional[float] = None
    shellVolumeMm3: Optional[float] = None
    
    folderPath: StoredFileUrl = None
    
    materialCost: Optional[float] = None
    materialCostPaise: Optional[int] = None
    machineTimeCost: Optional[float] = None
    machineTimeCostPaise: Optional[int] = None
    supportCost: Optional[float] = None
    supportCostPaise: Optional[int] = None
    laborCost: Optional[float] = None
    laborCostPaise: Optional[int] = None
    
    calculatedPrice: float = Field(default=0.0, ge=0.0)
    calculatedPricePaise: Optional[int] = None
    taxAmount: float = 0.0
    taxAmountPaise: Optional[int] = None
    # Was 150.0 -- an unrelated, uncalibrated flat number (real shipping is
    # money.py's compute_shipping_price(), ₹80/kg with a ₹40 floor) that
    # every real caller (InternalQuoteBuilder.tsx) has always overridden
    # anyway. 0.0 fails safe -- a caller that forgets to send a real value
    # now shows up as visibly missing shipping, not silently wrong shipping.
    shippingPrice: float = 0.0
    shippingPricePaise: Optional[int] = None
    engineSnapshotJson: Optional[dict] = None
    engineVersion: Optional[str] = None
    # The settings this line was priced with: orientation (rotationX/Y/ZDeg),
    # infill, precision, file name. Staff quotes used to drop it, so a
    # re-opened quote lost its rotation (#369).
    configJson: Optional[dict] = None
    # Offline quotes only (no order/project): the customer staff typed in.
    # Saved as a Customer and linked, instead of living only in the page (#371).
    customerContact: Optional[CustomerContact] = None
    internalNotes: Optional[str] = None
    createdAt: Optional[datetime] = None
    statusUpdatedAt: Optional[datetime] = None
    statusActorId: Optional[str] = None

class QuoteGroupCreatePayload(BaseModel):
    """Structured batch create payload carrying parts, custom services, and discount."""
    items: List[QuoteLineItemCreate] = Field(..., min_length=1)
    customLineItems: List[CustomLineItemInput] = Field(default_factory=list)
    discountPercent: float = Field(default=0.0, ge=0.0, le=100.0)
    discountReason: Optional[str] = Field(default=None, max_length=500)


class QuoteAcceptAddress(BaseModel):
    line1: str = Field(default="", max_length=200)
    line2: Optional[str] = Field(default=None, max_length=200)
    city: str = Field(default="", max_length=100)
    state: str = Field(default="", max_length=100)
    postalCode: str = Field(default="", max_length=20)
    country: str = Field(default="India", max_length=100)


class QuoteAcceptDelivery(BaseModel):
    """How the customer gets the parts of a quote that has no order yet (#566)."""
    method: Literal["pickup", "courier"]
    address: Optional[QuoteAcceptAddress] = None
    # The shipping figure the customer was shown. A different server figure
    # is a 409, like checkout's expectedDeliveryCostPaise.
    expectedDeliveryCostPaise: Optional[int] = None

class QuoteLineItemStatusUpdate(BaseModel):
    status: str # "accepted" | "rejected"
    # Required to accept a quote that has no order (#566): accepting creates
    # the order, and this is the only point that knows its delivery.
    delivery: Optional[QuoteAcceptDelivery] = None
    # Only meaningful when status="accepted" and the quote's snapshotted
    # dfmScore is below EngineSetting's DFM_MIN_SCORE — mirrors
    # confirm_order's own ignoreDfm/overrideReason pattern. Internal/admin
    # only; a customer accepting their own quote can't set this (role
    # checked below, same as confirm_order's staff-only override gate).
    overrideReason: Optional[str] = None
    # Required when status="rejected" (#376): one of
    # quote_rejection.REJECTION_REASONS, plus optional text ("other" needs it).
    reasonCode: Optional[str] = None
    reason: Optional[str] = Field(default=None, max_length=1000)

class QuoteLineItemUpdate(BaseModel):
    quoteGroupId: Optional[str] = None
    customerId: Optional[str] = None
    orderId: Optional[str] = None
    projectId: Optional[str] = None
    status: Optional[str] = None
    materialId: Optional[str] = None
    processId: Optional[str] = None
    machineId: Optional[str] = None
    color: Optional[str] = None
    quantity: Optional[int] = None
    supportType: Optional[str] = None
    supportDensity: Optional[float] = None
    printTimeSeconds: WholeNumber = None
    filamentGrams: Optional[float] = None
    layers: WholeNumber = None
    supportVolumeMm3: Optional[float] = None
    infillVolumeMm3: Optional[float] = None
    shellVolumeMm3: Optional[float] = None
    folderPath: StoredFileUrl = None
    materialCost: Optional[float] = None
    materialCostPaise: Optional[int] = None
    machineTimeCost: Optional[float] = None
    machineTimeCostPaise: Optional[int] = None
    supportCost: Optional[float] = None
    supportCostPaise: Optional[int] = None
    laborCost: Optional[float] = None
    laborCostPaise: Optional[int] = None
    calculatedPrice: Optional[float] = None
    calculatedPricePaise: Optional[int] = None
    taxAmount: Optional[float] = None
    taxAmountPaise: Optional[int] = None
    shippingPrice: Optional[float] = None
    shippingPricePaise: Optional[int] = None
    internalNotes: Optional[str] = None

class QuoteLineItemResponse(BaseModel):
    id: str
    quoteGroupId: Optional[str] = None
    customerId: Optional[str] = None
    orderId: Optional[str] = None
    projectId: Optional[str] = None
    status: Optional[str] = None
    materialId: Optional[str] = None
    processId: Optional[str] = None
    machineId: Optional[str] = None
    color: Optional[str] = None
    quantity: int
    supportType: str
    supportDensity: Optional[float] = None
    printTimeSeconds: WholeNumber = None
    filamentGrams: Optional[float] = None
    layers: WholeNumber = None
    supportVolumeMm3: Optional[float] = None
    infillVolumeMm3: Optional[float] = None
    shellVolumeMm3: Optional[float] = None
    folderPath: StoredFileUrl = None
    materialCost: Optional[float] = None
    materialCostPaise: Optional[int] = None
    machineTimeCost: Optional[float] = None
    machineTimeCostPaise: Optional[int] = None
    supportCost: Optional[float] = None
    supportCostPaise: Optional[int] = None
    laborCost: Optional[float] = None
    laborCostPaise: Optional[int] = None
    calculatedPrice: float
    calculatedPricePaise: Optional[int] = None
    taxAmount: float
    taxAmountPaise: Optional[int] = None
    shippingPrice: float
    shippingPricePaise: Optional[int] = None
    internalNotes: Optional[str] = None
    createdAt: datetime
    statusUpdatedAt: Optional[datetime] = None
    statusActorId: Optional[str] = None
    sentAt: Optional[datetime] = None
    sentById: Optional[str] = None
    
    # Optional Relations
    customer: Optional[Any] = None
    order: Optional[Any] = None
    project: Optional[Any] = None
    material: Optional[Any] = None
    process: Optional[Any] = None
    machine: Optional[Any] = None

# ──────────────────────────────────────────────────────────────────────────────
# GET /api/quotes/groups/{group_id}
# ──────────────────────────────────────────────────────────────────────────────

@router.get("/groups/{group_id}", dependencies=[Depends(require_role(["internal", "admin", "customer"]))])
async def get_quote_group(
    group_id: str,
    current_user: dict = Depends(get_current_user)
):
    """One staff quote = every line created by one POST /quotes/ (#298).

    Each line goes through the single-line GET below, so a group gets exactly
    the same rules per line: the owner check on EVERY line (not just the
    first), drafts hidden from customers, and the same enrichment (file name,
    dimensions, infill, precision, process). A quote from before groups
    existed is addressed by its own line id.
    """
    try:
        rows = await db.quotelineitem.find_many(
            where={"quoteGroupId": group_id}, order={"createdAt": "asc"}
        )
        line_ids = [r.id for r in rows] or [group_id]
        items = [await get_quote_line_item(line_id, current_user) for line_id in line_ids]

        source_for_totals = [_totals_view(r) for r in rows] if extract_quote_group_snapshot(rows) is not None else items
        totals = await _quote_totals(source_for_totals, include_snapshot=True)
        snapshot = totals.get("snapshot")
        if snapshot is not None:
            safe = customer_safe_snapshot(snapshot)
            return {
                "id": group_id,
                "items": items,
                "status": items[0].get("status"),
                "subtotal": safe["discountedSubtotal"],
                "partsSubtotal": safe["partsSubtotal"],
                "customLineItems": safe["customLineItems"],
                "customServicesSubtotal": safe["customServicesSubtotal"],
                "grossSubtotal": safe["grossSubtotal"],
                "discountPercent": safe["discountPercent"],
                "discountReason": safe["discountReason"],
                "discountAmount": safe["discountAmount"],
                "discountedSubtotal": safe["discountedSubtotal"],
                "taxAmount": safe["taxAmount"],
                "shippingPrice": safe["shippingPrice"],
                "shippingIfDelivered": totals["shippingIfDelivered"],
                "pickupTotal": totals["pickupTotal"],
                "total": safe["totalAmount"],
                "totalAmount": safe["totalAmount"],
                "createdAt": items[0].get("createdAt"),
            }

        return {
            "id": group_id,
            "items": items,
            "status": items[0].get("status"),
            "subtotal": totals["subtotal"],
            "partsSubtotal": totals["subtotal"],
            "customLineItems": [],
            "customServicesSubtotal": 0.0,
            "grossSubtotal": totals["subtotal"],
            "discountPercent": 0.0,
            "discountReason": None,
            "discountAmount": 0.0,
            "discountedSubtotal": totals["subtotal"],
            "taxAmount": totals["taxAmount"],
            "shippingPrice": totals["shippingPrice"],
            "total": totals["total"],
            "totalAmount": totals["total"],
            "shippingIfDelivered": totals["shippingIfDelivered"],
            "pickupTotal": totals["pickupTotal"],
            "createdAt": items[0].get("createdAt"),
        }
    except HTTPException:
        raise
    except Exception:
        raise server_error(500, "Failed to load quote")


async def _quote_totals(items: list, *, include_snapshot: bool = False) -> typing.Dict[str, typing.Any]:
    """What the customer pays for one quote: unit price x quantity (the total
    create_order_from_quote_lines charges), then _quote_charges' tax and
    shipping, or the revalidated quoteGroupSnapshot if one is stored.
    The customer's quote page, list_my_quotes, and both quote-ready emails
    use this, so they always show the same figure (#553, #563)."""
    subtotal = round(sum((i.get("calculatedPrice") or 0.0) * (i.get("quantity") or 1) for i in items), 2)
    tax, shipping, shipping_if_delivered = await _quote_charges(items, subtotal)
    snapshot = extract_quote_group_snapshot(items)
    if snapshot is not None:
        revalidated = compute_quote_group_snapshot(
            items,
            custom_line_items=snapshot.get("customLineItems"),
            discount_percent=float(snapshot.get("discountPercent") or 0.0),
            discount_reason=snapshot.get("discountReason"),
            applicable_shipping=shipping,
        )
        out: typing.Dict[str, typing.Any] = {
            "subtotal": revalidated["discountedSubtotal"],
            "taxAmount": revalidated["taxAmount"],
            "shippingPrice": revalidated["shippingPrice"],
            "total": revalidated["totalAmount"],
            "shippingIfDelivered": shipping_if_delivered,
            "pickupTotal": round(revalidated["discountedSubtotal"] + revalidated["taxAmount"], 2),
        }
        if include_snapshot:
            out["snapshot"] = revalidated
        return out
    out = {
        "subtotal": subtotal,
        "taxAmount": tax,
        "shippingPrice": shipping,
        "total": round(subtotal + tax + shipping, 2),
        # No order yet (#566): the customer picks Courier or Pickup when they
        # accept, so the shipping is the courier figure, shown "if delivered",
        # and pickupTotal is what they pay if they collect it instead.
        "shippingIfDelivered": shipping_if_delivered,
        "pickupTotal": round(subtotal + tax, 2),
    }
    if include_snapshot:
        out["snapshot"] = None
    return out


def _totals_view(line: typing.Any) -> typing.Dict[str, typing.Any]:
    """The fields _quote_totals reads, from a QuoteLineItem row."""
    order_obj = getattr(line, "order", None)
    order_id = getattr(line, "orderId", None) or (getattr(order_obj, "id", None) if order_obj else None)
    order_dict: typing.Optional[typing.Dict[str, typing.Any]] = None
    if isinstance(order_id, str) and order_id:
        order_dict = {"id": order_id}
        delivery_cost = getattr(order_obj, "deliveryCost", None) if order_obj else None
        if isinstance(delivery_cost, (int, float)):
            order_dict["deliveryCost"] = float(delivery_cost)
    return {
        "calculatedPrice": getattr(line, "calculatedPrice", None),
        "quantity": getattr(line, "quantity", None),
        "taxAmount": getattr(line, "taxAmount", None),
        "shippingPrice": getattr(line, "shippingPrice", None),
        "configJson": getattr(line, "configJson", None),
        "filamentGrams": getattr(line, "filamentGrams", None),
        "order": order_dict,
    }


def _quote_price_text(totals: typing.Dict[str, typing.Any]) -> str:
    """The price line of a quote-ready email, the figures the quote page shows.
    With no order yet the customer still chooses delivery, so it gives both."""
    if totals.get("shippingIfDelivered"):
        return (
            f"{format_rupees(totals['total'])} delivered, including {format_rupees(totals['shippingPrice'])} delivery, "
            f"or {format_rupees(totals['pickupTotal'])} if you collect it from us"
        )
    return format_rupees(totals['total'])


def _quote_courier_cost(lines: typing.Iterable[typing.Any], rates: typing.Mapping[str, float]) -> float:
    """Courier cost for every part of one quote shipped in one box (#566).

    The same rule checkout and the order use (money.calculate_order_delivery_cost:
    the parts' combined weight x quantity). The quote used to show the
    heaviest single part's figure, which is too low for a multi-part quote.
    `lines` are QuoteLineItem rows or the dicts the API builds from them;
    `rates` are the admin's courier rates (services/shipping.shipping_rates).
    """
    def weight(line: typing.Any) -> SimpleNamespace:
        get = line.get if isinstance(line, dict) else (lambda k: getattr(line, k, None))
        return SimpleNamespace(filamentGrams=get("filamentGrams"), quantity=get("quantity"))

    courier = SimpleNamespace(deliveryMethod="standard")
    return round(calculate_order_delivery_cost(courier, [weight(line) for line in lines], **rates), 2)


_COURIER_ADDRESS_FIELDS = (("line1", "address"), ("city", "city"), ("state", "state"), ("postalCode", "PIN code"))


def _delivery_for_accept(
    delivery: Optional[QuoteAcceptDelivery], lines: typing.List[typing.Any],
    rates: typing.Mapping[str, float],
) -> typing.Dict[str, typing.Any]:
    """create_order_from_quote_lines' delivery arguments for accepting a
    quote that has no order (#566). Checked before anything is written.

    Courier is charged on the parts' combined weight, the figure the quote
    page shows; pickup is free. Courier needs the address the order ships to
    (the same four fields checkout requires).
    """
    if delivery is None:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Choose Courier or Pickup to accept this quote.")
    address_fields: typing.Optional[typing.Dict[str, typing.Any]] = None
    if delivery.method == "courier":
        address = delivery.address
        missing = [label for field, label in _COURIER_ADDRESS_FIELDS
                   if not (getattr(address, field, "") or "").strip()]
        if missing:
            raise HTTPException(
                status.HTTP_400_BAD_REQUEST,
                f"Enter the delivery {', '.join(missing)} for Courier, or choose Pickup.",
            )
        from app.services.customer_snapshot import build_order_customer_snapshot
        snapshot = build_order_customer_snapshot(delivery_input=delivery)
        address_fields = {k: v for k, v in snapshot.items() if k.startswith("delivery")}
        cost, method, days = _quote_courier_cost(lines, rates), "standard", 7
    else:
        cost, method, days = 0.0, "pickup", 3
    if delivery.expectedDeliveryCostPaise is not None and to_paise(cost) != delivery.expectedDeliveryCostPaise:
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            f"Shipping changed to ₹{cost:.2f}. Please review the updated total and try again.",
        )
    return {
        "delivery_method": method,
        "delivery_cost": cost,
        "estimated_days": days,
        "delivery_address": address_fields,
        # Charge exactly what the quote page showed for this choice: the
        # quote's own prices, in an order of its own. Merging into the
        # project's open pending_payment order (which can be a card checkout)
        # would charge a different total and change that order's delivery.
        "price_as_quoted": True,
        "reuse_confirmed_order_for_project": False,
    }


async def _quote_charges(items: list, subtotal: float) -> typing.Tuple[float, float, bool]:
    """(tax, shipping, shipping_if_delivered) for one quote; shipping is
    charged once, not per file.

    A quote for a submitted order is paid as that order, so it shows the
    order's own sums (_sync_order_pricing_from_quotes): GST on the subtotal, rounded
    once, and the delivery the customer chose at checkout. The lines' own
    shipping (0) quoted less than the payment charges (#433), and adding up
    per-line rounded tax can differ from the order's by a paisa.

    A quote with no order is charged by the order created when the customer
    accepts it (#566): GST on the subtotal, rounded once, and courier
    shipping on the combined weight if they choose delivery.
    """
    order_ids = {(i.get("order") or {}).get("id") for i in items} - {None}
    if len(order_ids) == 1:
        known_delivery = next(
            (
                (i.get("order") or {}).get("deliveryCost")
                for i in items
                if isinstance((i.get("order") or {}).get("deliveryCost"), (int, float))
            ),
            None,
        )
        if known_delivery is not None:
            return round(subtotal * DEFAULT_GST_RATE, 2), float(known_delivery), False
        order = await db.order.find_unique(where={"id": next(iter(order_ids))})
        if order:
            return round(subtotal * DEFAULT_GST_RATE, 2), order.deliveryCost or 0.0, False
    return round(subtotal * DEFAULT_GST_RATE, 2), _quote_courier_cost(items, await shipping_rates()), True

# ──────────────────────────────────────────────────────────────────────────────
# GET /api/quotes/  — list all quote line items
# ──────────────────────────────────────────────────────────────────────────────

@router.get("/", dependencies=[Depends(require_role(["internal", "admin"]))])
async def list_quote_line_items(
    customer_id: Optional[str] = None,
    order_id: Optional[str] = None,
    project_id: Optional[str] = None,
    include_self_serve_drafts: bool = Query(False, alias="includeSelfServeDrafts"),
    limit: int = 100,
    offset: int = 0,
):
    """Return all quote line items — the summary shape the internal quotes
    list/dashboard actually render, not a full row dump.

    Raw SQL rather than db.quotelineitem.find_many(): this generated Prisma
    Python client has no `select` (field-projection) support at all, only
    `include` for relations -- confirmed by reading actions.py directly,
    there's no way to ask it for fewer scalar columns. find_many() would
    pull every column on every row regardless, including
    slicerJson/dfmAnalysisJson/configJson/engineSnapshotJson -- real
    production data measured dfmAnalysisJson averaging ~8.8KB/row, so at
    this endpoint's own limit=100 that's up to ~1MB of pure waste per page
    load, for a table that renders about 10 lean fields. Found + fixed
    2026-09-01 chasing a real reported "internal dashboard is slow to load
    quotes/orders" complaint.
    """
    try:
        conditions = []
        params: list = []
        if customer_id:
            params.append(customer_id)
            conditions.append(f'q."customerId" = ${len(params)}::uuid')
        if order_id:
            params.append(order_id)
            conditions.append(f'q."orderId" = ${len(params)}::uuid')
        if project_id:
            params.append(project_id)
            conditions.append(f'q."projectId" = ${len(params)}::uuid')
        
        if not include_self_serve_drafts:
            conditions.append('(q.status != \'draft\' OR q."orderId" IS NOT NULL OR q."projectId" IS NOT NULL OR q."sentAt" IS NOT NULL)')
        # A staff draft replaced by a later save: never sent, never a quote.
        conditions.append('NOT (q.status = \'cancelled\' AND q."sentAt" IS NULL AND q."quoteGroupId" IS NOT NULL)')
        # Pre-checkout draft orders (status = 'model_confirmed') have not been
        # submitted by the customer yet (#646): their lines are marked 'accepted'
        # on the draft order, so exclude them from All Quotes; staff find them
        # under Orders -> Awaiting checkout.
        conditions.append('(o.status IS NULL OR o.status != \'model_confirmed\')')

        where_sql = f"WHERE {' AND '.join(conditions)}" if conditions else ""

        params.append(limit)
        limit_idx = len(params)
        params.append(offset)
        offset_idx = len(params)

        rows = await db.query_raw(
            f'''
            SELECT
                q.id, q."quoteGroupId", q."orderId", q."calculatedPrice", q."taxAmount",
                q."shippingPrice", q."createdAt", q.quantity, q.status, q."sentAt",
                -- The customer's own self-serve lines carry no customer; the
                -- order they submitted does (#433).
                COALESCE(c.name, oc.name, ou.name) as "customerName",
                COALESCE(c.company, oc.company, ou.company) as "customerCompany",
                COALESCE(c.email, oc.email, ou.email) as "customerEmail",
                o.id as "orderIdJoined", o."orderNumber" as "orderNumber",
                o.status as "orderStatus", o."reviewBeforePayment" as "orderReviewBeforePayment",
                p.id as "projectIdJoined", p.name as "projectName", p.status as "projectStatus",
                p."createdAt" as "projectCreatedAt",
                (SELECT array_agg(pi."fileName") FROM "project_items" pi WHERE pi."projectId" = p.id) as "projectFileNames",
                q."configJson"->>'fileName' as "fileNameSnapshot", q."folderPath",
                q."configJson"->'quoteGroupSnapshot' as "quoteGroupSnapshot",
                m.name as "materialName"
            FROM "quote_line_items" q
            LEFT JOIN "customers" c ON c.id = q."customerId"
            LEFT JOIN "orders" o ON o.id = q."orderId"
            LEFT JOIN "customers" oc ON oc.id = o."customerId"
            LEFT JOIN "users" ou ON ou.id = o."userId"
            LEFT JOIN "projects" p ON p.id = q."projectId"
            LEFT JOIN "materials" m ON m.id = q."materialId"
            {where_sql}
            ORDER BY q."createdAt" DESC
            LIMIT ${limit_idx} OFFSET ${offset_idx}
            ''',
            *params,
        )

        # Each line's own file name (snapshot, else an unambiguous upload name;
        # never another customer's) -- the staff list groups lines by project
        # and shows the parts.
        file_names = await resolve_file_names(db, [
            SimpleNamespace(
                id=r["id"],
                configJson={"fileName": r["fileNameSnapshot"]} if r["fileNameSnapshot"] else None,
                folderPath=r["folderPath"],
            )
            for r in rows
        ])

        # Where each submitted order is in the quote loop, from ALL its lines
        # (not just the ones on this page) -- the same rule the order pages use.
        stages = await _review_stages(rows)

        result = []
        for r in rows:
            result.append({
                "id": r["id"],
                "quoteGroupId": r["quoteGroupId"],
                "orderId": r["orderId"],
                "calculatedPrice": r["calculatedPrice"],
                "taxAmount": r["taxAmount"],
                "shippingPrice": r["shippingPrice"],
                "createdAt": r["createdAt"].isoformat() if hasattr(r["createdAt"], "isoformat") else r["createdAt"],
                "quantity": r["quantity"],
                "status": r["status"],
                # Set on the lines staff sent; the customer's own priced lines never are.
                "sentAt": r["sentAt"].isoformat() if hasattr(r["sentAt"], "isoformat") else r["sentAt"],
                "fileName": file_names.get(r["id"]),
                "customer": {"name": r["customerName"], "company": r["customerCompany"], "email": r["customerEmail"]} if r["customerName"] else None,
                "order": {
                    "id": r["orderIdJoined"], "orderNumber": r["orderNumber"], "status": r["orderStatus"],
                    "reviewBeforePayment": bool(r["orderReviewBeforePayment"]),
                    "reviewStage": stages.get(r["orderIdJoined"]),
                } if r["orderIdJoined"] else None,
                "project": {
                    "id": r["projectIdJoined"], "name": r["projectName"], "status": r["projectStatus"],
                    "displayName": project_display_name(r["projectName"], r["projectFileNames"] or [], r["projectCreatedAt"]),
                } if r["projectIdJoined"] else None,
                "material": {"name": r["materialName"]} if r["materialName"] else None,
                "quoteGroupSnapshot": r["quoteGroupSnapshot"] if isinstance(r.get("quoteGroupSnapshot"), dict) else None,
            })

        count_rows = await db.query_raw(
            f'SELECT count(*) as c FROM "quote_line_items" q LEFT JOIN "orders" o ON o.id = q."orderId" {where_sql}',
            *params[:-2],
        )
        total = count_rows[0]["c"]

        return {"quotes": result, "total": total}

    except Exception as e:
        logger.error(f"Failed to fetch quote line items: {e}")
        raise server_error(500, "Failed to fetch quote line items")


async def _review_stages(rows: list) -> typing.Dict[str, typing.Optional[str]]:
    """order id -> review stage (review_stage.py) for the submitted orders in `rows`."""
    orders = {
        r["orderIdJoined"]: SimpleNamespace(reviewBeforePayment=True, status=r["orderStatus"])
        for r in rows
        if r["orderIdJoined"] and r["orderReviewBeforePayment"] and r["orderStatus"] == "placed"
    }
    if not orders:
        return {}
    lines = await db.query_raw(
        'SELECT "orderId", status, "sentAt" FROM "quote_line_items" WHERE "orderId" = ANY($1::uuid[])',
        list(orders),
    )
    by_order: typing.Dict[str, list] = {}
    for line in lines:
        by_order.setdefault(line["orderId"], []).append(SimpleNamespace(status=line["status"], sentAt=line["sentAt"]))
    return {oid: review_stage(o, by_order.get(oid, [])) for oid, o in orders.items()}

# ──────────────────────────────────────────────────────────────────────────────
# GET /api/quotes/{item_id}
# ──────────────────────────────────────────────────────────────────────────────

@router.get("/{item_id}", dependencies=[Depends(require_role(["internal", "admin", "customer"]))])
async def get_quote_line_item(item_id: str, current_user: dict = Depends(get_current_user)):
    """
    Customer access added 2026-08-14: this is the real destination of the
    "Your Fracktal Works quote is ready" email's link (/quote/{id} on the
    frontend) -- previously staff-only, so a customer clicking that link
    could never actually load their own quote (403), a dead end for the
    exact flow the email exists to support. Same ownership check as the
    PATCH .../status endpoint below, not a new trust boundary.
    """
    try:
        item = await db.quotelineitem.find_unique(
            where={"id": item_id},
            include={
                "customer": True,
                "order": {"include": {"items": True}},
                "project": True,
                "material": True,
                "machine": True,
                "process": True,
            },
        )
        if not item:
            raise HTTPException(status_code=404, detail="Item not found")
        is_customer = bool(current_user and current_user.get("role") == "customer")
        if is_customer:
            await _assert_quote_owner(item, current_user)
            # Found in review 2026-08-17: ownership was checked but status
            # never was, so a customer who obtained a still-draft quote's id
            # (e.g. linked to an Order they already own, before staff ever
            # calls /send) could view full pricing/cost data before the
            # item had been reviewed or formally sent -- a draft was never
            # meant to be a customer-visible state at all.
            if item.status == "draft":
                raise HTTPException(status_code=404, detail="Item not found")

        d = _serialize_line_item_required(item, for_customer=is_customer)

        # Enrich line item with fileName, dimensions, volume, infill, precision, process
        # Name safety: UploadedFile rows from different customers share one
        # fileUrl once uploads are content-addressed, so a name is NEVER taken
        # from "some UploadedFile with this url" -- see services/file_names.py.
        file_name = snapshot_file_name(item)
        infill_label = d.get("infillLabel")
        precision_label = d.get("precisionLabel")
        process_name = d.get("process", {}).get("name") if isinstance(d.get("process"), dict) else None

        # Check linked order / order items
        order_items = (item.order.items if item.order else None) or []
        if order_items:
            matched = next((it for it in order_items if getattr(it, "quoteLineId", None) == item.id), None)
            if not matched and item.folderPath:
                fname = item.folderPath.split("/")[-1]
                matched = next((it for it in order_items if it.folderPath and it.folderPath.endswith(fname)), None)
            if not matched and order_items:
                matched = order_items[0]
            if matched:
                if matched.fileName and not file_name:
                    file_name = matched.fileName
                if not infill_label and matched.infillLabel:
                    infill_label = matched.infillLabel
                if not precision_label and matched.precisionLabel:
                    precision_label = matched.precisionLabel
                if not process_name and matched.processName:
                    process_name = matched.processName

        # Check UploadedFile
        if item.folderPath:
            fname = item.folderPath.split("/")[-1]
            uf = await db.uploadedfile.find_first(
                where={"fileUrl": {"endswith": fname}}
            )
            if not file_name:
                file_name = (await resolve_file_names(db, [item])).get(item.id)
            if uf:
                # Geometry is a property of the bytes, identical across every
                # row sharing this fileUrl -- only originalName is per-upload.
                if uf.boundingBoxX and uf.boundingBoxY and uf.boundingBoxZ:
                    d["dimensions"] = {
                        "x": round(uf.boundingBoxX, 1),
                        "y": round(uf.boundingBoxY, 1),
                        "z": round(uf.boundingBoxZ, 1),
                    }
                if uf.volumeMm3:
                    d["volumeMm3"] = round(uf.volumeMm3, 1)

        # Check configJson for infill/precision/rotation
        if getattr(item, "configJson", None):
            cfg = item.configJson if isinstance(item.configJson, dict) else {}
            if isinstance(item.configJson, str):
                try:
                    cfg = json.loads(item.configJson)
                except Exception:
                    cfg = {}
            if not infill_label and "infillPercent" in cfg:
                d["infillPercent"] = cfg["infillPercent"]
                d["infillLabel"] = f"{cfg['infillPercent']}% Infill"
            if not precision_label and "precisionId" in cfg:
                p_id = str(cfg["precisionId"]).lower()
                d["precisionId"] = p_id
                d["precisionLabel"] = "0.12mm (Fine)" if p_id == "fine" else "0.20mm (Standard)" if p_id == "standard" else str(cfg["precisionId"])
            if "rotationXDeg" in cfg or "rotationYDeg" in cfg or "rotationZDeg" in cfg:
                d["rotationDeg"] = [
                    float(cfg.get("rotationXDeg", 0.0) or 0.0),
                    float(cfg.get("rotationYDeg", 0.0) or 0.0),
                    float(cfg.get("rotationZDeg", 0.0) or 0.0),
                ]

        if item.folderPath:
            # folderPath is the stored proxy URL; the key after /api/files/ can
            # contain a slash (quote/<sha>.stl), so don't take the last segment.
            d["fileUrl"] = f"/api/files/{key_from_file_url(item.folderPath)}"

        if file_name:
            d["fileName"] = file_name
        if infill_label:
            d["infillLabel"] = infill_label
        if precision_label:
            d["precisionLabel"] = precision_label
        if process_name:
            d["process"] = {"name": process_name}
        elif not d.get("process"):
            d["process"] = {"name": "FDM"}

        return d
    except HTTPException:
        raise
    except Exception:
        raise server_error(500, "Failed to load quote")

# ──────────────────────────────────────────────────────────────────────────────
# POST /api/quotes/  — create new line items (can accept a list)
# ──────────────────────────────────────────────────────────────────────────────

async def _customer_id_for_contact(contact: "CustomerContact") -> Optional[str]:
    """Create the offline customer, or fill the gaps on an existing one with
    that email. Never overwrites what a customer entered themselves."""
    email = contact.email.strip().lower()
    if "@" not in email:
        return None
    existing = await db.customer.find_unique(where={"email": email})
    fields = {"name": contact.name, "company": contact.company, "phone": contact.phone}
    if existing:
        gaps = {k: v.strip() for k, v in fields.items() if v and v.strip() and not getattr(existing, k, None)}
        if gaps:
            await db.customer.update(where={"id": existing.id}, data=typing.cast(typing.Any, gaps))
        return existing.id
    created = await db.customer.create(data=typing.cast(typing.Any, {
        "email": email,
        "name": (contact.name or "").strip() or email.split("@")[0],
        **{k: v.strip() for k, v in fields.items() if k != "name" and v and v.strip()},
    }))
    return created.id


async def _customer_id_for(order_id: Optional[str], project_id: Optional[str]) -> Optional[str]:
    """The customer a staff quote is for, from its order or project; None if unknown."""
    if order_id and is_valid_uuid(order_id):
        order = await db.order.find_unique(where={"id": order_id})
        if order and getattr(order, "customerId", None):
            return order.customerId
    if project_id and is_valid_uuid(project_id):
        project = await db.project.find_unique(where={"id": project_id})
        email = getattr(project, "customerEmail", None) if project else None
        if email:
            customer = await db.customer.find_unique(where={"email": email})
            if customer:
                return customer.id
    return None


def _assert_order_open_for_quote(order: typing.Any, *, action: str) -> None:
    """Only an unpaid order still in 'placed' status may have quotes created,
    edited, or sent (#539, #581)."""
    if order is None:
        raise HTTPException(status_code=404, detail="Order not found")
    raw_status = getattr(order, "status", None)
    order_status = str(getattr(raw_status, "value", raw_status) if raw_status is not None else "")
    if order_status != "placed" or is_paid(order):
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"A quote can't be {action} for an order in '{order_status}' status.",
        )


@router.post("/", status_code=status.HTTP_201_CREATED, dependencies=[Depends(require_role(["internal", "admin"]))])
async def create_quote_line_items(
    raw_body: Union[QuoteGroupCreatePayload, List[QuoteLineItemCreate]],
    current_user: dict = Depends(get_current_user),
):
    try:
        created = []
        if isinstance(raw_body, QuoteGroupCreatePayload):
            body = raw_body.items
            custom_line_items = raw_body.customLineItems
            discount_percent = raw_body.discountPercent
            discount_reason = raw_body.discountReason
        else:
            body = raw_body
            custom_line_items = []
            discount_percent = 0.0
            discount_reason = None

        if not body:
            return {"items": []}

        # Every part's material first, before anything is written (a Customer
        # for an offline contact included): one unknown material refuses the
        # whole quote, never a part of it.
        material_ids = [await _material_id_for(item.materialId, snapshot_file_name(item)) for item in body]

        # Generate one quote group ID for the whole batch
        group_id = str(uuid.uuid4())

        # The customer each line belongs to: the one sent, else the order's,
        # else the project's (by email). The builder used to fall back to the
        # first customer in the database, attaching the quote -- and its
        # company/name on every view -- to an unrelated customer (#375).
        resolved_customer: typing.Dict[str, typing.Optional[str]] = {}
        for item in body:
            if item.customerId and is_valid_uuid(item.customerId):
                continue
            key = f"{item.orderId}|{item.projectId}"
            if key not in resolved_customer:
                resolved_customer[key] = await _customer_id_for(item.orderId, item.projectId)
                if not resolved_customer[key] and item.customerContact and not item.orderId and not item.projectId:
                    resolved_customer[key] = await _customer_id_for_contact(item.customerContact)
            item.customerId = resolved_customer[key]

        order_ids = {item.orderId for item in body if item.orderId and is_valid_uuid(item.orderId)}
        applicable_shipping = max((item.shippingPrice or 0.0 for item in body), default=0.0)
        for oid in sorted(order_ids):
            linked_order = await db.order.find_unique(where={"id": oid})
            _assert_order_open_for_quote(linked_order, action="created")
            if len(order_ids) == 1 and linked_order is not None:
                applicable_shipping = calculate_order_delivery_cost(linked_order, body, **await shipping_rates())

        # Compute authoritative server-side quote-group snapshot (parts + custom
        # services - discount + GST + shipping without double-counting).
        snapshot = compute_quote_group_snapshot(
            body,
            custom_line_items=custom_line_items,
            discount_percent=discount_percent,
            discount_reason=discount_reason,
            applicable_shipping=applicable_shipping,
        )
        group_tax = snapshot["taxAmount"]
        parts_subtotal = snapshot["partsSubtotal"]
        tax_remaining = group_tax

        has_group_extras = bool(custom_line_items) or float(discount_percent or 0.0) > 0.0 or bool(
            isinstance(discount_reason, str) and discount_reason.strip()
        )
        async with db.tx() as tx:
            # One open staff draft per order: saving again replaces the last
            # unsent one. Save as Draft twice, or a draft then Save & Send,
            # used to leave each save behind as a separate quote. Only staff
            # saves carry a quoteGroupId; the customer's own priced lines
            # (accepted, no group) are never touched.
            for oid in order_ids:
                await tx.quotelineitem.update_many(
                    where={"orderId": oid, "status": "draft", "sentAt": None, "quoteGroupId": {"not": None}},
                    data=typing.cast(typing.Any, {"status": "cancelled", "statusUpdatedAt": datetime.utcnow()}),
                )
            for i, item in enumerate(body):
                data: typing.Dict[str, typing.Any] = {
                    "quoteGroupId": group_id,
                    "quantity": item.quantity,
                    "status": QuoteStatus(item.status) if item.status else QuoteStatus.draft,
                    "supportType": item.supportType,
                    "supportDensity": item.supportDensity,
                    "printTimeSeconds": item.printTimeSeconds,
                    "filamentGrams": item.filamentGrams,
                    "layers": item.layers,
                    "supportVolumeMm3": item.supportVolumeMm3,
                    "infillVolumeMm3": item.infillVolumeMm3,
                    "shellVolumeMm3": item.shellVolumeMm3,
                    "folderPath": item.folderPath,
                    "materialCost": item.materialCost,
                    "machineTimeCost": item.machineTimeCost,
                    "supportCost": item.supportCost,
                    "laborCost": item.laborCost,
                    "calculatedPrice": item.calculatedPrice,
                    "shippingPrice": item.shippingPrice,
                    "internalNotes": item.internalNotes,
                    "color": item.color,
                }
                
                # Distribute authoritative group tax deterministically across lines
                if i == len(body) - 1:
                    item_tax = round(tax_remaining, 2)
                else:
                    line_val = round((item.calculatedPrice or 0.0) * (item.quantity or 1), 2)
                    share = (line_val / parts_subtotal) if parts_subtotal > 0 else (1.0 / len(body))
                    item_tax = round(group_tax * share, 2)
                    tax_remaining -= item_tax
                data["taxAmount"] = item_tax

                # A hand price has no engine result behind it. A snapshot kept
                # from the part's earlier automatic price would be what an
                # order made from this quote charges (orders.py reads its
                # total_price first), not the price staff typed.
                hand_priced = isinstance(item.configJson, dict) and item.configJson.get("priceSource") == "manual"
                if item.engineSnapshotJson is not None and not hand_priced:
                    # The object itself, not json.dumps() of it: that stored a
                    # JSON *string*, which reads back as a str, not a dict (#369).
                    data["engineSnapshotJson"] = Json(item.engineSnapshotJson)
                    data["engineVersion"] = item.engineVersion
                if has_group_extras:
                    stamped_config = _stamp_quote_config(item.configJson or {}, current_user) or {}
                    stamped_config["quoteGroupSnapshot"] = snapshot
                    data["configJson"] = Json(stamped_config)
                elif item.configJson is not None:
                    data["configJson"] = Json(_stamp_quote_config(item.configJson, current_user))
                if item.id:
                    data["id"] = item.id
                if item.createdAt:
                    data["createdAt"] = item.createdAt
                    
                if item.customerId and is_valid_uuid(item.customerId):
                    data["customer"] = {"connect": {"id": item.customerId}}
                if item.orderId and is_valid_uuid(item.orderId):
                    data["order"] = {"connect": {"id": item.orderId}}
                if item.projectId and is_valid_uuid(item.projectId):
                    data["project"] = {"connect": {"id": item.projectId}}
                if material_ids[i]:
                    data["material"] = {"connect": {"id": material_ids[i]}}
                if item.processId and is_valid_uuid(item.processId):
                    data["process"] = {"connect": {"id": item.processId}}
                if item.machineId and is_valid_uuid(item.machineId):
                    data["machine"] = {"connect": {"id": item.machineId}}
                    
                new_item = await tx.quotelineitem.create(
                    data=typing.cast(typing.Any, with_paise(data)),
                    include={"customer": True, "material": True}
                )
                created.append(_serialize_line_item(new_item))

                if item.folderPath:
                    try:
                        await run_in_threadpool(storage_service.touch, key_from_file_url(item.folderPath))
                    except Exception as touch_err:
                        logger.warning(f"Could not refresh retention clock for staff quote file {item.folderPath}: {touch_err}")

        # The order is not re-priced here: a draft is staff's work in
        # progress. Saving one used to rewrite the customer's order total and
        # item prices at once (2026-10-26). The order follows a quote once it
        # is sent or accepted.
        return {"items": created, "quoteGroup": snapshot}
    except HTTPException:
        raise
    except ValueError as ve:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(ve))
    except Exception:
        raise server_error(500, "Failed to create quote")

# ──────────────────────────────────────────────────────────────────────────────
# PATCH /api/quotes/{item_id}  — update a line item
# ──────────────────────────────────────────────────────────────────────────────

@router.patch("/{item_id}", dependencies=[Depends(require_role(["internal", "admin"]))])
async def update_quote_line_item(item_id: str, body: QuoteLineItemUpdate):
    try:
        # A price edit writes its paise twin too (#449 M2).
        update_data = with_paise(body.model_dump(exclude_unset=True))
        if not update_data:
            current = await db.quotelineitem.find_unique(
                where={"id": item_id},
                include={
                    "customer": True,
                    "order": {"include": {"items": True}},
                    "project": True,
                    "material": True,
                    "machine": True,
                    "process": True,
                },
            )
            if not current:
                raise HTTPException(status_code=404, detail="Item not found")
            return _serialize_line_item_required(current, for_customer=False)

        touches_price = bool(_PRICE_AFFECTING_FIELDS & update_data.keys())
        touches_order = "orderId" in update_data
        current = await db.quotelineitem.find_unique(where={"id": item_id}, include={"order": True})
        if not current:
            raise HTTPException(status_code=404, detail="Item not found")
        if touches_price and current.status == "accepted":
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=(
                    "This quote has already been accepted and converted to an order -- "
                    "price fields are locked. Edit the order directly if it needs correcting."
                ),
            )
        existing_order_id = getattr(current, "orderId", None)
        if existing_order_id:
            existing_order = getattr(current, "order", None) or await db.order.find_unique(where={"id": existing_order_id})
            _assert_order_open_for_quote(existing_order, action="updated")
        if touches_order:
            new_order_id = update_data.get("orderId")
            if new_order_id and is_valid_uuid(new_order_id) and new_order_id != existing_order_id:
                new_order = await db.order.find_unique(where={"id": new_order_id})
                _assert_order_open_for_quote(new_order, action="updated")
        if touches_price:
            if current.status == "sent" and "status" not in update_data:
                # The customer has already been emailed this quote at its
                # current price. Revising a price-affecting field now must
                # not leave it silently acceptable at a number they never
                # saw -- revert to draft so /status's `item.status != "sent"`
                # check (see update_quote_status below) blocks any pending
                # accept until staff explicitly re-sends the revised quote.
                update_data["status"] = "draft"
                logger.warning(
                    f"Quote line {item_id}: price-affecting fields edited after being "
                    f"sent to the customer -- reverted to draft, requires re-send. "
                    f"Fields changed: {sorted(_PRICE_AFFECTING_FIELDS & update_data.keys())}"
                )

            # Invalidate any stored pricing engine snapshot since manual price
            # edits break the link between the snapshotted config and the new price.
            update_data["engineSnapshotJson"] = Json(None)
            update_data["engineVersion"] = None

        # Extract connections
        connections: typing.Dict[str, typing.Any] = {}
        if update_data.get("materialId"):
            # By id or by name, like a new line; an unknown one is a 422, not
            # a silent disconnect.
            update_data["materialId"] = await _material_id_for(update_data["materialId"], snapshot_file_name(current))
        for key in ["customerId", "orderId", "projectId", "materialId", "processId", "machineId"]:
            if key in update_data:
                val = update_data.pop(key)
                if val and is_valid_uuid(val):
                    connections[key.replace("Id", "")] = {"connect": {"id": val}}
                else:
                    connections[key.replace("Id", "")] = {"disconnect": True}
                    
        data: typing.Any = {**update_data, **connections}
        
        updated = await db.quotelineitem.update(
            where={"id": item_id},
            data=data,
            include={
                "customer": True,
                "order": True,
                "project": True,
                "material": True,
                "machine": True,
                "process": True,
            },
        )
        if not updated:
            raise HTTPException(status_code=404, detail="Item not found")

        if updated.orderId and updated.status not in _NOT_PRICING_THE_ORDER:
            try:
                await _sync_order_pricing_from_quotes(updated.orderId)
            except Exception as sync_err:
                logger.warning(f"Failed to sync pricing for order {updated.orderId}: {sync_err}")
        return _serialize_line_item(updated)
    except HTTPException:
        raise
    except Exception:
        raise server_error(500, "Failed to update quote")

# ──────────────────────────────────────────────────────────────────────────────
# POST /api/quotes/{item_id}/send
# ──────────────────────────────────────────────────────────────────────────────

@router.post("/{item_id}/send", dependencies=[Depends(require_role(["internal", "admin"]))])
async def send_quote_line_item(
    item_id: str,
    current_user: dict = Depends(get_current_user)
):
    try:
        item = await db.quotelineitem.find_unique(where={"id": item_id})
        if not item:
            raise HTTPException(status_code=404, detail="Item not found")
        if item.status != "draft":
            # Idempotent if already sent
            if item.status == "sent":
                return _serialize_line_item(item)
            raise HTTPException(status_code=400, detail=f"Cannot send quote in status: {item.status}")

        # #539: an order-backed quote line must not send a partial single-item
        # quote when it belongs to a quote group or a multi-part order.
        order_id = getattr(item, "orderId", None)
        group_id = getattr(item, "quoteGroupId", None)
        if order_id:
            if group_id:
                group_result = await send_quote_group(group_id, current_user)
                matched = next(
                    (it for it in group_result.get("items", []) if isinstance(it, dict) and it.get("id") == item_id),
                    None,
                )
                return {**(matched or {}), **group_result}
            linked_order = await db.order.find_unique(where={"id": order_id}, include={"items": True})
            _assert_order_open_for_quote(linked_order, action="sent")
            order_items = getattr(linked_order, "items", None) or []
            other_active_quotes = await db.quotelineitem.find_many(
                where={
                    "orderId": order_id,
                    "id": {"not": item_id},
                    "status": {"in": [QuoteStatus.draft, QuoteStatus.sent, QuoteStatus.viewed]},
                }
            )
            if len(order_items) > 1 or len(other_active_quotes) > 0:
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail=(
                        "This order has other parts or another active quote. "
                        "Send the complete quote from the order page."
                    ),
                )
            
        actor_id = current_user.get("id") or current_user.get("sub") if current_user else None
        send_time = datetime.utcnow()
        update_data = {
            "status": QuoteStatus.sent,
            "statusUpdatedAt": send_time,
            "sentAt": send_time,
        }
        if actor_id:
            update_data["statusActorId"] = actor_id
            update_data["sentById"] = actor_id

        merged_quote_data = {
            "id": item.id,
            "calculatedPrice": getattr(item, "calculatedPrice", None),
            **update_data,
        }
        try:
            validate_quote_invariants(merged_quote_data, QuoteStatus.sent)
        except ValueError as e:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(e))

        updated = await db.quotelineitem.update(
            where={"id": item_id},
            data=typing.cast(typing.Any, update_data),
            include={
                "customer": True,
                "order": {"include": {"customer": True}},
                "project": True,
                "material": True, "machine": True, "process": True
            }
        )
        if not updated:
            raise HTTPException(status_code=404, detail="Item not found")

        # Sync the order's pricing, but leave its status alone: sending a
        # quote isn't the customer approving it (#321 -- this used to flip a
        # 'placed' order to 'confirmed', which staff then read as approved).
        # The order moves to 'quote_approved' when the customer accepts.
        if updated.orderId:
            try:
                await _sync_order_pricing_from_quotes(updated.orderId)
            except Exception as sync_err:
                logger.warning(f"Failed to sync order {updated.orderId} on quote send: {sync_err}")

        # ── Quote-sent email ────────────────────────────────────────────────
        # Was the other of two real "customer never hears from us" gaps
        # (order confirmation is customer.py's place_order). A quote can be
        # raised against a real Customer (order re-quote), a Project lead
        # (needs_help, no Customer row yet), or an Order whose own customerId
        # was never resolved onto this specific QuoteLineItem — the internal
        # quote builder's customerId fallback chain (saveQuoteToBackendImpl)
        # isn't guaranteed to land a real id, and when it doesn't, this
        # endpoint used to have no order-based fallback at all: the status
        # flip to "sent" would succeed silently with zero recipient and zero
        # error surfaced anywhere. Found live 2026-08-19 as "no sender
        # destination" -- try customer, then the linked order's own
        # customer, then the project, in that order.
        recipient_email, recipient_name, recipient_company = _resolve_quote_recipient(
            updated.customer, updated.order, updated.project
        )
        email_sent = False
        if recipient_email:
            try:
                import os
                from app.services.email import send_email_async
                from app.services.email_identity import support_identity
                frontend_url = os.environ.get("FRONTEND_URL", "http://localhost:5173")
                _from_addr, _from_name, _reply_to = await support_identity()
                # What the customer will pay, the figure the quote page shows:
                # unit price x quantity, plus GST and shipping (#563). It
                # used to say the price of one unit.
                # With no order yet, both the delivered and the pickup
                # figure: the customer chooses when they accept (#566).
                price_text = _quote_price_text(await _quote_totals([_totals_view(updated)]))
                await send_email_async(
                    to=recipient_email,
                    subject="Your Fracktal Works quote is ready",
                    body=(
                        f"Hi {recipient_name},\n\n"
                        f"{'Quote for ' + recipient_company + '.' + chr(10) + chr(10) if recipient_company else ''}"
                        f"A new quote is ready for you"
                        f"{' (' + updated.material.name + ')' if updated.material else ''}: {price_text}.\n\n"
                        f"View it here: {quote_link(frontend_url, updated.id, recipient_email, [updated])}\n\n"
                        "— Fracktal Works"
                    ),
                    from_address=_from_addr,
                    from_name=_from_name,
                    reply_to=_reply_to,
                )
                email_sent = True
            except Exception as e:
                logger.error(f"Quote {item_id} sent, but notification email failed: {e}")
        else:
            # No customer/order/project had a usable email -- the status
            # flip still succeeds (a staff member may have a real reason to
            # mark this sent), but this must not look identical to an actual
            # send. Previously nothing logged or returned here at all.
            logger.warning(
                f"Quote {item_id} marked sent, but no recipient email could be resolved "
                f"(no linked customer, order customer, or project customerEmail)."
            )

        result = _serialize_line_item_required(updated)
        result["emailSent"] = email_sent
        result["recipientEmail"] = recipient_email
        return result
    except HTTPException:
        raise
    except Exception:
        raise server_error(500, "Failed to send quote")

# ──────────────────────────────────────────────────────────────────────────────
# POST /api/quotes/groups/{group_id}/send
# ──────────────────────────────────────────────────────────────────────────────

@router.post("/groups/{group_id}/send", dependencies=[Depends(require_role(["internal", "admin"]))])
async def send_quote_group(
    group_id: str,
    current_user: dict = Depends(get_current_user)
):
    try:
        items = await db.quotelineitem.find_many(where={"quoteGroupId": group_id})
        if not items:
            raise HTTPException(status_code=404, detail="Group not found")

        order_ids = sorted({item.orderId for item in items if getattr(item, "orderId", None)})
        if len(order_ids) > 1:
            raise HTTPException(
                status_code=400,
                detail="Quote group spans multiple orders, which is not supported.",
            )

        # Sending re-prices the order and supersedes its earlier sent lines, so
        # only an order still waiting for its quote may get one: not one the
        # customer already approved, paid, or that is in production.
        linked_order = None
        if order_ids:
            linked_order = await db.order.find_unique(where={"id": order_ids[0]})
            _assert_order_open_for_quote(linked_order, action="sent")

        actor_id = current_user.get("id") or current_user.get("sub") if current_user else None
        now = datetime.utcnow()

        stored_snapshot = extract_quote_group_snapshot(items)
        revalidated_snapshot = None
        if stored_snapshot is not None:
            applicable_shipping = (
                calculate_order_delivery_cost(linked_order, items, **await shipping_rates())
                if linked_order is not None
                else max((getattr(i, "shippingPrice", 0.0) or 0.0 for i in items), default=0.0)
            )
            try:
                revalidated_snapshot = compute_quote_group_snapshot(
                    items,
                    custom_line_items=stored_snapshot.get("customLineItems"),
                    discount_percent=float(stored_snapshot.get("discountPercent") or 0.0),
                    discount_reason=stored_snapshot.get("discountReason"),
                    applicable_shipping=applicable_shipping,
                )
            except ValueError as e:
                raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(e))

        pending_updates: typing.List[typing.Tuple[str, typing.Dict[str, typing.Any]]] = []
        for item in items:
            if item.status != "draft" and item.status != "sent":
                raise HTTPException(status_code=400, detail=f"Cannot send quote in status: {item.status}")

            data: typing.Dict[str, typing.Any] = {
                "status": QuoteStatus.sent,
                "statusUpdatedAt": now,
                "statusActorId": actor_id,
            }
            if revalidated_snapshot is not None:
                cfg = dict(getattr(item, "configJson", None) or {})
                cfg["quoteGroupSnapshot"] = revalidated_snapshot
                data["configJson"] = Json(cfg)
            # #297: My Quotes lists only lines with sentAt, so a grouped
            # quote must be stamped exactly like a single /send. Set
            # once: re-sending keeps the first send time.
            if not getattr(item, "sentAt", None):
                data["sentAt"] = now
                data["sentById"] = actor_id

            check_data = {
                "sentAt": data.get("sentAt") or getattr(item, "sentAt", None),
                "sentById": data.get("sentById") or getattr(item, "sentById", None) or actor_id,
                "calculatedPrice": getattr(item, "calculatedPrice", None),
            }
            try:
                validate_quote_invariants(check_data, QuoteStatus.sent)
            except ValueError as e:
                raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(e))
            pending_updates.append((item.id, data))

        group_item_ids = [item.id for item in items]

        async with db.tx() as tx:
            updated_items = []
            for item_id, data in pending_updates:
                upd = await tx.quotelineitem.update(
                    where={"id": item_id},
                    data=typing.cast(typing.Any, data),
                    include={
                        "customer": True,
                        "order": {"include": {"customer": True}},
                        "project": True,
                        "material": True, "machine": True, "process": True
                    }
                )
                updated_items.append(upd)

            # Supersede earlier active quotes on the same order (from prior Quote
            # Builder sends or order-page send-quote) so re-sending/accepting never
            # double-counts stale sent lines alongside this group. Customer
            # self-checkout lines have status="accepted" and sentAt=None.
            for order_id in order_ids:
                await tx.quotelineitem.update_many(
                    where={
                        "orderId": order_id,
                        "id": {"not_in": group_item_ids},
                        "status": {"in": [QuoteStatus.sent, QuoteStatus.viewed]},
                    },
                    data=typing.cast(typing.Any, {
                        "status": QuoteStatus.cancelled,
                        "statusUpdatedAt": now,
                    }),
                )
                group_subtotal = round(
                    sum((u.calculatedPrice or 0.0) * (u.quantity or 1) for u in updated_items),
                    2,
                )
                await tx.activitylog.create(
                    data=typing.cast(typing.Any, {
                        "orderId": order_id,
                        "action": "quote_sent",
                        "userId": actor_id,
                        "details": Json({
                            "quoteGroupId": group_id,
                            "itemCount": len(updated_items),
                            "subtotal": group_subtotal,
                            "sentBy": current_user.get("email") if current_user else None,
                        }),
                    })
                )

        # Sync the linked order's pricing outside db.tx() so the helper sees
        # the committed sent lines, while leaving order.status untouched until
        # customer acceptance (#477, #321).
        for order_id in order_ids:
            try:
                await _sync_order_pricing_from_quotes(order_id)
            except Exception as sync_err:
                logger.warning(f"Failed to sync order {order_id} on quote group send: {sync_err}")

        # Send one email for the entire group
        linked_customer = next(
            (u.customer for u in updated_items if getattr(u, "customer", None) and getattr(u.customer, "email", None)),
            None,
        )
        linked_order = next((u.order for u in updated_items if getattr(u, "order", None)), None) or linked_order
        linked_project = next(
            (u.project for u in updated_items if getattr(u, "project", None) and getattr(u.project, "customerEmail", None)),
            None,
        )
        recipient_email, recipient_name, recipient_company = _resolve_quote_recipient(
            linked_customer, linked_order, linked_project
        )
            
        email_sent = False
        if recipient_email:
            try:
                import os
                from app.services.email import send_email_async
                from app.services.email_identity import support_identity
                frontend_url = os.environ.get("FRONTEND_URL", "http://localhost:5173")
                _from_addr, _from_name, _reply_to = await support_identity()
                
                # We link the group ID in the email so the frontend can load the whole group
                # If they visit /quote/<group_id>, the frontend will fetch it.
                # What the customer will actually pay, the figure the quote
                # page shows (#553, #563, #566): shared _quote_totals calculation.
                price_text = _quote_price_text(await _quote_totals([_totals_view(i) for i in updated_items]))
                await send_email_async(
                    to=recipient_email,
                    subject="Your Fracktal Works quote is ready",
                    body=(
                        f"Hi {recipient_name},\n\n"
                        f"{'Quote for ' + recipient_company + '.' + chr(10) + chr(10) if recipient_company else ''}"
                        f"A new quote is ready for you: {price_text}.\n\n"
                        f"View it here: {quote_link(frontend_url, group_id, recipient_email, updated_items)}\n\n"
                        "— Fracktal Works"
                    ),
                    from_address=_from_addr,
                    from_name=_from_name,
                    reply_to=_reply_to,
                )
                email_sent = True
            except Exception as e:
                logger.error(f"Quote group {group_id} sent, but notification email failed: {e}")

        response: typing.Dict[str, typing.Any] = {
            "items": [_serialize_line_item(item) for item in updated_items],
            "emailSent": email_sent,
        }
        if order_ids:
            response["reviewStage"] = review_stage(linked_order, updated_items) if linked_order else None
        return response
    except HTTPException:
        raise
    except Exception:
        raise server_error(500, "Failed to send quote")

# ──────────────────────────────────────────────────────────────────────────────
# POST /api/quotes/groups/{group_id}/claim
# ──────────────────────────────────────────────────────────────────────────────

class QuoteClaimRequest(BaseModel):
    token: str = Field(..., min_length=1, max_length=4096)


class QuoteClaimResponse(BaseModel):
    quoteId: str
    claimed: bool


_CLAIM_LINK_BAD = (
    "This quote link doesn't work any more. Open the newest quote email from us, "
    "or ask us to send the quote again."
)
_CLAIM_WRONG_ADDRESS = (
    "This quote was sent to a different email address. "
    "Sign in with the address the quote email was sent to."
)
_CLAIM_TOO_MANY = "Too many tries. Wait a minute, then open the link from the quote email again."
_CLAIM_INCLUDE = {"customer": True, "order": {"include": {"customer": True}}, "project": True}


@router.post(
    "/groups/{group_id}/claim",
    response_model=QuoteClaimResponse,
    dependencies=[Depends(require_role(["customer"]))],
)
async def claim_quote_group(
    group_id: str,
    body: QuoteClaimRequest,
    request: Request,
    current_user: dict = Depends(get_current_user),
):
    """Claim a quote from its email's link (Metorite 1567, quote_claims.py).

    The link's code names the quote and the address it was sent to. The
    signed-in account's address must be that address, and so must every line's
    recipient. Then the account owns the quote as if it had been made after
    the account. The code is never logged or stored."""
    # Read the code, then drop it before anything can fail: an error report
    # (sentry-sdk) captures this frame's local variables, and `body` would
    # carry the raw code. Only what it names (the quote, the address) stays.
    claim = quote_claim_tokens.read(body.token)
    del body

    user_id = str(current_user.get("id") or current_user.get("sub") or "")
    if not user_id:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Not authenticated")
    # Per (IP, account), counted across instances like login. Before any
    # answer about the code, so the limit covers every try.
    try:
        await enforce_login_rate_limit(request, f"<quote-claim>:{user_id}")
    except HTTPException as err:
        if err.status_code == status.HTTP_429_TOO_MANY_REQUESTS:
            raise HTTPException(status_code=status.HTTP_429_TOO_MANY_REQUESTS, detail=_CLAIM_TOO_MANY)
        raise

    if claim is None or claim.quote_id != group_id:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=_CLAIM_LINK_BAD)
    if normalize_customer_email(current_user.get("email")) != claim.email:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=_CLAIM_WRONG_ADDRESS)
    # Accounts that differ only by letter case (#683) can't tell which one
    # reads the inbox, so neither claims by email, as for every email match.
    if not await sole_account_for_email(db, current_user):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=_CLAIM_WRONG_ADDRESS)

    try:
        # The lines GET /groups/{id} shows: the group's, or a line from
        # before groups addressed by its own id.
        lines = await db.quotelineitem.find_many(where={"quoteGroupId": group_id}, include=_CLAIM_INCLUDE)
        if not lines:
            single = await db.quotelineitem.find_unique(where={"id": group_id}, include=_CLAIM_INCLUDE)
            lines = [single] if single else []
        if not lines or not any(getattr(line, "sentAt", None) for line in lines):
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Quote not found")
        for line in lines:
            recipient, _name, _company = _resolve_quote_recipient(
                getattr(line, "customer", None), getattr(line, "order", None), getattr(line, "project", None)
            )
            if normalize_customer_email(recipient) != claim.email:
                raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=_CLAIM_WRONG_ADDRESS)

        line_ids = [line.id for line in lines]
        existing = await db.activitylog.find_many(
            where={"action": QUOTE_CLAIMED_ACTION, "userId": user_id, "quoteLineId": {"in": line_ids}}
        )
        already = {row.quoteLineId for row in existing}
        new_lines = [line for line in lines if line.id not in already]
        if new_lines:
            async with db.tx() as tx:
                for line in new_lines:
                    await tx.activitylog.create(data=typing.cast(typing.Any, {
                        "quoteLineId": line.id,
                        "userId": user_id,
                        "action": QUOTE_CLAIMED_ACTION,
                        "details": Json({
                            "quoteGroupId": getattr(line, "quoteGroupId", None),
                            "via": "quote_email_link",
                        }),
                    }))
            logger.info(f"Quote {group_id}: {len(new_lines)} line(s) claimed by user {user_id} from the quote email link.")
        return {"quoteId": group_id, "claimed": True}
    except HTTPException:
        raise
    except Exception:
        raise server_error(500, "Failed to claim quote")

# ──────────────────────────────────────────────────────────────────────────────
# PATCH /api/quotes/groups/{group_id}/status
# ──────────────────────────────────────────────────────────────────────────────

@router.patch("/groups/{group_id}/status", dependencies=[Depends(require_role(["internal", "admin", "customer"]))])
async def update_quote_group_status(
    group_id: str, 
    payload: QuoteLineItemStatusUpdate,
    current_user: dict = Depends(get_current_user)
):
    try:
        items = await db.quotelineitem.find_many(where={"quoteGroupId": group_id})
        if not items:
            # A quote from before groups existed is addressed by its own line
            # id (the migration backfills quoteGroupId = id, this covers any
            # line it didn't).
            single = await db.quotelineitem.find_unique(where={"id": group_id})
            if single and not single.quoteGroupId:
                items = [single]
        if not items:
            raise HTTPException(status_code=404, detail="Quote group not found")
            
        user_role = current_user.get("role") if current_user else None
        if user_role == "customer":
            # Every line, not just the first: accepting creates an order and a
            # payment for all of them.
            for item in items:
                await _assert_quote_owner(item, current_user)
            
        target_status = payload.status
        try:
            target_status_enum = QuoteStatus(target_status)
            for item in items:
                validate_quote_transition(QuoteStatus(item.status), target_status_enum, user_role == "customer")
        except (ValueError, KeyError) as e:
            raise HTTPException(status_code=400, detail=str(e))
            
        actor_id = current_user.get("id") or current_user.get("sub") if current_user else None
        now = datetime.utcnow()

        # Check if all items are already in target status
        if all(item.status == target_status for item in items):
            return {"items": [_serialize_line_item(item, for_customer=(user_role == "customer")) for item in items]}

        rejection = validate_rejection(payload.reasonCode, payload.reason) if target_status == "rejected" else None

        if target_status == "accepted":
            for itm in items:
                try:
                    validate_quote_invariants(
                        {"calculatedPrice": getattr(itm, "calculatedPrice", None)},
                        QuoteStatus.accepted
                    )
                except ValueError as e:
                    raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(e))

            snapshot = extract_quote_group_snapshot(items)
            group_subtotal = (
                snapshot["discountedSubtotal"]
                if snapshot is not None
                else sum((ql.calculatedPrice or 0.0) * (ql.quantity or 1) for ql in items)
            )
            if group_subtotal <= 0 and not (snapshot and (snapshot.get("grossSubtotal") or 0) > 0):
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail="Cannot accept quote with zero or invalid subtotal."
                )

            # Check if any item has an order ID
            order_ids = set(item.orderId for item in items if item.orderId)
            
            if len(order_ids) > 1:
                raise HTTPException(status_code=400, detail="Quote group spans multiple orders, which is not supported.")
                
            if order_ids:
                order_id = order_ids.pop()
                await _order_ready_for_accept(order_id, current_user, user_role)
                # One transaction: the lines are accepted and the order is
                # re-priced and moved to quote_approved together, or not at
                # all. A failed sync used to leave the lines accepted and the
                # order untouched, and a retry returned early (#488).
                async with db.tx() as tx:
                    await _accept_lines(tx, items, actor_id, now)
                    await _sync_order_pricing_from_quotes(
                        order_id, new_status="quote_approved", accepted_lines=items, client=tx,
                    )
                await alert_team(order_id, "accepted", by_staff=user_role in ("internal", "admin"))
            else:
                from app.services.orders import create_order_from_quote_lines
                
                user_id = current_user.get("id") if user_role == "customer" and current_user else None
                allow_override = bool(payload.overrideReason)
                if allow_override and user_role not in ("internal", "admin"):
                    raise HTTPException(status_code=403, detail="Only internal staff can override DFM checks.")

                item_ids = [item.id for item in items]
                # Courier or Pickup, chosen now: the order charges what the
                # quote page showed for that choice (#566).
                delivery_kwargs = _delivery_for_accept(payload.delivery, items, await shipping_rates())

                created = await create_order_from_quote_lines(
                    item_ids,
                    project_id=items[0].projectId,
                    user_id=user_id,
                    allow_dfm_override=allow_override,
                    dfm_override_reason=payload.overrideReason,
                    payment_method="card",
                    initial_status="pending_payment",
                    quote_group_snapshot=snapshot,
                    **delivery_kwargs,
                )
                async with db.tx() as tx:
                    for item in items:
                        await tx.quotelineitem.update(
                            where={"id": item.id},
                            data=typing.cast(typing.Any, {"statusActorId": actor_id, "statusUpdatedAt": now}),
                        )
                await alert_team(created["orderId"], "accepted", by_staff=user_role in ("internal", "admin"))
        else:
            async with db.tx() as tx:
                for item in items:
                    await tx.quotelineitem.update(
                        where={"id": item.id},
                        data=typing.cast(typing.Any, {
                            "status": target_status,
                            "statusActorId": actor_id,
                            "statusUpdatedAt": now
                        }),
                    )

        if rejection:
            code, label, text = rejection
            await record_rejection(items, reason_code=code, label=label, text=text, actor_id=actor_id,
                                   by_customer=(user_role == "customer"), group_id=group_id)

        updated = await db.quotelineitem.find_many(
            where={"quoteGroupId": group_id},
            include={
                "customer": True, "order": True, "project": True,
                "material": True, "machine": True, "process": True
            }
        )
        return {"items": [_serialize_line_item(item, for_customer=(user_role == "customer")) for item in updated]}
    except HTTPException:
        raise
    except Exception:
        raise server_error(500, "Failed to update quote status")

# ──────────────────────────────────────────────────────────────────────────────
# PATCH /api/quotes/{item_id}/status
# ──────────────────────────────────────────────────────────────────────────────

@router.patch("/{item_id}/status", dependencies=[Depends(require_role(["internal", "admin", "customer"]))])
async def update_quote_status(
    item_id: str, 
    payload: QuoteLineItemStatusUpdate,
    current_user: dict = Depends(get_current_user)
):
    try:
        item = await db.quotelineitem.find_unique(where={"id": item_id})
        if not item:
            raise HTTPException(status_code=404, detail="Item not found")
            
        if item.quoteGroupId:
            raise HTTPException(
                status_code=400, 
                detail="This line item belongs to a quote group. Please use the group-level status endpoint to accept or reject the entire quote."
            )
        
        user_role = current_user.get("role") if current_user else None
        if user_role == "customer":
            await _assert_quote_owner(item, current_user)
            
        target_status = QuoteStatus(payload.status)
        try:
            validate_quote_transition(QuoteStatus(item.status), target_status, user_role == "customer")
        except ValueError as e:
            raise HTTPException(status_code=400, detail=str(e))

        if item.status == payload.status:
            return _serialize_line_item(item, for_customer=(user_role == "customer")) # idempotent

        rejection = validate_rejection(payload.reasonCode, payload.reason) if target_status == "rejected" else None
        actor_id = current_user.get("id") or current_user.get("sub") if current_user else None

        # Accepting a quote used to only flip this status string — no
        # Order was ever created or linked, unlike what
        # docs/contracts/orders.md originally described (TEAM-TASKS.md's
        # "disconnected quote lines" finding, resolved 2026-08-11).
        # create_order_from_quote_lines does its own status="accepted" +
        # order-connect update, so it replaces the plain status patch
        # below for the accept path specifically.
        if target_status == "accepted":
            try:
                validate_quote_invariants(
                    {"calculatedPrice": getattr(item, "calculatedPrice", None)},
                    QuoteStatus.accepted
                )
            except ValueError as e:
                raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(e))

            if item.orderId:
                await _order_ready_for_accept(item.orderId, current_user, user_role)
                # Accept the line and re-price/confirm the order together (#488).
                async with db.tx() as tx:
                    await _accept_lines(tx, [item], actor_id, datetime.utcnow())
                    await _sync_order_pricing_from_quotes(item.orderId, new_status="quote_approved", client=tx)
                await alert_team(item.orderId, "accepted", by_staff=user_role in ("internal", "admin"))
            else:
                from app.services.orders import create_order_from_quote_lines

                # No relation between Customer and User to hop through — when
                # the customer themself is accepting, their own JWT id is
                # already the right user_id. When staff accepts on a
                # customer's behalf there's no reliable JWT-derived customer
                # identity to use, so this stays None (matches the previous
                # de facto behavior, since Customer.userId was never
                # populated in practice either).
                user_id = current_user.get("id") if user_role == "customer" and current_user else None

                allow_override = bool(payload.overrideReason)
                if allow_override and user_role not in ("internal", "admin"):
                    raise HTTPException(status_code=403, detail="Only internal staff can override DFM checks.")

                # Accepting a quote has no separate "how will you pay" step the
                # way cart checkout does -- route it straight through Razorpay
                # (the only real payment path this app has) rather than the
                # "model_confirmed" default, so the order lands in pending_payment
                # and the customer-facing quote page can offer a real Pay
                # button instead of a dead "our team will contact you" message.
                # Delivery is chosen now, as on the group endpoint (#566).
                delivery_kwargs = _delivery_for_accept(payload.delivery, [item], await shipping_rates())
                created = await create_order_from_quote_lines(
                    [item_id],
                    project_id=item.projectId,
                    user_id=user_id,
                    allow_dfm_override=allow_override,
                    dfm_override_reason=payload.overrideReason,
                    payment_method="card",
                    initial_status="pending_payment",
                    **delivery_kwargs,
                )
                await db.quotelineitem.update(
                    where={"id": item_id},
                    data=typing.cast(typing.Any, {"statusActorId": actor_id, "statusUpdatedAt": datetime.utcnow()}),
                )
                await alert_team(created["orderId"], "accepted", by_staff=user_role in ("internal", "admin"))
        else:
            update_data = {
                "status": target_status,
                "statusActorId": actor_id,
                "statusUpdatedAt": datetime.utcnow()
            }
            await db.quotelineitem.update(
                where={"id": item_id},
                data=typing.cast(typing.Any, update_data),
            )
            if rejection:
                code, label, text = rejection
                await record_rejection([item], reason_code=code, label=label, text=text, actor_id=actor_id,
                                       by_customer=(user_role == "customer"))

        updated = await db.quotelineitem.find_unique(
            where={"id": item_id},
            include={
                "customer": True, "order": True, "project": True,
                "material": True, "machine": True, "process": True
            }
        )
        return _serialize_line_item(updated, for_customer=(user_role == "customer"))
    except HTTPException:
        raise
    except Exception:
        raise server_error(500, "Failed to update quote status")

# Fields never meant to leave the internal portal -- cost-breakdown
# components (reveal margin once compared against calculatedPrice, the
# price the customer is actually shown), staff notes, the actor who last
# touched the item, and the raw internal snapshots/DFM payload. Found
# 2026-08-17: get_quote_line_item's customer branch (added 2026-08-14 to
# let a customer open their own quote-sent email link) only gated *access
# to the row*, not *which fields came back* -- _serialize_line_item did
# `dict(item)`, a verbatim dump of every column, for every caller.
_CUSTOMER_HIDDEN_FIELDS = (
    "materialCost", "materialCostPaise",
    "machineTimeCost", "machineTimeCostPaise",
    "supportCost", "supportCostPaise",
    "laborCost", "laborCostPaise",
    "internalNotes",
    "statusActorId",
    "configJson", "slicerJson", "engineSnapshotJson", "dfmAnalysisJson",
    "geometryHash",
)


def _serialize_line_item_required(item, for_customer: bool = False) -> typing.Dict[str, typing.Any]:
    if item is None:
        raise ValueError("item is required")
    result = _serialize_line_item(item, for_customer=for_customer)
    if result is None:
        raise ValueError("item is required")
    return result

def _normalize_email(value: Optional[str]) -> Optional[str]:
    if not isinstance(value, str):
        return None
    trimmed = value.strip()
    return trimmed or None


def _resolve_quote_recipient(
    customer: Any = None,
    order: Any = None,
    project: Any = None,
) -> tuple[Optional[str], str, Optional[str]]:
    """Resolve (email, name, company) from customer -> linked order contact -> project."""
    customer_email = _normalize_email(getattr(customer, "email", None)) if customer else None
    if customer_email:
        return (
            customer_email,
            getattr(customer, "name", None) or "there",
            getattr(customer, "company", None),
        )
    if order:
        order_contact = resolve_order_customer_identity(order)
        order_email = _normalize_email(order_contact.get("email"))
        if order_email:
            return (
                order_email,
                order_contact.get("name") or "there",
                order_contact.get("company"),
            )
    project_email = _normalize_email(getattr(project, "customerEmail", None)) if project else None
    if project_email:
        return (
            project_email,
            getattr(project, "customerName", None) or "there",
            None,
        )
    return (None, "there", None)


def _serialize_line_item(item, for_customer: bool = False) -> typing.Optional[typing.Dict[str, typing.Any]]:
    if not item:
        return None
    d = dict(item)

    # Format ISO strings
    if getattr(item, "createdAt", None):
        d["createdAt"] = item.createdAt.isoformat()
    if getattr(item, "statusUpdatedAt", None):
        d["statusUpdatedAt"] = item.statusUpdatedAt.isoformat()
    if getattr(item, "sentAt", None):
        d["sentAt"] = item.sentAt.isoformat()
        
    if getattr(item, "customer", None):
        d["customer"] = {
            "id": item.customer.id,
            "name": item.customer.name,
            "email": _normalize_email(item.customer.email),
            # Was missing, so every quote view showed no company (#375).
            "company": getattr(item.customer, "company", None),
            # Their saved address fills the delivery form when they accept a
            # quote with no order (#566). Only the quote's owner and staff
            # can read a quote (_assert_quote_owner).
            "address": getattr(item.customer, "address", None),
            "city": getattr(item.customer, "city", None),
            "state": getattr(item.customer, "state", None),
            "pincode": getattr(item.customer, "pincode", None),
        }
    if getattr(item, "order", None):
        order_dict = {
            "id": item.order.id,
            "orderNumber": item.order.orderNumber,
            "status": item.order.status,
            # What the customer pays for the whole order: every part, GST
            # and its delivery cost (#564, #567). Their own order, so customers
            # may see it too.
            "subtotal": getattr(item.order, "subtotal", None),
            "taxAmount": getattr(item.order, "taxAmount", None),
            "deliveryCost": getattr(item.order, "deliveryCost", None),
            "totalAmount": getattr(item.order, "totalAmount", None),
        }
        order_contact_email = _normalize_email(resolve_order_customer_identity(item.order).get("email"))
        if order_contact_email:
            order_dict["contactEmail"] = order_contact_email
        d["order"] = order_dict
    if getattr(item, "project", None):
        project_dict = {
            "id": item.project.id,
            "name": item.project.name,
            "status": item.project.status,
        }
        project_email = _normalize_email(getattr(item.project, "customerEmail", None))
        if project_email:
            project_dict["customerEmail"] = project_email
        d["project"] = project_dict
    if getattr(item, "material", None):
        d["material"] = {
            "id": item.material.id,
            "name": item.material.name,
        }
    if getattr(item, "process", None):
        d["process"] = {
            "id": item.process.id,
            "name": item.process.name,
        }
    if getattr(item, "machine", None):
        d["machine"] = {
            "id": item.machine.id,
            "name": item.machine.name,
        }

    # configJson is staff-only; these parts of it are safe for the customer too.
    config = getattr(item, "configJson", None)
    d["pricedByHand"] = isinstance(config, dict) and config.get("priceSource") == "manual"
    d["excludedParts"] = [
        {"fileName": p.get("fileName"), "reason": p.get("reason")} for p in excluded_parts(config)
    ]
    if isinstance(config, dict) and isinstance(config.get("quoteGroupSnapshot"), dict):
        snap = config["quoteGroupSnapshot"]
        d["quoteGroupSnapshot"] = customer_safe_snapshot(snap) if for_customer else snap

    if for_customer:
        for field in _CUSTOMER_HIDDEN_FIELDS:
            d.pop(field, None)
        # Which machine actually produces the part is shop-floor/operational
        # detail, not something a customer needs or should see -- same
        # principle pricing.py's PriceResponse.resolvedMachine already
        # applies to the live quote-calculation response.
        d.pop("machine", None)

    return d
