from fastapi import APIRouter, HTTPException, status, Depends, Request, Response
from pydantic import BaseModel, EmailStr
import asyncio
import bcrypt
import hashlib
import hmac
import time
from collections import defaultdict, deque
from datetime import datetime, timedelta, timezone
from threading import Lock
import jwt
import logging
import os
import uuid
from typing import Any, Literal, Optional, List

from prisma import Json

from app.api.core.db import db
from app.services import totp
from app.services.customer_snapshot import email_match_filter, normalize_customer_email, same_email

logger = logging.getLogger(__name__)

router = APIRouter()
logger = logging.getLogger("uvicorn")


# ──────────────────────────────────────────────
# Login rate limiting
# ──────────────────────────────────────────────
# A brute-forced staff/admin account directly controls pricing config
# (engine_config.py's admin-only routes) -- /login, /internal/login, and
# /admin/login had no rate limiting or lockout at all, a real security
# gap, not a cosmetic one. Per-(IP, email) sliding window. The shared,
# database-backed limit below (enforce_login_rate_limit, #527) is what login
# and register use; this in-memory one is its fallback when the
# login_attempts table can't be used, and counts per instance only.
_LOGIN_WINDOW_SECONDS = 60
_LOGIN_MAX_ATTEMPTS = 5
_login_attempts: dict = defaultdict(deque)
_login_attempts_lock = Lock()

# Each deque self-trims its own stale timestamps, but nothing ever removed
# the outer dict KEY itself -- a (IP, email) pair that's attempted once and
# never again left an empty-but-present deque behind forever, an unbounded
# leak keyed by every unique pair a login attempt has ever seen (CLAUDE.md's
# 2026-08-24 full-stack complexity audit). Piggybacks a periodic sweep on
# the existing lock/call path instead of a separate thread/scheduler --
# this endpoint's own traffic is what drives the dict's growth, so it's
# also naturally what should drive its cleanup.
_LOGIN_SWEEP_INTERVAL_SECONDS = 300
_last_login_sweep = 0.0


def _check_login_rate_limit(request: Request, email: str) -> None:
    """
    Raises HTTPException(429) once the caller has made
    _LOGIN_MAX_ATTEMPTS login attempts (successful or not -- simplest
    correct behavior for a first pass, see module comment) for the same
    (client IP, email) pair within _LOGIN_WINDOW_SECONDS. Keyed on the
    pair rather than IP alone (so one shared office IP can't lock every
    account behind it out from a single attacker targeting one email) or
    email alone (so a distributed attacker spraying many guessed emails
    from one IP is still limited per guess, not given one shared budget
    across all of them).
    """
    global _last_login_sweep
    client_ip = request.client.host if request.client else "unknown"
    key = f"{client_ip}:{(email or '').strip().lower()}"
    now = time.monotonic()
    with _login_attempts_lock:
        if now - _last_login_sweep > _LOGIN_SWEEP_INTERVAL_SECONDS:
            _last_login_sweep = now
            for stale_key in [
                k for k, dq in _login_attempts.items()
                if not dq or now - dq[-1] > _LOGIN_WINDOW_SECONDS
            ]:
                del _login_attempts[stale_key]

        hits = _login_attempts[key]
        while hits and now - hits[0] > _LOGIN_WINDOW_SECONDS:
            hits.popleft()
        if len(hits) >= _LOGIN_MAX_ATTEMPTS:
            raise HTTPException(
                status.HTTP_429_TOO_MANY_REQUESTS,
                f"Too many login attempts for this account. Try again in a minute.",
            )
        hits.append(now)


# Shared limit (#527 step 5). The in-memory limit above counts per Cloud Run
# instance, so a scale-out or a restart reset it. Each allowed attempt is a
# login_attempts row, counted across every instance. A request already over
# the limit is refused without writing (so a flood costs one COUNT, and the
# lock lifts a minute after the attempts that caused it). An allowed attempt
# is written and counted again, so attempts arriving together on different
# instances see each other. If the table can't be used, the in-memory limit
# applies and an error is logged (at most every 10 minutes per instance).
_LOGIN_ATTEMPT_RETENTION = timedelta(hours=1)
_LOGIN_ATTEMPT_CLEANUP_SECONDS = 600
_LOGIN_FALLBACK_ALERT_SECONDS = 600
_last_attempt_cleanup: float | None = None
_last_fallback_alert: float | None = None

_TOO_MANY_LOGINS = "Too many login attempts for this account. Try again in a minute."
# The address cap's answer: about this network, not one account, and never
# how many attempts are allowed.
_TOO_MANY_FROM_ADDRESS = "Too many sign-in attempts from your network. Try again in a minute."


def _hashed_key(raw: str) -> str:
    """HMAC of a limit key: the table never holds a raw email or IP."""
    return hmac.new(SECRET_KEY.encode("utf-8"), raw.encode("utf-8"), hashlib.sha256).hexdigest()


def _attempt_key(client_ip: str, email: str) -> str:
    """HMAC of IP + email: the table never holds a raw email or IP."""
    return _hashed_key(f"{client_ip}:{(email or '').strip().lower()}")


async def _delete_old_login_attempts(now: datetime) -> None:
    """Best effort, at most every 10 minutes per instance; never fails a login."""
    global _last_attempt_cleanup
    tick = time.monotonic()
    if (
        _last_attempt_cleanup is not None
        and _last_attempt_cleanup > 0
        and tick - _last_attempt_cleanup < _LOGIN_ATTEMPT_CLEANUP_SECONDS
    ):
        return
    _last_attempt_cleanup = tick
    try:
        await db.loginattempt.delete_many(where={"createdAt": {"lt": now - _LOGIN_ATTEMPT_RETENTION}})
    except Exception:
        logger.warning("Could not delete old login attempts.", exc_info=True)


def _log_shared_limit_unavailable() -> None:
    global _last_fallback_alert
    tick = time.monotonic()
    if (
        _last_fallback_alert is None
        or _last_fallback_alert <= 0
        or tick - _last_fallback_alert >= _LOGIN_FALLBACK_ALERT_SECONDS
    ):
        _last_fallback_alert = tick
        logger.error(
            "Shared login rate limit unavailable (login_attempts); each instance is counting on its own.",
            exc_info=True,
        )
    else:
        logger.debug("Shared login rate limit still unavailable.", exc_info=True)


async def _shared_limit_reached(key: str, now: datetime, window_seconds: int, max_attempts: int) -> bool:
    """Count `key`'s attempts in the window, recording this one if it is
    allowed. Raises if the login_attempts table can't be used."""
    window = {"key": key, "createdAt": {"gte": now - timedelta(seconds=window_seconds)}}
    if await db.loginattempt.count(where=window) >= max_attempts:
        return True
    await db.loginattempt.create(data={"key": key, "createdAt": now})
    return await db.loginattempt.count(where=window) > max_attempts


async def enforce_login_rate_limit(
    request: Request,
    email: str,
    *,
    window_seconds: int = _LOGIN_WINDOW_SECONDS,
    max_attempts: int = _LOGIN_MAX_ATTEMPTS,
) -> None:
    """429 once (client IP, email) has made `max_attempts` attempts in
    `window_seconds` (login's 5 a minute by default), counted across every
    instance. The in-memory fallback always counts login's 5 a minute."""
    client_ip = request.client.host if request.client else "unknown"
    key = _attempt_key(client_ip, email)
    now = datetime.now(timezone.utc)
    try:
        over_limit = await _shared_limit_reached(key, now, window_seconds, max_attempts)
    except Exception:
        _log_shared_limit_unavailable()
        _check_login_rate_limit(request, email)
        return
    await _delete_old_login_attempts(now)
    if over_limit:
        raise HTTPException(status.HTTP_429_TOO_MANY_REQUESTS, _TOO_MANY_LOGINS)


# A cap on one key whatever the IP (e.g. reset emails to one address), in
# the same table. Its window must stay within _LOGIN_ATTEMPT_RETENTION, or old
# rows are deleted before they stop counting. If the table can't be used, an
# in-memory count per instance applies, as for the login limit.
_capped_attempts: dict = defaultdict(deque)
_CAPPED_SWEEP_SIZE = 1000


def _memory_cap_reached(key: str, window_seconds: int, max_attempts: int, *, store: Optional[dict] = None,
                        record: bool = True) -> bool:
    """In-memory count of `key` (one instance only). `store`: whose dict holds
    it, _capped_attempts by default; keep one window per store, as the sweep
    uses the window of the call that triggers it. record=False only looks."""
    store = _capped_attempts if store is None else store
    now = time.monotonic()
    with _login_attempts_lock:
        if len(store) > _CAPPED_SWEEP_SIZE:
            for stale in [k for k, dq in store.items() if not dq or now - dq[-1] > window_seconds]:
                del store[stale]
        hits = store[key]
        while hits and now - hits[0] > window_seconds:
            hits.popleft()
        if len(hits) >= max_attempts:
            return True
        if record:
            hits.append(now)
        return False


async def cap_reached(name: str, *, window_seconds: int, max_attempts: int,
                      memory_store: Optional[dict] = None, record: bool = True) -> bool:
    """True once `name` has been used `max_attempts` times in `window_seconds`,
    from any IP, counted across every instance. Only allowed uses count.
    `memory_store`: the in-memory fallback's dict (see _memory_cap_reached).
    record=False only counts: it writes nothing, and this use doesn't count."""
    if timedelta(seconds=window_seconds) > _LOGIN_ATTEMPT_RETENTION:
        raise ValueError("A cap's window can't outlast login_attempts retention.")
    key = _hashed_key(f"<cap>:{(name or '').strip().lower()}")
    now = datetime.now(timezone.utc)
    try:
        if record:
            reached = await _shared_limit_reached(key, now, window_seconds, max_attempts)
        else:
            window = {"key": key, "createdAt": {"gte": now - timedelta(seconds=window_seconds)}}
            return await db.loginattempt.count(where=window) >= max_attempts
    except Exception:
        _log_shared_limit_unavailable()
        return _memory_cap_reached(key, window_seconds, max_attempts, store=memory_store, record=record)
    await _delete_old_login_attempts(now)
    return reached


# Every login from one address, whatever the email, before any password is
# checked: a spray across many emails (each with its own per-email budget)
# would otherwise make the server run bcrypt for every guess. Counted across
# every instance; the in-memory fallback shares _login_attempts' 60 s window.
LOGINS_PER_IP_PER_MINUTE = 30


async def _ip_login_cap_reached(request: Request, *, record: bool = True) -> bool:
    client_ip = request.client.host if request.client else "unknown"
    return await cap_reached(
        f"<login-ip>:{client_ip}", window_seconds=_LOGIN_WINDOW_SECONDS,
        max_attempts=LOGINS_PER_IP_PER_MINUTE, memory_store=_login_attempts, record=record,
    )

# ──────────────────────────────────────────────
# JWT Config
# ──────────────────────────────────────────────

SECRET_KEY = os.getenv("JWT_SECRET_KEY")
if not SECRET_KEY:
    raise RuntimeError(
        "JWT_SECRET_KEY environment variable is not set. Refusing to start with "
        "a hardcoded/guessable secret — set it in .env (see .env.example)."
    )
ALGORITHM = "HS256"
ACCESS_TOKEN_EXPIRE_MINUTES = 60 * 24 * 7  # 1 week (customers)

# Staff sessions are short (#527): an admin or internal token can change every
# price, margin and machine rate, and nothing can revoke a token before it
# expires. get_current_user enforces this by the user's *current* role, so a
# customer token from before a promotion to staff is held to it too.
STAFF_ROLES = ("admin", "internal")
STAFF_ACCESS_TOKEN_EXPIRE_MINUTES = int(os.getenv("STAFF_ACCESS_TOKEN_EXPIRE_MINUTES", str(60 * 12)))


# Two-factor login (#527 step 4): an admin must enter a code from an
# authenticator app; internal staff may turn it on. ADMIN_TOTP_REQUIRED=0
# switches the requirement off (for an emergency, not for everyday use); an
# account that has already turned two-factor login on always needs its code.
ADMIN_TOTP_REQUIRED = os.getenv("ADMIN_TOTP_REQUIRED", "1").strip() != "0"
# A setup token proves the password only. It is good for setting up two-factor
# login and nothing else, and only for a short while.
TOTP_SETUP_PURPOSE = "totp_setup"
TOTP_SETUP_TOKEN_MINUTES = 15
# Wrong codes lock the account, counted in the database so every server sees
# them: 5 wrong codes lock it for 15 minutes, each further 5 for twice as long,
# up to a day. The per-IP login limit alone let someone holding the password
# guess from many addresses (review of #527 step 4).
TOTP_FAILURES_PER_LOCK = 5
TOTP_FIRST_LOCK_MINUTES = 15
TOTP_MAX_LOCK_MINUTES = 24 * 60


def totp_lock_minutes(failures: int) -> int:
    """How long the account locks once it reaches `failures` wrong codes in a
    row (a multiple of TOTP_FAILURES_PER_LOCK)."""
    rounds = max(failures // TOTP_FAILURES_PER_LOCK, 1)
    return min(TOTP_FIRST_LOCK_MINUTES * 2 ** (rounds - 1), TOTP_MAX_LOCK_MINUTES)


def access_token_lifetime(role: Optional[str]) -> timedelta:
    """How long a newly issued access token for this role lasts."""
    if role in STAFF_ROLES:
        return timedelta(minutes=STAFF_ACCESS_TOKEN_EXPIRE_MINUTES)
    return timedelta(minutes=ACCESS_TOKEN_EXPIRE_MINUTES)


def token_issued_at(payload: dict) -> Optional[datetime]:
    """When the token was issued (naive UTC). Tokens minted before `iat` was
    added (2026-12-01) all lasted ACCESS_TOKEN_EXPIRE_MINUTES, so their issue
    time is exp minus that."""
    iat = payload.get("iat")
    if iat is not None:
        return datetime.utcfromtimestamp(iat)
    exp = payload.get("exp")
    if exp is not None:
        return datetime.utcfromtimestamp(exp) - timedelta(minutes=ACCESS_TOKEN_EXPIRE_MINUTES)
    return None


# ──────────────────────────────────────────────
# Password helpers
# ──────────────────────────────────────────────

# bcrypt reads at most 72 bytes of a password and (bcrypt 5) raises ValueError
# for more: an unhandled 500, with the password in the error report's frame.
MAX_PASSWORD_BYTES = 72


def password_too_long(password: Optional[str]) -> bool:
    return len((password or "").encode("utf-8")) > MAX_PASSWORD_BYTES


def verify_password(plain_password: str, hashed_password: str) -> bool:
    """False for a password bcrypt can't check (over MAX_PASSWORD_BYTES): no
    account can have one, as check_password_fits refuses them when set."""
    if password_too_long(plain_password):
        return False
    return bcrypt.checkpw(plain_password.encode('utf-8'), hashed_password.encode('utf-8'))

# One rule for every password a person chooses: registration, Add staff and
# password reset (launch, 2026-12-23; registration used to accept any length).
MIN_PASSWORD_LENGTH = 8


_PASSWORD_TOO_LONG = (
    f"Use at most {MAX_PASSWORD_BYTES} characters for the password (fewer if it has accents or emoji)."
)


def check_password_fits(password: Optional[str]) -> None:
    """400 for a password longer than bcrypt can take. Every path that sets a
    password checks this (checkout, which has no minimum, calls it alone)."""
    if password_too_long(password):
        raise HTTPException(status.HTTP_400_BAD_REQUEST, _PASSWORD_TOO_LONG)


def check_new_password(password: str) -> None:
    if len(password or "") < MIN_PASSWORD_LENGTH:
        raise HTTPException(status.HTTP_400_BAD_REQUEST,
                            f"Use at least {MIN_PASSWORD_LENGTH} characters for the password.")
    check_password_fits(password)


def get_password_hash(password: str) -> str:
    salt = bcrypt.gensalt()
    return bcrypt.hashpw(password.encode('utf-8'), salt).decode('utf-8')


# Checked instead of a real hash when /login finds no account (or one with no
# password), so every login does one bcrypt check at the same cost and an
# unknown email doesn't answer faster than a wrong password. Made once at
# import, from a random password nobody knows, by get_password_hash itself
# (so its cost factor is always the real one).
_DUMMY_PASSWORD_HASH = get_password_hash(uuid.uuid4().hex)

def password_fingerprint(password_hash: Optional[str]) -> str:
    """A short keyed fingerprint of the account's current password hash (#527).

    Every token we issue carries it as `pwv`. When the password changes (or
    is reset), the fingerprint changes and get_current_user rejects every
    older token on its next request, so a leaked session ends with the
    password. HMAC with the server secret, so the claim (readable by whoever
    holds the token) says nothing about the password or its hash.
    """
    digest = hmac.new(SECRET_KEY.encode("utf-8"), (password_hash or "").encode("utf-8"), hashlib.sha256)
    return digest.hexdigest()[:16]


def issue_access_token(user_id: str, role: str, password_hash: Optional[str], *, purpose: Optional[str] = None) -> str:
    """The token for a signed-in user: id, role, password fingerprint, and the
    session length for that role. Use this, not create_access_token, wherever
    a real login happens.

    With `purpose` (TOTP_SETUP_PURPOSE), the token is good only for that
    purpose and lasts TOTP_SETUP_TOKEN_MINUTES; get_current_user refuses it."""
    data = {"sub": user_id, "role": role, "pwv": password_fingerprint(password_hash)}
    lifetime = access_token_lifetime(role)
    if purpose is not None:
        data["purpose"] = purpose
        lifetime = timedelta(minutes=TOTP_SETUP_TOKEN_MINUTES)
    return create_access_token(data=data, expires_delta=lifetime)


def create_access_token(data: dict, expires_delta: Optional[timedelta] = None):
    to_encode = data.copy()
    now = datetime.utcnow()
    if expires_delta:
        expire = now + expires_delta
    else:
        expire = now + timedelta(minutes=15)
    to_encode.update({"exp": expire, "iat": now})
    encoded_jwt = jwt.encode(to_encode, SECRET_KEY, algorithm=ALGORITHM)
    return encoded_jwt


async def create_user_account(
    *,
    name: str,
    email: str,
    password: str,
    role: str = "customer",
    company: Optional[str] = None,
    phone: Optional[str] = None,
):
    """
    Shared "hash password + create User row + mint a token" logic, factored
    out of register() so a second call site (customer.py's checkout, see
    the optional create-password-at-checkout field) can create a real
    account the exact same way instead of a second, drift-prone copy of
    the same hashing/creation/token-minting steps. Raises HTTPException(400)
    if the email is already registered — same message register() always
    raised for this case, callers that want a softer, non-erroring signal
    for that (checkout does — see place_order) must check for an existing
    User themselves BEFORE calling this, same as register() never needed to
    because it's always creating a genuinely new user.

    Returns (new_user, access_token).

    The email is stored normalised (stripped, lower-case): users.email's
    unique index is case-sensitive, so `Jane@x.com` and `jane@x.com` could
    otherwise be two accounts, while every email-ownership check ignores case.
    """
    email = normalize_customer_email(email)
    check_password_fits(password)
    # bcrypt takes a fraction of a second: off the event loop, so one request
    # doesn't hold up every other on this instance.
    hashed_password = await asyncio.to_thread(get_password_hash, password)
    new_user = await db.user.create(
        data={
            "name": name,
            "company": company,
            "email": email,
            "phone": phone,
            "passwordHash": hashed_password,
            "role": role,
        }
    )
    access_token = issue_access_token(new_user.id, role, hashed_password)
    return new_user, access_token


async def accounts_with_email(email: str) -> list:
    """Accounts whose email is this one in any letter case. The database
    filter only narrows the search; the exact normalised comparison decides."""
    rows = await db.user.find_many(where={"email": email_match_filter(email)}, take=10)
    return [u for u in rows if same_email(u.email, email)]


async def email_is_registered(email: str) -> bool:
    """True when any account has this email in any letter case."""
    return bool(await accounts_with_email(email))


# ──────────────────────────────────────────────
# Reusable Auth Dependencies
# ──────────────────────────────────────────────

async def get_current_user(request: Request) -> dict:
    """
    Extract and validate JWT from the Authorization header.
    Returns a dict with user info: { id, name, email, phone, company, role }

    Investigated 2026-08-24 (CLAUDE.md's backend hardening batch, Task 9):
    does every caller genuinely need the full DB row on every request, or
    only `phone`/`company`? Findings, and why this DB round trip was left
    as-is rather than trimmed:

    - The JWT payload itself only ever carries `sub` (user id) and `role`
      (see create_access_token's callers below) — `name`/`email` are NOT
      already present in the token the way this investigation's premise
      assumed, so "return the JWT-only fields directly" doesn't skip a DB
      call for those either; only `sub`/`role` are actually free.
    - grep across every route file confirms `phone`/`company` are read
      from `current_user` ONLY by GET /me (which returns this dict
      verbatim) — no other route touches either field.
    - BUT this DB fetch is also what makes `role` trustworthy: the code
      deliberately returns `user.role` (fresh from the DB) rather than
      `payload.get("role")` (the value baked into the JWT at login time).
      Given ACCESS_TOKEN_EXPIRE_MINUTES is 7 days, trusting the JWT's role
      claim instead would mean a demoted/deactivated admin or internal
      account — the exact role that controls engine_config.py's pricing
      writes — keeps that access for up to a week after being revoked,
      not until their next request. That is a real security regression,
      not a redundant safety net, so it wasn't removed.
    - A single indexed-PK Postgres lookup is not a meaningful latency cost
      on its own; the actual concern (DB connection-pool pressure under
      concurrency) would be better addressed by a short-TTL (a few
      seconds) in-memory cache keyed by user id if this ever shows up as a
      real bottleneck — not by dropping the freshness check outright.
      Nothing in this codebase's current traffic profile indicates that's
      needed yet, so no cache was added speculatively either.

    Net: left unchanged. Trimming this would either not save a DB call
    (if role freshness is kept) or reopen a real security gap (if it
    isn't) — neither is a net win over leaving it as one indexed lookup.
    """
    user = await _authenticated_user(request)
    return {
        "id": user.id,
        "name": user.name,
        "email": user.email,
        "phone": user.phone,
        "company": user.company,
        "role": user.role,
        # Email-matched guest records count only from here on (email_claims.py).
        "createdAt": user.createdAt,
    }


async def _authenticated_user(request: Request, *, allow_purpose: Optional[str] = None) -> Any:
    """The user row behind the request's token, after every session check.

    A token with a `purpose` claim is limited to that purpose: it passes only
    where the route asks for it (allow_purpose), never as a normal session."""
    auth_header = request.headers.get("Authorization", "")
    if not auth_header.startswith("Bearer "):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Not authenticated",
            headers={"WWW-Authenticate": "Bearer"},
        )
    token = auth_header[7:]
    try:
        payload = jwt.decode(token, SECRET_KEY, algorithms=[ALGORITHM])
        user_id: str = payload.get("sub")
        if not user_id:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Your session is no longer valid. Please log in again.",
            )
    except jwt.ExpiredSignatureError:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Your session has ended. Please log in again.",
        )
    except jwt.InvalidTokenError:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Your session is no longer valid. Please log in again.",
        )

    purpose = payload.get("purpose")
    if purpose is not None and purpose != allow_purpose:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Finish setting up two-factor login first.",
            headers={"WWW-Authenticate": "Bearer"},
        )

    user = await db.user.find_unique(where={"id": user_id})
    if not user:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="User not found",
        )

    # A staff account whose password was cleared is locked out (#497's
    # lock-out, #527 step 2): its sessions end now, not when the token
    # expires. Login already refuses a user with no password, and every
    # account the app creates has one. Staff only, the accounts #527 is about.
    if user.role in STAFF_ROLES and not getattr(user, "passwordHash", None):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="This account is disabled.",
            headers={"WWW-Authenticate": "Bearer"},
        )

    # A token issued before the password last changed is no longer valid
    # (#527): changing or resetting a password ends every session issued
    # before it, including the one that made the change unless that request
    # hands back a fresh token. Tokens without `pwv` predate this check (or
    # come from tests); they still expire on their own (staff 12 h, customers
    # 7 days). App code issues tokens only through issue_access_token, so it
    # never mints one without `pwv` (test_password_change_ends_sessions).
    pwv = payload.get("pwv")
    if pwv is not None and not hmac.compare_digest(
        str(pwv), password_fingerprint(getattr(user, "passwordHash", None))
    ):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Your password was changed. Log in again.",
            headers={"WWW-Authenticate": "Bearer"},
        )

    # Staff sessions end after STAFF_ACCESS_TOKEN_EXPIRE_MINUTES, judged by
    # the role the user has now, not the one in the token (#527).
    if user.role in STAFF_ROLES:
        issued_at = token_issued_at(payload)
        max_age = timedelta(minutes=STAFF_ACCESS_TOKEN_EXPIRE_MINUTES)
        if issued_at is None or datetime.utcnow() - issued_at > max_age:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Your session has ended. Please log in again.",
                headers={"WWW-Authenticate": "Bearer"},
            )

    return user


async def get_current_user_optional(request: Request) -> Optional[dict]:
    """Like get_current_user, but returns None instead of raising when no
    (or an invalid/expired) token is present. For routes that serve both
    guests and authenticated users with different scoping, rather than
    routes that require auth outright (use get_current_user/require_role
    for those)."""
    auth_header = request.headers.get("Authorization", "")
    if not auth_header.startswith("Bearer "):
        return None
    try:
        return await get_current_user(request)
    except HTTPException:
        return None


def require_role(allowed_roles: List[str]):
    """
    Factory that returns a FastAPI dependency which checks the current
    user's role against `allowed_roles`. Raises 403 if not authorised.

    Usage:
        @router.get("/", dependencies=[Depends(require_role(["admin"]))])
        async def admin_only_route(): ...
    """
    async def role_checker(current_user: dict = Depends(get_current_user)):
        if current_user["role"] not in allowed_roles:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Your account doesn't have access to this.",
            )
        return current_user
    return role_checker


# ──────────────────────────────────────────────
# Pydantic Models
# ──────────────────────────────────────────────

class RegisterRequest(BaseModel):
    name: str
    company: Optional[str] = None
    email: EmailStr
    password: str
    confirm_password: str

class StaffRegisterRequest(BaseModel):
    name: str
    email: EmailStr
    # Optional (#497): the dashboard has no use for a teammate's phone, and the
    # planned internal_users table (#396) drops it.
    phone: Optional[str] = None
    password: str
    confirm_password: str
    # Explicit, not inferred from which URL the caller happened to use --
    # replaces the old separate /internal/register and /admin/register
    # endpoints (see staff_register() below), which differed ONLY in this
    # one value, hardcoded per-route, duplicating the entire rest of the
    # handler.
    role: Literal["internal", "admin"] = "internal"

class LoginRequest(BaseModel):
    email: EmailStr
    password: str
    # The 6-digit authenticator code, for an account with two-factor login on.
    totpCode: Optional[str] = None


# Response models — added 2026-09-12 as part of the OpenAPI-generated
# frontend client work (API surface audit item). Each mirrors its
# endpoint's actual `return {...}` dict exactly (verified field-by-field
# against the code below, not guessed), so declaring these is purely
# additive to the OpenAPI schema — no wire-format change for any existing
# caller. Kept per-endpoint rather than one shared shape because the three
# `user` sub-objects genuinely differ (register has no phone, staff_register
# has no company) — a shared superset model would silently inject null
# fields into responses that don't have them today.
class RegisterUserOut(BaseModel):
    id: str
    name: str
    email: str
    company: Optional[str] = None
    role: str

class RegisterResponse(BaseModel):
    message: str
    access_token: str
    token_type: str
    user: RegisterUserOut


class LoginUserOut(BaseModel):
    id: str
    name: str
    email: str
    phone: Optional[str] = None
    company: Optional[str] = None
    role: str

class LoginResponse(BaseModel):
    access_token: str
    token_type: str
    user: LoginUserOut


class StaffRegisterUserOut(BaseModel):
    id: str
    name: str
    email: str
    phone: Optional[str] = None
    role: str

class StaffRegisterResponse(BaseModel):
    # No access_token (#497): this is an admin creating someone else's
    # account, so a token here would be a working login for that teammate
    # handed to whoever made or read the request.
    message: str
    user: StaffRegisterUserOut


class CurrentUserOut(BaseModel):
    id: str
    name: str
    email: str
    phone: Optional[str] = None
    company: Optional[str] = None
    role: str


# ──────────────────────────────────────────────
# POST /register — Customer registration
# ──────────────────────────────────────────────

@router.post("/register", status_code=status.HTTP_201_CREATED, response_model=RegisterResponse)
async def register(body: RegisterRequest, request: Request):
    # Per IP, like login: registration had no limit, so a script could create
    # accounts without end (2026-10-26 audit).
    await enforce_login_rate_limit(request, "<register>")
    if body.password != body.confirm_password:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Passwords do not match."
        )
    check_new_password(body.password)

    if await email_is_registered(str(body.email)):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Email is already registered."
        )

    new_user, access_token = await create_user_account(
        name=body.name,
        email=str(body.email),
        password=body.password,
        role="customer",
        company=body.company,
    )
    # Registering signs the customer in (the response carries a session).
    await log_sign_in(request, new_user, method="register")

    return {
        "message": "Registration successful",
        "access_token": access_token,
        "token_type": "bearer",
        "user": {
            "id": new_user.id,
            "name": new_user.name,
            "email": new_user.email,
            "company": new_user.company,
            "role": "customer",
        }
    }


# ──────────────────────────────────────────────
# POST /login — Universal login (returns role)
# ──────────────────────────────────────────────

@router.post("/login", status_code=status.HTTP_200_OK, response_model=LoginResponse)
async def login(body: LoginRequest, request: Request):
    # Customers and staff alike, including the second step that adds the
    # authenticator code. Each outcome leaves one audit row (see the sign-in
    # audit trail section below).
    # The address across all emails, first only counted: once it is over, a
    # request writes nothing (no login_attempts row, one log row a minute).
    if await _ip_login_cap_reached(request, record=False):
        await _log_rate_limited(request, email=str(body.email), per_address=True)
        raise HTTPException(status.HTTP_429_TOO_MANY_REQUESTS, _TOO_MANY_FROM_ADDRESS)
    try:
        await enforce_login_rate_limit(request, str(body.email))
    except HTTPException as err:
        if err.status_code == status.HTTP_429_TOO_MANY_REQUESTS:
            await _log_rate_limited(request, email=str(body.email))
        raise
    # Then this attempt counts against the address: only what would reach
    # bcrypt does (not attempts the per-email limit refused).
    if await _ip_login_cap_reached(request):
        await _log_rate_limited(request, email=str(body.email), per_address=True)
        raise HTTPException(status.HTTP_429_TOO_MANY_REQUESTS, _TOO_MANY_FROM_ADDRESS)
    # Any letter case, so accounts stored before emails were normalised still
    # sign in. Two accounts that differ only by case (made before the fix)
    # can't be told apart, so neither signs in until staff merge them. That
    # case is handled exactly like an unknown email: the same one dummy-hash
    # check, the same 401 and the same audit reason (no_account).
    matches = await accounts_with_email(str(body.email))
    user = matches[0] if len(matches) == 1 else None
    if len(matches) > 1:
        logger.warning(
            "Login refused: %d accounts share one email in different letter cases (user ids %s)",
            len(matches), ", ".join(str(u.id) for u in matches),
        )

    # Exactly one bcrypt check whatever is found: against the dummy hash when
    # there is no account or no password, so the answer takes as long either way.
    stored_hash = user.passwordHash if user and user.passwordHash else None
    # A password bcrypt can't take (over 72 bytes) matches no account: it is
    # refused like a wrong one, after the same one check (on the dummy hash).
    too_long = password_too_long(body.password)
    # In a thread: bcrypt would otherwise stall the event loop for every login.
    # The password goes straight in, never into a local of this frame: an
    # error report carries this function's locals (only body's repr is blanked).
    password_ok = await asyncio.to_thread(
        verify_password,
        "" if too_long else body.password,
        _DUMMY_PASSWORD_HASH if too_long or not stored_hash else stored_hash,
    ) and not too_long
    if not user:
        reason = "no_account"
    elif not stored_hash:
        # A staff account without one was locked out (#497); a customer's
        # simply has none to sign in with.
        reason = "disabled" if user.role in STAFF_ROLES else "no_password"
    elif not password_ok:
        reason = "wrong_password"
    else:
        reason = None
    if reason:
        # One call for every refusal, account or not; the answer is the same.
        await _log_login_failed(request, reason, user=user, email=str(body.email))
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid email or password",
            headers={"WWW-Authenticate": "Bearer"},
        )

    try:
        await _check_second_factor(user, body.totpCode)
    except HTTPException as err:
        factor_reason = _second_factor_reason(err)
        if factor_reason == "totp_required":
            await _log_sign_in_event(SECOND_FACTOR_REQUESTED, request, user=user)
        elif factor_reason:
            await _log_login_failed(request, factor_reason, user=user)
        raise
    response = _login_response(user)
    # After the check: an unreadable secret was cleared, and then no code was asked for.
    used_code = user.role in STAFF_ROLES and bool(getattr(user, "totpEnabledAt", None))
    await log_sign_in(request, user, method="password", two_factor=used_code)
    return response


def _login_response(user: Any) -> dict:
    return {
        "access_token": issue_access_token(user.id, user.role, user.passwordHash),
        "token_type": "bearer",
        "user": {
            "id": user.id,
            "name": user.name,
            "email": user.email,
            "phone": user.phone,
            "company": user.company,
            "role": user.role,
        }
    }


def _second_factor_error(code: str, message: str, **extra: Any) -> HTTPException:
    """401 with a {code, message} detail, so the login page can tell 'ask for
    the code' from 'wrong code' from 'set it up first' (#527)."""
    return HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail={"code": code, "message": message, **extra},
        headers={"WWW-Authenticate": "Bearer"},
    )


async def _claim_step(user_id: str, step: int) -> bool:
    """Record `step` as used, unless it (or a later one) already was, and clear
    the wrong-code count. One conditional write, so two logins racing with the
    same code can't both win."""
    claimed = await db.user.update_many(
        where={"id": user_id, "OR": [{"totpLastStep": None}, {"totpLastStep": {"lt": step}}]},
        data={"totpLastStep": step, "totpFailedCount": 0, "totpLockedUntil": None},
    )
    return bool(claimed)


def _as_utc(value: Optional[datetime]) -> Optional[datetime]:
    if value is None:
        return None
    return value if value.tzinfo else value.replace(tzinfo=timezone.utc)


def _locked_out(minutes_left: int) -> HTTPException:
    return HTTPException(
        status.HTTP_429_TOO_MANY_REQUESTS,
        {
            "code": "totp_locked",
            "message": f"Too many wrong codes. Try again in {minutes_left} minute{'s' if minutes_left != 1 else ''}.",
        },
    )


async def _record_wrong_code(user: Any) -> None:
    """Count a wrong code; every TOTP_FAILURES_PER_LOCK-th locks the account.
    The increment is atomic, so parallel guesses each get their own count."""
    updated = await db.user.update(where={"id": user.id}, data={"totpFailedCount": {"increment": 1}})
    failures = int(getattr(updated, "totpFailedCount", 0) or 0)
    if failures and failures % TOTP_FAILURES_PER_LOCK == 0:
        minutes = totp_lock_minutes(failures)
        await db.user.update(
            where={"id": user.id},
            data={"totpLockedUntil": datetime.now(timezone.utc) + timedelta(minutes=minutes)},
        )
        logger.warning(f"Staff user {user.id} locked for {minutes} min after {failures} wrong two-factor codes")
        await _log_security_event("totp_locked", user.id, {"userId": user.id, "failures": failures, "minutes": minutes})


async def _clear_unreadable_secret(user: Any) -> None:
    """The stored secret can't be decrypted (the key changed). Nobody can ever
    pass with it, so clear it: the person sets two-factor login up again at
    this login (admins) or signs in with the password (internal). Only a key
    change or a database write can cause this, never a login attempt."""
    logger.error(f"Two-factor secret for staff user {user.id} can't be read (key changed?); clearing it")
    await db.user.update(
        where={"id": user.id},
        data={"totpSecret": None, "totpEnabledAt": None, "totpLastStep": None,
              "totpFailedCount": 0, "totpLockedUntil": None},
    )
    await _log_security_event("totp_cleared_unreadable", user.id, {"userId": user.id, "email": user.email})
    user.totpSecret = user.totpEnabledAt = user.totpLastStep = user.totpLockedUntil = None
    user.totpFailedCount = 0


async def _check_second_factor(user: Any, code: Optional[str]) -> None:
    """After the password is right: ask for, check, or require setting up the
    authenticator code (#527 step 4). Customers have no second factor."""
    if user.role not in STAFF_ROLES:
        return
    if getattr(user, "totpEnabledAt", None):
        secret = totp.decrypt_secret(getattr(user, "totpSecret", None))
        if secret is None:
            await _clear_unreadable_secret(user)
        else:
            locked_until = _as_utc(getattr(user, "totpLockedUntil", None))
            now = datetime.now(timezone.utc)
            if locked_until and locked_until > now:
                raise _locked_out(max(1, -(-int((locked_until - now).total_seconds()) // 60)))
            if not (code or "").strip():
                raise _second_factor_error("totp_required", "Enter the 6-digit code from your authenticator app.")
            step = totp.matching_step(secret, code)
            if step is None or not await _claim_step(user.id, step):
                await _record_wrong_code(user)
                raise _second_factor_error("totp_invalid", "That code didn't work. Enter the newest code from your app.")
            return
    if user.role == "admin" and ADMIN_TOTP_REQUIRED:
        raise _second_factor_error(
            "totp_setup_required",
            "Admin accounts need two-factor login. Set it up to continue.",
            setupToken=issue_access_token(user.id, user.role, user.passwordHash, purpose=TOTP_SETUP_PURPOSE),
        )


# ──────────────────────────────────────────────
# POST /staff/register — Internal or admin user registration
# ──────────────────────────────────────────────
# Replaces the old /internal/register and /admin/register endpoints
# (removed 2026-09-12) — those were two byte-for-byte identical handlers
# differing only in a hardcoded role string. An admin creating a new
# teammate now says explicitly which role that teammate gets, instead of
# the role being an accident of which URL they happened to POST to.

@router.post("/staff/register", status_code=status.HTTP_201_CREATED, dependencies=[Depends(require_role(["admin"]))], response_model=StaffRegisterResponse)
async def staff_register(body: StaffRegisterRequest):
    if body.password != body.confirm_password:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Passwords do not match."
        )
    check_new_password(body.password)

    if await email_is_registered(str(body.email)):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Email is already registered."
        )

    new_user, _ = await create_user_account(
        name=body.name,
        email=str(body.email),
        password=body.password,
        role=body.role,
        phone=body.phone or None,
    )

    return {
        "message": f"{body.role.capitalize()} registration successful",
        "user": {
            "id": new_user.id,
            "name": new_user.name,
            "email": new_user.email,
            "phone": new_user.phone,
            "role": new_user.role,
        }
    }


# Staff login now goes through the same universal POST /login above
# (removed 2026-09-12: /internal/login and /admin/login were two more
# byte-for-byte-identical handlers, differing only in which roles they'd
# accept and the wording of the 403 they raised for the wrong one — /login
# already looked up the user, verified the password, and returned their
# real role with no restriction at all, so the other two added nothing
# `/login` didn't already do except a friendlier rejection message. That
# per-audience "does this account actually belong on this page" check
# moved to the frontend, which already has the role in the response and
# can react to a customer-role account landing on a staff login page
# without needing the server to reject the credentials themselves — the
# real security boundary was never which login URL was used, it's the
# require_role() dependency on every actual staff/admin route.


# ──────────────────────────────────────────────
# GET /me — Get current user info (protected)
# ──────────────────────────────────────────────

@router.get("/me", status_code=status.HTTP_200_OK, response_model=CurrentUserOut)
async def get_me(current_user: dict = Depends(get_current_user)):
    return current_user


# ──────────────────────────────────────────────
# Two-factor login (#527 step 4)
# ──────────────────────────────────────────────
# Setup: POST /totp/setup gives a new secret (shown as a QR code), then
# POST /totp/enable with a code from the app turns it on and signs the user
# in. An admin without it gets a setup token at login and goes through these
# two steps on the login page; an internal user can call them with their
# normal session. An admin resets someone who lost their phone.

class TotpSetupResponse(BaseModel):
    secret: str
    otpauthUri: str


class TotpSetupRequest(BaseModel):
    # Required when setting up from a normal session (not the setup token from
    # login), so a stolen session can't put the attacker's phone on the account.
    password: Optional[str] = None


class TotpEnableRequest(BaseModel):
    code: str


class TotpResetResponse(BaseModel):
    message: str


async def get_totp_enrolling_user(request: Request) -> Any:
    """A staff user setting up two-factor login: a setup token from login, or
    their normal session."""
    user = await _authenticated_user(request, allow_purpose=TOTP_SETUP_PURPOSE)
    if user.role not in STAFF_ROLES:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Two-factor login is for staff accounts.")
    return user


def _came_with_setup_token(request: Request) -> bool:
    """Whether the (already checked) token is login's setup token, which
    proves the password was just entered."""
    token = request.headers.get("Authorization", "")[7:]
    try:
        return jwt.decode(token, SECRET_KEY, algorithms=[ALGORITHM]).get("purpose") == TOTP_SETUP_PURPOSE
    except jwt.InvalidTokenError:
        return False


def _already_on() -> HTTPException:
    return HTTPException(status.HTTP_409_CONFLICT, "Two-factor login is already on for this account.")


async def _log_security_event(action: str, actor_id: Optional[str], details: dict) -> None:
    """Best effort: an audit row for a sign-in or account-security change.
    Logged, not raised, if it fails, since the change itself already happened.
    The warning names the action and error type only: the details (emails,
    addresses) and the error text (which can echo them) stay out of logs."""
    try:
        await db.activitylog.create(data={"userId": actor_id, "action": action, "details": Json(details)})
    except Exception as e:
        logger.warning(f"Could not record {action} ({type(e).__name__})")


# ──────────────────────────────────────────────
# Sign-in audit trail (Metorite 1574)
# ──────────────────────────────────────────────
# Every sign-in, refused sign-in and sign-out leaves one activity_logs row:
# login_succeeded, login_failed (details.reason, one of
# LOGIN_FAILURE_REASONS), login_second_factor_requested and logout. A row never holds a password, token or
# code. A known account is the row's userId; an email with no account is kept
# only as a keyed hash (details.emailHash), so repeated tries at one address
# can be grouped without keeping a list of what people typed.
#
# The address is request.client.host, the one the login rate limit uses:
# uvicorn's proxy-headers middleware sets it from X-Forwarded-For only when
# the peer is Cloud Run's proxy (--forwarded-allow-ips=169.254.0.0/16 in the
# Dockerfile, #426), so a caller can't choose what is recorded.
#
# A refused login writes its row in the same call whether or not the account
# exists, and the answer is unchanged, so the log tells a caller nothing.

LOGIN_FAILURE_REASONS = (
    "no_account", "wrong_password", "rate_limited",
    "totp_invalid", "totp_locked", "disabled", "no_password",
)
# Not a failure: the password was right and the code is asked for next (every
# staff sign-in with two-factor login on starts this way).
SECOND_FACTOR_REQUESTED = "login_second_factor_requested"
USER_AGENT_MAX_CHARS = 200
# Sign-out is cheap to call; this keeps one address from turning it into a
# stream of session lookups and writes.
LOGOUT_PER_IP_PER_MINUTE = 30
# In-memory counts for the two limits below, all on a 60 s window: kept out of
# _capped_attempts so they never sweep its longer-window caps (reset emails).
_sign_in_limits: dict = defaultdict(deque)

# Its own key, derived from JWT_SECRET_KEY under a label (like file_links.py),
# so an email hash here can't be compared with any other keyed value.
_SIGN_IN_EMAIL_KEY = hmac.new(SECRET_KEY.encode("utf-8"), b"fracktal-sign-in-audit-email-v1", hashlib.sha256).digest()


def sign_in_email_hash(email: Optional[str]) -> str:
    """Keyed hash of a typed email (trimmed, lower-cased) for login_failed rows."""
    return hmac.new(_SIGN_IN_EMAIL_KEY, (email or "").strip().lower().encode("utf-8"), hashlib.sha256).hexdigest()


def _client_details(request: Request) -> dict:
    return {
        "ip": request.client.host if request.client else "unknown",
        "userAgent": (request.headers.get("user-agent") or "")[:USER_AGENT_MAX_CHARS],
    }


async def _log_sign_in_event(action: str, request: Request, *, user: Any = None,
                             email: Optional[str] = None, **extra: Any) -> None:
    """One audit row for a sign-in event. Never raises."""
    try:
        details = {**_client_details(request), **extra}
        if user is not None:
            actor_id = user.id
            details["role"] = user.role
            details["accountKind"] = "staff" if user.role in STAFF_ROLES else "customer"
        else:
            actor_id = None
            details["emailHash"] = sign_in_email_hash(email)
    except Exception as e:
        logger.warning(f"Could not record {action} ({type(e).__name__})")
        return
    await _log_security_event(action, actor_id, details)


async def log_sign_in(request: Request, user: Any, *, method: str, two_factor: bool = False) -> None:
    """login_succeeded, once a session token has been issued for `user`.
    `method`: password, totp_setup, register or checkout."""
    await _log_sign_in_event("login_succeeded", request, user=user, method=method, twoFactor=two_factor)


async def _log_login_failed(request: Request, reason: str, *, user: Any = None, email: Optional[str] = None) -> None:
    await _log_sign_in_event("login_failed", request, user=user, email=email, reason=reason)


async def _log_rate_limited(request: Request, *, user: Any = None, email: Optional[str] = None,
                            per_address: bool = False) -> None:
    """login_failed / rate_limited, at most once a minute per instance and
    (address, account), or per address alone when the address cap refused
    (per_address): a flood of refused tries, or a spray of new emails, must
    not become a flood of permanent rows. details.limit says which refused."""
    try:
        who = "<ip-cap>" if per_address else (user.id if user is not None else sign_in_email_hash(email))
        ip = request.client.host if request.client else "unknown"
        if _memory_cap_reached(_hashed_key(f"<rate-limited-log>:{ip}:{who}"), _LOGIN_WINDOW_SECONDS, 1,
                               store=_sign_in_limits):
            return
    except Exception as e:
        logger.warning(f"Could not record login_failed ({type(e).__name__})")
        return
    await _log_sign_in_event("login_failed", request, user=user, email=email, reason="rate_limited",
                             limit="address" if per_address else "account")


def _second_factor_reason(err: HTTPException) -> Optional[str]:
    """What a refusal from _check_second_factor records: totp_required (the
    code is asked for: SECOND_FACTOR_REQUESTED), totp_invalid or totp_locked
    (login_failed), or None (totp_setup_required, a step of signing in)."""
    code = err.detail.get("code") if isinstance(err.detail, dict) else None
    return code if code in ("totp_required", "totp_invalid", "totp_locked") else None


@router.post("/logout", status_code=status.HTTP_204_NO_CONTENT, response_class=Response)
async def logout(request: Request) -> Response:
    """Records a sign-out (`logout`). The browser forgets its token whatever
    this answers. No token, or one that isn't a valid session: 204 and
    nothing is recorded. This does not revoke the token; it still expires on
    its own (staff 12 h, customers 7 days)."""
    client_ip = request.client.host if request.client else "unknown"
    if _memory_cap_reached(_hashed_key(f"<logout>:{client_ip}"), 60, LOGOUT_PER_IP_PER_MINUTE,
                           store=_sign_in_limits):
        raise HTTPException(status.HTTP_429_TOO_MANY_REQUESTS, "Too many requests. Try again in a minute.")
    try:
        user = await _authenticated_user(request)
    except HTTPException:
        return Response(status_code=status.HTTP_204_NO_CONTENT)
    except Exception as e:
        logger.warning(f"Sign-out not recorded: session check failed ({type(e).__name__})")
        return Response(status_code=status.HTTP_204_NO_CONTENT)
    await _log_sign_in_event("logout", request, user=user)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


# The "your password was changed" email waits at most this long, inside the
# request. It never fails the change itself.
PASSWORD_CHANGED_EMAIL_TIMEOUT_SECONDS = 5.0


async def _tell_password_changed(user: Any) -> None:
    """Email the account's stored address that its password just changed
    (after a reset by email), so a takeover doesn't go unseen.
    Never raises."""
    from app.services.account_mail import send_password_changed_email

    try:
        await asyncio.wait_for(
            send_password_changed_email(user, datetime.now(timezone.utc)),
            timeout=PASSWORD_CHANGED_EMAIL_TIMEOUT_SECONDS,
        )
    except Exception as err:
        logger.error(f"Password-changed email for user {user.id} did not go out ({type(err).__name__})")


@router.post("/totp/setup", response_model=TotpSetupResponse)
async def totp_setup(request: Request, body: Optional[TotpSetupRequest] = None, user: Any = Depends(get_totp_enrolling_user)):
    if not _came_with_setup_token(request):
        _check_login_rate_limit(request, user.email)
        password = body.password if body else None
        if not password or not user.passwordHash or not await asyncio.to_thread(
            verify_password, password, user.passwordHash
        ):
            raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Enter your current password to set up two-factor login.")
    if getattr(user, "totpEnabledAt", None):
        raise _already_on()
    secret = totp.generate_secret()
    await db.user.update(
        where={"id": user.id},
        data={"totpSecret": totp.encrypt_secret(secret), "totpLastStep": None},
    )
    return {"secret": secret, "otpauthUri": totp.otpauth_uri(secret, user.email)}


@router.post("/totp/enable", response_model=LoginResponse)
async def totp_enable(body: TotpEnableRequest, request: Request, user: Any = Depends(get_totp_enrolling_user)):
    # Code guesses count against the same limit as login attempts.
    try:
        _check_login_rate_limit(request, user.email)
    except HTTPException:
        await _log_rate_limited(request, user=user)
        raise
    if getattr(user, "totpEnabledAt", None):
        raise _already_on()
    secret = totp.decrypt_secret(getattr(user, "totpSecret", None))
    if secret is None:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Start two-factor setup again.")
    step = totp.matching_step(secret, body.code)
    if step is None:
        await _log_login_failed(request, "totp_invalid", user=user)
        raise HTTPException(
            status.HTTP_400_BAD_REQUEST,
            {"code": "totp_invalid", "message": "That code didn't work. Enter the newest code from your app."},
        )
    enabled = await db.user.update_many(
        where={"id": user.id, "totpEnabledAt": None},
        data={"totpEnabledAt": datetime.utcnow(), "totpLastStep": step},
    )
    if not enabled:
        raise _already_on()
    await _log_security_event("totp_enabled", user.id, {"userId": user.id, "email": user.email})
    # Turning it on signs the user in, with the code just checked.
    response = _login_response(user)
    await log_sign_in(request, user, method="totp_setup", two_factor=True)
    return response


@router.post("/staff/{user_id}/totp/reset", response_model=TotpResetResponse)
async def totp_reset(user_id: str, current_user: dict = Depends(require_role(["admin"]))):
    """Turn two-factor login off for a staff member who lost their phone.
    Their next login asks them to set it up again (admins) or skips it
    (internal)."""
    try:
        uuid.UUID(user_id)
    except ValueError:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Staff member not found.")
    target = await db.user.find_unique(where={"id": user_id})
    if not target or target.role not in STAFF_ROLES:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Staff member not found.")
    await db.user.update(
        where={"id": user_id},
        data={"totpSecret": None, "totpEnabledAt": None, "totpLastStep": None,
              "totpFailedCount": 0, "totpLockedUntil": None},
    )
    await _log_security_event(
        "totp_reset", current_user.get("id"), {"userId": target.id, "email": target.email, "by": current_user.get("email")}
    )
    return {"message": f"Two-factor login was reset for {target.email}."}


# ──────────────────────────────────────────────
# Forgot / reset password (Metorite 1557)
# ──────────────────────────────────────────────
# A forgotten password is recovered by email: /forgot-password sends a link
# (account_tokens.py, account_mail.py), /reset-password sets the new password.
# A reset never signs anyone in. The person signs in afterwards on their usual
# page, so two-factor login and its required setup still apply to staff.

class ForgotPasswordRequest(BaseModel):
    email: EmailStr


class ResetPasswordRequest(BaseModel):
    token: str
    password: str


class ForgotPasswordResponse(BaseModel):
    message: str


class ResetPasswordResponse(BaseModel):
    message: str
    # Which sign-in page to go to next: staff (/staff/login) or customer (/login).
    signIn: Literal["staff", "customer"]


_RESET_LINK_SENT = "If an account uses that email, we've sent a link to reset its password."
_RESET_LINK_BAD = "This reset link has expired or was already used. Ask for a new one."
_TOO_MANY_RESETS = "Too many requests. Wait a minute, then try again."


# At most this many reset emails to one address in the window, whatever the
# IP: over it the answer is the same and nothing is sent, so the cap tells
# nobody anything and can't be used to fill someone's inbox.
RESET_EMAILS_PER_ADDRESS = 3
RESET_EMAIL_WINDOW_SECONDS = 15 * 60

# Every /forgot-password answer takes at least this long from the start of
# the request, so a sent email (or a lookup that finds nothing) doesn't show
# in the timing. The email is sent inside the request (Cloud Run may stop
# the CPU once the response is out), within FORGOT_SEND_TIMEOUT_SECONDS.
FORGOT_MIN_RESPONSE_SECONDS = 3.0
FORGOT_SEND_TIMEOUT_SECONDS = 10.0


def _friendly_429(err: HTTPException) -> HTTPException:
    if err.status_code == status.HTTP_429_TOO_MANY_REQUESTS:
        return HTTPException(status.HTTP_429_TOO_MANY_REQUESTS, _TOO_MANY_RESETS)
    return err


def _check_reset_rate_limit(request: Request, key: str) -> None:
    """The in-memory (client IP, key) window, with words that fit here."""
    try:
        _check_login_rate_limit(request, key)
    except HTTPException as err:
        raise _friendly_429(err)


def may_self_reset(user: Any) -> bool:
    """Whether this account may set a new password from an emailed link: the
    one rule, used by /forgot-password and /reset-password alike. Customers
    may. Staff may only with two-factor login on (owner decision,
    2026-12-28): an email inbox alone must not be enough to take over a
    staff account. Staff without it ask an admin instead.

    "On" means usable: switched on AND a secret that still decrypts. With an
    unreadable secret, the next login clears it (_check_second_factor), so
    internal staff would sign in with the password alone and an admin would
    get a setup token: no second factor would stand behind the reset."""
    if user.role in STAFF_ROLES:
        return bool(getattr(user, "totpEnabledAt", None)) and (
            totp.decrypt_secret(getattr(user, "totpSecret", None)) is not None
        )
    return True


async def _send_forgot_email(send: Any, user: Any, what: str) -> None:
    """Never raises: the answer is the same whether or not the email went out."""
    try:
        await asyncio.wait_for(send(user), timeout=FORGOT_SEND_TIMEOUT_SECONDS)
    except Exception as err:
        logger.error(f"{what} email for user {user.id} did not go out ({type(err).__name__})")


@router.post("/forgot-password", response_model=ForgotPasswordResponse)
async def forgot_password(body: ForgotPasswordRequest, request: Request):
    # The same answer, in the same time, whether or not the account exists,
    # so this can't tell anyone who has an account.
    started = time.monotonic()
    try:
        return await _forgot_password(body, request)
    finally:
        await asyncio.sleep(max(0.0, FORGOT_MIN_RESPONSE_SECONDS - (time.monotonic() - started)))


async def _forgot_password(body: ForgotPasswordRequest, request: Request) -> dict:
    # Limited per (IP, email) across every instance, apart
    # from login's count, like /register.
    try:
        await enforce_login_rate_limit(request, f"<forgot>:{body.email}")
    except HTTPException as err:
        raise _friendly_429(err)
    if await cap_reached(
        f"<reset-email>:{body.email}",
        window_seconds=RESET_EMAIL_WINDOW_SECONDS, max_attempts=RESET_EMAILS_PER_ADDRESS,
    ):
        logger.warning("Password reset email not sent: this address reached its limit for now.")
        return {"message": _RESET_LINK_SENT}
    # The lookup login uses, so a reset finds exactly the accounts login finds
    # (test_forgot_finds_exactly_the_accounts_login_finds): any letter case,
    # and only when exactly one account matches, as login signs in only then.
    # Two accounts that differ only by case get nothing, like an unknown email.
    # The link goes to the stored address (user.email), never the typed one.
    matches = await accounts_with_email(str(body.email))
    user = matches[0] if len(matches) == 1 else None
    if len(matches) > 1:
        logger.warning(
            "Password reset email not sent: %d accounts share one email in different letter cases (user ids %s)",
            len(matches), ", ".join(str(u.id) for u in matches),
        )
    from app.services import account_mail

    # Unknown, or no password (a disabled staff account): nothing is sent.
    if user and user.passwordHash:
        if may_self_reset(user):
            await _send_forgot_email(account_mail.send_password_reset_email, user, "Password reset")
        else:
            await _send_forgot_email(account_mail.send_ask_an_admin_email, user, "Ask-an-admin")
    return {"message": _RESET_LINK_SENT}


@router.post("/reset-password", response_model=ResetPasswordResponse)
async def reset_password(body: ResetPasswordRequest, request: Request):
    from app.services.account_tokens import password_reset_tokens

    # Per IP: the request names no account until the token is read.
    _check_reset_rate_limit(request, "<reset>")
    check_new_password(body.password)
    user_id = password_reset_tokens.user_id(body.token)
    user = await db.user.find_unique(where={"id": user_id}) if user_id else None
    if not user or not password_reset_tokens.verify(body.token, user):
        raise HTTPException(status.HTTP_400_BAD_REQUEST, _RESET_LINK_BAD)
    # Checked again here: two-factor login may have been turned off since
    # the link was sent. Same answer as any link that no longer works.
    if not may_self_reset(user):
        raise HTTPException(status.HTTP_400_BAD_REQUEST, _RESET_LINK_BAD)
    # Only if the password is still the one the link was issued for, in one
    # write, so two requests with the same link can't both set a password.
    new_hash = await asyncio.to_thread(get_password_hash, body.password)
    changed = await db.user.update_many(
        where={"id": user.id, "passwordHash": user.passwordHash},
        data={"passwordHash": new_hash},
    )
    if not changed:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, _RESET_LINK_BAD)
    # The new hash ends every older session (get_current_user's `pwv` check).
    await _log_security_event("password_reset", user.id, {"userId": user.id, "email": user.email})
    await _tell_password_changed(user)
    return {
        "message": "Your password is changed. Sign in with the new one.",
        "signIn": "staff" if user.role in STAFF_ROLES else "customer",
    }
