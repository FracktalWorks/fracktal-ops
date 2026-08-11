"""
Money Utility Functions
======================

Provides deterministic conversion helpers between INR floats (Rupees) and integer minor units (Paise),
plus standard INR formatting helpers.
"""

from decimal import Decimal, ROUND_HALF_UP
from typing import Optional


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
