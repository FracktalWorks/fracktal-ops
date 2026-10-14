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


async def review_before_payment() -> bool:
    value = await get_app_setting(
        INSTANT_PAYMENT_KEY,
        default="false",
        description=(
            "true = customers pay at checkout for parts that pass the automatic checks. "
            "false (default) = every order is reviewed and quoted by our engineers before payment."
        ),
    )
    return str(value).strip().lower() not in ("true", "1", "yes", "on")
