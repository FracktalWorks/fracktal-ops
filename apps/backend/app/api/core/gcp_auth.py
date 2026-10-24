import os
import time
import logging
from typing import Optional

logger = logging.getLogger("uvicorn")

_cached_tokens: dict[str, str] = {}
_token_expiries: dict[str, float] = {}
# Off Cloud Run with no Google credentials (a laptop, a CI runner), every
# lookup failed the same way after ~3 s of probing for a metadata server,
# blocking the event loop on every slicer/DFM call. Remembered for the life
# of the process there. Never on Cloud Run (K_SERVICE is set): the same error
# there is a passing metadata-server hiccup, and remembering it would send
# unauthenticated calls until the next retry.
_no_credentials_here = False


def get_cloud_run_identity_token(audience: str) -> Optional[str]:
    """
    Fetches an OIDC Identity Token for the given audience (Cloud Run URL).
    Returns None if not running in a Google Cloud environment or if credentials
    are unavailable (e.g., local development without gcloud auth).
    Caches the token for 50 minutes (tokens are valid for 1 hour).

    """
    global _cached_tokens, _token_expiries, _no_credentials_here

    now = time.time()
    if audience in _cached_tokens and now < _token_expiries.get(audience, 0):
        return _cached_tokens[audience]
    if _no_credentials_here:
        return None

    try:
        from google.auth.transport.requests import Request
        import google.oauth2.id_token
        from google.auth.exceptions import DefaultCredentialsError
    except ImportError:
        logger.warning("google-auth not installed, cannot fetch identity token.")
        return None

    try:
        req = Request()
        token = google.oauth2.id_token.fetch_id_token(req, audience)
        _cached_tokens[audience] = token
        _token_expiries[audience] = now + (50 * 60)  # Cache for 50 mins
        return _cached_tokens[audience]
    except DefaultCredentialsError as e:
        if not os.environ.get("K_SERVICE"):
            _no_credentials_here = True
        logger.debug(f"Could not fetch identity token (likely local dev): {e}")
        return None
    except Exception as e:
        # A metadata-server or token-endpoint error
        logger.debug(f"Could not fetch identity token: {e}")
        return None
