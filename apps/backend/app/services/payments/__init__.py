"""
app.services.payments — payment gateway integration.

Public surface for the rest of the app: create_payment_intent/
handle_webhook/is_gateway_method (service.py's orchestration, provider-
neutral) and get_provider (for anything that needs the active provider
directly, e.g. the webhook route resolving which one a URL names).
Route/other-service code should import from this package, never reach
into razorpay_provider.py/pinelabs_provider.py directly -- those are
implementation detail behind the PaymentProvider interface (base.py).
"""

from .base import PaymentIntent, PaymentProvider, WebhookOutcome
from .service import (
    create_payment_intent,
    get_provider,
    handle_webhook,
    is_gateway_method,
    verify_no_captured_payment,
)

__all__ = [
    "PaymentIntent",
    "PaymentProvider",
    "WebhookOutcome",
    "create_payment_intent",
    "get_provider",
    "handle_webhook",
    "is_gateway_method",
    "verify_no_captured_payment",
]
