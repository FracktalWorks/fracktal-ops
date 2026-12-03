"""
email_config_check.py — say loudly, at startup, when production can't send email.

Production ran for weeks with no email provider configured (issue #395): every
order confirmation, quote and receipt was only written to the log, and the only
sign was a WARNING per email that nobody was paged on. This check runs once at
startup and logs at ERROR when the deployed environment is production and no
provider can send. ERROR lines become Sentry events (main.py's
LoggingIntegration, event_level=ERROR), so a misconfigured deploy alerts once
instead of failing quietly.

It never changes how email is sent or blocks startup: a deploy with no email is
still better than no deploy. Outside production (local dev, tests, staging) the
same gap is a WARNING, because log-only email is normal there.

"Can send" means one of:
- EMAIL_PROVIDER unset or "smtp", with SMTP_HOST set. SMTP_USER and
  SMTP_PASSWORD must be both set or both unset: email.py only logs in when it
  has both, so one without the other fails at the relay on every send.
- EMAIL_PROVIDER "brevo", with BREVO_API_KEY set.
EMAIL_PROVIDER "log" (or any other value) cannot send. EMAIL_PROVIDER and the
Brevo provider come with the durable-notifications work; on main today only the
SMTP path exists, and an unset EMAIL_PROVIDER reads as SMTP either way.
"""

import logging
import os
from typing import Mapping, Optional

logger = logging.getLogger("uvicorn")

PRODUCTION_ENVIRONMENTS = frozenset({"production"})


def email_config_problem(env: Mapping[str, str]) -> Optional[str]:
    """The reason email can't be sent with this environment, or None if it can."""
    provider = (env.get("EMAIL_PROVIDER") or "").strip().lower()

    if provider in ("", "smtp"):
        if not (env.get("SMTP_HOST") or "").strip():
            return "SMTP_HOST is not set, so every email is only written to the log"
        has_user = bool((env.get("SMTP_USER") or "").strip())
        has_password = bool((env.get("SMTP_PASSWORD") or "").strip())
        if has_user != has_password:
            missing = "SMTP_PASSWORD" if has_user else "SMTP_USER"
            return f"SMTP_HOST is set but {missing} is not, so the relay will refuse every send"
        return None

    if provider == "brevo":
        if not (env.get("BREVO_API_KEY") or "").strip():
            return "EMAIL_PROVIDER is brevo but BREVO_API_KEY is not set"
        return None

    if provider == "log":
        return "EMAIL_PROVIDER is log, so every email is only written to the log"

    return f"EMAIL_PROVIDER {provider!r} is not a provider this backend supports"


def check_email_config(env: Optional[Mapping[str, str]] = None) -> Optional[str]:
    """Log the email-config problem, if any: ERROR in production, else WARNING.

    Returns the problem (or None) so callers and tests can see what was found.
    Never raises.
    """
    env = os.environ if env is None else env
    problem = email_config_problem(env)
    if problem is None:
        return None

    environment = (env.get("SENTRY_ENVIRONMENT") or "development").strip().lower()
    message = f"Email is not configured ({environment}): {problem}. Customers get no order, quote or receipt email."
    if environment in PRODUCTION_ENVIRONMENTS:
        logger.error(message)
    else:
        logger.warning(message)
    return problem
