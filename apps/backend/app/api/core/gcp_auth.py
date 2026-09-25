import time
import logging
from typing import Optional

logger = logging.getLogger("uvicorn")

_cached_token: Optional[str] = None
_token_expiry: float = 0.0

def get_cloud_run_identity_token(audience: str) -> Optional[str]:
    """
    Fetches an OIDC Identity Token for the given audience (Cloud Run URL).
    Returns None if not running in a Google Cloud environment or if credentials
    are unavailable (e.g., local development without gcloud auth).
    Caches the token for 50 minutes (tokens are valid for 1 hour).
    """
    global _cached_token, _token_expiry
    
    now = time.time()
    if _cached_token and now < _token_expiry:
        return _cached_token
        
    try:
        from google.auth.transport.requests import Request
        import google.oauth2.id_token
        from google.auth.exceptions import DefaultCredentialsError
        
        req = Request()
        token = google.oauth2.id_token.fetch_id_token(req, audience)
        _cached_token = token
        _token_expiry = now + (50 * 60)  # Cache for 50 mins
        return _cached_token
    except ImportError:
        logger.warning("google-auth not installed, cannot fetch identity token.")
        return None
    except Exception as e:
        # DefaultCredentialsError or DefaultCredentialsError
        logger.debug(f"Could not fetch identity token (likely local dev): {e}")
        return None
