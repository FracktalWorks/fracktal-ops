"""
service.py — provider-neutral orchestration: which provider is active,
and what happens on intent creation / a verified webhook.

Nothing in this file knows anything gateway-specific -- that's the whole
point of the PaymentProvider split (base.py). Adding a third gateway
means one new class implementing PaymentProvider and one new line in
_PROVIDERS; this file does not change.
"""

import asyncio
from datetime import datetime, timezone
import json
import logging
import os
import typing
from datetime import datetime, timezone

from fastapi import HTTPException, status
from prisma import Json
from prisma.enums import QuoteStatus
from prisma.errors import UniqueViolationError
from starlette.datastructures import Headers

from app.api.core.db import db
from app.services.money import to_paise
from app.services.workflow_service import validate_quote_invariants, validate_quote_transition

from .base import PaymentProvider, WebhookOutcome
from .pinelabs_provider import PineLabsProvider
from .razorpay_provider import RazorpayProvider

logger = logging.getLogger("uvicorn")

_GATEWAY_METHODS = {"card", "upi"}
_GATEWAY_CHECK_TIMEOUT_SECONDS = float(os.environ.get("PAYMENT_GATEWAY_CHECK_TIMEOUT_SECONDS", "5.0"))
_FRESH_INTENT_LOCK_SECONDS = int(os.environ.get("PAYMENT_INTENT_DECLINE_LOCK_SECONDS", "900"))
_MAX_PENDING_GATEWAY_CHECKS = 2

#: Registry of every known provider by its `Payment.gateway` value.
#: Constructing is cheap (env var reads only) -- see base.py's docstring
#: on why a fresh instance per call is fine, not a missed-caching bug.
_PROVIDERS: dict[str, type[PaymentProvider]] = {
    "razorpay": RazorpayProvider,
    "pinelabs": PineLabsProvider,
}


def is_gateway_method(payment_method_enum: str) -> bool:
    """True for payment methods that go through a gateway provider rather
    than the existing bank_transfer/pay_later manual-confirmation flow.
    Independent of which provider is active -- this is about the
    customer's chosen payment *method*, not the gateway behind it."""
    return payment_method_enum in _GATEWAY_METHODS


def get_provider(name: typing.Optional[str] = None) -> PaymentProvider:
    """Resolve a provider by name, defaulting to PAYMENT_PROVIDER (itself
    defaulting to "razorpay", the actual production plan). Used directly
    with an explicit name by the webhook route (the URL names the
    provider, e.g. /api/webhooks/payment/pinelabs) and with no argument
    by create_payment_intent (uses whichever provider is currently
    configured as active)."""
    resolved = name or os.environ.get("PAYMENT_PROVIDER", "razorpay")
    provider_cls = _PROVIDERS.get(resolved)
    if not provider_cls:
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"Unknown payment provider '{resolved}'.")
    return provider_cls()


async def create_payment_intent(order_id: str) -> dict:
    """Creates a payment intent via the currently-active provider for the
    given Order's total, and persists a pending Payment row. Returns the
    shape the frontend needs, merging in whatever provider-specific
    client_config the active provider's widget/redirect flow needs.
    Rejects orders that are not in pending_payment status or are already paid.
    Reuses existing pending payment intents to avoid duplicate gateway orders."""
    order = await db.order.find_unique(where={"id": order_id})
    if not order:
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"Order '{order_id}' not found.")

    # An order whose staff quote the customer accepted (review before
    # payment) is payable: it becomes pending_payment as they start paying,
    # so the webhook's pending_payment -> paid applies. Without this, Pay on
    # an accepted quote was a 409 and no reviewed order could be paid online
    # (found in the 2026-10-16 flow review).
    if order.status not in ("pending_payment", "quote_approved"):
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            f"Order '{order_id}' is no longer pending payment."
        )

    succeeded_payment = await db.payment.find_first(where={"orderId": order.id, "status": "succeeded"})
    if succeeded_payment:
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            f"Order '{order_id}' has already been paid."
        )

    from app.services.money import paise_of
    amount_paise = paise_of(order, "totalAmount")
    if not amount_paise or amount_paise <= 0:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Order has no valid total to charge.")

    claimed_from_quote_approved = False
    if order.status == "quote_approved":
        claimed = await db.order.update_many(
            where={"id": order.id, "status": "quote_approved"},
            data={"status": "pending_payment"},
        )
        if not claimed:
            raise HTTPException(
                status.HTTP_409_CONFLICT,
                f"Order '{order_id}' is no longer eligible for payment (quote may have been recalled).",
            )
        claimed_from_quote_approved = True

    provider = get_provider()

    intent = await _reuse_or_guard_existing_intents(order, provider, amount_paise)
    if intent is not None:
        return _intent_response(order, intent)

    async def _release_claim():
        # Nothing was charged and no payment row exists: hand the order back
        # to quote_approved so the customer can try again.
        if claimed_from_quote_approved:
            await db.order.update_many(
                where={"id": order.id, "status": "pending_payment"},
                data={"status": "quote_approved"},
            )

    try:
        intent = await provider.create_intent(order_id=order.id, amount_paise=amount_paise, receipt=order.orderNumber)
    except Exception:
        await _release_claim()
        raise
    try:
        created = await db.payment.create(
            data=typing.cast(
                typing.Any,
                {
                    "orderId": order.id,
                    "gateway": provider.name,
                    "intentId": intent.intent_id,
                    "amount": intent.amount_paise,
                    "status": "pending",
                },
            )
        )
    except UniqueViolationError:
        # payments is unique on (gateway, intentId) (#449 M5). A gateway that
        # hands back the same order id for a repeat request (Pine Labs keys on
        # our order number) means the row is already here: use it. The same
        # id on another order would be a gateway fault, never silently shared.
        same = await db.payment.find_first(where={"gateway": provider.name, "intentId": intent.intent_id})
        if same and same.orderId == order.id:
            return _intent_response(order, intent)
        await _release_claim()
        raise HTTPException(status.HTTP_502_BAD_GATEWAY, "The payment gateway returned a payment id already in use. Try again.")

    # Two concurrent requests can both miss the lookup above and each
    # create a row. Both then see the same oldest row here; the later one
    # drops its own row and returns the oldest, so the customer only ever
    # holds one open intent. (Its unused gateway order simply expires.)
    reusable = {"orderId": order.id, "status": "pending", "gateway": provider.name, "amount": amount_paise}
    oldest = await db.payment.find_first(where=reusable, order={"createdAt": "asc"})
    if oldest and oldest.id != created.id:
        reused = await provider.reuse_intent(oldest.intentId, amount_paise=amount_paise)
        if reused:
            await db.payment.delete(where={"id": created.id})
            intent = reused

    return _intent_response(order, intent)


async def _mark_order_paid(client: typing.Any, order_id: str, allowed_statuses: list[str]) -> int:
    """Move the order to paid from one of `allowed_statuses`, and make sure
    paidAt is set (#503: paid means paidAt, whatever the status is by now)."""
    moved = await client.order.update_many(
        where={"id": order_id, "status": {"in": allowed_statuses}},
        data=typing.cast(typing.Any, {"status": "paid"}),
    )
    await client.order.update_many(
        where={"id": order_id, "paidAt": None},
        data=typing.cast(typing.Any, {"paidAt": datetime.now(timezone.utc)}),
    )
    return moved if isinstance(moved, int) else 0


def _is_fresh_intent(payment: typing.Any, now: typing.Optional[datetime] = None) -> bool:
    created_at = getattr(payment, "createdAt", None)
    if not isinstance(created_at, datetime):
        return False
    ref_now = now or datetime.now(timezone.utc)
    if created_at.tzinfo is None:
        created_at = created_at.replace(tzinfo=timezone.utc)
    return (ref_now - created_at).total_seconds() < _FRESH_INTENT_LOCK_SECONDS


def _expected_order_total_paise(order: typing.Any) -> typing.Optional[int]:
    if not order:
        return None
    paise = getattr(order, "totalAmountPaise", None)
    if isinstance(paise, int) and paise > 0:
        return paise
    total_amount = getattr(order, "totalAmount", None)
    if isinstance(total_amount, (int, float)):
        return to_paise(total_amount)
    return None


def _parse_declined_line_ids(log_entry: typing.Any) -> list[str]:
    if not log_entry:
        return []
    details = getattr(log_entry, "details", None)
    if isinstance(details, str):
        try:
            details = json.loads(details)
        except Exception:
            return []
    if not isinstance(details, dict):
        return []
    raw_ids = details.get("quoteLineIds")
    if not isinstance(raw_ids, list):
        return []
    return [str(item_id) for item_id in raw_ids if item_id]


async def _alert_staff_payment_issue(*, subject: str, body: str) -> None:
    try:
        from app.services.email import send_email_async
        from app.services.email_identity import support_identity

        address, name, reply_to = await support_identity()
        if not address:
            logger.warning(f"Staff alert skipped (no support email configured): {subject}")
            return
        await send_email_async(
            to=address,
            subject=subject,
            body=body,
            from_address=address,
            from_name=name or "Fracktal Works",
            reply_to=reply_to,
        )
    except Exception as exc:
        logger.error(f"Failed to send staff payment alert '{subject}': {exc}")


async def _check_pending_intents_captured(pending_payments: list[typing.Any], *, client: typing.Any) -> None:
    if not pending_payments:
        return

    async def _probe(p: typing.Any) -> tuple[typing.Any, bool]:
        provider = get_provider(getattr(p, "gateway", None))
        return p, await provider.is_intent_captured(p.intentId)

    try:
        results = await asyncio.wait_for(
            asyncio.gather(*(_probe(p) for p in pending_payments)),
            timeout=_GATEWAY_CHECK_TIMEOUT_SECONDS,
        )
    except asyncio.TimeoutError:
        raise HTTPException(
            status.HTTP_502_BAD_GATEWAY,
            "Payment gateway timed out while verifying whether your payment went through. Please wait a moment and try again.",
        )
    except HTTPException as exc:
        if exc.status_code >= 500:
            raise HTTPException(
                status.HTTP_502_BAD_GATEWAY,
                "Could not verify payment status with the payment gateway. Please wait a moment and try again.",
            )
        raise
    except Exception:
        raise HTTPException(
            status.HTTP_502_BAD_GATEWAY,
            "Could not verify payment status with the payment gateway. Please wait a moment and try again.",
        )

    for p, captured in results:
        if captured:
            await client.payment.update(where={"id": p.id}, data={"status": "succeeded"})
            await _mark_order_paid(client, p.orderId, ["pending_payment", "quote_approved"])
            raise HTTPException(
                status.HTTP_409_CONFLICT,
                "Cannot decline quote: payment has already been captured for this order.",
            )


async def _reuse_or_guard_existing_intents(order: typing.Any, provider: PaymentProvider, amount_paise: int):
    reusable = {"orderId": order.id, "status": "pending", "gateway": provider.name, "amount": amount_paise}
    existing = await db.payment.find_first(where=reusable, order={"createdAt": "asc"})
    if existing:
        intent = await provider.reuse_intent(existing.intentId, amount_paise=amount_paise)
        if intent:
            return intent

    prior_pending = await db.payment.find_many(
        where={"orderId": order.id, "status": "pending"},
        order={"createdAt": "desc"},
        take=_MAX_PENDING_GATEWAY_CHECKS,
    )
    if not prior_pending:
        return None

    await _check_pending_intents_captured(prior_pending, client=db)
    for old in prior_pending:
        old_provider = get_provider(getattr(old, "gateway", None))
        try:
            closed = await asyncio.wait_for(
                old_provider.close_intent(old.intentId),
                timeout=_GATEWAY_CHECK_TIMEOUT_SECONDS,
            )
        except Exception:
            closed = False
        if not closed and _is_fresh_intent(old):
            raise HTTPException(
                status.HTTP_409_CONFLICT,
                "An active payment session for a previous quote total is still open with the gateway and cannot be closed remotely. Complete it or wait for it to lapse before starting a new payment.",
            )
        await db.payment.update(where={"id": old.id}, data={"status": "failed"})
    return None


def _intent_response(order, intent) -> dict:
    return {
        "intentId": intent.intent_id,
        "amount": intent.amount_paise,
        "currency": intent.currency,
        "orderId": order.id,
        "orderNumber": order.orderNumber,
        **intent.client_config,
    }


async def handle_webhook(provider_name: str, raw_body: bytes, headers: Headers) -> None:
    """Resolves the named provider, verifies+parses the webhook through
    it, then applies the same gateway-neutral outcome handling regardless
    of which gateway sent it: dedupe on the event's own id, and
    idempotently transition the Order to "paid" on a captured outcome. A
    replayed webhook is a safe no-op, never a double-credit."""
    provider = get_provider(provider_name)
    outcome = await provider.parse_webhook(raw_body, headers)

    if outcome.result == "ignored":
        return

    payment = await db.payment.find_first(where={"intentId": outcome.intent_id, "gateway": provider.name})
    if not payment:
        return

    # Exact replay of an already-processed event for this payment -- no-op.
    if outcome.event_id and payment.eventId == outcome.event_id:
        return

    new_status = "succeeded" if outcome.result == "captured" else "failed"
    moved_to_paid = False
    # One transaction: a payment marked succeeded always has its order's
    # paidAt. Apart, a failure in between left the event claimed (a redelivery
    # stops at the eventId check above) and the order never marked paid.
    try:
        async with db.tx() as tx:
            await tx.payment.update(where={"id": payment.id}, data={"status": new_status, "eventId": outcome.event_id})
            if outcome.result == "captured":
                # where-guarded updates are naturally idempotent: a replay
                # finds paidAt set / the Order already "paid" and no-ops.
                # paidAt is written whatever the status is by now; the status
                # moves only from pending_payment. A failed outcome
                # deliberately never touches the Order -- a failed attempt
                # doesn't mean the customer won't retry, and the actual
                # disposition (retry vs. cancel) is a staff call, not this
                # webhook's to make.
                await tx.order.update_many(
                    where={"id": payment.orderId, "paidAt": None},
                    data=typing.cast(typing.Any, {"paidAt": datetime.now(timezone.utc)}),
                )
                moved = await tx.order.update_many(
                    where={"id": payment.orderId, "status": "pending_payment"},
                    data={"status": "paid"},
                )
                moved_to_paid = isinstance(moved, int) and moved > 0
    except Exception as e:
        if "Unique constraint" in str(e):
            # eventId is globally unique -- a truly concurrent redelivery
            # of this same event already claimed it on another request.
            # Already being handled, safe to stop here.
            return
        raise
    if outcome.result == "captured" and not moved_to_paid:
        # The order had left pending_payment (cancelled, already paid, back to
        # review...) before this capture arrived: #489's late-capture rules
        # decide what happens and flag it for staff. Outside the transaction:
        # it sends staff alerts, and the payment row is already recorded.
        await _handle_post_pending_capture(provider, payment, outcome)


def _parse_activity_details(raw: typing.Any) -> dict[str, typing.Any]:
    if isinstance(raw, dict):
        return raw
    if isinstance(raw, str):
        try:
            parsed = json.loads(raw)
            if isinstance(parsed, dict):
                return parsed
        except Exception:
            return {}
    return {}


async def _flag_payment_reconciliation(
    *,
    order_id: str,
    payment: typing.Any,
    gateway: str,
    reason: str,
    instructions: str,
    order_status: str,
    amount_paise: typing.Optional[int] = None,
    expected_order_total_paise: typing.Optional[int] = None,
    gateway_payment_id: typing.Optional[str] = None,
    event_id: typing.Optional[str] = None,
    refund_required: bool = True,
    extra: typing.Optional[dict[str, typing.Any]] = None,
) -> bool:
    """Create a deduplicated staff-visible payment reconciliation flag on the order.

    Returns True if a new flag was created, False if an identical payment/event
    was already flagged (preventing duplicate flags on repeat webhooks).
    """
    existing_logs = await db.activitylog.find_many(
        where={"orderId": order_id, "action": "payment_reconciliation_required"},
        order={"createdAt": "desc"},
    ) or []
    payment_id = getattr(payment, "id", None)
    for log in existing_logs:
        details = _parse_activity_details(getattr(log, "details", None))
        if payment_id and details.get("paymentId") == payment_id:
            return False
        if event_id and details.get("eventId") == event_id:
            return False

    payload: dict[str, typing.Any] = {
        "reason": reason,
        "paymentId": payment_id,
        "intentId": getattr(payment, "intentId", None),
        "gateway": gateway,
        "gatewayPaymentId": gateway_payment_id,
        "eventId": event_id,
        "amountPaise": amount_paise,
        "expectedOrderTotalPaise": expected_order_total_paise,
        "previousOrderStatus": order_status,
        "refundRequired": refund_required,
        "instructions": instructions,
    }
    if extra:
        payload.update(extra)

    await db.activitylog.create(
        data=typing.cast(
            typing.Any,
            {
                "orderId": order_id,
                "action": "payment_reconciliation_required",
                "details": Json(payload),
            },
        )
    )
    return True


async def get_payment_reconciliation(order_id: str, *, client: typing.Any = None) -> list[dict[str, typing.Any]]:
    """Return staff-facing payment reconciliation flags for an order."""
    target_db = client or db
    logs = await target_db.activitylog.find_many(
        where={"orderId": order_id, "action": "payment_reconciliation_required"},
        order={"createdAt": "desc"},
    ) or []
    items: list[dict[str, typing.Any]] = []
    for log in logs:
        details = _parse_activity_details(getattr(log, "details", None))
        created_at = getattr(log, "createdAt", None)
        items.append({
            "id": getattr(log, "id", None),
            "reason": details.get("reason") or "payment_reconciliation_required",
            "paymentId": details.get("paymentId"),
            "intentId": details.get("intentId"),
            "gateway": details.get("gateway"),
            "gatewayPaymentId": details.get("gatewayPaymentId"),
            "amountPaise": details.get("amountPaise"),
            "expectedOrderTotalPaise": details.get("expectedOrderTotalPaise"),
            "orderStatus": details.get("previousOrderStatus") or details.get("orderStatus"),
            "refundRequired": bool(details.get("refundRequired", True)),
            "instructions": details.get("instructions") or "Review this captured payment in the gateway dashboard and issue a manual refund if needed.",
            "createdAt": created_at.isoformat() if hasattr(created_at, "isoformat") else created_at,
        })
    return items


async def _handle_post_pending_capture(
    provider: PaymentProvider,
    payment: typing.Any,
    outcome: WebhookOutcome,
) -> None:
    order = await db.order.find_unique(where={"id": payment.orderId})
    if not order:
        return

    order_status = str(getattr(order, "status", "") or "")
    order_number = getattr(order, "orderNumber", None) or payment.orderId
    captured_paise = (
        outcome.amount_paise
        if outcome.amount_paise is not None
        else (payment.amount if isinstance(getattr(payment, "amount", None), int) else None)
    )
    expected_paise = _expected_order_total_paise(order)

    if order_status == "cancelled":
        instructions = (
            f"Order {order_number} is already cancelled. Do not fulfill; issue a manual refund in the "
            f"{provider.name} dashboard for paymentId={payment.id} (intentId={getattr(payment, 'intentId', None)})."
        )
        created = await _flag_payment_reconciliation(
            order_id=payment.orderId,
            payment=payment,
            gateway=provider.name,
            reason="late_capture_after_cancel",
            instructions=instructions,
            order_status=order_status,
            amount_paise=captured_paise,
            expected_order_total_paise=expected_paise,
            gateway_payment_id=outcome.gateway_payment_id,
            event_id=outcome.event_id,
            refund_required=True,
        )
        if created:
            await _alert_staff_payment_issue(
                subject=f"[ACTION REQUIRED] Manual refund needed — late payment on cancelled order {order_number}",
                body=(
                    f"URGENT: Payment was captured for already-cancelled order {order_number} ({order.id}).\n"
                    f"Automatic refunds are disabled for late captures; please issue a manual refund immediately.\n"
                    f"paymentId={payment.id}, intentId={getattr(payment, 'intentId', None)}, "
                    f"gateway={provider.name}, gatewayPaymentId={outcome.gateway_payment_id}, amountPaise={captured_paise}.\n"
                ),
            )
        return

    if order_status in ("paid", "confirmed", "in_production", "quality_check", "ready", "shipped", "delivered", "refunded"):
        instructions = (
            f"A second/late payment was captured while order {order_number} is already in '{order_status}' status. "
            f"Verify in the {provider.name} dashboard and issue a manual refund if this is a duplicate capture."
        )
        created = await _flag_payment_reconciliation(
            order_id=payment.orderId,
            payment=payment,
            gateway=provider.name,
            reason="duplicate_capture_on_paid_order",
            instructions=instructions,
            order_status=order_status,
            amount_paise=captured_paise,
            expected_order_total_paise=expected_paise,
            gateway_payment_id=outcome.gateway_payment_id,
            event_id=outcome.event_id,
            refund_required=True,
        )
        if created:
            await _alert_staff_payment_issue(
                subject=f"[ACTION REQUIRED] Duplicate/late capture on {order_status} order {order_number}",
                body=(
                    f"A payment was captured for order {order_number} ({order.id}) while it is already '{order_status}'.\n"
                    f"Please verify in {provider.name} and issue a manual refund if needed.\n"
                    f"paymentId={payment.id}, intentId={getattr(payment, 'intentId', None)}, amountPaise={captured_paise}.\n"
                ),
            )
        return

    if order_status not in ("quote_approved", "placed"):
        return

    if captured_paise is not None and expected_paise is not None and captured_paise != expected_paise:
        instructions = (
            f"Captured amount ({captured_paise} paise) does not match current order total ({expected_paise} paise). "
            f"Order remains '{order_status}' and quote lines were not auto-accepted; reconcile or issue a manual refund in {provider.name}."
        )
        created = await _flag_payment_reconciliation(
            order_id=payment.orderId,
            payment=payment,
            gateway=provider.name,
            reason="late_capture_amount_mismatch",
            instructions=instructions,
            order_status=order_status,
            amount_paise=captured_paise,
            expected_order_total_paise=expected_paise,
            gateway_payment_id=outcome.gateway_payment_id,
            event_id=outcome.event_id,
            refund_required=True,
        )
        if created:
            await _alert_staff_payment_issue(
                subject=f"[ACTION REQUIRED] Payment amount mismatch on order {order_number}",
                body=(
                    f"Payment captured for order {order_number} ({order.id}) does not match the current order total "
                    f"(captured={captured_paise} paise vs expected={expected_paise} paise).\n"
                    f"Order status remains '{order_status}' and quote lines were NOT auto-accepted. Please review and reconcile or issue a manual refund.\n"
                ),
            )
        return

    if order_status == "quote_approved":
        await _mark_order_paid(db, payment.orderId, ["quote_approved"])
        return

    # Late capture on a declined review order ('placed'): if a new quote has
    # already been re-sent (sent/viewed lines exist), never revive the old
    # declined checkout or mark the order paid with sent quote lines open.
    active_sent_lines = await db.quotelineitem.find_many(
        where={"orderId": payment.orderId, "status": {"in": ["sent", "viewed"]}},
    ) or []
    if any(getattr(line, "sentAt", None) is not None for line in active_sent_lines):
        instructions = (
            f"A payment from a previous checkout was captured after a new quote was re-sent on order {order_number}. "
            f"The order was NOT marked paid and the active quote lines remain sent; issue a manual refund in {provider.name} or reconcile with the customer."
        )
        created = await _flag_payment_reconciliation(
            order_id=payment.orderId,
            payment=payment,
            gateway=provider.name,
            reason="late_capture_after_quote_resend",
            instructions=instructions,
            order_status=order_status,
            amount_paise=captured_paise,
            expected_order_total_paise=expected_paise,
            gateway_payment_id=outcome.gateway_payment_id,
            event_id=outcome.event_id,
            refund_required=True,
        )
        if created:
            await _alert_staff_payment_issue(
                subject=f"[ACTION REQUIRED] Old checkout captured after quote re-send on order {order_number}",
                body=(
                    f"Payment was captured for order {order_number} ({order.id}) via an old checkout after a quote was re-sent.\n"
                    f"Order remains 'placed' and quote lines remain 'sent'. Please review and issue a manual refund if needed.\n"
                ),
            )
        return

    # Otherwise restore only the exact quote lines rejected by the corresponding
    # decline after checking transitions.
    decline_log = await db.activitylog.find_first(
        where={"orderId": payment.orderId, "action": {"in": ["quote_declined", "quote_rejected"]}},
        order={"createdAt": "desc"},
    )
    declined_line_ids = _parse_declined_line_ids(decline_log)
    restorable_ids: list[str] = []
    if declined_line_ids:
        declined_lines = await db.quotelineitem.find_many(
            where={"id": {"in": declined_line_ids}, "orderId": payment.orderId},
        )
        for line in declined_lines:
            if getattr(line, "sentAt", None) is None:
                continue
            try:
                validate_quote_transition(
                    QuoteStatus(line.status),
                    QuoteStatus.accepted,
                    allow_rejected_restore=True,
                )
                validate_quote_invariants(
                    {"calculatedPrice": getattr(line, "calculatedPrice", None)},
                    QuoteStatus.accepted,
                )
                restorable_ids.append(line.id)
            except (ValueError, KeyError):
                continue

    if not restorable_ids:
        instructions = (
            f"Payment was captured on order {order_number} while status is 'placed', but the declined quote lines could not be safely auto-restored. "
            f"Verify the quote state and issue a manual refund in {provider.name} if needed."
        )
        created = await _flag_payment_reconciliation(
            order_id=payment.orderId,
            payment=payment,
            gateway=provider.name,
            reason="late_capture_review_required",
            instructions=instructions,
            order_status=order_status,
            amount_paise=captured_paise,
            expected_order_total_paise=expected_paise,
            gateway_payment_id=outcome.gateway_payment_id,
            event_id=outcome.event_id,
            refund_required=True,
            extra={"declinedLineIds": declined_line_ids},
        )
        if created:
            await _alert_staff_payment_issue(
                subject=f"[ACTION REQUIRED] Late payment captured on declined order {order_number}",
                body=(
                    f"Payment was captured for order {order_number} ({order.id}) while status is 'placed', "
                    f"but the declined quote lines could not be safely auto-restored.\n"
                    f"Please verify the order quote state and reconcile manually.\n"
                ),
            )
        return

    moved = await _mark_order_paid(db, payment.orderId, ["placed"])
    if moved:
        await db.quotelineitem.update_many(
            where={"id": {"in": restorable_ids}, "orderId": payment.orderId, "status": "rejected"},
            data=typing.cast(typing.Any, {"status": "accepted"}),
        )
    await db.activitylog.create(
        data=typing.cast(
            typing.Any,
            {
                "orderId": payment.orderId,
                "action": "late_payment_captured_after_decline",
                "details": Json({
                    "paymentId": payment.id,
                    "intentId": getattr(payment, "intentId", None),
                    "gateway": provider.name,
                    "amountPaise": captured_paise,
                    "restoredLineIds": restorable_ids,
                    "previousOrderStatus": "placed",
                }),
            },
        )
    )


async def verify_no_captured_payment(
    order_id: str,
    *,
    db_client: typing.Any = None,
    close_for_decline: bool = False,
) -> None:
    """Confirm neither local DB nor the newest pending gateway intents show a
    captured payment for `order_id` before allowing a quote decline.

    When `close_for_decline` is True, attempts to close each pending intent with
    the gateway and blocks declining while a fresh unclosable intent remains open.
    """
    client = db_client or db
    succeeded = await client.payment.find_first(where={"orderId": order_id, "status": "succeeded"})
    if succeeded:
        await _mark_order_paid(client, order_id, ["pending_payment", "quote_approved"])
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            "Cannot decline quote: payment has already been completed for this order.",
        )

    pending_payments = await client.payment.find_many(
        where={"orderId": order_id, "status": "pending"},
        order={"createdAt": "desc"},
        take=_MAX_PENDING_GATEWAY_CHECKS,
    ) or []
    if not pending_payments:
        return

    await _check_pending_intents_captured(pending_payments, client=client)

    if close_for_decline:
        for p in pending_payments:
            provider = get_provider(getattr(p, "gateway", None))
            try:
                closed = await asyncio.wait_for(
                    provider.close_intent(p.intentId),
                    timeout=_GATEWAY_CHECK_TIMEOUT_SECONDS,
                )
            except Exception:
                closed = False
            if not closed and _is_fresh_intent(p):
                raise HTTPException(
                    status.HTTP_409_CONFLICT,
                    "Cannot decline quote right now: an active payment checkout session is still open and cannot be closed with the payment gateway. Please wait a few minutes for the checkout window to lapse before declining.",
                )
