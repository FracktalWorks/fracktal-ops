"""
guest_security.py — Stateless PII masking and 3D model file redaction for guest orders.

Addresses Issue #478:
Protects customer PII, delivery addresses, notes, proprietary uploaded 3D model links,
and quote action capabilities on unauthenticated/unlinked guest orders
(orders where order.userId is None) using a strict allow-list.
"""

import re
from typing import Optional, Dict, Any, List


def mask_name(val: Optional[str]) -> str:
    if not val or not val.strip():
        return ""
    words = val.strip().split()
    masked_words = []
    for w in words:
        if len(w) <= 1:
            masked_words.append(w + "***")
        else:
            masked_words.append(w[0] + "***")
    return " ".join(masked_words)


def mask_email(val: Optional[str]) -> str:
    if not val or not val.strip():
        return ""
    val = val.strip()
    if "@" not in val:
        return "***@***.***"
    user_part, domain_part = val.split("@", 1)
    if len(user_part) <= 1:
        masked_user = user_part + "***"
    else:
        masked_user = user_part[0] + "***"

    if "." in domain_part:
        d_name, d_ext = domain_part.split(".", 1)
        masked_domain = (d_name[0] if d_name else "e") + "***." + d_ext
    else:
        masked_domain = domain_part[0] + "***"
    return f"{masked_user}@{masked_domain}"


def mask_phone(val: Optional[str]) -> str:
    if not val or not val.strip():
        return ""
    cleaned = re.sub(r"[^\d+]", "", val.strip())
    if len(cleaned) <= 4:
        return "******"
    return "******" + cleaned[-4:]


def mask_company(val: Optional[str]) -> str:
    if not val or not val.strip():
        return ""
    words = val.strip().split()
    return " ".join(w[0] + "***" for w in words if w)


_SAFE_ORDER_FIELDS = (
    "id",
    "orderNumber",
    "status",
    "createdAt",
    "updatedAt",
    "placedAt",
    "sentToProductionAt",
    "subtotal",
    "deliveryCost",
    "taxAmount",
    "totalAmount",
    "reviewStage",
    # Not here on purpose: paymentRecord (bank/UPI reference and the name of
    # the staff member who recorded it), reviewedByStaff and
    # productionBlockedReason. Only the staff order page reads them, and
    # staff never get a masked response.
)


def _safe_material_name(obj: Dict[str, Any]) -> Optional[str]:
    mat = obj.get("material")
    if isinstance(mat, dict):
        return mat.get("name")
    if mat is not None:
        return mat
    return obj.get("materialName")


def mask_order_response(order_dict: Dict[str, Any]) -> Dict[str, Any]:
    """Return a strict allow-list copy of an order dict for unauthenticated or non-owner callers.

    Excludes all customer PII, delivery addresses, tracking numbers, notes,
    3D model file names/URLs, internal staff notes, and quote action capabilities.
    """
    res: Dict[str, Any] = {field: order_dict.get(field) for field in _SAFE_ORDER_FIELDS}
    res["masked"] = True
    res["allowedNextStatuses"] = []

    safe_items: List[Dict[str, Any]] = []
    for item in order_dict.get("items") or []:
        if isinstance(item, dict):
            safe_items.append({
                "id": item.get("id"),
                "quantity": item.get("quantity"),
                "material": _safe_material_name(item),
                "unitPrice": item.get("unitPrice"),
                "totalPrice": item.get("totalPrice"),
            })
    res["items"] = safe_items

    safe_quote_lines: List[Dict[str, Any]] = []
    for ql in order_dict.get("quoteLineItems") or []:
        if isinstance(ql, dict):
            unit_price = ql.get("unitPrice")
            if unit_price is None:
                unit_price = ql.get("calculatedPrice")
            safe_quote_lines.append({
                "id": ql.get("id"),
                "quantity": ql.get("quantity"),
                "material": _safe_material_name(ql),
                "unitPrice": unit_price,
                "totalPrice": ql.get("totalPrice"),
                "status": ql.get("status"),
            })
    res["quoteLineItems"] = safe_quote_lines

    return res
