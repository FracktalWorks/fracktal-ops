"""
guest_security.py — Cryptographic verification and PII masking for guest orders.

Addresses Issue #478:
Protects customer PII, full delivery addresses, and proprietary CAD downloads
on guest orders (orders where order.userId is None). An order UUID alone is never
treated as an authorization secret.

Core security rules:
1. Anonymous/unverified callers to guest orders receive masked PII and stripped
   file URLs (folderPath=None) with guestVerificationRequired=True.
2. Legitimate guest customers verify ownership via short-lived, tamper-proof
   cryptographic verification tokens sent to their registered contact email.
3. Verified sessions (guest_session capability tokens) grant access to that
   exact order ID only, scoped to permitted actions.
4. Quote actions and payments for guest orders require verified guest sessions.
5. Verification requests and confirmation attempts are rate-limited.
"""

import base64
import copy
import hashlib
import hmac
import json
import logging
import os
import re
import time
import asyncio
from typing import Optional, Dict, Any, List, Tuple
from fastapi import Request, HTTPException, status

logger = logging.getLogger("uvicorn")

GUEST_VERIFY_TOKEN_TTL = int(os.getenv("GUEST_VERIFY_TOKEN_TTL", "900"))       # 15 minutes
GUEST_SESSION_TOKEN_TTL = int(os.getenv("GUEST_SESSION_TOKEN_TTL", "7200"))     # 2 hours
GUEST_FILE_URL_TTL = int(os.getenv("GUEST_FILE_URL_TTL", "7200"))               # 2 hours

MAX_VERIFY_REQUESTS = 5
MAX_CONFIRM_ATTEMPTS = 5
RATE_LIMIT_WINDOW = 900.0  # 15 minutes

# In-memory sliding window rate limiting
_rate_limit_lock = asyncio.Lock()
_verify_request_counts: Dict[str, List[float]] = {}
_confirm_attempt_counts: Dict[str, List[float]] = {}
_last_sweep = 0.0
_SWEEP_INTERVAL = 60.0


def _get_signing_key() -> bytes:
    dedicated = os.getenv("GUEST_TOKEN_SECRET") or os.getenv("FILE_URL_SIGNING_KEY")
    if dedicated:
        return dedicated.encode("utf-8")
    base = os.getenv("JWT_SECRET_KEY", "fracktal-guest-security-fallback-secret-2026")
    return hmac.new(base.encode("utf-8"), b"fracktal-guest-security-v1", hashlib.sha256).digest()


def _b64encode(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).decode("utf-8").rstrip("=")


def _b64decode(s: str) -> bytes:
    padding = "=" * ((4 - len(s) % 4) % 4)
    return base64.urlsafe_b64decode(s + padding)


# ──────────────────────────────────────────────────────────────────────────────
# PII Masking Helpers
# ──────────────────────────────────────────────────────────────────────────────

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
    
    Used when a guest order is retrieved without an authorized guest verification session.
    """
    res = copy.deepcopy(order_dict)
    res["guestVerificationRequired"] = True
    res["guestVerificationContact"] = "email"

    contact_email = res.get("contactEmail") or (res.get("customer") or {}).get("email") or ""
    res["guestVerificationMaskedTarget"] = mask_email(contact_email)

    if res.get("billingName"):
        res["billingName"] = mask_name(res["billingName"])
    if res.get("billingCompany"):
        res["billingCompany"] = mask_company(res["billingCompany"])
    if res.get("contactEmail"):
        res["contactEmail"] = mask_email(res["contactEmail"])
    if res.get("contactPhone"):
        res["contactPhone"] = mask_phone(res["contactPhone"])
    
    # Mask delivery address lines
    if res.get("deliveryLine1"):
        res["deliveryLine1"] = "[Verified address on file]"
    if res.get("deliveryLine2"):
        res["deliveryLine2"] = None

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

    return res


# ──────────────────────────────────────────────────────────────────────────────
# Cryptographic Token Generation & Validation
# ──────────────────────────────────────────────────────────────────────────────

def create_guest_verify_token(order_id: str, email: str, ttl_seconds: int = GUEST_VERIFY_TOKEN_TTL) -> str:
    """Issue a tamper-proof, single-purpose verification token (magic link token)."""
    now = time.time()
    payload = {
        "oid": str(order_id),
        "em": email.strip().lower(),
        "pur": "guest_verify",
        "iat": int(now),
        "exp": int(now + ttl_seconds),
        "rnd": os.urandom(8).hex(),
    }
    raw_payload = json.dumps(payload, separators=(",", ":")).encode("utf-8")
    b64_payload = _b64encode(raw_payload)
    sig = hmac.new(_get_signing_key(), b64_payload.encode("utf-8"), hashlib.sha256).digest()
    b64_sig = _b64encode(sig)
    return f"{b64_payload}.{b64_sig}"


def verify_guest_verify_token(token: str, expected_order_id: str) -> Dict[str, Any]:
    """Validate a verification token against an order ID. Raises HTTPException if invalid/expired."""
    if not token or "." not in token:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Invalid verification token format.")
    parts = token.split(".")
    if len(parts) != 2:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Invalid verification token format.")
    b64_payload, b64_sig = parts

    expected_sig = hmac.new(_get_signing_key(), b64_payload.encode("utf-8"), hashlib.sha256).digest()
    try:
        actual_sig = _b64decode(b64_sig)
    except Exception:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Invalid token signature.")

    if not hmac.compare_digest(expected_sig, actual_sig):
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Invalid or tampered verification token.")

    try:
        payload = json.loads(_b64decode(b64_payload).decode("utf-8"))
    except Exception:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Corrupted token payload.")

    now = time.time()
    if payload.get("exp", 0) < now:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Verification token has expired. Please request a new one.")

    if payload.get("pur") != "guest_verify":
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Invalid token purpose.")

    if str(payload.get("oid")) != str(expected_order_id):
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Verification token does not match this order.")

    return payload


def create_guest_session_token(
    order_id: str,
    email: str,
    scopes: Optional[List[str]] = None,
    ttl_seconds: int = GUEST_SESSION_TOKEN_TTL,
) -> str:
    """Issue a verified guest session capability token granting scoped access to an order."""
    now = time.time()
    default_scopes = ["order:view", "order:download", "quote:action"]
    payload = {
        "oid": str(order_id),
        "em": email.strip().lower(),
        "pur": "guest_session",
        "scp": scopes or default_scopes,
        "iat": int(now),
        "exp": int(now + ttl_seconds),
        "rnd": os.urandom(8).hex(),
    }
    raw_payload = json.dumps(payload, separators=(",", ":")).encode("utf-8")
    b64_payload = _b64encode(raw_payload)
    sig = hmac.new(_get_signing_key(), b64_payload.encode("utf-8"), hashlib.sha256).digest()
    b64_sig = _b64encode(sig)
    return f"{b64_payload}.{b64_sig}"


def verify_guest_session_token(
    token: str,
    expected_order_id: Optional[str] = None,
    required_scope: Optional[str] = None,
) -> Dict[str, Any]:
    """Validate a guest session token and enforce order ID and scope permissions."""
    if not token or "." not in token:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Invalid guest session token format.")
    parts = token.split(".")
    if len(parts) != 2:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Invalid guest session token format.")
    b64_payload, b64_sig = parts

    expected_sig = hmac.new(_get_signing_key(), b64_payload.encode("utf-8"), hashlib.sha256).digest()
    try:
        actual_sig = _b64decode(b64_sig)
    except Exception:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Invalid token signature.")

    if not hmac.compare_digest(expected_sig, actual_sig):
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Invalid or tampered guest session token.")

    try:
        payload = json.loads(_b64decode(b64_payload).decode("utf-8"))
    except Exception:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Corrupted token payload.")

    now = time.time()
    if payload.get("exp", 0) < now:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Guest session has expired. Please verify again.")

    if payload.get("pur") != "guest_session":
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Invalid token purpose.")

    if expected_order_id and str(payload.get("oid")) != str(expected_order_id):
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Guest session token does not match this order.")

    if required_scope:
        scopes = payload.get("scp") or []
        if required_scope not in scopes:
            raise HTTPException(
                status.HTTP_403_FORBIDDEN,
                f"Guest session does not have the required permission: {required_scope}",
            )

    return payload


# ──────────────────────────────────────────────────────────────────────────────
# Request Token Extraction & Order Authorization Helper
# ──────────────────────────────────────────────────────────────────────────────

def extract_guest_token(request: Request) -> Optional[str]:
    """Extract a guest token from X-Guest-Token header, Authorization header, or query params."""
    header_token = request.headers.get("X-Guest-Token")
    if header_token and header_token.strip():
        return header_token.strip()

    auth_header = request.headers.get("Authorization", "")
    if auth_header.startswith("Bearer "):
        candidate = auth_header[7:].strip()
        # Guest tokens contain payload.sig with standard dot separator
        if candidate.count(".") == 1:
            return candidate

    query_params = request.query_params
    for key in ("guestToken", "guest_token", "token"):
        q_token = query_params.get(key)
        if q_token and q_token.strip():
            return q_token.strip()

    return None


def is_order_verified_for_request(
    order_id: str,
    request: Request,
    required_scope: Optional[str] = "order:view",
) -> bool:
    """Return True if the request carries a valid guest session token authorizing order_id."""
    token = extract_guest_token(request)
    if not token:
        return False
    try:
        verify_guest_session_token(token, expected_order_id=order_id, required_scope=required_scope)
        return True
    except HTTPException:
        return False
    except Exception as e:
        logger.warning(f"Error checking guest session verification: {e}")
        return False


# ──────────────────────────────────────────────────────────────────────────────
# Rate Limiting Helpers
# ──────────────────────────────────────────────────────────────────────────────

def _sweep_stale(now: float):
    global _last_sweep
    if now - _last_sweep < _SWEEP_INTERVAL:
        return
    _last_sweep = now
    cutoff = now - RATE_LIMIT_WINDOW
    for d in (_verify_request_counts, _confirm_attempt_counts):
        for stale in [k for k, ts in d.items() if not ts or ts[-1] <= cutoff]:
            del d[stale]


async def check_verify_request_rate_limit(request: Request, order_id: str):
    """Enforce maximum verification requests per IP and order ID."""
    client_ip = request.client.host if request.client else "unknown"
    key = f"{client_ip}:{order_id}"
    now = time.time()
    cutoff = now - RATE_LIMIT_WINDOW

    async with _rate_limit_lock:
        _sweep_stale(now)
        timestamps = _verify_request_counts.get(key, [])
        valid_timestamps = [t for t in timestamps if t > cutoff]
        _verify_request_counts[key] = valid_timestamps

        if len(valid_timestamps) >= MAX_VERIFY_REQUESTS:
            raise HTTPException(
                status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                detail="Too many verification requests for this order. Please try again later.",
            )
        valid_timestamps.append(now)


async def check_confirm_attempt_rate_limit(request: Request, order_id: str):
    """Enforce maximum confirmation attempts to prevent brute force token attacks."""
    client_ip = request.client.host if request.client else "unknown"
    key = f"{client_ip}:{order_id}"
    now = time.time()
    cutoff = now - RATE_LIMIT_WINDOW

    async with _rate_limit_lock:
        _sweep_stale(now)
        timestamps = _confirm_attempt_counts.get(key, [])
        valid_timestamps = [t for t in timestamps if t > cutoff]
        _confirm_attempt_counts[key] = valid_timestamps

        if len(valid_timestamps) >= MAX_CONFIRM_ATTEMPTS:
            raise HTTPException(
                status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                detail="Too many failed verification attempts. Please request a new verification link.",
            )
        valid_timestamps.append(now)
