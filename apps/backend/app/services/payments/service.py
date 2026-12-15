"""
service.py — provider-neutral orchestration: which provider is active,
and what happens on intent creation / a verified webhook.

Nothing in this file knows anything gateway-specific -- that's the whole
point of the PaymentProvider split (base.py). Adding a third gateway
means one new class implementing PaymentProvider and one new line in
_PROVIDERS; this file does not change.
"""

import asyncio
from datetime import datetime, timedelta, timezone
import json
import logging
import os
import typing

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

    # Paid means orders.paidAt (#503). A captured payment flagged for a refund
    # (an old checkout paid after a re-quote, #489) leaves the order unpaid,
    # so the customer can still pay the current quote.
    from app.services.production_gate import is_paid
    if is_paid(order):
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

    async def _release_claim():
        # Nothing was charged and no payment row exists: hand the order back
        # to quote_approved so the customer can try again. (If the guard
        # below found a capture, the order is paid now and this matches
        # nothing.)
        if claimed_from_quote_approved:
            await db.order.update_many(
                where={"id": order.id, "status": "pending_payment"},
                data={"status": "quote_approved"},
            )

    try:
        intent = await _reuse_or_guard_existing_intents(order, provider, amount_paise)
    except HTTPException:
        await _release_claim()
        raise
    if intent is not None:
        return _intent_response(order, intent)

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
    from app.services.production_gate import _stale_before
    reusable = {
        "orderId": order.id,
        "status": "pending",
        "gateway": provider.name,
        "amount": amount_paise,
        "createdAt": {"gte": _stale_before()},
    }
    oldest = await db.payment.find_first(where=reusable, order={"createdAt": "asc"})
    held_id = created.id
    if oldest and oldest.id != created.id:
        reused = await provider.reuse_intent(oldest.intentId, amount_paise=amount_paise)
        if reused:
            await db.payment.delete(where={"id": created.id})
            intent = reused
            held_id = oldest.id

    # Staff may have recalled the quote while this checkout was starting
    # (#481). Recall refuses while a live pending payment exists, so check
    # the order once more now that ours does: if it moved, close ours.
    current = await db.order.find_unique(where={"id": order.id})
    if not current or str(current.status) != "pending_payment":
        await db.payment.update_many(where={"id": held_id, "status": "pending"}, data={"status": "failed"})
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            "This order changed while checkout was starting (the quote may have been recalled). Refresh the page.",
        )

    return _intent_response(order, intent)


async def _set_paid_at(client: typing.Any, order_id: str) -> None:
    """Record when the order's money came in (#503), once."""
    await client.order.update_many(
        where={"id": order_id, "paidAt": None},
        data=typing.cast(typing.Any, {"paidAt": datetime.now(timezone.utc)}),
    )


async def _mark_order_paid(client: typing.Any, order_id: str, allowed_statuses: list[str]) -> int:
    """Move the order to paid from one of `allowed_statuses`, and set
    paidAt only if it moved: a capture that doesn't pay for the order
    (flagged for a refund) must not make it read as paid."""
    moved = await client.order.update_many(
        where={"id": order_id, "status": {"in": allowed_statuses}},
        data=typing.cast(typing.Any, {"status": "paid"}),
    )
    moved = moved if isinstance(moved, int) else 0
    if moved:
        await _set_paid_at(client, order_id)
    return moved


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


async def _check_pending_intents_captured(pending_payments: list[typing.Any], *, client: typing.Any) -> set[str]:
    """Ask the gateway whether any of these pending checkouts was paid.

    A capture for the order's current total marks it paid and raises 409.
    A capture for another total is recorded succeeded and flagged for staff;
    its id is returned so the caller doesn't treat it as an open checkout
    (close it, mark it failed, or say "complete it")."""
    captured_ids: set[str] = set()
    if not pending_payments:
        return captured_ids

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
        if not captured:
            continue
        await client.payment.update(where={"id": p.id}, data={"status": "succeeded"})
        order = await client.order.find_unique(where={"id": p.orderId})
        if order is not None and _pays_current_total(order, p, None):
            await _mark_order_paid(client, p.orderId, ["pending_payment", "quote_approved"])
            raise HTTPException(
                status.HTTP_409_CONFLICT,
                "A payment has already been captured for this order.",
            )
        # Captured for a different total than the order's now (staff
        # repriced it, or a quote line was merged in, while this checkout
        # was open): the same rule as the webhook. It doesn't pay the order;
        # staff are told to refund or reconcile it, and the order stays
        # payable for its current total.
        await _flag_probe_amount_mismatch(client, p, order)
        captured_ids.add(p.id)
    return captured_ids


async def _reuse_or_guard_existing_intents(order: typing.Any, provider: PaymentProvider, amount_paise: int):
    from app.services.production_gate import _stale_before
    reusable = {
        "orderId": order.id,
        "status": "pending",
        "gateway": provider.name,
        "amount": amount_paise,
        "createdAt": {"gte": _stale_before()},
    }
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

    captured_ids = await _check_pending_intents_captured(prior_pending, client=db)
    # A payment the probe just found captured is money in, not an open checkout.
    for old in [p for p in prior_pending if p.id not in captured_ids]:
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
        # Only while still pending: a capture that landed after the gateway
        # check above must not be overwritten with failed (#548).
        marked = await db.payment.update_many(where={"id": old.id, "status": "pending"}, data={"status": "failed"})
        if not marked:
            # The webhook decided this checkout meanwhile. If its capture paid
            # the order, say so instead of opening a second checkout that the
            # customer could also pay. (A capture for another total was
            # flagged for refund: the order still needs paying.)
            from app.services.production_gate import is_paid
            current = await db.order.find_unique(where={"id": order.id})
            if current is not None and is_paid(current):
                # "paid", not "captured": staff may have recorded it by hand.
                raise HTTPException(
                    status.HTTP_409_CONFLICT,
                    f"Order '{order.id}' has already been paid.",
                )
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
    alerts: list[tuple[str, str]] = []
    pay_evt = None
    # One transaction: the payment row, the order, #489's late-capture
    # decision (flag, restore, mark paid), and the notification outbox event
    # commit together. If anything fails, it all rolls back, the event stays
    # unclaimed, and the gateway's retry runs it again.
    try:
        async with db.tx() as tx:
            if outcome.result == "captured":
                # Lock the order before anything else: two captures for one
                # order then decide one after the other, and this takes the
                # order before the payment rows, the same order as a quote
                # decline (order -> lines -> payments), so the two can't
                # deadlock.
                await _lock_order(tx, payment.orderId)
            should_publish = False
            event_type = None
            order = None
            if outcome.result == "captured":
                await tx.payment.update(where={"id": payment.id}, data={"status": new_status, "eventId": outcome.event_id})
                failed_marked = 0
            else:
                # A failed attempt never undoes a capture (#548): Razorpay allows
                # several attempts per order and doesn't promise delivery order,
                # so attempt 1's payment.failed can arrive after attempt 2's
                # capture. The order stays paid either way; the row must too.
                failed_marked = await tx.payment.update_many(
                    where={"id": payment.id, "status": {"not": "succeeded"}},
                    data={"status": new_status, "eventId": outcome.event_id},
                )
            if outcome.result == "captured":
                # A failed outcome deliberately never touches the Order -- a
                # failed attempt doesn't mean the customer won't retry, and
                # the actual disposition (retry vs. cancel) is a staff call,
                # not this webhook's to make.
                order = await tx.order.find_unique(where={"id": payment.orderId})
                if (
                    order is not None
                    and str(getattr(order, "status", "")) == "pending_payment"
                    and _pays_current_total(order, payment, outcome)
                    # Staff were already told to refund this payment (the probe
                    # flagged it): it never pays the order, even if the total
                    # has since come back to its amount.
                    and payment.id not in await _refund_flagged_payment_ids(tx, payment.orderId)
                ):
                    # The normal case: this capture pays the order's current
                    # total. where-guarded, so a replay finds it already paid.
                    should_publish = bool(await _mark_order_paid(tx, payment.orderId, ["pending_payment"]))
                else:
                    # The order moved on, or this is an old checkout for a
                    # different total (still payable at the gateway after a
                    # decline and re-quote, #489): #489's late-capture rules.
                    alerts = await _settle_late_capture(tx, provider, payment, outcome)
                    if not alerts and payment.id not in await _refund_flagged_payment_ids(tx, payment.orderId):
                        order_after = await tx.order.find_unique(where={"id": payment.orderId})
                        if order_after is not None and str(getattr(order_after, "status", "")) in _LIVE_PAID_STATUSES:
                            order = order_after
                            should_publish = True
                if should_publish:
                    from app.services.notifications import EVENT_PAYMENT_SUCCEEDED
                    event_type = EVENT_PAYMENT_SUCCEEDED
            else:
                from app.services.notifications import EVENT_PAYMENT_FAILED
                event_type = EVENT_PAYMENT_FAILED
                should_publish = bool(failed_marked)
                if should_publish:
                    order = await tx.order.find_unique(where={"id": payment.orderId})

            if should_publish and event_type:
                from app.services.notifications import publish_payment_event
                payload = {
                    "paymentId": payment.id,
                    "orderId": payment.orderId,
                    "orderNumber": getattr(order, "orderNumber", None) if order else None,
                    "amount": (payment.amount or 0) / 100,
                    "gateway": provider.name,
                    "reason": getattr(outcome, "reason", None) or (
                        "Payment captured successfully" if outcome.result == "captured" else "Payment capture failed"
                    ),
                }
                pay_evt = await publish_payment_event(
                    payment_id=payment.id,
                    event_type=event_type,
                    provider_event_id=outcome.event_id,
                    payload=payload,
                    transaction=tx,
                )
    except Exception as e:
        if "Unique constraint" in str(e):
            # eventId is globally unique -- a truly concurrent redelivery
            # of this same event already claimed it on another request.
            # Already being handled, safe to stop here.
            return
        raise
    # Email only once the decision is committed (it can't be rolled back).
    for subject, body in alerts:
        await _alert_staff_payment_issue(subject=subject, body=body)

    if pay_evt:
        try:
            from app.services.notifications import process_event
            await process_event(pay_evt.id)
        except Exception as notif_err:
            logger.warning(f"Failed to process payment notification event for payment {payment.id}: {notif_err}")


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
    client: typing.Any,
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
    existing_logs = await client.activitylog.find_many(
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

    await client.activitylog.create(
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


RECONCILIATION_FLAG_ACTION = "payment_reconciliation_required"
RECONCILIATION_RESOLVED_ACTION = "payment_reconciliation_resolved"


def _iso(value: typing.Any) -> typing.Any:
    return value.isoformat() if hasattr(value, "isoformat") else value


async def _reconciliation_resolutions(client: typing.Any, order_id: str) -> dict[str, dict[str, typing.Any]]:
    """Resolutions on this order, by the flag (activity log id) they resolve.

    A resolution is its own activity log entry (#550). The flag itself is
    never edited, so the duplicate-flag check and _refund_flagged_payment_ids
    still see a resolved payment as flagged and don't treat it as paid.
    """
    logs = await client.activitylog.find_many(
        where={"orderId": order_id, "action": RECONCILIATION_RESOLVED_ACTION},
        order={"createdAt": "asc"},
    ) or []
    resolved: dict[str, dict[str, typing.Any]] = {}
    for log in logs:
        details = _parse_activity_details(getattr(log, "details", None))
        flag_id = details.get("flagId")
        if flag_id and str(flag_id) not in resolved:  # the first resolution counts
            resolved[str(flag_id)] = {
                "note": details.get("note"),
                "by": details.get("by"),
                "at": _iso(getattr(log, "createdAt", None)),
            }
    return resolved


class ReconciliationFlagNotFound(Exception):
    """No reconciliation flag with that id on that order."""


class ReconciliationAlreadyResolved(Exception):
    """The flag was already marked resolved."""


async def resolve_payment_reconciliation(
    order_id: str,
    flag_id: str,
    *,
    note: str,
    actor_id: typing.Optional[str],
    actor_name: typing.Optional[str],
) -> None:
    """Staff mark a reconciliation flag resolved, with a note (#550).

    For when the money was refunded or reconciled outside the app, in the
    gateway dashboard. This moves no money: it records who, when and the
    note, and the order page stops showing the flag as needing action.
    """
    async with db.tx() as tx:
        # Two staff resolving at once: the second waits here, then sees the
        # first one's resolution and gets ReconciliationAlreadyResolved.
        await _lock_order(tx, order_id)
        flag = await tx.activitylog.find_first(
            where={"id": flag_id, "orderId": order_id, "action": RECONCILIATION_FLAG_ACTION},
        )
        if not flag:
            raise ReconciliationFlagNotFound(flag_id)
        # The id as stored, not as typed: an upper-case UUID in the URL finds
        # the same row but would never match get_payment_reconciliation.
        flag_id = str(flag.id)
        if flag_id in await _reconciliation_resolutions(tx, order_id):
            raise ReconciliationAlreadyResolved(flag_id)
        flag_details = _parse_activity_details(getattr(flag, "details", None))
        await tx.activitylog.create(
            data=typing.cast(
                typing.Any,
                {
                    "orderId": order_id,
                    "userId": actor_id,
                    "action": RECONCILIATION_RESOLVED_ACTION,
                    "details": Json({
                        "flagId": flag_id,
                        "paymentId": flag_details.get("paymentId"),
                        "reason": flag_details.get("reason"),
                        "note": note,
                        "by": actor_name,
                    }),
                },
            )
        )


async def get_payment_reconciliation(order_id: str, *, client: typing.Any = None) -> list[dict[str, typing.Any]]:
    """Return staff-facing payment reconciliation flags for an order, each
    with its resolution (resolvedAt/resolvedBy/resolutionNote), or None
    while it still needs action."""
    target_db = client or db
    logs = await target_db.activitylog.find_many(
        where={"orderId": order_id, "action": RECONCILIATION_FLAG_ACTION},
        order={"createdAt": "desc"},
    ) or []
    resolutions = await _reconciliation_resolutions(target_db, order_id) if logs else {}
    items: list[dict[str, typing.Any]] = []
    for log in logs:
        details = _parse_activity_details(getattr(log, "details", None))
        created_at = getattr(log, "createdAt", None)
        resolution = resolutions.get(str(getattr(log, "id", None))) or {}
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
            "createdAt": _iso(created_at),
            "resolvedAt": resolution.get("at"),
            "resolvedBy": resolution.get("by"),
            "resolutionNote": resolution.get("note"),
        })
    return items


async def _lock_order(client: typing.Any, order_id: str) -> None:
    """Row-lock the order for the rest of the transaction."""
    await client.query_raw('SELECT "id" FROM "orders" WHERE "id" = $1::uuid FOR UPDATE', order_id)


def _captured_paise(payment: typing.Any, outcome: typing.Optional[WebhookOutcome]) -> typing.Optional[int]:
    if outcome is not None and outcome.amount_paise is not None:
        return outcome.amount_paise
    amount = getattr(payment, "amount", None)
    return amount if isinstance(amount, int) else None


async def _flag_probe_amount_mismatch(client: typing.Any, payment: typing.Any, order: typing.Any) -> None:
    """A capture the gateway probe found for a different total than the
    order's current one: flag it for staff (once per payment) and alert."""
    gateway = getattr(payment, "gateway", None) or "gateway"
    order_status = str(getattr(order, "status", "") or "")
    order_number = getattr(order, "orderNumber", None) or payment.orderId
    captured_paise = _captured_paise(payment, None)
    expected_paise = _expected_order_total_paise(order)
    created = await _flag_payment_reconciliation(
        client,
        order_id=payment.orderId,
        payment=payment,
        gateway=gateway,
        reason="late_capture_amount_mismatch",
        instructions=(
            f"Captured amount ({captured_paise} paise) does not match current order total ({expected_paise} paise). "
            f"Order remains '{order_status}'; reconcile or issue a manual refund in {gateway}."
        ),
        order_status=order_status,
        amount_paise=captured_paise,
        expected_order_total_paise=expected_paise,
        refund_required=True,
    )
    if created:
        await _alert_staff_payment_issue(
            subject=f"[ACTION REQUIRED] Payment amount mismatch on order {order_number}",
            body=(
                f"Payment captured for order {order_number} ({payment.orderId}) does not match the current order total "
                f"(captured={captured_paise} paise vs expected={expected_paise} paise).\n"
                f"Order status remains '{order_status}'. Please review and reconcile or issue a manual refund.\n"
            ),
        )


def _pays_current_total(order: typing.Any, payment: typing.Any, outcome: typing.Optional[WebhookOutcome]) -> bool:
    """The capture is for the order's current total (unknown counts as yes:
    nothing to compare). An old checkout for an earlier quote total doesn't."""
    captured = _captured_paise(payment, outcome)
    expected = _expected_order_total_paise(order)
    return captured is None or expected is None or captured == expected


async def _refund_flagged_payment_ids(client: typing.Any, order_id: str) -> list[str]:
    """Payments on this order already flagged for staff to refund/reconcile."""
    logs = await client.activitylog.find_many(
        where={"orderId": order_id, "action": "payment_reconciliation_required"},
    ) or []
    ids = []
    for log in logs:
        payment_id = _parse_activity_details(getattr(log, "details", None)).get("paymentId")
        if payment_id:
            ids.append(str(payment_id))
    return ids


# Order statuses that mean the order is live and already paid for (or past
# needing payment). "refunded" is not one: money arriving there always needs
# a person.
_LIVE_PAID_STATUSES = ("paid", "confirmed", "in_production", "quality_check", "ready", "shipped", "delivered")


async def _settle_late_capture(
    client: typing.Any,
    provider: PaymentProvider,
    payment: typing.Any,
    outcome: WebhookOutcome,
) -> list[tuple[str, str]]:
    """A capture that found the order no longer in pending_payment (#489).

    Runs inside handle_webhook's transaction with its client, so every write
    here commits or rolls back with the payment row. Returns the staff alerts
    (subject, body) to send once the transaction has committed.

    paidAt is written only where this money pays for the order (#503). A
    capture flagged for a refund leaves the order unpaid: it doesn't unblock
    production, and the customer can still pay or decline the current quote.
    """
    # handle_webhook has locked the order row (_lock_order), so a second
    # capture for the same order sees this one's committed result.
    order = await client.order.find_unique(where={"id": payment.orderId})
    if not order:
        return []
    if payment.id in await _refund_flagged_payment_ids(client, payment.orderId):
        # Already handed to staff to refund or reconcile (by the gateway probe
        # or an earlier delivery): it never pays the order, and they were told.
        return []

    order_status = str(getattr(order, "status", "") or "")
    order_number = getattr(order, "orderNumber", None) or payment.orderId
    intent_id = getattr(payment, "intentId", None)
    captured_paise = _captured_paise(payment, outcome)
    expected_paise = _expected_order_total_paise(order)

    async def flag(reason: str, instructions: str, subject: str, body: str,
                   extra: typing.Optional[dict[str, typing.Any]] = None) -> list[tuple[str, str]]:
        created = await _flag_payment_reconciliation(
            client,
            order_id=payment.orderId,
            payment=payment,
            gateway=provider.name,
            reason=reason,
            instructions=instructions,
            order_status=order_status,
            amount_paise=captured_paise,
            expected_order_total_paise=expected_paise,
            gateway_payment_id=outcome.gateway_payment_id,
            event_id=outcome.event_id,
            refund_required=True,
            extra=extra,
        )
        # A flag already exists for this payment/event: staff were told once.
        return [(subject, body)] if created else []

    if order_status == "cancelled":
        return await flag(
            "late_capture_after_cancel",
            f"Order {order_number} is already cancelled. Do not fulfill; issue a manual refund in the "
            f"{provider.name} dashboard for paymentId={payment.id} (intentId={intent_id}).",
            f"[ACTION REQUIRED] Manual refund needed — late payment on cancelled order {order_number}",
            f"URGENT: Payment was captured for already-cancelled order {order_number} ({order.id}).\n"
            f"Automatic refunds are disabled for late captures; please issue a manual refund immediately.\n"
            f"paymentId={payment.id}, intentId={intent_id}, "
            f"gateway={provider.name}, gatewayPaymentId={outcome.gateway_payment_id}, amountPaise={captured_paise}.\n",
        )

    if order_status in _LIVE_PAID_STATUSES:
        # A payment already flagged for a refund (an old checkout captured
        # after a re-quote, #489) keeps its succeeded row but is not money
        # for this order: it must not make the real payment look like a
        # second one.
        flagged_ids = await _refund_flagged_payment_ids(client, payment.orderId)
        other_payment = await client.payment.find_first(
            where={
                "orderId": payment.orderId,
                "status": "succeeded",
                "id": {"not_in": [payment.id, *flagged_ids]},
            },
        )
        if other_payment is None:
            # This capture is the order's own payment, not a second one: the
            # gateway probe recorded it before the webhook, staff moved the order
            # on before the webhook arrived, or this is a concurrent redelivery
            # of the same event. Nothing to refund; record when it was paid.
            await _set_paid_at(client, payment.orderId)
            return []
        return await flag(
            "duplicate_capture_on_paid_order",
            f"A second/late payment was captured while order {order_number} is already in '{order_status}' status. "
            f"Verify in the {provider.name} dashboard and issue a manual refund if this is a duplicate capture.",
            f"[ACTION REQUIRED] Duplicate/late capture on {order_status} order {order_number}",
            f"A payment was captured for order {order_number} ({order.id}) while it is already '{order_status}'.\n"
            f"Please verify in {provider.name} and issue a manual refund if needed.\n"
            f"paymentId={payment.id}, intentId={intent_id}, amountPaise={captured_paise}.\n",
        )

    if order_status not in ("pending_payment", "quote_approved", "placed"):
        # refunded, or a state a capture shouldn't land on: never drop money
        # silently, hand it to a person.
        return await flag(
            "late_capture_review_required",
            f"Payment was captured on order {order_number} while it is '{order_status}'. "
            f"Verify it in the {provider.name} dashboard and refund or reconcile it.",
            f"[ACTION REQUIRED] Payment captured on {order_status} order {order_number}",
            f"Payment was captured for order {order_number} ({order.id}) while it is '{order_status}'.\n"
            f"paymentId={payment.id}, intentId={intent_id}, amountPaise={captured_paise}. Please review it.\n",
        )

    if captured_paise is not None and expected_paise is not None and captured_paise != expected_paise:
        return await flag(
            "late_capture_amount_mismatch",
            f"Captured amount ({captured_paise} paise) does not match current order total ({expected_paise} paise). "
            f"Order remains '{order_status}' and quote lines were not auto-accepted; reconcile or issue a manual refund in {provider.name}.",
            f"[ACTION REQUIRED] Payment amount mismatch on order {order_number}",
            f"Payment captured for order {order_number} ({order.id}) does not match the current order total "
            f"(captured={captured_paise} paise vs expected={expected_paise} paise).\n"
            f"Order status remains '{order_status}' and quote lines were NOT auto-accepted. Please review and reconcile or issue a manual refund.\n",
        )

    if order_status in ("pending_payment", "quote_approved"):
        if await _mark_order_paid(client, payment.orderId, [order_status]):
            return []
        return await flag(
            "late_capture_review_required",
            f"Payment was captured on order {order_number} but the order could not be marked paid. "
            f"Verify it in the {provider.name} dashboard and refund or reconcile it.",
            f"[ACTION REQUIRED] Payment captured on order {order_number} needs review",
            f"Payment was captured for order {order_number} ({order.id}) but the order could not be marked paid.\n"
            f"paymentId={payment.id}, intentId={intent_id}, amountPaise={captured_paise}. Please review it.\n",
        )

    # Late capture on a declined review order ('placed'): if a new quote has
    # already been re-sent (sent/viewed lines exist), never revive the old
    # declined checkout or mark the order paid with sent quote lines open.
    active_sent_lines = await client.quotelineitem.find_many(
        where={"orderId": payment.orderId, "status": {"in": ["sent", "viewed"]}},
    ) or []
    if any(getattr(line, "sentAt", None) is not None for line in active_sent_lines):
        return await flag(
            "late_capture_after_quote_resend",
            f"A payment from a previous checkout was captured after a new quote was re-sent on order {order_number}. "
            f"The order was NOT marked paid and the active quote lines remain sent; issue a manual refund in {provider.name} or reconcile with the customer.",
            f"[ACTION REQUIRED] Old checkout captured after quote re-send on order {order_number}",
            f"Payment was captured for order {order_number} ({order.id}) via an old checkout after a quote was re-sent.\n"
            f"Order remains 'placed' and quote lines remain 'sent'. Please review and issue a manual refund if needed.\n",
        )

    # Otherwise restore only the exact quote lines rejected by the corresponding
    # decline after checking transitions.
    decline_log = await client.activitylog.find_first(
        where={"orderId": payment.orderId,
               "action": {"in": ["quote_declined", "quote_rejected", "quote_recalled"]}},
        order={"createdAt": "desc"},
    )
    if decline_log is not None and getattr(decline_log, "action", None) == "quote_recalled":
        # Staff recalled the quote to revise it (#509 allows that from an
        # abandoned checkout). A capture on that checkout must not restore
        # an earlier round's declined lines or mark the order paid; staff
        # decide whether to keep the money or refund it.
        return await flag(
            "late_capture_review_required",
            f"A payment was captured on order {order_number} after its quote was recalled by staff. "
            f"The order was NOT marked paid. To keep it, record it with Record payment (use the gateway payment id as the reference); otherwise refund it in {provider.name}.",
            f"[ACTION REQUIRED] Payment captured after quote recall on order {order_number}",
            f"Payment was captured for order {order_number} ({order.id}) after staff recalled its quote.\n"
            f"Order remains 'placed'. paymentId={payment.id}, intentId={intent_id}, amountPaise={captured_paise}.\n",
        )
    declined_line_ids = _parse_declined_line_ids(decline_log)
    restorable_ids: list[str] = []
    if declined_line_ids:
        declined_lines = await client.quotelineitem.find_many(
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
        return await flag(
            "late_capture_review_required",
            f"Payment was captured on order {order_number} while status is 'placed', but the declined quote lines could not be safely auto-restored. "
            f"Verify the quote state and issue a manual refund in {provider.name} if needed.",
            f"[ACTION REQUIRED] Late payment captured on declined order {order_number}",
            f"Payment was captured for order {order_number} ({order.id}) while status is 'placed', "
            f"but the declined quote lines could not be safely auto-restored.\n"
            f"Please verify the order quote state and reconcile manually.\n",
            extra={"declinedLineIds": declined_line_ids},
        )

    moved = await _mark_order_paid(client, payment.orderId, ["placed"])
    if not moved:
        return await flag(
            "late_capture_review_required",
            f"Payment was captured on order {order_number} but the order could not be marked paid. "
            f"Verify it in the {provider.name} dashboard and refund or reconcile it.",
            f"[ACTION REQUIRED] Payment captured on order {order_number} needs review",
            f"Payment was captured for order {order_number} ({order.id}) but the order could not be marked paid.\n"
            f"paymentId={payment.id}, intentId={intent_id}, amountPaise={captured_paise}. Please review it.\n",
        )
    if moved:
        await client.quotelineitem.update_many(
            where={"id": {"in": restorable_ids}, "orderId": payment.orderId, "status": "rejected"},
            data=typing.cast(typing.Any, {"status": "accepted"}),
        )
    await client.activitylog.create(
        data=typing.cast(
            typing.Any,
            {
                "orderId": payment.orderId,
                "action": "late_payment_captured_after_decline",
                "details": Json({
                    "paymentId": payment.id,
                    "intentId": intent_id,
                    "gateway": provider.name,
                    "amountPaise": captured_paise,
                    "restoredLineIds": restorable_ids,
                    "previousOrderStatus": "placed",
                }),
            },
        )
    )
    return []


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
    # Paid means orders.paidAt (#503): the webhook writes it with the payment
    # in one transaction. A captured payment flagged for a refund (an old
    # checkout paid after a re-quote) leaves it unset and doesn't block this.
    from app.services.production_gate import is_paid
    order = await client.order.find_unique(where={"id": order_id})
    if order is not None and is_paid(order):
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

    captured_ids = await _check_pending_intents_captured(pending_payments, client=client)

    if close_for_decline:
        # A payment the probe just found captured is money in (flagged for
        # staff), not an open checkout: nothing to close or wait for.
        for p in [p for p in pending_payments if p.id not in captured_ids]:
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
                    f"Cannot decline quote right now: an active payment checkout session is still open and cannot be closed with the payment gateway. "
                    f"You can decline once it lapses, up to {max(1, _FRESH_INTENT_LOCK_SECONDS // 60)} minutes after the checkout was started.",
                )
