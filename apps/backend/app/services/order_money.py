"""Order money: subtotal, GST, delivery and total for an Order, in one place.

Why this module exists (#566, #596 step 1): order GST and totals were
computed inline in several places (services/orders.py when an order is
created or a quote line merges into an open one, routes/quotes.py,
routes/customer.py), while services/quote_totals.py prices the quote page
on its own. Two of those copies drifting apart is how an accepted quote
came to charge a different amount from the one the quote page showed
(#566).

The plan, in order:

1. Every order-money computation moves here, one call site per PR.
   Today create_order_from_quote_lines in services/orders.py uses it (the
   new-order and merge-into-open-order paths). Still inline:
   _release_open_review_draft in services/orders.py (resets an order to
   subtotal 0, tax 0, total = delivery; moving it needs care, because
   compute_order_money(0, d).total is round(d, 2), not d), and the
   routes/quotes.py and routes/customer.py sites, which follow once the
   open PRs that edit those files have landed.
2. Until that move is complete, this module reproduces the existing
   float semantics EXACTLY: tax is Python ``round(subtotal * gst_rate, 2)``
   on a float and the total is ``round(subtotal + tax + delivery, 2)``.
   Moving a call site onto it must change no stored or charged value.
3. Then, in ONE later change, the rounding here switches to half-up on
   integer paise, so it agrees with quote_totals. The two methods differ
   for about 1.5% of subtotals (at Rs 1003.25 float rounding gives
   180.58 GST, half-up paise gives 180.59). That switch must be atomic:
   made piecemeal, a draft's stored tax would differ from what checkout
   charges for the same parts.

Pure: no database, no I/O.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Optional

from app.services.money import to_paise


@dataclass(frozen=True)
class OrderMoney:
    """An order's money in rupees, each with its paise twin (money.to_paise)."""

    subtotal: float
    tax: float
    delivery: float
    total: float
    subtotal_paise: Optional[int]
    tax_paise: Optional[int]
    delivery_paise: Optional[int]
    total_paise: Optional[int]


def compute_order_money(subtotal: float, delivery: float, *, gst_rate: float) -> OrderMoney:
    """GST and total for an order whose goods come to ``subtotal`` rupees.

    ``subtotal`` is taken as given and returned unchanged: callers that
    store a rounded subtotal round it before calling, as they did inline.
    ``delivery`` is added after tax, untaxed. The paise fields are
    ``to_paise`` of the matching rupee values.

    Float semantics on purpose, to match the code this replaces; see the
    module docstring for the planned single switch to half-up paise.
    """
    tax = round(subtotal * gst_rate, 2)
    total = round(subtotal + tax + delivery, 2)
    return OrderMoney(
        subtotal=subtotal,
        tax=tax,
        delivery=delivery,
        total=total,
        subtotal_paise=to_paise(subtotal),
        tax_paise=to_paise(tax),
        delivery_paise=to_paise(delivery),
        total_paise=to_paise(total),
    )
