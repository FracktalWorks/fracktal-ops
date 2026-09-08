"""
pinelabs_provider.py — PineLabsProvider(PaymentProvider). TEST MODE ONLY.

Added 2026-09-08 per Pavan: he already has a Pine Labs merchant account
and wants to validate the order -> intent -> webhook -> paid flow against
it before committing effort to a live Razorpay integration. Razorpay
(razorpay_provider.py) remains the actual production plan -- this exists
to test the *flow*, not to replace it.

*** UNVERIFIED AGAINST REAL PINE LABS API DOCS -- READ BEFORE TRUSTING ***
Razorpay's provider was refactored from code that was already traced
directly from their official Python SDK in this repo -- every call shape
there was confirmed, not guessed. Pine Labs has no such prior art here,
and their online-payment product has been restructured/rebranded across
different product lines (POS-terminal integration vs. hosted-checkout are
genuinely different APIs with different auth/signing schemes). What
follows is a structurally-correct scaffold built on the standard OAuth2
client-credentials pattern implied by having a client_id/client_secret/MID
triple -- it satisfies the PaymentProvider interface correctly and will
plug into the rest of the app with zero other changes once confirmed, but
three things specifically need verification against your actual Pine
Labs dashboard/API docs before a real test transaction:
  1. PINELABS_BASE_URL and the exact path/field names below (marked inline)
  2. The webhook signature scheme (assumed here: HMAC-SHA256 over the raw
     body using the client secret, hex digest, header name
     "x-pinelabs-signature" -- a common default, not confirmed)
  3. Which fields the webhook payload actually carries for intent id /
     outcome -- the parsing below is a best guess at a conventional shape

Getting (1)/(2) wrong fails loudly (a 502 from create_intent, or a 400 on
every webhook) rather than silently -- there is no code path here that
treats an unverified assumption as a successful payment.
"""

import hashlib
import hmac
import json
import os
from typing import Mapping

import httpx
from fastapi import HTTPException, status

from .base import PaymentIntent, PaymentProvider, WebhookOutcome


class PineLabsProvider(PaymentProvider):
    name = "pinelabs"

    def __init__(self) -> None:
        self._client_id = os.environ.get("PINELABS_CLIENT_ID")
        self._client_secret = os.environ.get("PINELABS_CLIENT_SECRET")
        self._mid = os.environ.get("PINELABS_MID")
        self._base_url = (os.environ.get("PINELABS_BASE_URL") or "").rstrip("/")
        if not all([self._client_id, self._client_secret, self._mid, self._base_url]):
            raise HTTPException(
                status.HTTP_503_SERVICE_UNAVAILABLE,
                "Pine Labs is not configured (PINELABS_CLIENT_ID/CLIENT_SECRET/MID/BASE_URL unset).",
            )

    async def _get_access_token(self, client: httpx.AsyncClient) -> str:
        # UNVERIFIED: path + grant param names. OAuth2 client-credentials
        # is the standard shape for a client_id/client_secret pair; the
        # exact endpoint is Pine Labs-specific.
        resp = await client.post(
            f"{self._base_url}/oauth/token",
            data={
                "grant_type": "client_credentials",
                "client_id": self._client_id,
                "client_secret": self._client_secret,
            },
        )
        if resp.status_code != 200:
            raise HTTPException(
                status.HTTP_502_BAD_GATEWAY,
                f"Pine Labs auth failed ({resp.status_code}): {resp.text}",
            )
        token = resp.json().get("access_token")
        if not token:
            raise HTTPException(status.HTTP_502_BAD_GATEWAY, "Pine Labs auth response had no access_token.")
        return token

    async def create_intent(self, *, order_id: str, amount_paise: int, receipt: str) -> PaymentIntent:
        async with httpx.AsyncClient(timeout=15.0) as client:
            token = await self._get_access_token(client)

            # UNVERIFIED: path + request field names/shape.
            resp = await client.post(
                f"{self._base_url}/v1/order",
                headers={"Authorization": f"Bearer {token}"},
                json={
                    "merchantId": self._mid,
                    "amount": amount_paise,
                    "currency": "INR",
                    "referenceId": receipt,
                },
            )
            if resp.status_code not in (200, 201):
                raise HTTPException(
                    status.HTTP_502_BAD_GATEWAY,
                    f"Pine Labs order creation failed ({resp.status_code}): {resp.text}",
                )
            body = resp.json()

        # UNVERIFIED: response field name for the intent/order id, and
        # whatever the actual widget/redirect flow needs the frontend to
        # receive (client_config is opaque past this point -- the route
        # layer just forwards it, see base.py's PaymentIntent docstring).
        intent_id = body.get("orderId") or body.get("id")
        if not intent_id:
            raise HTTPException(status.HTTP_502_BAD_GATEWAY, f"Pine Labs response had no order id: {body}")

        return PaymentIntent(
            intent_id=intent_id,
            amount_paise=amount_paise,
            currency="INR",
            client_config={"merchantId": self._mid, "raw": body},
        )

    async def parse_webhook(self, raw_body: bytes, headers: Mapping[str, str]) -> WebhookOutcome:
        # UNVERIFIED: header name and signing scheme (HMAC-SHA256 over the
        # raw body, hex digest, is the common default assumed here).
        signature = headers.get("x-pinelabs-signature", "")
        expected = hmac.new(self._client_secret.encode(), raw_body, hashlib.sha256).hexdigest()
        if not signature or not hmac.compare_digest(signature, expected):
            raise HTTPException(status.HTTP_400_BAD_REQUEST, "Invalid webhook signature.")

        event = json.loads(raw_body)
        event_id = event.get("id") or event.get("eventId")

        # UNVERIFIED: actual event-type/status vocabulary and payload
        # shape -- assumed a top-level "status" field with SUCCESS/FAILED
        # values and an "orderId" matching create_intent's intent_id.
        event_status = (event.get("status") or "").upper()
        intent_id = event.get("orderId") or event.get("id")
        if not intent_id or event_status not in ("SUCCESS", "FAILED", "CAPTURED", "FAILURE"):
            return WebhookOutcome(intent_id="", event_id=event_id, result="ignored")

        result = "captured" if event_status in ("SUCCESS", "CAPTURED") else "failed"
        return WebhookOutcome(intent_id=intent_id, event_id=event_id, result=result)
