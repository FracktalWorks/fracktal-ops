"""
Review before payment (decided by Pavan, 2026-10-14).

While pricing is not yet calibrated against real prints, every order is
reviewed by our engineers before the customer pays: Continue submits all
parts (ready AND flagged) as one order, staff build one quote from it, the
customer accepts and pays, and only a paid order goes to production.

`instant_payment_enabled` (Admin > App Settings) brings back paying at
checkout for parts that pass the automatic checks. It is off by default.
"""

from app.api.routes.app_settings import get_app_setting

INSTANT_PAYMENT_KEY = "instant_payment_enabled"

# Online payment (2026-12-23, Pavan: payments paused). Off by default: no
# Pay buttons; staff collect the money and record it on the order page, and
# the customer is told "our team will contact you with payment details".
# Turning it on brings back paying online (Razorpay must be configured).
ONLINE_PAYMENTS_KEY = "online_payments_enabled"
ONLINE_PAYMENTS_DESCRIPTION = (
    "true = customers can pay online (Pay buttons, Razorpay). false (default) = "
    "online payment is paused: staff collect payment and record it on the order page."
)


def _is_on(value) -> bool:
    return str(value).strip().lower() in ("true", "1", "yes", "on")


async def online_payments_enabled() -> bool:
    return _is_on(await get_app_setting(ONLINE_PAYMENTS_KEY, default="false", description=ONLINE_PAYMENTS_DESCRIPTION))


async def review_before_payment() -> bool:
    # Paying at checkout needs online payment; while it's paused every order
    # is reviewed, quoted and paid by hand.
    if not await online_payments_enabled():
        return True
    value = await get_app_setting(
        INSTANT_PAYMENT_KEY,
        default="false",
        description=(
            "true = customers pay at checkout for parts that pass the automatic checks. "
            "false (default) = every order is reviewed and quoted by our engineers before payment."
        ),
    )
    return str(value).strip().lower() not in ("true", "1", "yes", "on")
