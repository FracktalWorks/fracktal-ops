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

import logging
from enum import Enum
import time
import typing
import uuid
from datetime import datetime, timedelta, timezone

from fastapi import HTTPException, status
from starlette.concurrency import run_in_threadpool

from prisma.types import OrderWhereInput

from app.api.core.db import db
from app.services.money import to_paise, DEFAULT_GST_RATE
from app.services.estimator_client import provisional_review_reason, review_threshold
from app.services.storage_service import storage_service, key_from_file_url
from app.services.file_names import resolve_file_names

logger = logging.getLogger("uvicorn")


async def _promote_quote_files(validated: typing.Sequence[typing.Tuple[typing.Any, int, float]]) -> None:
    """
    Best-effort: copy each purchased item's stored file from quote/<x> to
    order/<x> (StorageService.promote_to_order) so it outlives the 30-day
    quote-file expiry. REQUIRED for GCS retention -- the bucket lifecycle
    rule deletes quote/ objects, so a purchased file that is not promoted
    would be lost -- but it must NEVER block or fail the order: the order is
    already committed here, so every failure is logged (ERROR -> Sentry, with
    the quote id and key needed to promote by hand) and swallowed.

    File key resolution: QuoteLineItem.folderPath FIRST -- pricing.py sets it
    to exactly the fileUrl of the UploadedFile that was priced, so it names
    the object that was bought. geometryHash is only a fallback for a quote
    with no folderPath: after the storage cutover several UploadedFile rows
    (a legacy <uuid>.stl one and a quote/<sha>.stl one) share one hash, and
    find_first(geometryHash) can return the legacy row, which would make the
    promotion a silent no-op and let the lifecycle delete the file bought.
    No-op on the local provider; a legacy flat key on GCS is logged as a
    WARNING by StorageService.promote_to_order.
    """
    for quote, _, _ in validated:
        key = ""
        try:
            file_url = quote.folderPath if isinstance(quote.folderPath, str) and quote.folderPath else None
            if not file_url and getattr(quote, "uploadedFileId", None):
                # Direct FK lookup — deterministic, never crosses customer boundaries.
                # Replaces the old find_first(geometryHash) that was non-deterministic
                # when two customers uploaded geometry-identical STLs (audit 2026-09-18).
                uploaded = await db.uploadedfile.find_unique(where={"id": quote.uploadedFileId})
                if uploaded and uploaded.fileUrl:
                    file_url = uploaded.fileUrl
            key = key_from_file_url(file_url) if isinstance(file_url, str) and file_url else ""
            if not key:
                logger.warning(f"No stored file to promote for quote {quote.id} (no UploadedFile/folderPath).")
                continue
            await run_in_threadpool(storage_service.promote_to_order, key)
            
            # Optional cleanup: remove the quote/ file if no other un-ordered quotes depend on it.
            # This is safe to do because file reads fall back from quote/ to order/ if the quote/ file is missing.
            if key.startswith("quote/"):
                active_quotes_using_file = await db.quotelineitem.find_first(
                    where={
                        "uploadedFileId": quote.uploadedFileId,
                        "orderId": None
                    }
                )
                if not active_quotes_using_file:
                    await run_in_threadpool(storage_service.delete, key)
        except Exception as e:
            logger.error(
                f"Failed to promote file '{key}' for quote {quote.id} to order storage "
                f"(order NOT affected; promote manually before the quote-file lifecycle expiry): {e}",
                exc_info=True,
            )


class DfmState(str, Enum):
    NOT_ATTEMPTED = "not_attempted"
    PASSED = "passed"
    FAILED_OR_TIMED_OUT = "failed_or_timed_out"
    BELOW_THRESHOLD = "below_threshold"


def get_dfm_state(quote: typing.Any, dfm_threshold: float = 30.0) -> DfmState:
    """
    Classify a QuoteLineItem into one of four distinct DFM states:
    1. NOT_ATTEMPTED: DFM was never run (e.g., manual staff quotes created via POST /api/quotes/).
       Both dfmScore and dfmVerdict are None.
    2. FAILED_OR_TIMED_OUT: DFM analysis was attempted, but failed or timed out.
       dfmScore is None, but dfmVerdict is set (e.g., "consult", "block") or dfmAnalysisJson indicates an error/attempt.
    3. BELOW_THRESHOLD: DFM was attempted and produced a score, but score < dfm_threshold (or dfmVerdict is "block" or "consult").
    4. PASSED: DFM was attempted and produced a score >= dfm_threshold (and dfmVerdict not in ("block", "consult")).
    """
    score = getattr(quote, "dfmScore", None)
    verdict = getattr(quote, "dfmVerdict", None)
    # Check if dfmScore is a concrete number
    if isinstance(score, (int, float)):
        if score < dfm_threshold:
            return DfmState.BELOW_THRESHOLD
        if isinstance(verdict, str) and verdict.lower() in ("block", "consult"):
            return DfmState.BELOW_THRESHOLD
        return DfmState.PASSED

    # dfmScore is None (or non-numeric):
    analysis = getattr(quote, "dfmAnalysisJson", None)

    # Check if DFM was attempted and failed/timed out
    has_failed_verdict = isinstance(verdict, str) and verdict.lower() in ("consult", "block", "failed", "fail")
    has_failed_analysis = isinstance(analysis, dict) and (analysis.get("status") == "failed" or "error" in analysis)

    if has_failed_verdict or has_failed_analysis:
        return DfmState.FAILED_OR_TIMED_OUT

    if isinstance(verdict, str) and verdict.lower() in ("pass", "warn", "surcharge"):
        return DfmState.PASSED

    return DfmState.NOT_ATTEMPTED


# [DATA GOVERNANCE RISK]: Order ownership relies on email matching (no User FK) —
# see schema.prisma's Customer model comment for the full explanation and
# the residual risk this creates if email-change support is ever added.
async def create_order_from_quote_lines(
    quote_ids: typing.List[str],
    *,
    project_id: typing.Optional[str] = None,
    user_id: typing.Optional[str] = None,
    project_name: typing.Optional[str] = None,
    allow_dfm_override: bool = False,
    dfm_override_reason: typing.Optional[str] = None,
    customer_id: typing.Optional[str] = None,
    delivery_method: str = "pickup",
    delivery_cost: float = 0.0,
    estimated_days: int = 3,
    payment_method: str = "bank_transfer",
    initial_status: str = "model_confirmed",
    tracking_number: typing.Optional[str] = None,
    reuse_confirmed_order_for_project: bool = True,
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

    customer_id / delivery_method / delivery_cost / estimated_days /
    payment_method / initial_status / tracking_number /
    reuse_confirmed_order_for_project — added so customer.py's checkout
    ("legacy", no confirm-order step first) flow can delegate here too,
    instead of keeping its own inline copy of this exact validate-then-
    create logic (found duplicated 2026-08-20 — and with it, its own copy
    of the already-consumed race the OrderItem.quoteLineId unique
    constraint below protects against, meaning that flow never actually
    got the 5246a515 fix). All default to confirm_order/quotes.py's
    existing behavior (pickup/free delivery, bank_transfer, status
    "confirmed", always reuse an open project order), so neither of those
    two existing callers changes behavior. reuse_confirmed_order_for_project
    is set False by checkout specifically: that flow already knows the
    customer's real delivery/payment choice at creation time, so merging
    into a stale "confirmed" order from an earlier confirm-order step
    (which only carries pickup/bank_transfer defaults) would silently
    drop the customer's actual selections — checkout always wants its own
    fresh order instead.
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

        # Carried through both gates below so a provisional-estimate note
        # appends to a DFM bypass note instead of overwriting it.
        quote_notes = quote.internalNotes or ""
        config = await get_config()
        dfm_threshold = float(config.get("settings", {}).get("DFM_MIN_SCORE", 30.0))
        dfm_state = get_dfm_state(quote, dfm_threshold)

        if dfm_state == DfmState.FAILED_OR_TIMED_OUT:
            if allow_dfm_override:
                if not dfm_override_reason:
                    raise HTTPException(
                        status.HTTP_400_BAD_REQUEST,
                        "An override reason is required to bypass DFM.",
                    )
                new_note = f"DFM Bypass (Service Unavailable): {dfm_override_reason}"
                current_notes = quote.internalNotes or ""
                new_notes = f"{current_notes}\n{new_note}" if current_notes else new_note
                await db.quotelineitem.update(where={"id": quote.id}, data={"internalNotes": new_notes})
                quote_notes = new_notes
            else:
                raise HTTPException(
                    status.HTTP_400_BAD_REQUEST,
                    f"Quote '{quote_id}' has no valid DFM score (analysis failed or timed out) and requires manual review.",
                )
        elif dfm_state == DfmState.BELOW_THRESHOLD:
            if allow_dfm_override:
                if not dfm_override_reason:
                    raise HTTPException(
                        status.HTTP_400_BAD_REQUEST,
                        "An override reason is required to bypass DFM.",
                    )
                new_note = f"DFM Bypass: {dfm_override_reason}"
                current_notes = quote.internalNotes or ""
                new_notes = f"{current_notes}\n{new_note}" if current_notes else new_note
                await db.quotelineitem.update(where={"id": quote.id}, data={"internalNotes": new_notes})
                quote_notes = new_notes
            else:
                verdict_str = getattr(quote, "dfmVerdict", None)
                if isinstance(verdict_str, str) and verdict_str.lower() in ("block", "consult") and quote.dfmScore is not None and quote.dfmScore >= dfm_threshold:
                    raise HTTPException(
                        status.HTTP_400_BAD_REQUEST,
                        f"Quote '{quote_id}' requires manual review (DFM verdict '{verdict_str}').",
                    )
                raise HTTPException(
                    status.HTTP_400_BAD_REQUEST,
                    f"Quote '{quote_id}' failed DFM (score {quote.dfmScore} < {dfm_threshold}).",
                )
        elif dfm_state in (DfmState.NOT_ATTEMPTED, DfmState.PASSED):
            pass

        # Contract §4 item 3 (docs/contracts/estimate.md): a provisional
        # quote — priced from a Tier 1 fallback because the slicer was
        # unavailable — is shown to the customer, but converting it to an
        # order is routed to a human when its value exceeds the
        # fallback_manual_review_threshold EngineSetting, when it can never
        # be re-sliced automatically (a non-retryable fallback), or when the
        # reconcile job found the real slice outside the estimate's band.
        # Same gate shape as the DFM check above: a 400 unless staff supply
        # an explicit override reason (customer.py/quotes.py already 403 a
        # non-staff override attempt), recorded in internalNotes.
        review_reason = provisional_review_reason(quote.engineSnapshotJson, review_threshold(config))
        if review_reason:
            if allow_dfm_override:
                if not dfm_override_reason:
                    raise HTTPException(
                        status.HTTP_400_BAD_REQUEST,
                        "An override reason is required to confirm a provisional estimate.",
                    )
                note = f"Provisional estimate confirmed by staff: {dfm_override_reason}"
                quote_notes = f"{quote_notes}\n{note}" if quote_notes else note
                await db.quotelineitem.update(where={"id": quote.id}, data={"internalNotes": quote_notes})
            else:
                raise HTTPException(
                    status.HTTP_400_BAD_REQUEST,
                    f"Quote '{quote_id}' needs manual review before it can be ordered: {review_reason}. "
                    "Our team will confirm the price.",
                )

        quantity = quote.quantity or 1
        # Derive the exact value from the pricing-engine output that produced the quote,
        # to prevent rounding drift from multiplying an already-rounded unit price.
        # This snapshot is only used if valid; if the quote was manually edited by staff,
        # engineSnapshotJson is cleared and we fallback to calculatedPrice.
        if quote.engineSnapshotJson and isinstance(quote.engineSnapshotJson, dict):
            if "total_price" in quote.engineSnapshotJson:
                line_total = float(quote.engineSnapshotJson["total_price"])
            elif "result" in quote.engineSnapshotJson and isinstance(quote.engineSnapshotJson["result"], dict) and "total_price" in quote.engineSnapshotJson["result"]:
                line_total = float(quote.engineSnapshotJson["result"]["total_price"])
            else:
                line_total = quote.calculatedPrice * quantity
        else:
            line_total = quote.calculatedPrice * quantity
            
        subtotal += line_total
        validated.append((quote, quantity, line_total))

    tax_amount = round(subtotal * DEFAULT_GST_RATE, 2)
    total_amount = round(subtotal + tax_amount + delivery_cost, 2)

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
    # reuse_confirmed_order_for_project=False (checkout) skips this
    # entirely and always creates its own order -- see the docstring note
    # on that parameter for why.
    # Matched against initial_status, not a hardcoded "confirmed" --
    # quotes.py's accept path now creates pending_payment orders (so an
    # accepted quote gets a real Pay button instead of a dead "confirmed"
    # status with no payment path), and a multi-part project accepted
    # line-by-line must still merge into that SAME pending_payment order
    # rather than fragmenting into one separate order per part, each
    # needing its own separate payment.
    existing_order = None
    if project_id and reuse_confirmed_order_for_project:
        existing_order = await db.order.find_first(
            where=typing.cast(OrderWhereInput, {"projectId": project_id, "status": initial_status})
        )

    if existing_order:
        # Two concurrent confirms against the same open project order used
        # to race here: both read existing_order.subtotal before either
        # write landed, so `existing_order.subtotal + subtotal` in each
        # request computed from the SAME stale base -- the second write
        # clobbered the first (lost update), silently dropping one
        # customer's added part from the order total with no error to
        # anyone. Fixed by moving the read+write into one DB transaction
        # and using Prisma's atomic `increment` for the addition itself
        # (a single `UPDATE ... SET subtotal = subtotal + $1` at the SQL
        # level, not an app-side read-modify-write) -- the increment holds
        # the row lock until commit, so a second concurrent call's own
        # increment genuinely waits and adds on top instead of overwriting.
        # tax/total are then derived from the POST-increment subtotal read
        # back inside the same transaction, so they can't be computed from
        # a stale value either. Same `db.tx(max_wait=...)` pattern already
        # used for projects.py's item-replace race.
        async with db.tx(max_wait=timedelta(seconds=10)) as transaction:
            bumped = await transaction.order.update(
                where={"id": existing_order.id},
                data=typing.cast(typing.Any, {"subtotal": {"increment": subtotal}}),
            )
            if bumped is None:
                raise ValueError(
                    f"Order {existing_order.id} was not found during subtotal increment — "
                    "it may have been deleted concurrently."
                )
            new_subtotal = bumped.subtotal
            new_tax = round(new_subtotal * DEFAULT_GST_RATE, 2)
            new_total = round(new_subtotal + new_tax + (existing_order.deliveryCost or 0), 2)
            order = await transaction.order.update(
                where={"id": existing_order.id},
                data=typing.cast(typing.Any, {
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
            "status": initial_status,
            "deliveryMethod": delivery_method,
            "deliveryCost": delivery_cost,
            "deliveryCostPaise": to_paise(delivery_cost),
            "estimatedDays": estimated_days,
            "paymentMethod": payment_method,
            "subtotal": subtotal,
            "subtotalPaise": to_paise(subtotal),
            "taxAmount": tax_amount,
            "taxAmountPaise": to_paise(tax_amount),
            "totalAmount": total_amount,
            "totalAmountPaise": to_paise(total_amount),
            "projectName": project_name,
            "trackingNumber": tracking_number,
        }
        if project_id:
            proj = await db.project.find_unique(where={"id": project_id})
            if proj:
                order_data["projectId"] = project_id
        if customer_id:
            order_data["customerId"] = customer_id
        if user_id:
            user_exists = await db.user.find_unique(where={"id": user_id})
            if user_exists:
                order_data["userId"] = user_id
                # No relation between Customer and User -- match by email
                # instead (both User.email and Customer.email are unique
                # and always populated, unlike the old Customer.userId FK).
                # Skipped if the caller already supplied an explicit
                # customer_id (checkout always knows its own upserted
                # Customer row directly and that must win).
                if not customer_id:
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
        # NOT find_first(geometryHash): with content-addressed dedupe the rows
        # for one hash belong to different customers, and this name is
        # persisted on the OrderItem -- see services/file_names.py.
        resolved_file_name = quote.geometryHash
        safe_name = (await resolve_file_names(db, [quote])).get(quote.id)
        if safe_name:
            resolved_file_name = safe_name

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
                # Thread the direct FK forward so OrderItem can also resolve its
                # source file without a hash lookup (pre-launch audit 2026-09-18).
                "uploadedFileId": getattr(quote, "uploadedFileId", None),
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

    # After the order + items are committed, so a storage problem can only ever
    # be logged, never roll back or fail a real order.
    await _promote_quote_files(validated)

    return {
        "order": order_updated,
        "orderId": order_updated.id,
        "orderNumber": order_updated.orderNumber,
        "subtotal": subtotal,
        "taxAmount": tax_amount,
        "totalAmount": total_amount,
    }
