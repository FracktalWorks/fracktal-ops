"""
orders.py — shared "create a real Order from N QuoteLineItems" logic.

Extracted from customer.py's confirm_order (the customer-facing entry
point) so the exact same, single, correct creation logic can also be
triggered from quotes.py's internal quote-accept transition. Closes
TEAM-TASKS.md's "disconnected quote lines" finding: accepting an internal
quote via PATCH /quotes/{id}/status used to only flip its status string —
no Order was ever created or linked, unlike what docs/contracts/orders.md
originally described.
"""

import time
import typing
import uuid
from datetime import datetime, timezone

from fastapi import HTTPException, status

from app.api.core.db import db
from app.services.money import to_paise


async def create_order_from_quote_lines(
    quote_ids: typing.List[str],
    *,
    project_id: typing.Optional[str] = None,
    user_id: typing.Optional[str] = None,
    project_name: typing.Optional[str] = None,
    allow_dfm_override: bool = False,
    dfm_override_reason: typing.Optional[str] = None,
) -> dict:
    """
    Validates each QuoteLineItem (not expired, not already consumed by an
    existing OrderItem, passes the DFM gate unless explicitly overridden
    with a reason), then creates one real Order + its OrderItems, marks
    each QuoteLineItem "accepted", and connects it directly to the new
    order via QuoteLineItem.orderId — a dedicated FK the schema already
    had for this that confirm_order itself never populated (found
    2026-08-11: a quote's own `order` relation stayed null even after a
    real order existed for it via the separate OrderItem.quoteLineId
    link). Raises HTTPException on any validation failure; the calling
    endpoint decides how (or whether) to translate that further.
    """
    if not quote_ids:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "No quote line items provided.")

    from app.services.config import get_config

    subtotal = 0.0
    validated: typing.List[typing.Tuple[typing.Any, int, float]] = []
    for quote_id in quote_ids:
        quote = await db.quotelineitem.find_unique(
            where={"id": quote_id}, include={"material": True, "process": True}
        )
        if not quote:
            raise HTTPException(status.HTTP_404_NOT_FOUND, f"Quote '{quote_id}' not found.")
        if quote.expiresAt and quote.expiresAt < datetime.now(timezone.utc):
            raise HTTPException(status.HTTP_400_BAD_REQUEST, f"Quote '{quote_id}' has expired.")
        already_consumed = await db.orderitem.find_first(where={"quoteLineId": quote_id})
        if already_consumed:
            raise HTTPException(status.HTTP_400_BAD_REQUEST, f"Quote '{quote_id}' has already been consumed.")

        if quote.dfmScore is not None:
            config = await get_config()
            dfm_threshold = float(config.get("settings", {}).get("DFM_MIN_SCORE", 30.0))
            if quote.dfmScore < dfm_threshold:
                if allow_dfm_override:
                    if not dfm_override_reason:
                        raise HTTPException(status.HTTP_400_BAD_REQUEST, "An override reason is required to bypass DFM.")
                    new_note = f"DFM Bypass: {dfm_override_reason}"
                    current_notes = quote.internalNotes or ""
                    new_notes = f"{current_notes}\n{new_note}" if current_notes else new_note
                    await db.quotelineitem.update(where={"id": quote.id}, data={"internalNotes": new_notes})
                else:
                    raise HTTPException(
                        status.HTTP_400_BAD_REQUEST,
                        f"Quote '{quote_id}' failed DFM (score {quote.dfmScore} < {dfm_threshold}).",
                    )

        quantity = quote.quantity or 1
        line_total = quote.calculatedPrice * quantity
        subtotal += line_total
        validated.append((quote, quantity, line_total))

    tax_amount = round(subtotal * 0.18, 2)
    total_amount = round(subtotal + tax_amount, 2)

    # A single Project (all its files/parts, confirmed together in the UI
    # as one customer session) was silently fragmenting into multiple
    # unrelated Order rows in the internal Orders table -- confirmed live
    # 2026-08-12 against real data: the same projectId showed up on two
    # separate orders ("test case"/"test case 2"), because this function
    # unconditionally created a brand-new Order every single call. If the
    # customer added more parts to the same project and confirmed again
    # before checking out, that second confirm produced an entirely
    # separate order internal had no way to associate with the first.
    # Fix: reuse the existing still-open ('confirmed', not yet checked
    # out via /checkout -> 'placed') order for this project instead of
    # creating a new one. Once an order is 'placed' it's a locked,
    # in-progress transaction -- a further confirm against the same
    # project is a genuinely new order, not an edit to a finished one.
    existing_order = None
    if project_id:
        existing_order = await db.order.find_first(
            where={"projectId": project_id, "status": "confirmed"}
        )

    if existing_order:
        new_subtotal = existing_order.subtotal + subtotal
        new_tax = round(new_subtotal * 0.18, 2)
        new_total = round(new_subtotal + new_tax, 2)
        order = await db.order.update(
            where={"id": existing_order.id},
            data=typing.cast(typing.Any, {
                "subtotal": new_subtotal,
                "subtotalPaise": to_paise(new_subtotal),
                "taxAmount": new_tax,
                "taxAmountPaise": to_paise(new_tax),
                "totalAmount": new_total,
                "totalAmountPaise": to_paise(new_total),
            }),
        )
        subtotal, tax_amount, total_amount = new_subtotal, new_tax, new_total
    else:
        order_number = f"FW-{int(time.time() * 1000):X}"
        order_data: typing.Any = {
            "orderNumber": order_number,
            "status": "confirmed",
            "deliveryMethod": "pickup",
            "deliveryCost": 0.0,
            "deliveryCostPaise": 0,
            "estimatedDays": 3,
            "paymentMethod": "bank_transfer",
            "subtotal": subtotal,
            "subtotalPaise": to_paise(subtotal),
            "taxAmount": tax_amount,
            "taxAmountPaise": to_paise(tax_amount),
            "totalAmount": total_amount,
            "totalAmountPaise": to_paise(total_amount),
            "projectName": project_name,
        }
        if project_id:
            proj = await db.project.find_unique(where={"id": project_id})
            if proj:
                order_data["projectId"] = project_id
        if user_id:
            user_exists = await db.user.find_unique(where={"id": user_id})
            if user_exists:
                order_data["userId"] = user_id
                # No relation between Customer and User -- match by email
                # instead (both User.email and Customer.email are unique
                # and always populated, unlike the old Customer.userId FK).
                customer = await db.customer.find_first(where={"email": user_exists.email})
                if customer:
                    order_data["customerId"] = customer.id

        order = await db.order.create(data=order_data)
    if not order:
        raise HTTPException(status.HTTP_500_INTERNAL_SERVER_ERROR, "Failed to create order")

    order_items_data = []
    for quote, qty, line_total in validated:
        config = quote.configJson if isinstance(quote.configJson, dict) else {}

        # Same UUID-safety guard as confirm_order originally had:
        # InlinePartCard.tsx sends the raw UI keyword ("1"/"2"/"3") as
        # precisionId, never a UUID, so find_unique against a @db.Uuid
        # column would raise a raw Prisma parsing error here. Cosmetic
        # display label only, not part of the locked-in price.
        precision_label = None
        raw_precision_id = config.get("precisionId")
        if raw_precision_id:
            try:
                uuid.UUID(str(raw_precision_id))
            except ValueError:
                raw_precision_id = None
        if raw_precision_id:
            prec = await db.precisionoption.find_unique(where={"id": raw_precision_id})
            if prec:
                precision_label = prec.label

        infill_label = f"{config.get('infillPercent')}%" if config.get("infillPercent") is not None else None

        # Resolve the real original filename via UploadedFile instead of
        # storing the raw geometry hash as the item's fileName -- this is
        # the shared creation path (confirm-order, internal quote-accept,
        # AND customer.py's own checkout endpoint had the identical bug,
        # fixed the same day). Falls back to the hash only if no
        # UploadedFile match exists. Found live 2026-08-19.
        resolved_file_name = quote.geometryHash
        if quote.geometryHash:
            uploaded = await db.uploadedfile.find_first(where={"geometryHash": quote.geometryHash})
            if uploaded and uploaded.originalName:
                resolved_file_name = uploaded.originalName

        order_items_data.append(
            {
                "quantity": qty,
                "unitPrice": quote.calculatedPrice,
                "unitPricePaise": quote.calculatedPricePaise or to_paise(quote.calculatedPrice),
                "totalPrice": line_total,
                "totalPricePaise": to_paise(line_total),
                "fileName": resolved_file_name,
                "materialName": quote.material.name if quote.material else None,
                "color": quote.color,
                "processName": quote.process.name if quote.process else "FDM",
                "folderPath": quote.folderPath,
                "infillLabel": infill_label,
                "precisionLabel": precision_label,
                "quoteLineId": quote.id,
            }
        )

    # OrderItem.quoteLineId is @unique (added 2026-08-18, closing a real
    # race: two concurrent accept calls on the same QuoteLineItem used to
    # both pass the already_consumed check above -- a read-then-branch
    # with no lock -- and each create a separate real Order billing the
    # same part). The DB constraint is the actual backstop; this just
    # turns the loser's failure into a clean 409 instead of a raw 500.
    # Known residual gap, not fixed here: if the losing request's Order
    # was newly created (not reused via existing_order above), that Order
    # row is left behind with zero items -- a harmless orphan, not a
    # double-billing, but a real follow-up would wrap the whole function
    # in a transaction rather than relying on this narrower catch.
    try:
        order_updated = await db.order.update(
            where={"id": order.id},
            data={"items": {"create": typing.cast(typing.Any, order_items_data)}},
            include={"items": True, "user": True},
        )
    except Exception as e:
        if "Unique constraint" in str(e) and "quoteLineId" in str(e):
            raise HTTPException(
                status.HTTP_409_CONFLICT,
                "One or more of these quotes were already accepted by a concurrent request.",
            )
        raise
    if not order_updated:
        raise HTTPException(status.HTTP_500_INTERNAL_SERVER_ERROR, "Failed to retrieve order after update")

    for quote, _, _ in validated:
        await db.quotelineitem.update(
            where={"id": quote.id},
            data=typing.cast(typing.Any, {"status": "accepted", "order": {"connect": {"id": order.id}}}),
        )

    return {
        "order": order_updated,
        "orderId": order_updated.id,
        "orderNumber": order_updated.orderNumber,
        "subtotal": subtotal,
        "taxAmount": tax_amount,
        "totalAmount": total_amount,
    }
