"""
guest_security.py — Stateless PII masking and CAD link redaction for guest orders.

Addresses Issue #478:
Protects customer PII, delivery addresses, notes, proprietary CAD downloads,
and quote action capabilities on unauthenticated/unlinked guest orders
(orders where order.userId is None).
"""

import copy
import re
from typing import Optional, Dict, Any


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


def mask_order_response(order_dict: Dict[str, Any]) -> Dict[str, Any]:
    """Return a sanitized copy of an order dict with all PII and CAD links masked.

    Used when a guest order (userId is None) is retrieved by an unauthenticated caller
    or non-staff user.
    """
    res = copy.deepcopy(order_dict)
    res["guestVerificationRequired"] = True

    if res.get("billingName"):
        res["billingName"] = mask_name(res["billingName"])
    if res.get("billingCompany"):
        res["billingCompany"] = mask_company(res["billingCompany"])
    if res.get("contactEmail"):
        res["contactEmail"] = mask_email(res["contactEmail"])
    if res.get("contactPhone"):
        res["contactPhone"] = mask_phone(res["contactPhone"])

    # Redact delivery address lines
    if res.get("deliveryLine1"):
        res["deliveryLine1"] = "[Verified address on file]"
    if res.get("deliveryLine2"):
        res["deliveryLine2"] = None

    # Redact notes / special instructions
    if res.get("notes"):
        res["notes"] = "[Protected customer note]"
    if res.get("specialInstructions"):
        res["specialInstructions"] = "[Protected customer instructions]"

    # Mask customer object
    if isinstance(res.get("customer"), dict):
        cust = res["customer"]
        if cust.get("name"):
            cust["name"] = mask_name(cust["name"])
        if cust.get("email"):
            cust["email"] = mask_email(cust["email"])
        if cust.get("phone"):
            cust["phone"] = mask_phone(cust["phone"])
        if cust.get("company"):
            cust["company"] = mask_company(cust["company"])
        if cust.get("address"):
            cust["address"] = "[Verified address on file]"

    # Strip CAD / model storage paths & direct download URLs completely
    for item in res.get("items") or []:
        if isinstance(item, dict):
            item["folderPath"] = None
            item.pop("fileUrl", None)
            quote_line = item.get("quoteLine")
            if isinstance(quote_line, dict):
                quote_line["folderPath"] = None
                quote_line.pop("fileUrl", None)
                uploaded_file = quote_line.get("uploadedFile")
                if isinstance(uploaded_file, dict):
                    uploaded_file["fileUrl"] = None
                    uploaded_file["url"] = None

    for ql in res.get("quoteLineItems") or []:
        if isinstance(ql, dict):
            ql["folderPath"] = None
            ql.pop("fileUrl", None)

    # Strip quote action capabilities
    res["allowedNextStatuses"] = []
    res.pop("quoteRejection", None)

    return res
