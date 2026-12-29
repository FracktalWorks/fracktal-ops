"""sentry_scrub.py — no signed link or session token reaches an error report.

sentry-sdk sends each frame's local variables with an exception, plus log
messages, breadcrumbs and the request. A login, reset or quote-claim token is
a JWT, and one in a local variable (a request body model, say) went out with
the report: anyone who can read Sentry could use it. Its own scrubber only
blanks values under keys such as "token", not a token inside another value.

`scrub_event` (main.py's `before_send`) blanks every JWT-shaped string
anywhere in the event: three base64url segments joined by dots, the first
starting `eyJ` (base64 of `{"`, how every JWT header starts).

It also blanks secrets that aren't JWTs (review of Metorite 1574): the value
under any sensitive key (a password, a two-factor code, a token) anywhere in
the event, frame variables and request data included, and any text that
holds a password field, such as a request model's repr
(`LoginRequest(email=..., password='...')`) or a raw JSON body.
"""

import re
import typing

REDACTED = "[redacted]"

_JWT = re.compile(r"eyJ[A-Za-z0-9_-]*\.[A-Za-z0-9_-]+\.[A-Za-z0-9_-]*")

# Keys whose value is blanked wherever they appear (compared lower-cased); any
# key containing "password" is too (confirm_password, passwordHash, ...).
SENSITIVE_KEYS = frozenset({
    "password", "newpassword", "currentpassword", "plain_password",
    "totpcode", "code", "token", "access_token", "setuptoken",
})
# A password field inside text: `password=` (a repr), `"password":` (JSON).
_PASSWORD_FIELD = re.compile(r"password['\"]?\s*[:=]", re.IGNORECASE)


def is_sensitive_key(key: typing.Any) -> bool:
    name = str(key).lower()
    return name in SENSITIVE_KEYS or "password" in name


def scrub_text(value: str) -> str:
    if _PASSWORD_FIELD.search(value):
        return REDACTED
    return _JWT.sub(REDACTED, value)


def _scrub(value: typing.Any, depth: int = 0) -> typing.Any:
    if depth > 50:
        return value
    if isinstance(value, str):
        return scrub_text(value)
    if isinstance(value, dict):
        return {
            key: REDACTED if item is not None and is_sensitive_key(key) else _scrub(item, depth + 1)
            for key, item in value.items()
        }
    if isinstance(value, list):
        return [_scrub(item, depth + 1) for item in value]
    if isinstance(value, tuple):
        return tuple(_scrub(item, depth + 1) for item in value)
    return value


def scrub_event(event: typing.Any, hint: typing.Any = None) -> typing.Any:
    """Sentry `before_send`: the event with every JWT-shaped string, every
    sensitive key's value and every text holding a password field blanked, in
    frame variables, messages, breadcrumbs, the request and extra data."""
    return _scrub(event)
