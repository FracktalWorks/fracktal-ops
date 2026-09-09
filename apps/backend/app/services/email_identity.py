"""
email_identity.py — the support@/no-reply@ split, added 2026-09-09.

Centralizes the two sender identities so no caller hardcodes an address:
- SUPPORT: real, two-way mailbox (support@fracktal.in). Anything a customer
  might reasonably reply to (order confirmation, quote sent) goes out From
  this address with a matching Reply-To, so a reply lands in an inbox a
  human actually reads.
- NO_REPLY: system-only (no-reply@fracktal.in). For anything the customer
  should never reply to (e.g. a future signup/email-verification link).

Both fall back to SMTP_FROM/SMTP_FROM_NAME (email.py's existing defaults)
when their env var isn't set, so this is a no-op until someone configures
SMTP_SUPPORT_EMAIL/SMTP_NO_REPLY_EMAIL against the real Workspace/365 relay
— see .env.example for the exact vars.
"""

import os


def support_identity() -> tuple[str | None, str | None, str | None]:
    """Returns (from_address, from_name, reply_to) for a customer-facing,
    two-way transactional email. All three are None (send_email()'s own
    SMTP_FROM/SMTP_FROM_NAME defaults apply) until SMTP_SUPPORT_EMAIL is set."""
    address = os.environ.get("SMTP_SUPPORT_EMAIL")
    if not address:
        return None, None, None
    name = os.environ.get("SMTP_SUPPORT_NAME", "Fracktal Quotes Support")
    return address, name, address


def no_reply_identity() -> tuple[str | None, str | None, str | None]:
    """Returns (from_address, from_name, reply_to) for a system-only email
    the customer should never reply to. reply_to is always None here —
    intentionally not the same mailbox the mail was sent from."""
    address = os.environ.get("SMTP_NO_REPLY_EMAIL")
    if not address:
        return None, None, None
    name = os.environ.get("SMTP_NO_REPLY_NAME", "Fracktal Quotes")
    return address, name, None
