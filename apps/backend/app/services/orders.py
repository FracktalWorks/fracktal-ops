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
from datetime import datetime, timedelta, timezone

from fastapi import HTTPException, status
from starlette.concurrency import run_in_threadpool

from prisma.types import OrderWhereInput

from app.api.core.db import db
from app.services.money import to_paise, DEFAULT_GST_RATE
from app.services.order_money import compute_order_money
from app.services.provisional_quotes import provisional_review_reason, review_threshold
from app.services.storage_service import storage_service, key_from_file_url, order_key_for
from app.services.file_names import resolve_file_names
from app.services.precision import resolve_precision
from app.services.reference_cache import get_active_precision_options

logger = logging.getLogger("uvicorn")


async def has_live_quote_references_for_storage_key(
    storage_key: str,
    *,
    db_client: typing.Any = None,
    excluding_quote_line_id: typing.Optional[str] = None,
    excluding_quote_line_ids: typing.Optional[typing.Sequence[str]] = None,
) -> bool:
    """
    Check if any active (un-ordered) quote lines depend on the physical storage object `storage_key`.

    Reference rules (Issue #344):
    1. A quote line is considered a live reference if:
       - Its folderPath points to storage_key, OR
       - Its uploadedFileId points to an UploadedFile whose fileUrl resolves to storage_key.
       - AND its orderId is None (not ordered).
       - AND it has not already been consumed into an OrderItem.
       - AND it is not among the excluded quote lines (e.g. lines currently being converted to orders).
    2. Multiple UploadedFile rows with the same fileUrl are treated as references to the same physical object.
    3. Multiple UploadedFile rows with the same geometryHash but DIFFERENT fileUrl are NOT treated as the same physical object.
    4. Conservative fail-safe: on database errors, logs and returns True to prevent premature deletion.
    """
    if not storage_key or not storage_key.startswith("quote/"):
        return True

    client = db_client or db
    exclude_set = set(excluding_quote_line_ids or [])
    if excluding_quote_line_id:
        exclude_set.add(excluding_quote_line_id)

    try:
        # Step 1: Find all UploadedFile rows matching this exact physical storage key
        uploaded_rows = await client.uploadedfile.find_many(where={"fileUrl": {"endswith": storage_key}})

        matching_file_ids = {
            r.id for r in uploaded_rows
            if getattr(r, "id", None) and key_from_file_url(getattr(r, "fileUrl", "")) == storage_key
        }

        # Step 2: Query candidate QuoteLineItems referencing this physical object
        or_clauses: list[dict[str, typing.Any]] = [
            {"folderPath": {"endswith": storage_key}}
        ]
        if matching_file_ids:
            or_clauses.append({"uploadedFileId": {"in": list(matching_file_ids)}})

        candidates = await client.quotelineitem.find_many(where={"orderId": None, "OR": or_clauses})

        for q in candidates:
            if getattr(q, "id", None) in exclude_set:
                continue
            if getattr(q, "orderId", None) is not None:
                continue

            folder_key = key_from_file_url(getattr(q, "folderPath", "") or "")
            file_id = getattr(q, "uploadedFileId", None)
            if folder_key != storage_key and (not file_id or file_id not in matching_file_ids):
                continue

            # Verify if this quote line has already been consumed by an order item
            consumed = await client.orderitem.find_first(where={"quoteLineId": q.id})
            if not consumed:
                logger.info(
                    f"Live quote reference found: quote {getattr(q, 'id', '')} references storage key '{storage_key}'."
                )
                return True

        return False
    except Exception as e:
        logger.error(
            f"Error checking live quote references for storage key '{storage_key}': {e}",
            exc_info=True,
        )
        # Conservative fail-safe: assume references exist
        return True


async def clean_promoted_quote_file(
    storage_svc: typing.Any,
    storage_key: str,
    *,
    db_client: typing.Any = None,
    excluding_quote_line_id: typing.Optional[str] = None,
    excluding_quote_line_ids: typing.Optional[typing.Sequence[str]] = None,
) -> bool:
    """
    Safely delete the quote/<hash>.ext storage object after promotion to order/<hash>.ext.

    The quote object is deleted ONLY when:
    1. storage_key starts with 'quote/'. Legacy flat keys or order keys are never deleted.
    2. The durable order copy (order/<hash>.ext) is confirmed to exist in storage.
    3. No other live quote or active reference in the database depends on storage_key.

    Returns True if deleted, False if retained or skipped. Never raises on error.
    """
    if not storage_key or not storage_key.startswith("quote/"):
        return False

    order_key = order_key_for(storage_key)
    try:
        # Step 1: Ensure durable order copy exists in storage before deleting the quote copy
        order_exists = await run_in_threadpool(storage_svc.exists, order_key)
        if not order_exists:
            logger.info(
                f"Skipping quote cleanup for '{storage_key}': order copy '{order_key}' does not exist."
            )
            return False

        # Step 2: Check for any other live quote references
        has_refs = await has_live_quote_references_for_storage_key(
            storage_key,
            db_client=db_client,
            excluding_quote_line_id=excluding_quote_line_id,
            excluding_quote_line_ids=excluding_quote_line_ids,
        )
        if has_refs:
            logger.info(
                f"Retaining quote copy '{storage_key}': other live quote references still exist."
            )
            return False

        # Step 3: Delete redundant quote copy
        success = await run_in_threadpool(storage_svc.delete, storage_key)
        if success:
            logger.info(f"Successfully cleaned up promoted quote file '{storage_key}'.")
            return True
        return False
    except Exception as e:
        logger.error(
            f"Failed safe cleanup of quote file '{storage_key}' (file left intact): {e}",
            exc_info=True,
        )
        return False


async def _promote_key(key: str, what: str, exclude_quote_ids: typing.Sequence[str]) -> None:
    """promote_to_order one key, then drop its quote/ copy if nothing else
    needs it. Never raises: the order is already committed."""
    try:
        await run_in_threadpool(storage_service.promote_to_order, key)

        # Safe quote-object cleanup: remove the quote/ file only if:
        # 1. order copy exists in storage.
        # 2. no other live un-ordered quote references depend on it.
        await clean_promoted_quote_file(
            storage_service,
            key,
            db_client=db,
            excluding_quote_line_ids=exclude_quote_ids,
        )
    except Exception as e:
        logger.error(
            f"Failed to promote file '{key}' for {what} to order storage "
            f"(order NOT affected; promote manually before the quote-file lifecycle expiry): {e}",
            exc_info=True,
        )


async def _promote_quote_files(
    validated: typing.Sequence[typing.Tuple[typing.Any, int, float]],
    review_file_urls: typing.Sequence[typing.Optional[str]] = (),
) -> None:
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

    review_file_urls: the stored links of parts sent for review with no quote
    line (could not be priced automatically -- e.g. a large file). They are
    ordered parts too, so they are promoted the same way; otherwise the
    quote/ lifecycle could delete them while the order is still open.
    """
    all_quote_ids = [quote.id for quote, _, _ in validated]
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
        except Exception as e:
            logger.error(
                f"Failed to resolve the stored file of quote {quote.id} for promotion to order storage "
                f"(order NOT affected; promote manually before the quote-file lifecycle expiry): {e}",
                exc_info=True,
            )
            continue
        if not key:
            logger.warning(f"No stored file to promote for quote {quote.id} (no UploadedFile/folderPath).")
            continue
        await _promote_key(key, f"quote {quote.id}", all_quote_ids)

    for file_url in review_file_urls:
        key = key_from_file_url(file_url) if isinstance(file_url, str) and file_url else ""
        if not key:
            logger.warning("No stored file to promote for a part sent for review (no fileUrl).")
            continue
        await _promote_key(key, "a part sent for review", all_quote_ids)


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
async def _find_releasable_review_draft(
    project_id: str, user_id: typing.Optional[str], draft_status: str
) -> typing.Any:
    """This project's not-yet-submitted draft order that a resubmission
    replaces, or None. Only the same user's draft, and never one that has
    been checked out (its status has moved on)."""
    draft = await db.order.find_first(
        where=typing.cast(OrderWhereInput, {"projectId": project_id, "status": draft_status})
    )
    if not draft or (draft.userId or None) != (user_id or None):
        return None
    return draft


async def _release_open_review_draft(draft: typing.Any, draft_status: str) -> None:
    """Empty the draft so a resubmission rebuilds it from the current parts.
    Its quote lines go back to draft so they can be ordered again. Called
    only after every part of the resubmission has passed validation (#574:
    it used to run first, so a failed check left the draft empty)."""
    from app.services.payments.service import _lock_order
    async with db.tx(max_wait=timedelta(seconds=10)) as transaction:
        # Order row first, as every other order write does (payments,
        # part removal), so the two can't deadlock (#574).
        await _lock_order(transaction, draft.id)
        current = await transaction.order.find_unique(where={"id": draft.id})
        if current is None or str(getattr(current, "status", "")) != draft_status:
            raise HTTPException(
                status.HTTP_409_CONFLICT,
                "This order was checked out while you were submitting. Refresh to see it.",
            )
        await transaction.orderitem.delete_many(where={"orderId": draft.id})
        for line in await transaction.quotelineitem.find_many(where={"orderId": draft.id}):
            await transaction.quotelineitem.update(
                where={"id": line.id},
                data=typing.cast(typing.Any, {"status": "draft", "order": {"disconnect": True}}),
            )
        delivery = current.deliveryCost or 0  # read under the lock
        await transaction.order.update(
            where={"id": draft.id},
            data=typing.cast(typing.Any, {
                "subtotal": 0.0, "subtotalPaise": 0,
                "taxAmount": 0.0, "taxAmountPaise": 0,
                "totalAmount": delivery, "totalAmountPaise": to_paise(delivery),
            }),
        )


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
    notes: typing.Optional[str] = None,
    reuse_confirmed_order_for_project: bool = True,
    for_review: bool = False,
    review_items: typing.Optional[typing.List[dict]] = None,
    customer_notes: typing.Optional[typing.Dict[str, str]] = None,
    customer_snapshot: typing.Optional[dict] = None,
    quote_group_snapshot: typing.Optional[dict] = None,
    price_as_quoted: bool = False,
    delivery_address: typing.Optional[dict] = None,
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

    price_as_quoted / delivery_address — accepting a quote that has no order
    (#566). price_as_quoted charges each line unit price x quantity, what the
    quote page showed, instead of the engine snapshot's total.
    delivery_address holds the Order delivery* snapshot fields for the
    customer's choice and wins over their saved address. That caller also
    passes reuse_confirmed_order_for_project=False, so the order is charged
    exactly what the quote page showed and never changes another order.
    """
    if not quote_ids and not review_items:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "No quote line items provided.")

    # A review submission always carries the whole project. Going back from
    # checkout and submitting again must replace the still-open draft, not
    # trip over its own parts as "already consumed" (found live 2026-10-14).
    # The draft is only released once every part below has passed (#574).
    replaced_draft = None
    if for_review and project_id and reuse_confirmed_order_for_project:
        replaced_draft = await _find_releasable_review_draft(project_id, user_id, initial_status)

    from app.services.config import get_config

    subtotal = 0.0
    validated: typing.List[typing.Tuple[typing.Any, int, float]] = []
    unpriced_review_quotes: typing.Set[str] = set()
    review_reasons_by_quote: typing.Dict[str, typing.Optional[str]] = {}
    for quote_id in quote_ids:
        quote = await db.quotelineitem.find_unique(
            where={"id": quote_id}, include={"material": True, "process": True}
        )
        if not quote:
            raise HTTPException(status.HTTP_404_NOT_FOUND, f"Quote '{quote_id}' not found.")
        if quote.expiresAt and quote.expiresAt < datetime.now(timezone.utc):
            raise HTTPException(status.HTTP_400_BAD_REQUEST, f"Quote '{quote_id}' has expired.")
        consumed_where: typing.Dict[str, typing.Any] = {"quoteLineId": quote_id}
        if replaced_draft is not None:
            # Its parts on the draft this submission replaces aren't consumed.
            consumed_where["NOT"] = {"orderId": replaced_draft.id}
        already_consumed = await db.orderitem.find_first(where=typing.cast(typing.Any, consumed_where))
        if already_consumed:
            raise HTTPException(status.HTTP_400_BAD_REQUEST, f"Quote '{quote_id}' has already been consumed.")

        # Carried through both gates below so a provisional-estimate note
        # appends to a DFM bypass note instead of overwriting it.
        quote_notes = quote.internalNotes or ""
        config = await get_config()
        dfm_threshold = float(config.get("settings", {}).get("DFM_MIN_SCORE", 30.0))
        dfm_state = get_dfm_state(quote, dfm_threshold)

        line_review_reasons: typing.List[str] = []
        if for_review:
            # Submitted for engineer review: nothing is paid until staff quote
            # it, so a DFM or provisional-estimate gate becomes a note for the
            # engineers instead of refusing the part.
            if dfm_state == DfmState.FAILED_OR_TIMED_OUT:
                line_review_reasons.append("Automatic DFM check unavailable")
            elif dfm_state == DfmState.BELOW_THRESHOLD:
                verdict_str = getattr(quote, "dfmVerdict", None) or "below threshold"
                line_review_reasons.append(f"DFM {verdict_str} (score {quote.dfmScore})")
            provisional = provisional_review_reason(quote.engineSnapshotJson, review_threshold(config))
            if provisional:
                line_review_reasons.append(f"Provisional estimate: {provisional}")
        else:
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
        # Any part held for DFM or provisional review is unpriced on the
        # customer-facing OrderItem until staff quote it (#645). Customer
        # questions alone (customerNotes) must not zero a passing part.
        is_unpriced_review_part = for_review and bool(line_review_reasons)
        if is_unpriced_review_part:
            line_total = 0.0
            unpriced_review_quotes.add(quote.id)
        elif price_as_quoted:
            line_total = round((quote.calculatedPrice or 0.0) * quantity, 2)
        elif quote.engineSnapshotJson and isinstance(quote.engineSnapshotJson, dict):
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
        # The customer's own question comes first: it is why they asked us (#379).
        note = (customer_notes or {}).get(quote.id)
        if note:
            line_review_reasons.insert(0, f"Customer asked: {note}")
        review_reasons_by_quote[quote.id] = "; ".join(line_review_reasons) or None

    # Every part passed: now empty the draft this submission replaces.
    if replaced_draft is not None:
        await _release_open_review_draft(replaced_draft, initial_status)

    revalidated: typing.Optional[dict] = None
    if quote_group_snapshot is not None:
        from app.services.quote_totals import compute_quote_group_snapshot

        revalidated = compute_quote_group_snapshot(
            [quote for quote, _, _ in validated],
            custom_line_items=quote_group_snapshot.get("customLineItems"),
            discount_percent=float(quote_group_snapshot.get("discountPercent") or 0.0),
            discount_reason=quote_group_snapshot.get("discountReason"),
            applicable_shipping=delivery_cost,
        )
        subtotal = revalidated["discountedSubtotal"]
        tax_amount = revalidated["taxAmount"]
        delivery_cost = revalidated["shippingPrice"]
        total_amount = revalidated["totalAmount"]
    else:
        if price_as_quoted:
            subtotal = round(subtotal, 2)  # as _quote_totals rounds it
        money = compute_order_money(subtotal, delivery_cost, gst_rate=DEFAULT_GST_RATE)
        tax_amount, total_amount = money.tax, money.total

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
            merged = compute_order_money(
                round(bumped.subtotal, 2),
                existing_order.deliveryCost or 0,
                gst_rate=DEFAULT_GST_RATE,
            )
            new_subtotal, new_tax, new_total = merged.subtotal, merged.tax, merged.total
            update_fields: typing.Dict[str, typing.Any] = {
                "subtotalPaise": merged.subtotal_paise,
                "taxAmount": new_tax,
                "taxAmountPaise": merged.tax_paise,
                "totalAmount": new_total,
                "totalAmountPaise": merged.total_paise,
                **({"reviewBeforePayment": True} if for_review else {}),
            }
            if customer_snapshot:
                if getattr(existing_order, "billingName", None) is None and getattr(existing_order, "contactEmail", None) is None:
                    update_fields.update(customer_snapshot)
            order = await transaction.order.update(
                where={"id": existing_order.id},
                data=typing.cast(typing.Any, update_fields),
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
            "notes": notes,
            "reviewBeforePayment": for_review,
        }
        if project_id:
            proj = await db.project.find_unique(where={"id": project_id})
            if proj:
                order_data["projectId"] = project_id
        resolved_customer = None
        if customer_id:
            order_data["customerId"] = customer_id
            resolved_customer = await db.customer.find_unique(where={"id": customer_id})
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
                    from app.services.customer_snapshot import email_match_filter, same_email
                    resolved_customer = await db.customer.find_first(
                        where={"email": email_match_filter(user_exists.email)}
                    )
                    # The filter only narrows; the exact normalised address decides.
                    if resolved_customer and not same_email(resolved_customer.email, user_exists.email):
                        resolved_customer = None
                    if resolved_customer:
                        order_data["customerId"] = resolved_customer.id

        from app.services.customer_snapshot import build_order_customer_snapshot
        if customer_snapshot:
            order_data.update(customer_snapshot)
        elif resolved_customer:
            order_data.update(build_order_customer_snapshot(customer_input=resolved_customer))
        if delivery_address:
            # The address the customer gave when accepting a quote (#566).
            order_data.update(delivery_address)

        order = await db.order.create(data=order_data)
    if not order:
        raise HTTPException(status.HTTP_500_INTERNAL_SERVER_ERROR, "Failed to create order")

    if revalidated is not None and hasattr(db, "orderadjustment"):
        from app.services.quote_totals import build_order_adjustments_from_snapshot
        # The re-validated snapshot priced this order; the rows must add up to it.
        for adj in build_order_adjustments_from_snapshot(revalidated):
            create_adj = getattr(db.orderadjustment, "create", None)
            if callable(create_adj):
                res = create_adj(data=typing.cast(typing.Any, {"orderId": order.id, **adj}))
                if hasattr(res, "__await__"):
                    await res

    order_items_data = []
    for quote, qty, line_total in validated:
        config = quote.configJson if isinstance(quote.configJson, dict) else {}

        # Same UUID-safety guard as confirm_order originally had:
        # InlinePartCard.tsx sends the raw UI keyword ("1"/"2"/"3") as
        # precisionId, never a UUID, so find_unique against a @db.Uuid
        # column would raise a raw Prisma parsing error here. Cosmetic
        # display label only, not part of the locked-in price.
        # The same resolution pricing used (id, label or legacy "1"/"2"/"3"),
        # so staff see the chosen precision on the order (services/precision.py).
        precision_label = None
        if config.get("precisionId"):
            prec = resolve_precision(await get_active_precision_options(), config.get("precisionId"))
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

        is_unpriced_review_part = quote.id in unpriced_review_quotes
        unit_price = 0.0 if is_unpriced_review_part else quote.calculatedPrice
        unit_price_paise = 0 if is_unpriced_review_part else (quote.calculatedPricePaise or to_paise(quote.calculatedPrice))

        order_items_data.append(
            {
                "quantity": qty,
                "unitPrice": unit_price,
                "unitPricePaise": unit_price_paise,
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
                "reviewReason": review_reasons_by_quote.get(quote.id),
            }
        )

    # Parts that could not be priced automatically (e.g. a mesh too complex
    # to slice): on the order with their reason, priced by staff in the quote.
    for item in review_items or []:
        order_items_data.append({
            "quantity": int(item.get("quantity") or 1),
            "unitPrice": 0.0,
            "unitPricePaise": 0,
            "totalPrice": 0.0,
            "totalPricePaise": 0,
            "fileName": item.get("fileName"),
            "materialName": item.get("materialName"),
            "color": item.get("color"),
            "processName": "FDM",
            "folderPath": item.get("fileUrl"),
            "infillLabel": f"{item['infillPercent']}%" if item.get("infillPercent") is not None else None,
            "reviewReason": item.get("reason") or "Needs a manual review and quote",
        })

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
    await _promote_quote_files(validated, [item.get("fileUrl") for item in review_items or []])

    return {
        "order": order_updated,
        "orderId": order_updated.id,
        "orderNumber": order_updated.orderNumber,
        "subtotal": subtotal,
        "taxAmount": tax_amount,
        "totalAmount": total_amount,
    }
