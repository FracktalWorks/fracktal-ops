"""Telling an engine's storage failure from an engine fault (Metorite 1588).

With ENGINES_READ_FROM_STORAGE on, the backend sends slicer-service and the
DFM engine a storage key instead of the bytes of a file over 31 MiB. When
the engine can't read that key -- the bucket isn't set or allowed on that
service, the object is gone, the key or the internal key is refused, or the
deployed engine predates storageKey -- the part goes to staff (422
LARGE_FILE), and it is not an outage of the engine: neither circuit breaker
counts it.

Both engines mark these answers with ``error_code`` (slicer-service
main.py ``_storage_error``, DFM-Engine main.py ``StorageRequestError``). An
engine from before storageKey answers FastAPI's own 422 ("Field required"
for ``file``), recognised here too.
"""

from typing import Any, Optional

STORAGE_ERROR_CODES = frozenset({
    "STORAGE_KEY_INVALID",
    "STORAGE_KEY_FORBIDDEN",
    "STORAGE_OBJECT_MISSING",
    "STORAGE_UNAVAILABLE",
})

STORAGE_KEY_UNSUPPORTED = "STORAGE_KEY_UNSUPPORTED"


def storage_read_failure(response: Any) -> Optional[str]:
    """The reason code when ``response`` (to a storageKey request) is a
    storage failure, else None."""
    try:
        body = response.json()
    except Exception:
        return None
    if not isinstance(body, dict):
        return None
    code = body.get("error_code")
    if code in STORAGE_ERROR_CODES:
        return code
    detail = body.get("detail")
    if response.status_code == 422 and isinstance(detail, list):
        for item in detail:
            loc = item.get("loc") if isinstance(item, dict) else None
            if isinstance(loc, (list, tuple)) and "file" in loc:
                return STORAGE_KEY_UNSUPPORTED
    return None
