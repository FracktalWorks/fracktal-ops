"""
email_identity.py — the support@/no-reply@ split, added 2026-09-09.
Made admin-configurable 2026-09-09 (Pavan: "add, modify, change mails
easily without hardcoding those mail IDs") — backed by AppSetting
(app_settings.py's generic string-config table, same one
"production_handoff_email" already lives in), editable via
PATCH /api/internal/app-settings/{key} and the Admin → Settings → Email
Identities panel. No schema migration needed; AppSetting rows are
lazily seeded with their default on first read (get_app_setting).

Two identities, both here:
- SUPPORT: real, two-way mailbox (e.g. 3dprint@fracktal.in, the address
  customers are told to write to; no built-in default, blank until an admin
  sets it). Anything a customer might reasonably reply to (order
  confirmation, quote sent) goes out From this address with a matching
  Reply-To.
- NO_REPLY: system-only (e.g. no-reply@fracktal.in; also blank by
  default). For anything the
  customer should never reply to (e.g. a future signup/email-verification
  link).

A third identity — "who does the Send to Production email come from" —
is deliberately NOT here. It uses whichever internal staff member is
actually logged in and clicks the button (their real account email),
resolved directly in customer.py from current_user, not a configured
address. There's nothing to seed or edit for that one: it's always
exactly the person who did it.

Both SUPPORT/NO_REPLY fall back to SMTP_FROM/SMTP_FROM_NAME (email.py's
existing defaults) until an admin sets a real address here — this is a
no-op out of the box, same as before this file existed.
"""

from app.api.routes.app_settings import get_app_setting

SUPPORT_ADDRESS_KEY = "email_support_address"
SUPPORT_NAME_KEY = "email_support_name"
NO_REPLY_ADDRESS_KEY = "email_no_reply_address"
NO_REPLY_NAME_KEY = "email_no_reply_name"


async def support_identity() -> tuple[str | None, str | None, str | None]:
    """Returns (from_address, from_name, reply_to) for a customer-facing,
    two-way transactional email. All three are None (send_email()'s own
    SMTP_FROM/SMTP_FROM_NAME defaults apply) until an admin sets a real
    address for email_support_address."""
    address = await get_app_setting(
        SUPPORT_ADDRESS_KEY, default="",
        description="Two-way sender for customer-facing order/quote emails (a real mailbox someone reads replies from). Leave blank to keep using SMTP_FROM.",
    )
    if not address:
        return None, None, None
    name = await get_app_setting(SUPPORT_NAME_KEY, default="Fracktal Quotes Support", description="Display name for email_support_address.")
    return address, name, address


async def no_reply_identity() -> tuple[str | None, str | None, str | None]:
    """Returns (from_address, from_name, reply_to) for a system-only email
    the customer should never reply to. reply_to is always None here —
    intentionally not the same mailbox the mail was sent from."""
    address = await get_app_setting(
        NO_REPLY_ADDRESS_KEY, default="",
        description="One-way sender for system-only emails the customer should never reply to (e.g. account/email verification). Leave blank to keep using SMTP_FROM.",
    )
    if not address:
        return None, None, None
    name = await get_app_setting(NO_REPLY_NAME_KEY, default="Fracktal Quotes", description="Display name for email_no_reply_address.")
    return address, name, None
