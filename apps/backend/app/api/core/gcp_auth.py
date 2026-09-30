import time
import logging
from typing import Optional

logger = logging.getLogger("uvicorn")

_cached_tokens: dict[str, str] = {}
_token_expiries: dict[str, float] = {}

def get_cloud_run_identity_token(audience: str) -> Optional[str]:
    """
    Fetches an OIDC Identity Token for the given audience (Cloud Run URL).
    Returns None if not running in a Google Cloud environment or if credentials
    are unavailable (e.g., local development without gcloud auth).
    Caches the token for 50 minutes (tokens are valid for 1 hour).
    
    WARNING: This caching logic duplicates estimator_client._auth_headers (from #299).
    Will consolidate with #299's helper on the next rebase from main.
    WARNING: A duplicate of this OIDC fetch/cache logic exists in apps/estimator/slicer_backend.py.
    Keep both in sync until extracted to a shared internal package.
    """
    global _cached_tokens, _token_expiries
    
    now = time.time()
    if audience in _cached_tokens and now < _token_expiries.get(audience, 0):
        return _cached_tokens[audience]
        
    try:
        from google.auth.transport.requests import Request
        import google.oauth2.id_token
        from google.auth.exceptions import DefaultCredentialsError
        
        req = Request()
        token = google.oauth2.id_token.fetch_id_token(req, audience)
        _cached_tokens[audience] = token
        _token_expiries[audience] = now + (50 * 60)  # Cache for 50 mins
        return _cached_tokens[audience]
    except ImportError:
        logger.warning("google-auth not installed, cannot fetch identity token.")
        return None
    except Exception as e:
        # DefaultCredentialsError (no ADC locally) or a metadata-server error
        logger.debug(f"Could not fetch identity token (likely local dev): {e}")
        return None
