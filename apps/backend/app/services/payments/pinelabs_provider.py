"""
pinelabs_provider.py — PineLabsProvider(PaymentProvider). TEST MODE ONLY.

Added 2026-09-08 per Pavan: he already has a Pine Labs merchant account
and wants to validate the order -> intent -> webhook -> paid flow against
it before committing effort to a live Razorpay integration. Razorpay
(razorpay_provider.py) remains the actual production plan -- this exists
to test the *flow*, not to replace it.

Built on the real `pinelabs-python` SDK (Fern-generated, PyPI) rather than
hand-rolled HTTP calls -- installed and inspected its actual source
directly (apps/backend/.venv/Lib/site-packages/pinelabs/), not guessed
from docs alone. Every call shape below was verified LIVE against Pine
Labs' real UAT sandbox with the real test credentials (client_id and MID 
redacted — see Pine Labs sandbox dashboard for test credentials) on 2026-09-08:
  - Token bootstrap: confirmed working, POST {base_url}/api/auth/v1/token,
    real 200 response with a real access_token.
  - Order creation: confirmed working via the real SDK's
    `client.checkout.generate_checkout_link(...)`, produced a real
    order_id + redirect_url against the live sandbox.
  - Webhook signature: confirmed byte-for-byte via `pinelabs webhooks
    sign` (the official CLI) against a hand-computed HMAC in Python --
    not just read from docs, the two outputs were compared and matched
    exactly.

One thing NOT hand-rolled: the SDK's own `authentication.generate_token()`
is unusable for the bootstrap call specifically -- its client wrapper
unconditionally attaches `Authorization: Bearer <token>` to every request
(pinelabs/core/client_wrapper.py's get_headers(), no conditional), which
the auth server rejects with a 401 on the one call that has no token yet
to send. Confirmed this 401 empirically, then confirmed the real token
endpoint directly (bypassing the SDK for just this one bootstrap call)
works cleanly with no Authorization header at all. Every other real call
(order creation) goes through the genuine SDK, which is architecturally
right (bearer token already in hand by then, no quirk to work around).

One thing genuinely still unconfirmed: the exact top-level field name for
a webhook event's type (`type` is assumed -- the CLI's own docs example
for constructing a custom trigger payload used a bare {id, data} shape
without showing the type field's key explicitly). The event *values*
("payment.captured"/"payment.failed"/"payment.authorized"/
"payment.pending") ARE confirmed real, via `pinelabs webhooks events`.
_extract_event_type() checks the 2 most likely key names defensively
rather than assuming just one; if a real webhook delivery uses a
different key, only the "unrecognized -> ignored" branch is affected
(fails safe: worst case a real capture is missed, never a forged one
accepted -- the signature check happens first and independently).

Redirect-based checkout, not an embedded widget: generate_checkout_link
returns a `redirect_url` the customer's browser must navigate to (Pine
Labs' own hosted checkout page), unlike Razorpay's in-page Checkout.js
widget. A frontend integration (not yet built) would do
`window.location.href = client_config.redirectUrl` rather than opening a
modal -- this is a real UX difference between the two providers, not an
implementation detail to paper over.
"""

import base64
import hashlib
import hmac
import json
import logging
import os
import time
from typing import Mapping, Optional

import httpx
from fastapi import HTTPException, status
from pinelabs import Amount, AsyncPinelabsApi

from .base import PaymentIntent, PaymentProvider, WebhookOutcome
from app.api.core.errors import server_error

logger = logging.getLogger("uvicorn")

# pinelabs/environment.py's own PinelabsApiEnvironment enum only defines
# PRODUCTION -- UAT isn't a named environment in the SDK itself, so it's
# passed as an explicit base_url override instead (both confirmed real,
# production from the SDK source, UAT from a live login+order test).
_PRODUCTION_BASE_URL = "https://api.pluralpay.in"
_UAT_BASE_URL = "https://pluraluat.v2.pinepg.in"

# Module-level, not per-instance: get_provider() constructs a fresh
# PineLabsProvider on every call (base.py's docstring explains why that's
# fine -- cheap, no network I/O in __init__), so a cache living on self
# would never actually be reused. Keyed by client_id in case more than
# one ever exists. Refreshed a margin before expiry per Pine Labs' own
# guidance (their CLI docs: "refresh ~30 seconds before expires_in").
_token_cache: dict[str, tuple[str, float]] = {}
_TOKEN_REFRESH_MARGIN_SECONDS = 30


def _parse_expires_at(expires_at_iso: Optional[str]) -> float:
    """Real response shape confirmed live: expires_at is an ISO 8601
    string (e.g. "2026-09-08T11:57:20.004Z"), not a relative expires_in
    seconds count. Falls back to a conservative 5-minute assumption if the
    field is ever absent, rather than caching a token with no known
    expiry."""
    if not expires_at_iso:
        return time.time() + 300
    try:
        from datetime import datetime
        dt = datetime.fromisoformat(expires_at_iso.replace("Z", "+00:00"))
        return dt.timestamp()
    except ValueError:
        return time.time() + 300


class PineLabsProvider(PaymentProvider):
    name = "pinelabs"

    def __init__(self) -> None:
        client_id = os.environ.get("PINELABS_CLIENT_ID")
        client_secret = os.environ.get("PINELABS_CLIENT_SECRET")
        if not client_id or not client_secret:
            raise HTTPException(
                status.HTTP_503_SERVICE_UNAVAILABLE,
                "Pine Labs is not configured (PINELABS_CLIENT_ID/CLIENT_SECRET unset).",
            )
        self._client_id: str = client_id
        self._client_secret: str = client_secret
        # Deliberately not required here, unlike client_id/secret -- create_intent
        # doesn't need it at all, only parse_webhook does (checked there,
        # same separation Razorpay's own provider uses). Testing order
        # creation shouldn't be blocked on a webhook secret not existing yet.
        self._webhook_secret = os.environ.get("PINELABS_WEBHOOK_SECRET")
        self._base_url = os.environ.get("PINELABS_BASE_URL") or _UAT_BASE_URL

    async def _get_access_token(self) -> str:
        cached = _token_cache.get(self._client_id)
        if cached and cached[1] - _TOKEN_REFRESH_MARGIN_SECONDS > time.time():
            return cached[0]

        # Direct call, not the SDK's authentication.generate_token() --
        # see this module's own docstring for why (the SDK client wrapper
        # unconditionally attaches a Bearer header even to this bootstrap
        # call, which the auth server then 401s since there's no real
        # token yet to send).
        async with httpx.AsyncClient(timeout=15.0) as client:
            resp = await client.post(
                f"{self._base_url}/api/auth/v1/token",
                json={
                    "client_id": self._client_id,
                    "client_secret": self._client_secret,
                    "grant_type": "client_credentials",
                },
            )
        if resp.status_code != 200:
            raise HTTPException(
                status.HTTP_502_BAD_GATEWAY,
                f"Pine Labs auth failed ({resp.status_code}): {resp.text}",
            )
        body = resp.json()
        access_token = body.get("access_token")
        if not access_token:
            raise HTTPException(status.HTTP_502_BAD_GATEWAY, "Pine Labs auth response had no access_token.")

        _token_cache[self._client_id] = (access_token, _parse_expires_at(body.get("expires_at")))
        return access_token

    async def create_intent(self, *, order_id: str, amount_paise: int, receipt: str) -> PaymentIntent:
        access_token = await self._get_access_token()
        client = AsyncPinelabsApi(base_url=self._base_url, token=access_token)

        callback_url = None
        frontend_url = os.environ.get("FRONTEND_URL")
        if frontend_url:
            callback_url = f"{frontend_url.rstrip('/')}/orders?orderId={order_id}"

        try:
            link = await client.checkout.generate_checkout_link(
                merchant_order_reference=receipt,
                order_amount=Amount(value=amount_paise, currency="INR"),
                callback_url=callback_url,
            )
        except Exception:
            raise server_error(502, "Pine Labs order creation failed")

        if not link.order_id or not link.redirect_url:
            raise HTTPException(
                status.HTTP_502_BAD_GATEWAY,
                f"Pine Labs response missing order_id/redirect_url: {link}",
            )

        return PaymentIntent(
            intent_id=link.order_id,
            amount_paise=amount_paise,
            currency="INR",
            # Redirect-based, not a widget -- see module docstring. The
            # frontend does `window.location.href = redirectUrl`.
            client_config={"redirectUrl": link.redirect_url},
        )

    async def is_intent_captured(self, intent_id: str) -> bool:
        try:
            access_token = await self._get_access_token()
            client = AsyncPinelabsApi(base_url=self._base_url, token=access_token)
            resp = await client.orders.get_order_by_id(intent_id)
        except HTTPException:
            raise
        except Exception:
            raise server_error(502, "Unable to verify payment status with payment gateway")

        data = getattr(resp, "data", None)
        if not data:
            return False
        order_status = str(getattr(data, "status", "") or "").upper()
        if order_status in ("PROCESSED", "CAPTURED", "PAID"):
            return True
        payments = getattr(data, "payments", None) or []
        return any(
            str(getattr(p, "status", "") or "").upper() in ("PROCESSED", "CAPTURED", "SUCCEEDED")
            for p in payments
        )

    async def close_intent(self, intent_id: str) -> bool:
        # Pine Labs `orders.cancel_order` only applies to pre-authorized orders
        # (`pre_auth=true` after a payment authorization), not unpaid checkout links.
        return False

    async def refund_payment(
        self,
        *,
        intent_id: str,
        amount_paise: int,
        gateway_payment_id: Optional[str] = None,
        reason: Optional[str] = None,
    ) -> Optional[str]:
        try:
            access_token = await self._get_access_token()
            client = AsyncPinelabsApi(base_url=self._base_url, token=access_token)
            kwargs = {}
            if reason:
                kwargs["merchant_metadata"] = {"reason": reason[:100]}
            resp = await client.refunds.create_refund(
                order_id=intent_id,
                merchant_order_reference=f"refund-{intent_id}"[:50],
                order_amount=Amount(value=amount_paise, currency="INR"),
                **kwargs,
            )
            data = getattr(resp, "data", None)
            return getattr(data, "order_id", None) or getattr(resp, "order_id", None) or "submitted"
        except Exception as exc:
            logger.warning(f"Pine Labs refund failed for intent {intent_id}: {exc}")
            return None

    async def parse_webhook(self, raw_body: bytes, headers: Mapping[str, str]) -> WebhookOutcome:
        if not self._webhook_secret:
            raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, "Pine Labs webhook secret not configured.")

        webhook_id = headers.get("webhook-id", "")
        webhook_timestamp = headers.get("webhook-timestamp", "")
        webhook_signature = headers.get("webhook-signature", "")
        if not (webhook_id and webhook_timestamp and webhook_signature):
            raise HTTPException(status.HTTP_400_BAD_REQUEST, "Missing webhook signature headers.")

        body_str = raw_body.decode("utf-8")
        signed_content = f"{webhook_id}.{webhook_timestamp}.{body_str}"
        expected = base64.b64encode(
            hmac.new(base64.b64decode(self._webhook_secret), signed_content.encode(), hashlib.sha256).digest()
        ).decode()

        # Confirmed real format via `pinelabs webhooks sign`: a "v1,"
        # prefix before the base64 digest (Svix-style versioned
        # signature). Space-separated multiple values are Svix's own
        # convention for signing-secret rotation -- not confirmed present
        # here, but checking every candidate costs nothing and is
        # forward-compatible if Pine Labs ever adds it.
        provided = [s.split(",", 1)[-1] for s in webhook_signature.split()]
        if not any(hmac.compare_digest(expected, sig) for sig in provided):
            raise HTTPException(status.HTTP_400_BAD_REQUEST, "Invalid webhook signature.")

        event = json.loads(raw_body)
        event_id = event.get("id") or webhook_id
        event_type = _extract_event_type(event)

        if event_type not in ("payment.captured", "payment.failed"):
            return WebhookOutcome(intent_id="", event_id=event_id, result="ignored")

        order_id = _extract_order_id(event)
        if not order_id:
            return WebhookOutcome(intent_id="", event_id=event_id, result="ignored")

        data = event.get("data") or {}
        raw_amount = (data.get("order_amount") or {}).get("value")
        amount_paise = raw_amount if isinstance(raw_amount, int) else None
        result = "captured" if event_type == "payment.captured" else "failed"
        return WebhookOutcome(
            intent_id=order_id,
            event_id=event_id,
            result=result,
            amount_paise=amount_paise,
        )


def _extract_event_type(event: dict) -> str:
    """See module docstring: the exact top-level key is the one piece not
    directly confirmed. `type` is the standard name for this class of
    webhook envelope (and what Pine Labs' own `webhooks events` command
    lists its event catalogue by); `event` is checked as a fallback in
    case it follows Razorpay's naming instead."""
    return event.get("type") or event.get("event") or ""


def _extract_order_id(event: dict) -> Optional[str]:
    data = event.get("data") or {}
    return data.get("order_id") or event.get("order_id")
