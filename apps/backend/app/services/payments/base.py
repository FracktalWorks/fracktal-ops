"""
base.py — the PaymentProvider interface every gateway implements.

Deliberately small (Interface Segregation): a caller only ever needs to
create an intent and turn a webhook into a gateway-neutral outcome.
Everything else (which gateway is active, the actual DB/Order update
business logic) lives in service.py and depends on this abstraction, not
on any concrete provider (Dependency Inversion) -- adding a third gateway
later means one new class here, zero changes to service.py or the routes.
"""

from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from typing import Any, Literal, Mapping, Optional


@dataclass(frozen=True)
class PaymentIntent:
    """What a caller needs after creating an intent -- intent_id/amount/
    currency are gateway-neutral (service.py persists these onto the
    Payment row directly); client_config is an opaque, gateway-specific
    dict merged verbatim into the API response the frontend widget reads
    (e.g. Razorpay's Checkout.js needs {keyId}, a different widget might
    need a redirect URL instead) -- the route layer never inspects it."""
    intent_id: str
    amount_paise: int
    currency: str
    client_config: dict[str, Any] = field(default_factory=dict)


WebhookResult = Literal["captured", "failed", "ignored"]


@dataclass(frozen=True)
class WebhookOutcome:
    """intent_id/event_id are empty strings for a genuinely "ignored"
    outcome (an event type this provider doesn't act on, or a payload
    missing the fields needed to look anything up) -- service.py treats
    an ignored outcome as a no-op before ever touching intent_id, so an
    empty value there is never actually used as a lookup key."""
    intent_id: str
    event_id: str | None
    result: WebhookResult
    amount_paise: Optional[int] = None
    gateway_payment_id: Optional[str] = None


class PaymentProvider(ABC):
    """One instance per request is expected (see service.py's registry) --
    providers are cheap to construct (env var reads only, no network I/O
    in __init__) and reading env vars fresh per call avoids ever serving
    a stale provider instance across a config change."""

    #: Must match the exact string stored in Payment.gateway for every
    #: intent this provider creates -- service.py's webhook lookup
    #: (`find_first(where={"intentId": ..., "gateway": provider.name})`)
    #: depends on this being consistent between create_intent and
    #: parse_webhook, for the same provider, always.
    name: str

    @abstractmethod
    async def create_intent(self, *, order_id: str, amount_paise: int, receipt: str) -> PaymentIntent:
        """Create a payment intent for `amount_paise` (already computed
        and validated by the caller). Raise HTTPException on any gateway-
        side failure (auth/config missing -> 503, gateway rejected the
        request -> 502) -- service.py does not catch or reinterpret
        exceptions from this method, it lets them propagate as-is."""
        ...

    async def reuse_intent(self, intent_id: str, *, amount_paise: int) -> Optional[PaymentIntent]:
        """Rebuild the client-facing PaymentIntent for an intent this
        provider already created, so a retried checkout reuses it instead
        of opening a duplicate (#208). Return None when the gateway can't
        re-open an existing intent (e.g. a redirect link whose URL we don't
        store) -- the caller then creates a fresh intent and a new Payment
        row, leaving the old row in place so a late webhook for the old
        intent still matches."""
        return None

    async def is_intent_captured(self, intent_id: str) -> bool:
        """Query the gateway directly to confirm whether `intent_id` has
        already captured payment (e.g. before a webhook delivery settles).
        Providers should fail closed (raise HTTPException) if the gateway
        cannot be reached to verify."""
        return False

    async def close_intent(self, intent_id: str) -> bool:
        """Attempt to cancel or expire an unpaid gateway intent so it cannot
        accept payment after a decline or re-quote. Returns True only when the
        gateway confirms the intent can no longer be paid; returns False when
        the provider does not support closing unpaid intents."""
        return False

    async def refund_payment(
        self,
        *,
        intent_id: str,
        amount_paise: int,
        gateway_payment_id: Optional[str] = None,
        reason: Optional[str] = None,
    ) -> Optional[str]:
        """Submit a full refund for a captured payment (for late payments
        captured after order cancellation). Returns the gateway refund id if
        submitted, or None if unavailable or rejected."""
        return None

    @abstractmethod
    async def parse_webhook(self, raw_body: bytes, headers: Mapping[str, str]) -> WebhookOutcome:
        """Verify the request is genuinely from this gateway (raise
        HTTPException(400) on a bad/missing signature -- never return an
        outcome for an unverified payload) and translate a verified event
        into a gateway-neutral outcome. Return result="ignored" for any
        event type this provider doesn't act on (e.g. Razorpay's
        payment.authorized) or a payload missing the fields needed to
        look up the Payment row -- this is a normal, expected outcome for
        many real webhook deliveries, not an error."""
        ...
