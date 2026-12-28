from prisma.enums import ProjectStatus, QuoteStatus, OrderStatus

# Support Request (Project) transitions
VALID_PROJECT_TRANSITIONS = {
    ProjectStatus.configuring: {ProjectStatus.needs_help, ProjectStatus.ordered},
    ProjectStatus.needs_help: {ProjectStatus.in_review, ProjectStatus.cancelled},
    ProjectStatus.in_review: {
        ProjectStatus.waiting_for_customer,
        ProjectStatus.quoted,
        ProjectStatus.cancelled,
        ProjectStatus.closed,
    },
    ProjectStatus.waiting_for_customer: {ProjectStatus.in_review, ProjectStatus.cancelled, ProjectStatus.closed},
    ProjectStatus.quoted: {ProjectStatus.quote_accepted, ProjectStatus.quote_rejected, ProjectStatus.cancelled},
    ProjectStatus.quote_accepted: {ProjectStatus.ordered, ProjectStatus.cancelled},
    ProjectStatus.quote_rejected: {ProjectStatus.in_review, ProjectStatus.closed, ProjectStatus.cancelled},
    ProjectStatus.ordered: set(),
    ProjectStatus.closed: {ProjectStatus.in_review},
    ProjectStatus.cancelled: set(),
}

CUSTOMER_ALLOWED_PROJECT_TRANSITIONS = {
    (ProjectStatus.configuring, ProjectStatus.needs_help),
    (ProjectStatus.waiting_for_customer, ProjectStatus.in_review),
    (ProjectStatus.quoted, ProjectStatus.quote_accepted),
    (ProjectStatus.quoted, ProjectStatus.quote_rejected),
    (ProjectStatus.needs_help, ProjectStatus.cancelled),
    (ProjectStatus.waiting_for_customer, ProjectStatus.cancelled),
}

# Quote transitions
VALID_QUOTE_TRANSITIONS = {
    QuoteStatus.draft: {QuoteStatus.sent, QuoteStatus.cancelled},
    QuoteStatus.sent: {QuoteStatus.viewed, QuoteStatus.accepted, QuoteStatus.rejected, QuoteStatus.expired, QuoteStatus.cancelled},
    QuoteStatus.viewed: {QuoteStatus.accepted, QuoteStatus.rejected, QuoteStatus.expired, QuoteStatus.cancelled},
    QuoteStatus.accepted: set(),
    QuoteStatus.rejected: set(),
    QuoteStatus.expired: set(),
    QuoteStatus.cancelled: set(),
}

CUSTOMER_ALLOWED_QUOTE_TRANSITIONS = {
    (QuoteStatus.sent, QuoteStatus.viewed),
    (QuoteStatus.sent, QuoteStatus.accepted),
    (QuoteStatus.sent, QuoteStatus.rejected),
    (QuoteStatus.viewed, QuoteStatus.accepted),
    (QuoteStatus.viewed, QuoteStatus.rejected),
}

# Order transitions
VALID_ORDER_TRANSITIONS = {
    OrderStatus.model_confirmed: {OrderStatus.pending_payment, OrderStatus.paid, OrderStatus.placed, OrderStatus.cancelled, OrderStatus.quote_approved},
    OrderStatus.quote_approved: {OrderStatus.pending_payment, OrderStatus.paid, OrderStatus.confirmed, OrderStatus.cancelled},
    OrderStatus.pending_payment: {OrderStatus.paid, OrderStatus.cancelled},
    OrderStatus.paid: {OrderStatus.confirmed, OrderStatus.in_production, OrderStatus.cancelled, OrderStatus.refunded},
    OrderStatus.placed: {OrderStatus.confirmed, OrderStatus.in_production, OrderStatus.cancelled, OrderStatus.pending_payment, OrderStatus.paid, OrderStatus.quote_approved},
    OrderStatus.confirmed: {OrderStatus.in_production, OrderStatus.cancelled, OrderStatus.refunded},
    OrderStatus.in_production: {OrderStatus.quality_check, OrderStatus.cancelled, OrderStatus.refunded},
    OrderStatus.quality_check: {OrderStatus.ready, OrderStatus.in_production, OrderStatus.cancelled},
    OrderStatus.ready: {OrderStatus.shipped, OrderStatus.cancelled},
    OrderStatus.shipped: {OrderStatus.delivered},
    OrderStatus.delivered: set(),
    OrderStatus.cancelled: set(),
    OrderStatus.refunded: set(),
}

def validate_support_request_transition(current: ProjectStatus, target: ProjectStatus, is_customer: bool = False):
    if target not in VALID_PROJECT_TRANSITIONS.get(current, set()):
        raise ValueError(f"Invalid transition from {current} to {target}")
    if is_customer and (current, target) not in CUSTOMER_ALLOWED_PROJECT_TRANSITIONS:
        raise ValueError(f"Customer not authorized to transition from {current} to {target}")

def validate_quote_transition(
    current: QuoteStatus,
    target: QuoteStatus,
    is_customer: bool = False,
    *,
    allow_accepted_decline: bool = False,
    allow_rejected_restore: bool = False,
):
    if allow_accepted_decline and current == QuoteStatus.accepted and target == QuoteStatus.rejected:
        return
    if allow_rejected_restore and current == QuoteStatus.rejected and target == QuoteStatus.accepted:
        return
    if target not in VALID_QUOTE_TRANSITIONS.get(current, set()):
        raise ValueError(f"Invalid quote transition from {current} to {target}")
    if is_customer and (current, target) not in CUSTOMER_ALLOWED_QUOTE_TRANSITIONS:
        raise ValueError(f"Customer not authorized to transition quote from {current} to {target}")

def validate_order_transition(current: OrderStatus, target: OrderStatus, is_customer: bool = False):
    if target not in VALID_ORDER_TRANSITIONS.get(current, set()):
        raise ValueError(f"Invalid order transition from {current} to {target}")
    if is_customer:
        raise ValueError("Customers cannot directly transition orders")


def resolve_quote_decline_order_status(current: OrderStatus, review_before_payment: bool) -> OrderStatus:
    """Return the valid post-decline OrderStatus for an unpaid quote-backed order.

    Only orders still before payment capture (`placed`, `quote_approved`,
    `pending_payment`) may decline their quote. Review-before-payment orders
    revert to `placed` (entering `quote_rejected` for revision/cancellation),
    while standalone quote-created orders are cancelled cleanly.
    """
    if current == OrderStatus.placed:
        return OrderStatus.placed
    if current in (OrderStatus.quote_approved, OrderStatus.pending_payment):
        return OrderStatus.placed if review_before_payment else OrderStatus.cancelled
    raise ValueError(f"Cannot decline quote for order in '{current.value}' status")


# An order production_gate.production_block_reason() blocks (any unpaid
# order: review, card/UPI, and since #479 bank transfer / Pay Later; those
# last two can go only through Send to Production with a reason, never
# from this menu) can't be moved toward the factory
# from the status menu either, from any state before it (#390, #535, #545).
# That includes Confirmed: orders reached it unpaid before #535 was fixed, and
# In Production from there could then never be sent. A paid order is not
# blocked, whatever its status, the same as Send to Production.
_BEFORE_PRODUCTION_STATES = {
    OrderStatus.placed, OrderStatus.quote_approved, OrderStatus.model_confirmed, OrderStatus.confirmed,
}
_NEEDS_PAYMENT_FIRST = {OrderStatus.confirmed, OrderStatus.in_production}


def allowed_next_order_statuses(
    current, *, production_blocked: bool = False, pickup: bool = False, sent: bool = False,
) -> list:
    """The statuses staff may move an order to from `current` (#377), in the
    lifecycle order of the OrderStatus enum. Unknown states allow nothing.
    `production_blocked`: production_block_reason(order) is not None.
    `pickup`: the customer collects it, so a ready order can go straight to
    delivered (it was forced through "shipped", and the customer was told so).
    `sent`: orders.sentToProductionAt is set, so the handoff is already recorded."""
    try:
        state = OrderStatus(str(getattr(current, "value", current)))
    except ValueError:
        return []
    allowed = set(VALID_ORDER_TRANSITIONS.get(state, set()))
    if pickup and state == OrderStatus.ready:
        allowed.add(OrderStatus.delivered)
    if production_blocked and state in _BEFORE_PRODUCTION_STATES:
        allowed -= _NEEDS_PAYMENT_FIRST
    # "Paid" comes from the gateway webhook or from recording a payment
    # (POST .../payments/manual: amount, reference, who), never from the
    # status menu, which marked orders paid with no record (2026-10-23).
    allowed.discard(OrderStatus.paid)
    # "Quote Approved" comes from customer quote acceptance, never from
    # the staff status dropdown menu.
    allowed.discard(OrderStatus.quote_approved)
    # "In Production" comes only from Send to Production
    # (POST .../send-to-production), which records the handoff: it sets
    # sentToProductionAt and logs who sent it (and emails production when an
    # address is set). Set from this menu, none of that happened and Send to
    # Production then refused the order. "paid" isn't in
    # _BEFORE_PRODUCTION_STATES but is before production too.
    # quality_check -> in_production stays: that's rework after a failed QC,
    # on an order that was already sent. So is an order already sent but
    # left at an earlier status (sent unpaid at pending_payment before #479,
    # then paid; sent at paid before #169): Send to Production refuses it,
    # so the menu is its only way into production.
    if not sent and (state in _BEFORE_PRODUCTION_STATES or state == OrderStatus.paid):
        allowed.discard(OrderStatus.in_production)
    return [s.value for s in OrderStatus if s in allowed]


# ─────────────────────────────────────────────────────────────────────────────
# Lifecycle Data Invariant Validators (Issue #320 Policy Enforcement)
# ─────────────────────────────────────────────────────────────────────────────

def validate_upload_invariants(data: dict, target_status: str) -> None:
    """Enforces Category B invariant on UploadedFile transitions.
    When reaching 'ready', geometry metrics must be non-null and physically valid.
    """
    st = str(target_status).lower()
    if st == "ready":
        required_geometry = [
            "volumeMm3",
            "surfaceAreaMm2",
            "boundingBoxX",
            "boundingBoxY",
            "boundingBoxZ",
            "triangleCount",
            "isManifold",
        ]
        missing = []
        for field_name in required_geometry:
            val = data.get(field_name)
            if val is None:
                missing.append(field_name)
        if missing:
            raise ValueError(
                f"UploadedFile cannot transition to 'ready' with missing geometry metrics: {', '.join(missing)}"
            )


def validate_quote_invariants(data: dict, target_status: QuoteStatus | str) -> None:
    """Enforces Category B invariant on QuoteLineItem transitions."""
    st = getattr(target_status, "value", target_status)
    if st == "sent":
        if not data.get("sentAt"):
            raise ValueError("QuoteLineItem cannot transition to 'sent' without 'sentAt' timestamp")
        if not data.get("sentById"):
            raise ValueError("QuoteLineItem cannot transition to 'sent' without 'sentById' actor")
        calc_price = data.get("calculatedPrice")
        if calc_price is None or calc_price < 0:
            raise ValueError("QuoteLineItem cannot transition to 'sent' without a valid non-negative 'calculatedPrice'")
    elif st == "accepted":
        calc_price = data.get("calculatedPrice")
        if calc_price is None or calc_price < 0:
            raise ValueError("QuoteLineItem cannot transition to 'accepted' without a valid 'calculatedPrice'")


def validate_order_invariants(
    order_data: dict,
    target_status: OrderStatus | str,
    customer_data: dict | None = None,
    items: list | None = None,
) -> None:
    """Enforces Category B invariants on Order transitions."""
    st = getattr(target_status, "value", target_status)

    # Orders progressing past initial configurator model confirmation require a customer identity
    committed_statuses = {
        "placed",
        "confirmed",
        "quote_approved",
        "in_production",
        "quality_check",
        "ready",
        "shipped",
        "delivered",
        "paid",
    }

    if st in committed_statuses:
        customer_id = order_data.get("customerId")
        if not customer_id and not customer_data:
            raise ValueError(
                f"Order cannot transition to '{st}' without an attached customerId or customer record"
            )

        if customer_data:
            c_name = customer_data.get("name") or customer_data.get("fullName")
            c_email = customer_data.get("email")
            c_phone = customer_data.get("phone")
            if not c_name or not str(c_name).strip():
                raise ValueError(f"Order cannot transition to '{st}': customer name is required")
            if not c_email or not str(c_email).strip():
                raise ValueError(f"Order cannot transition to '{st}': customer email is required")
            if not c_phone or not str(c_phone).strip():
                raise ValueError(f"Order cannot transition to '{st}': customer phone is required")

            delivery_method = order_data.get("deliveryMethod")
            if delivery_method in ("standard", "express", "courier"):
                for addr_field in ("address", "city", "state", "pincode"):
                    val = customer_data.get(addr_field)
                    if not val or not str(val).strip():
                        raise ValueError(
                            f"Order cannot transition to '{st}' with deliveryMethod='{delivery_method}': "
                            f"customer '{addr_field}' is required"
                        )

    if st == "shipped":
        delivery_method = order_data.get("deliveryMethod")
        if delivery_method != "pickup":
            tracking = order_data.get("trackingNumber")
            if not tracking or not str(tracking).strip():
                raise ValueError(
                    "Order cannot transition to 'shipped' without a non-empty trackingNumber (unless pickup)"
                )

    if st == "delivered":
        delivered_at = order_data.get("deliveredAt")
        if not delivered_at:
            raise ValueError("Order cannot transition to 'delivered' without a valid 'deliveredAt' timestamp")


def validate_payment_invariants(payment_data: dict, target_status: str) -> None:
    """Enforces Category A/B invariants on Payment transitions."""
    st = str(target_status).lower()
    if st == "succeeded":
        for req_field in ("gateway", "intentId", "orderId"):
            val = payment_data.get(req_field)
            if not val or not str(val).strip():
                raise ValueError(f"Payment cannot transition to 'succeeded' without '{req_field}'")
        amount = payment_data.get("amount")
        if amount is None or amount <= 0:
            raise ValueError("Payment cannot transition to 'succeeded' with non-positive amount")

