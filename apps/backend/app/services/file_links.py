"""
Signed, expiring links for stored model files (GET /api/files/<key>).

Before this, anyone holding a file link could download the file forever: the
key is a SHA-256 (not guessable), but links travel -- emails, browser
history, screenshots, logs. Now a link only works with an ``exp`` + ``sig``
query pair minted by the backend:

    /api/files/quote/<sha>.stl?exp=1791900000&sig=<hmac>

Who gets a signed link: whoever a route already decided may see the record
that carries it. ``SignedFileUrlMiddleware`` signs every file link in a JSON
response on its way out, so each route's own access check (customer
ownership, staff role, a project's unguessable id) decides -- the same rule
that already decided whether the caller sees that quote/order/project at all.

The database always stores the plain link (``canonical_file_url``); a
signature is never persisted, and a stale one is replaced on the way out.
"""

import hashlib
import hmac
import json
import os
import re
import time
from typing import Annotated, Optional

from pydantic import AfterValidator

_MARKER = "/api/files/"

# Links stay valid this long after the response that carried them. Long
# enough for a working session (open a project, leave the tab, come back);
# reloading the page fetches the records again and gets fresh links.
TTL_SECONDS = int(os.getenv("FILE_URL_TTL_SECONDS", str(24 * 3600)))

# Kill switch: "false" serves files without a signature again (old behaviour)
# while still signing links, so it can be flipped without a deploy.
REQUIRE_SIGNATURE = os.getenv("FILE_URL_REQUIRE_SIGNATURE", "true").strip().lower() != "false"


def _key() -> bytes:
    # A dedicated secret if set; otherwise derived from JWT_SECRET_KEY (already
    # required at startup) under its own label, so it's never the JWT key itself.
    dedicated = os.getenv("FILE_URL_SIGNING_KEY")
    if dedicated:
        return dedicated.encode()
    base = os.getenv("JWT_SECRET_KEY", "")
    if not base:
        raise RuntimeError("JWT_SECRET_KEY (or FILE_URL_SIGNING_KEY) must be set to sign file links.")
    return hmac.new(base.encode(), b"fracktal-file-links-v1", hashlib.sha256).digest()


def _sig(storage_key: str, exp: int, order_id: Optional[str] = None) -> str:
    msg = f"{storage_key}\n{exp}\n{order_id or ''}".encode()
    return hmac.new(_key(), msg, hashlib.sha256).hexdigest()[:32]


def canonical_file_url(url: Optional[str]) -> Optional[str]:
    """The stored form of a file link: no signature/query, no fragment."""
    if not url or _MARKER not in url:
        return url
    return url.split("#", 1)[0].split("?", 1)[0]


# For request models that accept a file link from the client (it may be a
# signed one): stored and looked up in its plain form.
StoredFileUrl = Annotated[Optional[str], AfterValidator(canonical_file_url)]


def sign_file_url(url: str, order_id: Optional[str] = None, ttl_seconds: Optional[int] = None, now: Optional[float] = None) -> str:
    """Append a fresh exp/sig (and optional bound order_id) to a file link (replacing any old one)."""
    plain = canonical_file_url(url) or url
    idx = plain.find(_MARKER)
    if idx == -1:
        return url
    storage_key = plain[idx + len(_MARKER):]
    ttl = ttl_seconds if ttl_seconds is not None else TTL_SECONDS
    exp = int((now if now is not None else time.time()) + ttl)
    sig = _sig(storage_key, exp, order_id)
    if order_id:
        return f"{plain}?exp={exp}&sig={sig}&order_id={order_id}"
    return f"{plain}?exp={exp}&sig={sig}"


def verify(storage_key: str, exp: Optional[str], sig: Optional[str], order_id: Optional[str] = None, now: Optional[float] = None) -> bool:
    if not exp or not sig:
        return False
    try:
        exp_i = int(exp)
    except ValueError:
        return False
    if exp_i < (now if now is not None else time.time()):
        return False
    if hmac.compare_digest(_sig(storage_key, exp_i, order_id), sig):
        return True
    if order_id and hmac.compare_digest(_sig(storage_key, exp_i, None), sig):
        return True
    return False


# A file link inside a JSON document: the marker, then the key up to the
# closing quote / query / whitespace. Absolute or relative.
_API_ROUTES = {"upload", "rotate-and-save"}
_LINK_IN_JSON = re.compile(r'((?:https?://[^"\s\\]+?)?/api/files/)([^"?#\s\\]+)(\?[^"#\s\\]*)?')


def sign_links_in_json(body: bytes, now: Optional[float] = None) -> bytes:
    """Sign every file link in a JSON response body. Bodies without a link
    are returned untouched (the common case: one substring check)."""
    if b"/api/files/" not in body:
        return body
    text = body.decode("utf-8")
    t = now if now is not None else time.time()
    exp = int(t + TTL_SECONDS)

    def repl(m: "re.Match[str]") -> str:
        prefix, raw_key = m.group(1), m.group(2)
        # The key as the server will see it after the client parses the JSON
        # (\uXXXX escapes resolved).
        try:
            storage_key = json.loads(f'"{raw_key}"')
        except ValueError:
            storage_key = raw_key
        if not storage_key or storage_key in _API_ROUTES:
            return m.group(0)  # API routes under /api/files, not stored files
        return f"{prefix}{raw_key}?exp={exp}&sig={_sig(storage_key, exp)}"

    return _LINK_IN_JSON.sub(repl, text).encode("utf-8")


def content_disposition(requested_name: Optional[str], fallback: str) -> str:
    """Download header naming the file ``requested_name`` (path parts and
    control characters stripped) or, without one, the storage name."""
    from urllib.parse import quote

    name = (requested_name or "").replace("\\", "/").split("/")[-1]
    name = "".join(ch for ch in name if ch.isprintable() and ch not in '"').strip()[:255] or fallback
    ascii_name = name.encode("ascii", "replace").decode().replace("?", "_")
    return f"attachment; filename=\"{ascii_name}\"; filename*=UTF-8''{quote(name)}"
