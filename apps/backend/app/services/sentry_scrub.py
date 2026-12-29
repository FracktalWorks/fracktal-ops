"""sentry_scrub.py — no signed link or session token reaches an error report.

sentry-sdk sends each frame's local variables with an exception, plus log
messages, breadcrumbs and the request. A login, reset or quote-claim token is
a JWT, and one in a local variable (a request body model, say) went out with
the report: anyone who can read Sentry could use it. Its own scrubber only
blanks values under keys such as "token", not a token inside another value.

`scrub_event` (main.py's `before_send`) blanks every JWT-shaped string
anywhere in the event: three base64url segments joined by dots, the first
starting `eyJ` (base64 of `{"`, how every JWT header starts).
"""

import re
import typing

REDACTED = "[redacted]"

_JWT = re.compile(r"eyJ[A-Za-z0-9_-]*\.[A-Za-z0-9_-]+\.[A-Za-z0-9_-]*")


def scrub_text(value: str) -> str:
    return _JWT.sub(REDACTED, value)


def _scrub(value: typing.Any, depth: int = 0) -> typing.Any:
    if depth > 50:
        return value
    if isinstance(value, str):
        return scrub_text(value)
    if isinstance(value, dict):
        return {key: _scrub(item, depth + 1) for key, item in value.items()}
    if isinstance(value, list):
        return [_scrub(item, depth + 1) for item in value]
    if isinstance(value, tuple):
        return tuple(_scrub(item, depth + 1) for item in value)
    return value


def scrub_event(event: typing.Any, hint: typing.Any = None) -> typing.Any:
    """Sentry `before_send`: the event with every JWT-shaped string blanked,
    in frame variables, messages, breadcrumbs, the request and extra data."""
    return _scrub(event)
