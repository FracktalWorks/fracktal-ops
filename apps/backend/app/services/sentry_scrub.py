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
the event, frame variables and request data included, every bcrypt hash,
and any text that holds a password or secret field (a user row's repr with
passwordHash= or totpSecret=), such as a request model's repr
(`LoginRequest(email=..., password='...')`) or a raw JSON body, or is a
two-factor request model's repr (`TotpEnableRequest(code='...')`). A bare
`code` key is blanked only when its value looks like a one-time code (6 to
8 digits), so error codes (`P2002`) and details (`{"code": "totp_invalid"}`)
stay readable.
"""

import re
import typing

REDACTED = "[redacted]"

_JWT = re.compile(r"eyJ[A-Za-z0-9_-]*\.[A-Za-z0-9_-]+\.[A-Za-z0-9_-]*")

# Keys whose value is blanked wherever they appear (compared lower-cased); any
# key containing "password", or ending in "totpcode", is too
# (confirm_password, passwordHash, ...). `secret`: a two-factor secret in
# totp.py's frames.
SENSITIVE_KEYS = frozenset({
    "password", "newpassword", "currentpassword", "plain_password",
    "totpcode", "token", "access_token", "setuptoken", "secret", "totpsecret",
})
# A password or secret field inside text: `password=`, `passwordHash=`,
# `totpSecret=` (a repr such as a user row's), `"password":` (JSON).
_PASSWORD_FIELD = re.compile(r"(password|secret)\w*['\"]?\s*[:=]", re.IGNORECASE)
# A bcrypt hash anywhere in text (a stored password hash in a local).
_BCRYPT_HASH = re.compile(r"\$2[aby]\$\d\d\$[./A-Za-z0-9]{53}")
# A two-factor request model's repr: TotpEnableRequest(code='654321').
_TOTP_MODEL = re.compile(r"\bTotp\w*\(")
# A one-time code as a value or a frame variable's repr: 654321, '654321',
# and as typed with a separator, which totp.matching_step accepts: '192 018',
# '192-018'. Digits only once spaces and dashes are gone, 6 to 8 of them.
_ONE_TIME_CODE = re.compile(r"\d{6,8}", re.ASCII)


def _looks_like_one_time_code(item: typing.Any) -> bool:
    text = str(item).strip().strip("'\"")
    return bool(_ONE_TIME_CODE.fullmatch(re.sub(r"[\s-]", "", text)))


def is_sensitive_key(key: typing.Any) -> bool:
    name = str(key).lower()
    return name in SENSITIVE_KEYS or "password" in name or name.endswith("totpcode")


def _is_sensitive(key: typing.Any, item: typing.Any) -> bool:
    if item is None:
        return False
    if is_sensitive_key(key):
        return True
    # A bare `code` only when it holds a one-time code, not an error code.
    return str(key).lower() == "code" and _looks_like_one_time_code(item)


def scrub_text(value: str) -> str:
    if _PASSWORD_FIELD.search(value) or _TOTP_MODEL.search(value):
        return REDACTED
    return _BCRYPT_HASH.sub(REDACTED, _JWT.sub(REDACTED, value))


def _scrub(value: typing.Any, depth: int = 0) -> typing.Any:
    if depth > 50:
        return value
    if isinstance(value, str):
        return scrub_text(value)
    if isinstance(value, dict):
        return {
            key: REDACTED if _is_sensitive(key, item) else _scrub(item, depth + 1)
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
