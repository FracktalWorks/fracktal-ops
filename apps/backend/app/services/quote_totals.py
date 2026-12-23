"""Authoritative quote-group totals calculation and validation.

Shared by POST /api/quotes/, GET /api/quotes/groups/{group_id},
POST /api/quotes/groups/{group_id}/send, _sync_order_pricing_from_quotes,
create_order_from_quote_lines, and GET /api/customers/quotes so every
surface produces the exact same subtotal, discount, GST, and total.
"""

from __future__ import annotations

import typing
import uuid
from decimal import Decimal, ROUND_HALF_UP
from typing import Literal, Optional

from pydantic import BaseModel, Field, field_validator, model_validator

from app.services.money import DEFAULT_GST_RATE, to_paise

ALLOWED_CUSTOM_LINE_CATEGORIES = ("design", "finishing", "assembly", "shipping", "rush", "other")
CustomLineCategory = Literal["design", "finishing", "assembly", "shipping", "rush", "other"]


def paise_to_rupees(paise: int) -> float:
    return round(paise / 100.0, 2)


class CustomLineItemInput(BaseModel):
    id: Optional[str] = None
    description: str = Field(..., min_length=1, max_length=500)
    category: CustomLineCategory = "other"
    quantity: int = Field(default=1, ge=1)
    unitPrice: float = Field(..., ge=0.0)
    totalPrice: Optional[float] = Field(default=None, ge=0.0)

    @field_validator("description")
    @classmethod
    def _trim_non_empty_description(cls, value: str) -> str:
        trimmed = value.strip()
        if not trimmed:
            raise ValueError("Custom line item description must not be empty.")
        return trimmed

    @model_validator(mode="after")
    def _validate_line_total(self) -> "CustomLineItemInput":
        expected = round(self.quantity * self.unitPrice, 2)
        if self.totalPrice is not None:
            if abs(self.totalPrice - expected) > 0.02:
                raise ValueError(
                    f"Custom line item '{self.description}' totalPrice ({self.totalPrice}) "
                    f"does not match quantity * unitPrice ({expected})."
                )
        else:
            self.totalPrice = expected
        return self


def normalize_custom_line_items(
    custom_items: Optional[typing.Iterable[typing.Union[CustomLineItemInput, dict]]],
) -> typing.List[typing.Dict[str, typing.Any]]:
    """Validate and normalize custom line items into a canonical list of dicts."""
    normalized: typing.List[typing.Dict[str, typing.Any]] = []
    if not custom_items:
        return normalized

    for raw in custom_items:
        item = raw if isinstance(raw, CustomLineItemInput) else CustomLineItemInput.model_validate(raw)
        unit_paise = to_paise(round(item.unitPrice, 2)) or 0
        line_total_rupees = round(item.quantity * (unit_paise / 100.0), 2)
        line_total_paise = to_paise(line_total_rupees) or 0
        normalized.append(
            {
                "id": (item.id or "").strip() or str(uuid.uuid4()),
                "description": item.description,
                "category": item.category,
                "quantity": int(item.quantity),
                "unitPrice": paise_to_rupees(unit_paise),
                "unitPricePaise": unit_paise,
                "totalPrice": paise_to_rupees(line_total_paise),
                "totalPricePaise": line_total_paise,
            }
        )
    return normalized


def compute_quote_group_snapshot(
    part_lines: typing.Iterable[typing.Any],
    *,
    custom_line_items: Optional[typing.Iterable[typing.Union[CustomLineItemInput, dict]]] = None,
    discount_percent: float = 0.0,
    discount_reason: Optional[str] = None,
    applicable_shipping: float = 0.0,
    gst_rate: float = DEFAULT_GST_RATE,
) -> typing.Dict[str, typing.Any]:
    """Compute the authoritative paise-backed quote-group totals snapshot."""
    if discount_percent < 0.0 or discount_percent > 100.0:
        raise ValueError("discountPercent must be between 0 and 100.")

    parts_subtotal_paise = 0
    for line in part_lines:
        if isinstance(line, dict):
            unit_price = float(line.get("calculatedPrice") or 0.0)
            qty = int(line.get("quantity") or 1)
        else:
            unit_price = float(getattr(line, "calculatedPrice", 0.0) or 0.0)
            qty = int(getattr(line, "quantity", 1) or 1)
        line_rupees = round(max(unit_price, 0.0) * max(qty, 1), 2)
        parts_subtotal_paise += to_paise(line_rupees) or 0

    normalized_custom = normalize_custom_line_items(custom_line_items)
    custom_subtotal_paise = sum(int(c["totalPricePaise"]) for c in normalized_custom)

    gross_subtotal_paise = parts_subtotal_paise + custom_subtotal_paise
    # Half a paisa rounds up, as in money.py, so a quote, its order and its
    # invoice agree; Python's round() sends 100.5 to 100 (#559 review).
    discount_amount_paise = _paise_half_up(Decimal(gross_subtotal_paise) * Decimal(str(discount_percent)) / 100)
    discounted_subtotal_paise = max(gross_subtotal_paise - discount_amount_paise, 0)
    tax_amount_paise = _paise_half_up(Decimal(discounted_subtotal_paise) * Decimal(str(gst_rate)))

    # Delivery is always server-owned, untaxed, and non-discountable.
    shipping_paise = to_paise(max(float(applicable_shipping or 0.0), 0.0)) or 0

    total_amount_paise = discounted_subtotal_paise + tax_amount_paise + shipping_paise
    clean_reason = discount_reason.strip() if isinstance(discount_reason, str) and discount_reason.strip() else None

    return {
        "version": 1,
        "customLineItems": normalized_custom,
        "discountPercent": round(float(discount_percent), 4),
        "discountReason": clean_reason,
        "partsSubtotal": paise_to_rupees(parts_subtotal_paise),
        "partsSubtotalPaise": parts_subtotal_paise,
        "customServicesSubtotal": paise_to_rupees(custom_subtotal_paise),
        "customServicesSubtotalPaise": custom_subtotal_paise,
        "grossSubtotal": paise_to_rupees(gross_subtotal_paise),
        "grossSubtotalPaise": gross_subtotal_paise,
        "discountAmount": paise_to_rupees(discount_amount_paise),
        "discountAmountPaise": discount_amount_paise,
        "discountedSubtotal": paise_to_rupees(discounted_subtotal_paise),
        "discountedSubtotalPaise": discounted_subtotal_paise,
        "taxAmount": paise_to_rupees(tax_amount_paise),
        "taxAmountPaise": tax_amount_paise,
        "shippingPrice": paise_to_rupees(shipping_paise),
        "shippingPricePaise": shipping_paise,
        "totalAmount": paise_to_rupees(total_amount_paise),
        "totalAmountPaise": total_amount_paise,
    }


def extract_quote_group_snapshot(items: typing.Iterable[typing.Any]) -> Optional[typing.Dict[str, typing.Any]]:
    """Return the stored quoteGroupSnapshot from configJson if any line carries it."""
    for item in items:
        config = item.get("configJson") if isinstance(item, dict) else getattr(item, "configJson", None)
        if isinstance(config, dict):
            snap = config.get("quoteGroupSnapshot")
            if isinstance(snap, dict):
                return snap
    return None


def customer_safe_snapshot(snapshot: typing.Dict[str, typing.Any]) -> typing.Dict[str, typing.Any]:
    """Return only customer-visible quote-group breakdown fields."""
    return {
        "customLineItems": [
            {
                "id": c.get("id"),
                "description": c.get("description"),
                "category": c.get("category"),
                "quantity": c.get("quantity"),
                "unitPrice": c.get("unitPrice"),
                "totalPrice": c.get("totalPrice"),
            }
            for c in (snapshot.get("customLineItems") or [])
        ],
        "discountPercent": snapshot.get("discountPercent", 0.0),
        "discountReason": snapshot.get("discountReason"),
        "discountAmount": snapshot.get("discountAmount", 0.0),
        "partsSubtotal": snapshot.get("partsSubtotal", 0.0),
        "customServicesSubtotal": snapshot.get("customServicesSubtotal", 0.0),
        "grossSubtotal": snapshot.get("grossSubtotal", 0.0),
        "discountedSubtotal": snapshot.get("discountedSubtotal", 0.0),
        "taxAmount": snapshot.get("taxAmount", 0.0),
        "shippingPrice": snapshot.get("shippingPrice", 0.0),
        "totalAmount": snapshot.get("totalAmount", 0.0),
    }


def _paise_half_up(value: Decimal) -> int:
    return int(value.quantize(Decimal("1"), rounding=ROUND_HALF_UP))


def build_order_adjustments_from_snapshot(
    snapshot: typing.Optional[typing.Dict[str, typing.Any]],
) -> typing.List[typing.Dict[str, typing.Any]]:
    """Build signed OrderAdjustment payloads from a quoteGroupSnapshot."""
    if not isinstance(snapshot, dict):
        return []
    rows: typing.List[typing.Dict[str, typing.Any]] = []
    for c in snapshot.get("customLineItems") or []:
        amt = round(float(c.get("totalPrice") or 0.0), 2)
        amt_paise = int(c.get("totalPricePaise") or to_paise(amt) or 0)
        rows.append(
            {
                "type": "service",
                "description": str(c.get("description") or "Additional Service"),
                "amount": amt,
                "amountPaise": amt_paise,
                "taxable": True,
            }
        )
    disc_paise = int(snapshot.get("discountAmountPaise") or 0)
    disc_amt = round(float(snapshot.get("discountAmount") or 0.0), 2)
    if disc_paise > 0 or disc_amt > 0:
        pct = float(snapshot.get("discountPercent") or 0.0)
        reason = snapshot.get("discountReason")
        desc = f"Discount ({pct:g}%): {reason}" if reason else f"Discount ({pct:g}%)"
        signed_paise = -abs(disc_paise or (to_paise(disc_amt) or 0))
        signed_amt = -abs(disc_amt or paise_to_rupees(abs(signed_paise)))
        rows.append(
            {
                "type": "discount",
                "description": desc,
                "amount": signed_amt,
                "amountPaise": signed_paise,
                "taxable": True,
            }
        )
    return rows

