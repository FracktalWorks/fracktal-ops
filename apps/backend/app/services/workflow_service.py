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
    OrderStatus.model_confirmed: {OrderStatus.pending_payment, OrderStatus.paid, OrderStatus.placed, OrderStatus.cancelled},
    OrderStatus.quote_approved: {OrderStatus.pending_payment, OrderStatus.paid, OrderStatus.confirmed, OrderStatus.cancelled},
    OrderStatus.pending_payment: {OrderStatus.paid, OrderStatus.cancelled},
    OrderStatus.paid: {OrderStatus.confirmed, OrderStatus.in_production, OrderStatus.cancelled, OrderStatus.refunded},
    OrderStatus.placed: {OrderStatus.confirmed, OrderStatus.in_production, OrderStatus.cancelled, OrderStatus.pending_payment, OrderStatus.paid},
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

def validate_quote_transition(current: QuoteStatus, target: QuoteStatus, is_customer: bool = False):
    if target not in VALID_QUOTE_TRANSITIONS.get(current, set()):
        raise ValueError(f"Invalid quote transition from {current} to {target}")
    if is_customer and (current, target) not in CUSTOMER_ALLOWED_QUOTE_TRANSITIONS:
        raise ValueError(f"Customer not authorized to transition quote from {current} to {target}")

def validate_order_transition(current: OrderStatus, target: OrderStatus, is_customer: bool = False):
    if target not in VALID_ORDER_TRANSITIONS.get(current, set()):
        raise ValueError(f"Invalid order transition from {current} to {target}")
    if is_customer:
        raise ValueError("Customers cannot directly transition orders")


# Review before payment (#390): staff quote the order, the customer pays, and
# only then does it go to the factory. Until it is paid, these are off limits
# from the pre-payment states (paid -> confirmed/in_production stays open).
_PRE_PAYMENT_STATES = {OrderStatus.placed, OrderStatus.quote_approved, OrderStatus.model_confirmed}
_NEEDS_PAYMENT_FIRST = {OrderStatus.confirmed, OrderStatus.in_production}


def allowed_next_order_statuses(current, review_before_payment: bool = False) -> list:
    """The statuses staff may move an order to from `current` (#377), in the
    lifecycle order of the OrderStatus enum. Unknown states allow nothing."""
    try:
        state = OrderStatus(str(getattr(current, "value", current)))
    except ValueError:
        return []
    allowed = set(VALID_ORDER_TRANSITIONS.get(state, set()))
    if review_before_payment and state in _PRE_PAYMENT_STATES:
        allowed -= _NEEDS_PAYMENT_FIRST
    # "Paid" comes from the gateway webhook or from recording a payment
    # (POST .../payments/manual: amount, reference, who), never from the
    # status menu, which marked orders paid with no record (2026-10-23).
    allowed.discard(OrderStatus.paid)
    return [s.value for s in OrderStatus if s in allowed]
