"""
Money Utility Functions
======================

Provides deterministic conversion helpers between INR floats (Rupees) and integer minor units (Paise),
plus standard INR formatting helpers.
"""

from decimal import Decimal, ROUND_HALF_UP
from typing import Any, Iterable, Optional

from app.services.review_stage import is_unprintable

# Flat placeholder rate -- real GST/place-of-supply tax logic isn't built
# yet (tracked separately, P1-4). Was duplicated as a bare 0.18 literal in
# 4 places across orders.py/customer.py before this constant existed
# (2026-08-20) -- kept here, not there, so the eventual real-tax-logic
# change only needs one edit point, matching money.ts's equivalent
# constant on the frontend side (apps/frontend/src/lib/money.ts).
DEFAULT_GST_RATE = 0.18

# Shipping constants + formula -- moved here 2026-09-18 from
# pricing_engine.py so customer.py's real checkout (place_order) and
# InternalQuoteBuilder.tsx's per-part quote lines can share the exact
# same calculation pricing_engine.py's own per-part preview already used,
# instead of each hardcoding an unrelated flat ₹150 (found live: three
# disconnected shipping numbers across the codebase, only this one ever
# actually calibrated). ₹80/kg with a ₹40 floor and a 20% packaging-weight
# buffer -- pricing_engine.py still owns the EngineSetting admin-override
# lookup for these three (shipping_weight_buffer/shipping_rate_per_kg/
# shipping_minimum), it just passes the resolved values in here instead
# of computing the formula itself, so a future caller with no engine
# config (tests, scripts) still gets a sane default.
SHIPPING_WEIGHT_BUFFER: float = 1.20   # 20% packaging overhead
SHIPPING_RATE_PER_KG:   float = 80.0   # ₹/kg
SHIPPING_MINIMUM:       float = 40.0   # ₹ minimum per shipment


def compute_shipping_price(
    total_weight_grams: float,
    *,
    weight_buffer: float = SHIPPING_WEIGHT_BUFFER,
    rate_per_kg: float = SHIPPING_RATE_PER_KG,
    minimum: float = SHIPPING_MINIMUM,
) -> float:
    """Real, weight-based shipping cost for a shipment of the given total
    filament weight (grams, already multiplied by quantity/summed across
    every part going in the same box) -- not a flat per-order guess.
    Negative weight is treated as zero rather than raising, matching how
    every other cost term in this codebase tolerates a data-quality gap
    (missing/zero geometry) instead of hard-failing a quote."""
    gross_weight_kg = (max(total_weight_grams, 0.0) * weight_buffer) / 1000.0
    return max(gross_weight_kg * rate_per_kg, minimum)


def calculate_order_delivery_cost(
    order: Any,
    items_or_lines: Optional[Iterable[Any]],
    *,
    weight_buffer: float = SHIPPING_WEIGHT_BUFFER,
    rate_per_kg: float = SHIPPING_RATE_PER_KG,
    minimum: float = SHIPPING_MINIMUM,
) -> float:
    """Calculate delivery cost for an order from its remaining printable parts.

    - Returns 0.0 if no printable parts remain.
    - Returns 0.0 if order.deliveryMethod is 'pickup'.
    - Excludes only parts marked Cannot Print (`is_unprintable`); a ₹0 part still counts.
    - Uses `filamentGrams` (on the item/line or `item.quoteLine`) * `quantity` and passes the sum
      to `compute_shipping_price`.
    """
    if not items_or_lines:
        return 0.0

    if str(getattr(order, "deliveryMethod", "") or "").strip().lower() == "pickup":
        return 0.0

    total_weight_grams = 0.0
    printable_count = 0

    for item in items_or_lines:
        if is_unprintable(item):
            continue
        printable_count += 1

        # A quote line has filamentGrams; an order item reads its quote line's.
        grams = getattr(item, "filamentGrams", None)
        if grams is None:
            grams = getattr(getattr(item, "quoteLine", None), "filamentGrams", None)
        total_weight_grams += max(float(grams or 0.0), 0.0) * max(int(item.quantity or 1), 1)

    if printable_count == 0:
        return 0.0

    return compute_shipping_price(
        total_weight_grams,
        weight_buffer=weight_buffer,
        rate_per_kg=rate_per_kg,
        minimum=minimum,
    )


def preserve_or_calculate_delivery_cost(
    order: Any,
    items_or_lines: Optional[Iterable[Any]],
) -> float:
    """Keep a staff-quoted delivery charge on review-before-payment orders
    (never overwriting it back to the minimum shipping floor). Non-review
    orders continue to compute shipping from printable parts' weight."""
    if str(getattr(order, "deliveryMethod", "") or "").strip().lower() == "pickup":
        return 0.0
    if not items_or_lines:
        return 0.0
    if getattr(order, "reviewBeforePayment", False) is True:
        existing = getattr(order, "deliveryCost", None)
        if isinstance(existing, (int, float)) and existing > 0:
            return round(float(existing), 2)
        return 0.0
    return calculate_order_delivery_cost(order, items_or_lines)


def to_paise(rupees: Optional[float]) -> Optional[int]:
    """Convert INR amount in Rupees to integer minor units (Paise). Rounding half up to nearest integer."""
    if rupees is None:
        return None
    d = Decimal(str(rupees)) * Decimal('100')
    return int(d.quantize(Decimal('1'), rounding=ROUND_HALF_UP))


def from_paise(paise: Optional[int]) -> Optional[float]:
    """Convert integer minor units (Paise) to INR float in Rupees."""
    if paise is None:
        return None
    return float(paise) / 100.0


# Every money column is stored twice: a rupee Float and an integer paise twin
# named `<field>Paise` (orders, order_items, quote_line_items, projects,
# project_items). The two must never disagree (#449 M2): the card gateway
# charges the paise value, while screens show the rupee one.
MONEY_FIELDS = (
    "totalAmount", "subtotal", "taxAmount", "deliveryCost",
    "unitPrice", "totalPrice",
    "calculatedPrice", "shippingPrice",
    "materialCost", "machineTimeCost", "supportCost", "laborCost",
)


def with_paise(data: dict) -> dict:
    """Keep each money field's paise twin in step in a create/update payload.

    A rupee value that is written also writes its paise from that same value
    (an explicit paise in the payload is overwritten, so the two can't
    disagree). A paise value written alone writes its rupee twin. Atomic
    operations such as {"increment": x} are left alone: the caller writes
    both sides itself. Returns the same dict, changed in place."""
    for field in MONEY_FIELDS:
        paise_field = f"{field}Paise"
        if field in data:
            value = data[field]
            if value is None:
                data[paise_field] = None
            elif isinstance(value, (int, float)) and not isinstance(value, bool):
                data[paise_field] = to_paise(value)
        elif paise_field in data:
            value = data[paise_field]
            if value is None:
                data[field] = None
            elif isinstance(value, int) and not isinstance(value, bool):
                data[field] = from_paise(value)
    return data


def paise_of(record: Any, field: str) -> Optional[int]:
    """A stored money value in paise: the paise column, or the rupee column
    converted when a row from before the backfill has no paise yet."""
    paise = getattr(record, f"{field}Paise", None)
    if paise is not None:
        return int(paise)
    return to_paise(getattr(record, field, None))


def rupees_of(record: Any, field: str, default: float = 0.0) -> float:
    """The same stored value in rupees, read from its paise column."""
    paise = paise_of(record, field)
    return default if paise is None else paise / 100.0


def format_inr(paise: Optional[int], show_symbol: bool = True) -> str:
    """Format paise as INR currency string (e.g., ₹1,234.50 or 1,234.50)."""
    if paise is None:
        return "₹0.00" if show_symbol else "0.00"
    
    rupees = from_paise(paise) or 0.0
    symbol = "₹" if show_symbol else ""
    return f"{symbol}{rupees:,.2f}"
