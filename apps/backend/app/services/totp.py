"""Time-based one-time codes (RFC 6238) for staff two-factor login (#527 step 4).

The same 6-digit, 30-second codes Google Authenticator, Microsoft
Authenticator, 1Password and Authy produce. Written against the RFC with the
standard library (HMAC-SHA1) so login adds no new dependency; the RFC's own
test vectors are in test_totp.py.

The shared secret is stored encrypted (Fernet). The key comes from
TOTP_ENCRYPTION_KEY, or is derived from JWT_SECRET_KEY when that is unset, so
a database copy alone (a backup, a TablePlus session) can't produce codes.
Changing whichever key is in use makes every stored secret unreadable; auth.py
then clears each one at that person's next login and they set two-factor login
up again (_clear_unreadable_secret). Set TOTP_ENCRYPTION_KEY in production so a
JWT_SECRET_KEY rotation doesn't cause that.
"""
from __future__ import annotations

import base64
import hashlib
import hmac
import os
import secrets
import struct
import time
from typing import Optional
from urllib.parse import quote

from cryptography.fernet import Fernet, InvalidToken

DIGITS = 6
STEP_SECONDS = 30
# Accept the code before and after the current one too, so a phone clock a
# few seconds off, or a code typed just as it rolled over, still works.
WINDOW_STEPS = 1
ISSUER = "Fracktal Quotes"


def generate_secret() -> str:
    """A new random 160-bit secret, base32 without padding (what apps expect)."""
    return base64.b32encode(secrets.token_bytes(20)).decode("ascii").rstrip("=")


def _secret_bytes(secret: str) -> bytes:
    cleaned = secret.strip().replace(" ", "").upper()
    return base64.b32decode(cleaned + "=" * (-len(cleaned) % 8))


def current_step(now: Optional[float] = None) -> int:
    return int((time.time() if now is None else now) // STEP_SECONDS)


def code_at(secret: str, step: int) -> str:
    """The code for one 30-second step (RFC 4226 dynamic truncation)."""
    digest = hmac.new(_secret_bytes(secret), struct.pack(">Q", step), hashlib.sha1).digest()
    offset = digest[-1] & 0x0F
    value = struct.unpack(">I", digest[offset:offset + 4])[0] & 0x7FFFFFFF
    return str(value % (10 ** DIGITS)).zfill(DIGITS)


def matching_step(secret: str, code: Optional[str], now: Optional[float] = None) -> Optional[int]:
    """The step whose code equals `code`, within the window, or None.

    The caller stores the step and refuses any step at or before it, so a
    code can't be used twice (someone reading it over a shoulder)."""
    cleaned = (code or "").strip().replace(" ", "")
    if len(cleaned) != DIGITS or not cleaned.isdigit():
        return None
    step = current_step(now)
    found: Optional[int] = None
    # Check every candidate (no early return) so timing doesn't say which matched.
    for candidate in range(step - WINDOW_STEPS, step + WINDOW_STEPS + 1):
        if hmac.compare_digest(code_at(secret, candidate), cleaned) and found is None:
            found = candidate
    return found


def otpauth_uri(secret: str, account: str) -> str:
    """The otpauth:// link an authenticator app scans from the QR code."""
    label = quote(f"{ISSUER}:{account}")
    return (
        f"otpauth://totp/{label}?secret={secret}&issuer={quote(ISSUER)}"
        f"&algorithm=SHA1&digits={DIGITS}&period={STEP_SECONDS}"
    )


def _fernet() -> Fernet:
    configured = os.getenv("TOTP_ENCRYPTION_KEY")
    if configured:
        return Fernet(configured.encode("ascii"))
    base = os.getenv("JWT_SECRET_KEY")
    if not base:
        raise RuntimeError("JWT_SECRET_KEY is not set; cannot protect two-factor secrets.")
    # Domain-separated, so this key is never the JWT signing key itself.
    derived = hashlib.sha256(b"fracktal-totp-secret-v1:" + base.encode("utf-8")).digest()
    return Fernet(base64.urlsafe_b64encode(derived))


def encrypt_secret(secret: str) -> str:
    return _fernet().encrypt(secret.encode("ascii")).decode("ascii")


def decrypt_secret(stored: Optional[str]) -> Optional[str]:
    """The plain secret, or None if it's missing or the key changed."""
    if not stored:
        return None
    try:
        return _fernet().decrypt(stored.encode("ascii")).decode("ascii")
    except (InvalidToken, ValueError):
        return None
