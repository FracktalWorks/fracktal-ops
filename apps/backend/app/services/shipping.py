"""Courier rates staff set on the Pricing Engine page.

The delivery charge is weight-based (money.compute_shipping_price: packed
weight x rate per kg, never below a minimum). Admins set those three numbers
as EngineSetting rows (shipping_rate_per_kg, shipping_minimum,
shipping_weight_buffer). Until 2026-12-23 only the per-part price preview read
them: checkout, quote totals and the order's own delivery charge used the
built-in ₹80/kg and ₹40 minimum, so an admin's change showed in the preview
and nowhere a customer pays. Every delivery calculation now takes its rates
from shipping_rates().
"""
from __future__ import annotations

from typing import Dict, NamedTuple

from app.services import config as engine_config
from app.services.money import SHIPPING_MINIMUM, SHIPPING_RATE_PER_KG, SHIPPING_WEIGHT_BUFFER


class ShippingSetting(NamedTuple):
    rates_arg: str      # the keyword money.compute_shipping_price takes
    default: float      # used when no row exists yet
    unit: str
    min_value: float
    max_value: float
    description: str


SHIPPING_SETTINGS: Dict[str, ShippingSetting] = {
    "shipping_rate_per_kg": ShippingSetting(
        "rate_per_kg", SHIPPING_RATE_PER_KG, "inr_per_kg", 0.0, 10000.0,
        "Courier rate per kg of packed weight (₹/kg).",
    ),
    "shipping_minimum": ShippingSetting(
        "minimum", SHIPPING_MINIMUM, "inr", 0.0, 100000.0,
        "Lowest courier charge for one shipment (₹).",
    ),
    "shipping_weight_buffer": ShippingSetting(
        "weight_buffer", SHIPPING_WEIGHT_BUFFER, "ratio", 1.0, 5.0,
        "Packing allowance on the parts' weight (1.2 = +20%).",
    ),
}


async def shipping_rates() -> Dict[str, float]:
    """The courier rates to charge with, as keyword arguments for
    money.compute_shipping_price / calculate_order_delivery_cost. Reads the
    cached engine config (no query per call); falls back to the built-in rate
    for any setting with no row, or if the config can't be loaded."""
    settings = (await engine_config.get_config()).get("settings") or {}
    rates: Dict[str, float] = {}
    for key, spec in SHIPPING_SETTINGS.items():
        value = settings.get(key)
        rates[spec.rates_arg] = float(value) if value is not None else spec.default
    return rates
