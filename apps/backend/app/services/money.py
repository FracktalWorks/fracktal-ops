"""
Money Utility Functions
======================

Provides deterministic conversion helpers between INR floats (Rupees) and integer minor units (Paise),
canonical integer-paise arithmetic, and standard INR formatting helpers.

Issue #449 (M2): integer paise is the canonical operational and persistence representation.
Floating point currency amounts are derived from paise at serialization boundaries.
"""

from decimal import Decimal, ROUND_HALF_UP
from typing import Any, Optional, Tuple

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
    """Real, weight-based shipping cost in rupees for a shipment of the given total
    filament weight (grams, already multiplied by quantity/summed across
    every part going in the same box) -- not a flat per-order guess.
    Negative weight is treated as zero rather than raising, matching how
    every other cost term in this codebase tolerates a data-quality gap
    (missing/zero geometry) instead of hard-failing a quote."""
    gross_weight_kg = (max(total_weight_grams, 0.0) * weight_buffer) / 1000.0
    return max(gross_weight_kg * rate_per_kg, minimum)


def compute_shipping_price_paise(
    total_weight_grams: float,
    *,
    weight_buffer: float = SHIPPING_WEIGHT_BUFFER,
    rate_per_kg: float = SHIPPING_RATE_PER_KG,
    minimum: float = SHIPPING_MINIMUM,
) -> int:
    """Canonical integer paise shipping calculation."""
    rupees = compute_shipping_price(
        total_weight_grams,
        weight_buffer=weight_buffer,
        rate_per_kg=rate_per_kg,
        minimum=minimum,
    )
    return to_paise(rupees) or 0


def to_paise(rupees: Optional[float | int | str | Decimal]) -> Optional[int]:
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


def calculate_tax_paise(subtotal_paise: int, gst_rate: float = DEFAULT_GST_RATE) -> int:
    """Canonical GST calculation strictly in integer paise with half-up rounding.
    Zero or negative subtotal returns 0 paise."""
    if not subtotal_paise or subtotal_paise <= 0:
        return 0
    d = (Decimal(subtotal_paise) * Decimal(str(gst_rate))).quantize(Decimal('1'), rounding=ROUND_HALF_UP)
    return int(d)


def calculate_order_totals_paise(
    subtotal_paise: int,
    delivery_cost_paise: int,
    gst_rate: float = DEFAULT_GST_RATE,
) -> Tuple[int, int, int]:
    """Calculate canonical order totals in integer paise:
    Returns (subtotal_paise, tax_paise, total_paise).
    Guarantees exact identity: total_paise == subtotal_paise + tax_paise + delivery_cost_paise."""
    sub_p = max(0, subtotal_paise)
    del_p = max(0, delivery_cost_paise)
    tax_p = calculate_tax_paise(sub_p, gst_rate=gst_rate)
    tot_p = sub_p + del_p + tax_p
    return sub_p, tax_p, tot_p


def format_inr(paise: Optional[int], show_symbol: bool = True) -> str:
    """Format paise as INR currency string (e.g., ₹1,234.50 or 1,234.50)."""
    if paise is None:
        return "₹0.00" if show_symbol else "0.00"
    
    rupees = from_paise(paise) or 0.0
    symbol = "₹" if show_symbol else ""
    return f"{symbol}{rupees:,.2f}"


def verify_money_integrity(float_val: Optional[float], paise_val: Optional[int]) -> bool:
    """Check if float rupees and integer paise represent the identical value under standard rounding."""
    if float_val is None and paise_val is None:
        return True
    if float_val is None or paise_val is None:
        return False
    return to_paise(float_val) == paise_val
