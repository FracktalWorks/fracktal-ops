"""
constants.py — Notification workflow constants, event catalog, channels, and statuses.
Issue #307: Durable Notification Workflow
"""

# Supported Event Types
EVENT_ORDER_CREATED = "order.created"
EVENT_ORDER_SUBMITTED_FOR_REVIEW = "order.submitted_for_review"
EVENT_PAYMENT_SUCCEEDED = "payment.succeeded"
EVENT_PAYMENT_FAILED = "payment.failed"
EVENT_QUOTE_CREATED = "quote.created"
EVENT_QUOTE_SENT = "quote.sent"
EVENT_QUOTE_ACCEPTED = "quote.accepted"
EVENT_QUOTE_REJECTED = "quote.rejected"
EVENT_ORDER_STATUS_CHANGED = "order.status_changed"
EVENT_ORDER_SHIPPED = "order.shipped"
EVENT_ORDER_DELIVERED = "order.delivered"
EVENT_ORDER_CANCELLED = "order.cancelled"
EVENT_ORDER_REFUNDED = "order.refunded"
EVENT_PROJECT_HELP_REQUESTED = "project.help_requested"
EVENT_PRODUCTION_HANDOFF_SENT = "production.handoff_sent"
EVENT_PRODUCTION_HANDOFF_FAILED = "production.handoff_failed"
EVENT_MANUAL_REVIEW_REQUIRED = "manual_review.required"
EVENT_DFM_FAILED = "dfm.failed"
EVENT_DFM_MANUAL_REVIEW = "dfm.manual_review"
EVENT_SLICER_FAILED = "slicer.failed"
EVENT_SLICER_MANUAL_REVIEW = "slicer.manual_review"

SUPPORTED_EVENT_TYPES = {
    EVENT_ORDER_CREATED,
    EVENT_ORDER_SUBMITTED_FOR_REVIEW,
    EVENT_PAYMENT_SUCCEEDED,
    EVENT_PAYMENT_FAILED,
    EVENT_QUOTE_CREATED,
    EVENT_QUOTE_SENT,
    EVENT_QUOTE_ACCEPTED,
    EVENT_QUOTE_REJECTED,
    EVENT_ORDER_STATUS_CHANGED,
    EVENT_ORDER_SHIPPED,
    EVENT_ORDER_DELIVERED,
    EVENT_ORDER_CANCELLED,
    EVENT_ORDER_REFUNDED,
    EVENT_PROJECT_HELP_REQUESTED,
    EVENT_PRODUCTION_HANDOFF_SENT,
    EVENT_PRODUCTION_HANDOFF_FAILED,
    EVENT_MANUAL_REVIEW_REQUIRED,
    EVENT_DFM_FAILED,
    EVENT_DFM_MANUAL_REVIEW,
    EVENT_SLICER_FAILED,
    EVENT_SLICER_MANUAL_REVIEW,
}

# Channels
CHANNEL_IN_APP = "in_app"
CHANNEL_EMAIL = "email"
CHANNEL_SLACK = "slack"

SUPPORTED_CHANNELS = {
    CHANNEL_IN_APP,
    CHANNEL_EMAIL,
    CHANNEL_SLACK,
}

# Delivery Statuses
STATUS_PENDING = "pending"
STATUS_PROCESSING = "processing"
STATUS_SENT = "sent"
STATUS_LOGGED_ONLY = "logged_only"
STATUS_DELIVERED = "delivered"
STATUS_FAILED = "failed"
STATUS_DEAD_LETTER = "dead_letter"
STATUS_SKIPPED = "skipped"

SUPPORTED_DELIVERY_STATUSES = {
    STATUS_PENDING,
    STATUS_PROCESSING,
    STATUS_SENT,
    STATUS_LOGGED_ONLY,
    STATUS_DELIVERED,
    STATUS_FAILED,
    STATUS_DEAD_LETTER,
    STATUS_SKIPPED,
}

# Categories
CATEGORY_ORDER = "order"
CATEGORY_QUOTE = "quote"
CATEGORY_PAYMENT = "payment"
CATEGORY_PROJECT = "project"
CATEGORY_PRODUCTION = "production"
CATEGORY_REVIEW = "review"
CATEGORY_SYSTEM = "system"

# Customer visible events (can generate customer recipient notifications)
CUSTOMER_FACING_EVENTS = {
    EVENT_ORDER_CREATED,
    EVENT_ORDER_SUBMITTED_FOR_REVIEW,
    EVENT_PAYMENT_SUCCEEDED,
    EVENT_PAYMENT_FAILED,
    EVENT_QUOTE_SENT,
    EVENT_QUOTE_ACCEPTED,
    EVENT_QUOTE_REJECTED,
    EVENT_ORDER_STATUS_CHANGED,
    EVENT_ORDER_SHIPPED,
    EVENT_ORDER_DELIVERED,
    EVENT_ORDER_CANCELLED,
    EVENT_ORDER_REFUNDED,
    EVENT_PROJECT_HELP_REQUESTED,
    EVENT_MANUAL_REVIEW_REQUIRED,
}

# Internal only events (never sent to customers)
INTERNAL_ONLY_EVENTS = {
    EVENT_PRODUCTION_HANDOFF_SENT,
    EVENT_PRODUCTION_HANDOFF_FAILED,
    EVENT_DFM_FAILED,
    EVENT_DFM_MANUAL_REVIEW,
    EVENT_SLICER_FAILED,
    EVENT_SLICER_MANUAL_REVIEW,
}

# Retry Configuration
# Attempt 1: immediate
# Attempt 2: 1 minute (60s)
# Attempt 3: 5 minutes (300s)
# Attempt 4: 30 minutes (1800s)
# After attempt 4: dead_letter
MAX_DELIVERY_ATTEMPTS = 4
MAX_EVENT_ATTEMPTS = MAX_DELIVERY_ATTEMPTS
RETRY_DELAYS_SECONDS = {
    1: 60,      # After attempt 1 fails, wait 60s for attempt 2
    2: 300,     # After attempt 2 fails, wait 300s for attempt 3
    3: 1800,    # After attempt 3 fails, wait 1800s for attempt 4
}
