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
    - Excludes only parts marked unprintable by `is_unprintable` (never uses price == 0 as a proxy).
    - Uses `filamentGrams` (on the item/line or `item.quoteLine`) * `quantity` and passes the sum
      to `compute_shipping_price`.
    """
    if not items_or_lines:
        return 0.0

    delivery_method = getattr(order, "deliveryMethod", None) if not isinstance(order, str) else order
    if str(delivery_method or "").strip().lower() == "pickup":
        return 0.0

    total_weight_grams = 0.0
    printable_count = 0

    for item in items_or_lines:
        if is_unprintable(item):
            continue
        printable_count += 1

        grams = getattr(item, "filamentGrams", None)
        if grams is None or not isinstance(grams, (int, float)):
            quote_line = getattr(item, "quoteLine", None)
            if quote_line is not None:
                grams = getattr(quote_line, "filamentGrams", None)

        qty = getattr(item, "quantity", 1)
        w = float(grams) if isinstance(grams, (int, float)) else 0.0
        q = int(qty) if isinstance(qty, (int, float)) else 1
        total_weight_grams += max(w, 0.0) * max(q, 1)

    if printable_count == 0:
        return 0.0

    return compute_shipping_price(
        total_weight_grams,
        weight_buffer=weight_buffer,
        rate_per_kg=rate_per_kg,
        minimum=minimum,
    )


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


def format_inr(paise: Optional[int], show_symbol: bool = True) -> str:
    """Format paise as INR currency string (e.g., ₹1,234.50 or 1,234.50)."""
    if paise is None:
        return "₹0.00" if show_symbol else "0.00"
    
    rupees = from_paise(paise) or 0.0
    symbol = "₹" if show_symbol else ""
    return f"{symbol}{rupees:,.2f}"
