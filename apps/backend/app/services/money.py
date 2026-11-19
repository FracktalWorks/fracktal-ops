"""
Money Utility Functions
======================

Provides deterministic conversion helpers between INR floats (Rupees) and integer minor units (Paise),
plus standard INR formatting helpers.
"""

from decimal import Decimal, ROUND_HALF_UP
from typing import Optional, Any, Iterable, List, Dict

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


def is_unprintable(item: Any) -> bool:
    """Canonical check for whether an OrderItem or quote item is unprintable.
    Returns True only when the item is explicitly marked as cannot print
    (e.g. structured flag cannotPrint=True, reason code 'cannot_print',
    reviewReason indicating unprintable status, or configJson.cannotPrint=True).
    Generic review reasons (e.g. 'Needs a manual review', 'Pending review') return False.
    """
    if not item:
        return False
    if getattr(item, "cannotPrint", False) is True:
        return True
    reason_code = getattr(item, "reasonCode", None) or getattr(item, "reviewCode", None)
    if isinstance(reason_code, str) and reason_code in ("cannot_print", "unprintable"):
        return True
    cfg = getattr(item, "configJson", None)
    if isinstance(cfg, dict) and cfg.get("cannotPrint") is True:
        return True
    raw_reason = getattr(item, "reviewReason", None)
    if not isinstance(raw_reason, str):
        raw_reason = getattr(item, "reason", None)
    if not isinstance(raw_reason, str):
        return False
    reason = raw_reason.strip().lower()
    if not reason:
        return False
    if reason.startswith("cannot be printed") or reason.startswith("unprintable"):
        return True
    if "cannot be printed" in reason or "unprintable" in reason:
        return True
    return False


def calculate_order_delivery_cost(
    order: Any,
    items_or_lines: Optional[Iterable[Any]],
    *,
    subtotal: Optional[float] = None,
    weight_buffer: float = SHIPPING_WEIGHT_BUFFER,
    rate_per_kg: float = SHIPPING_RATE_PER_KG,
    minimum: float = SHIPPING_MINIMUM,
) -> float:
    """Calculate the delivery cost for an order given its remaining active printable parts.

    - Returns 0.0 if there are no printable parts remaining, or if items_or_lines is empty.
    - Returns 0.0 if subtotal is explicitly passed as <= 0.
    - Returns 0.0 if order.deliveryMethod is "pickup".
    - Excludes items marked unprintable (via is_unprintable).
    - Otherwise, sums the pre-print weight (in grams) across active printable parts:
      each part's filamentGrams (via item.filamentGrams or item.quoteLine.filamentGrams)
      multiplied by item.quantity. Missing or zero weights contribute 0.0 without crashing.
    - Recalculates shipping via compute_shipping_price(total_weight_grams).
    - Idempotent and does not rely on previously stored order.deliveryCost.
    """
    if subtotal is not None and subtotal <= 0:
        return 0.0

    if not items_or_lines:
        return 0.0

    delivery_method = getattr(order, "deliveryMethod", None) if not isinstance(order, str) else order
    delivery_str = str(delivery_method or "").strip().lower()
    if delivery_str == "pickup":
        return 0.0

    total_weight_grams = 0.0
    printable_count = 0

    for item in items_or_lines:
        if is_unprintable(item):
            continue

        # If item has a unitPrice/calculatedPrice that is 0 or negative and reason indicates unprintable, skip
        price = getattr(item, "calculatedPrice", None)
        if price is None or not isinstance(price, (int, float)):
            price = getattr(item, "unitPrice", None)
        if isinstance(price, (int, float)) and price <= 0 and (getattr(item, "reviewReason", None) or getattr(item, "reason", None)):
            continue

        printable_count += 1

        # Check direct filamentGrams (QuoteLineItem or OrderItem with filamentGrams)
        grams = getattr(item, "filamentGrams", None)
        if grams is None or not isinstance(grams, (int, float)):
            # Check linked quoteLine (OrderItem.quoteLine.filamentGrams)
            quote_line = getattr(item, "quoteLine", None)
            if quote_line:
                grams = getattr(quote_line, "filamentGrams", None)

        qty = getattr(item, "quantity", 1)
        try:
            w = float(grams) if isinstance(grams, (int, float)) else 0.0
        except (ValueError, TypeError):
            w = 0.0
        try:
            q = int(qty) if isinstance(qty, (int, float)) else 1
        except (ValueError, TypeError):
            q = 1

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
