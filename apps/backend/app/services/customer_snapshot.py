"""
customer_snapshot.py — Customer email normalization and immutable order snapshots.

Issue #448:
1. Normalize customer emails consistently using strip().lower().
2. Store an immutable snapshot of the customer's billing/contact and delivery
   details on each order (Order.billingName, Order.contactEmail, etc.).
3. Operational consumers (order pages, production handoff emails, invoices)
   prefer the order snapshot rather than the mutable Customer row.
4. Legacy fallback: when snapshot fields are missing on historical orders,
   fall back to the linked Customer row without modifying the Order.
"""

from typing import Any, Dict, Optional


def normalize_customer_email(value: Optional[str]) -> str:
    """Normalize customer email input: strip leading/trailing whitespace and convert to lowercase."""
    if not value or not isinstance(value, str):
        return ""
    return value.strip().lower()


def _escape_like(value: str) -> str:
    """Escape ILIKE's wildcards with its default escape character, backslash."""
    return value.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


def email_match_filter(value: Optional[str]) -> Any:
    """A Prisma string filter for `value` in any letter case. The unique
    indexes on users.email and customers.email are case-sensitive, so an
    exact lookup misses `Jane@x.com` when `jane@x.com` is stored.

    On Postgres, Prisma renders an insensitive `equals` as ILIKE and escapes
    nothing, and an email may contain `%` and `_` before the @. Unescaped,
    `v%@corp.com` would match `victim@corp.com`, so the value is escaped
    here. Code that picks one row by email must still confirm it with
    `same_email`, which decides. (Typed Any: Prisma's StringFilter is a
    TypedDict a plain dict return can't satisfy.)"""
    return {"equals": _escape_like(normalize_customer_email(value)), "mode": "insensitive"}


def same_email(a: Optional[str], b: Optional[str]) -> bool:
    """True when two email addresses are the same after normalisation."""
    na = normalize_customer_email(a)
    return bool(na) and na == normalize_customer_email(b)


def _get_val(obj: Any, key: str, default: Any = None) -> Any:
    """Safely get attribute or dictionary value."""
    if obj is None:
        return default
    if isinstance(obj, dict):
        return obj.get(key, default)
    return getattr(obj, key, default)


def _clean_str(val: Any) -> Optional[str]:
    """Strip whitespace and return None if empty."""
    if val is None:
        return None
    s = str(val).strip()
    return s if s else None


def build_order_customer_snapshot(
    *,
    customer_input: Any = None,
    delivery_input: Any = None,
    normalized_email: Optional[str] = None,
) -> Dict[str, Optional[str]]:
    """
    Build immutable customer billing and delivery snapshot dictionary for Order.
    Accepts Pydantic models, dicts, or objects with attributes.
    """
    # ── Billing / Contact ─────────────────────────────────────────────────────
    raw_email = (
        normalized_email
        or _get_val(customer_input, "email")
        or _get_val(customer_input, "contactEmail")
    )
    email = normalize_customer_email(raw_email) if raw_email else None

    billing_name = _clean_str(
        _get_val(customer_input, "fullName")
        or _get_val(customer_input, "name")
        or _get_val(customer_input, "billingName")
    )
    billing_company = _clean_str(
        _get_val(customer_input, "company")
        or _get_val(customer_input, "billingCompany")
    )
    contact_phone = _clean_str(
        _get_val(customer_input, "phone")
        or _get_val(customer_input, "contactPhone")
    )

    # ── Delivery Address ──────────────────────────────────────────────────────
    # May be nested inside delivery_input.address or flat on delivery_input/customer_input
    addr_obj = _get_val(delivery_input, "address") if delivery_input else None
    if addr_obj is None and delivery_input:
        # Check if delivery_input is already flat address fields
        if _get_val(delivery_input, "line1") or _get_val(delivery_input, "deliveryLine1"):
            addr_obj = delivery_input

    # Fallback to customer_input address if no delivery address object
    if addr_obj is None and customer_input:
        addr_obj = customer_input

    delivery_line1 = _clean_str(
        _get_val(addr_obj, "line1")
        or _get_val(addr_obj, "deliveryLine1")
        or _get_val(addr_obj, "address")
    )
    delivery_line2 = _clean_str(
        _get_val(addr_obj, "line2")
        or _get_val(addr_obj, "deliveryLine2")
    )
    delivery_city = _clean_str(
        _get_val(addr_obj, "city")
        or _get_val(addr_obj, "deliveryCity")
    )
    delivery_state = _clean_str(
        _get_val(addr_obj, "state")
        or _get_val(addr_obj, "deliveryState")
    )
    delivery_pincode = _clean_str(
        _get_val(addr_obj, "postalCode")
        or _get_val(addr_obj, "pincode")
        or _get_val(addr_obj, "deliveryPincode")
    )
    delivery_country = _clean_str(
        _get_val(addr_obj, "country")
        or _get_val(addr_obj, "deliveryCountry")
    )

    return {
        "billingName": billing_name,
        "billingCompany": billing_company,
        "contactEmail": email,
        "contactPhone": contact_phone,
        "deliveryLine1": delivery_line1,
        "deliveryLine2": delivery_line2,
        "deliveryCity": delivery_city,
        "deliveryState": delivery_state,
        "deliveryPincode": delivery_pincode,
        "deliveryCountry": delivery_country,
    }


def resolve_order_customer_identity(order: Any) -> Dict[str, Optional[str]]:
    """
    Resolve the customer contact and delivery identity for an order.
    Prefers immutable order snapshot fields; falls back to linked Customer
    row only for legacy/un-backfilled orders. Does NOT mutate or write back.
    """
    customer = _get_val(order, "customer")

    billing_name = _clean_str(_get_val(order, "billingName")) or _clean_str(_get_val(customer, "name"))
    billing_company = _clean_str(_get_val(order, "billingCompany")) or _clean_str(_get_val(customer, "company"))
    contact_email = (
        _clean_str(_get_val(order, "contactEmail"))
        or (normalize_customer_email(_get_val(customer, "email")) if _get_val(customer, "email") else None)
    )
    contact_phone = _clean_str(_get_val(order, "contactPhone")) or _clean_str(_get_val(customer, "phone"))

    delivery_line1 = _clean_str(_get_val(order, "deliveryLine1")) or _clean_str(_get_val(customer, "address"))
    delivery_line2 = _clean_str(_get_val(order, "deliveryLine2"))
    delivery_city = _clean_str(_get_val(order, "deliveryCity")) or _clean_str(_get_val(customer, "city"))
    delivery_state = _clean_str(_get_val(order, "deliveryState")) or _clean_str(_get_val(customer, "state"))
    delivery_pincode = _clean_str(_get_val(order, "deliveryPincode")) or _clean_str(_get_val(customer, "pincode"))
    delivery_country = _clean_str(_get_val(order, "deliveryCountry"))

    # Format composite address lines
    address_parts = [
        p for p in [
            delivery_line1,
            delivery_line2,
            delivery_city,
            f"{delivery_state} {delivery_pincode}".strip() if (delivery_state or delivery_pincode) else None,
            delivery_country,
        ] if p
    ]
    formatted_address = ", ".join(address_parts) if address_parts else None

    return {
        "name": billing_name,
        "company": billing_company,
        "email": contact_email,
        "phone": contact_phone,
        "line1": delivery_line1,
        "line2": delivery_line2,
        "city": delivery_city,
        "state": delivery_state,
        "pincode": delivery_pincode,
        "country": delivery_country,
        "formatted_address": formatted_address,
    }
