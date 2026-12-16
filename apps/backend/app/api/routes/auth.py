from fastapi import APIRouter, HTTPException, status, Depends, Request
from pydantic import BaseModel, EmailStr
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
from typing import Literal, Optional, List

from app.api.core.db import db

router = APIRouter()


# ──────────────────────────────────────────────
# Login rate limiting
# ──────────────────────────────────────────────
# A brute-forced staff/admin account directly controls pricing config
# (engine_config.py's admin-only routes) -- /login, /internal/login, and
# /admin/login had no rate limiting or lockout at all, a real security
# gap, not a cosmetic one. In-memory, per-(IP, email) sliding window --
# same design apps/dfm/rate_limit.py already uses in this org (deliberately
# not Redis-backed: this backend is single-instance today, same as that
# service; if it ever runs multiple replicas the limit becomes per-replica
# rather than global, worth revisiting then, not before). Scoped to a
# plain function called from each login route rather than a blanket
# middleware, since nothing else here needs it yet.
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

def verify_password(plain_password: str, hashed_password: str) -> bool:
    return bcrypt.checkpw(plain_password.encode('utf-8'), hashed_password.encode('utf-8'))

def get_password_hash(password: str) -> str:
    salt = bcrypt.gensalt()
    return bcrypt.hashpw(password.encode('utf-8'), salt).decode('utf-8')

PASSWORD_MIN_LENGTH = 8


def normalize_email(email: str) -> str:
    return (email or "").strip().lower()


async def find_user_by_email(email: str):
    """The account for an email, ignoring case. Accounts were stored with the
    case they were typed in, so an exact match is tried first: it's the one
    to use if two accounts differ only by case."""
    exact = await db.user.find_unique(where={"email": email.strip()})
    if exact:
        return exact
    return await db.user.find_first(where={"email": {"equals": normalize_email(email), "mode": "insensitive"}})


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


def issue_access_token(user_id: str, role: str, password_hash: Optional[str]) -> str:
    """The token for a signed-in user: id, role, password fingerprint, and the
    session length for that role. Use this, not create_access_token, wherever
    a real login happens."""
    return create_access_token(
        data={"sub": user_id, "role": role, "pwv": password_fingerprint(password_hash)},
        expires_delta=access_token_lifetime(role),
    )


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
    """
    hashed_password = get_password_hash(password)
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
                detail="Invalid token",
            )
    except jwt.ExpiredSignatureError:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Token expired",
        )
    except jwt.InvalidTokenError:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid token",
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
                detail="Token expired",
                headers={"WWW-Authenticate": "Bearer"},
            )

    return {
        "id": user.id,
        "name": user.name,
        "email": user.email,
        "phone": user.phone,
        "company": user.company,
        "role": user.role,
        # Email-matched guest records count only from here on (email_claims.py).
        "createdAt": user.createdAt,
        # Ordering can require a verified email (account_mail.py).
        "emailVerifiedAt": getattr(user, "emailVerifiedAt", None),
    }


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
                detail=f"Access denied. Required role: {', '.join(allowed_roles)}",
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
    _check_login_rate_limit(request, "<register>")
    if body.password != body.confirm_password:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Passwords do not match."
        )

    if len(body.password) < PASSWORD_MIN_LENGTH:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, f"Use at least {PASSWORD_MIN_LENGTH} characters for your password.")
    email = normalize_email(str(body.email))
    if await find_user_by_email(email):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Email is already registered."
        )

    new_user, access_token = await create_user_account(
        name=body.name,
        email=email,
        password=body.password,
        role="customer",
        company=body.company,
    )
    from app.services.account_mail import send_verification_email
    await send_verification_email(new_user)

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
    _check_login_rate_limit(request, str(body.email))
    user = await find_user_by_email(str(body.email))
    
    if not user or not user.passwordHash:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid email or password",
            headers={"WWW-Authenticate": "Bearer"},
        )
        
    if not verify_password(body.password, user.passwordHash):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid email or password",
            headers={"WWW-Authenticate": "Bearer"},
        )

    access_token = issue_access_token(user.id, user.role, user.passwordHash)

    return {
        "access_token": access_token,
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

    existing_user = await db.user.find_unique(where={"email": str(body.email)})
    if existing_user:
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
# Forgot / reset password, verify email (2026-10-29)
# ──────────────────────────────────────────────
# Ordering needs an account now, so an account must never be a dead end:
# a forgotten password is recovered by email, and the email itself is
# confirmed by a link (account_tokens.py, account_mail.py).

class ForgotPasswordRequest(BaseModel):
    email: EmailStr

class ResetPasswordRequest(BaseModel):
    token: str
    password: str

class VerifyEmailRequest(BaseModel):
    token: str

class MessageResponse(BaseModel):
    message: str

class VerifyEmailResponse(BaseModel):
    message: str
    email: str

_RESET_LINK_SENT = "If an account uses that email, we've sent a link to reset its password."


@router.post("/forgot-password", response_model=MessageResponse)
async def forgot_password(body: ForgotPasswordRequest, request: Request):
    # The same answer whether or not the account exists, so this can't be
    # used to find out who has one. Rate-limited like login.
    _check_login_rate_limit(request, f"<forgot>:{body.email}")
    user = await find_user_by_email(str(body.email))
    if user and user.passwordHash:
        from app.services.account_mail import send_password_reset_email
        await send_password_reset_email(user)
    return {"message": _RESET_LINK_SENT}


@router.post("/reset-password", response_model=LoginResponse)
async def reset_password(body: ResetPasswordRequest, request: Request):
    from app.services.account_tokens import password_reset_tokens

    _check_login_rate_limit(request, "<reset>")
    if len(body.password) < PASSWORD_MIN_LENGTH:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, f"Use at least {PASSWORD_MIN_LENGTH} characters for your password.")
    user_id = password_reset_tokens.user_id(body.token)
    user = await db.user.find_unique(where={"id": user_id}) if user_id else None
    if not user or not password_reset_tokens.verify(body.token, user):
        raise HTTPException(
            status.HTTP_400_BAD_REQUEST,
            "This reset link has expired or was already used. Ask for a new one.",
        )
    # Opening the emailed link proves the address, so it's verified too.
    data: dict = {"passwordHash": get_password_hash(body.password)}
    if not getattr(user, "emailVerifiedAt", None):
        data["emailVerifiedAt"] = datetime.now(timezone.utc)
    user = await db.user.update(where={"id": user.id}, data=data)

    # Same token as a login (#527): a staff member resetting here gets a
    # staff-length session, and it carries the new password's fingerprint, so
    # it outlives the reset while every older session ends.
    access_token = issue_access_token(user.id, user.role, user.passwordHash)
    return {
        "access_token": access_token,
        "token_type": "bearer",
        "user": {
            "id": user.id, "name": user.name, "email": user.email,
            "phone": user.phone, "company": user.company, "role": user.role,
        },
    }


@router.post("/verify-email", response_model=VerifyEmailResponse)
async def verify_email(body: VerifyEmailRequest):
    from app.services.account_tokens import email_verification_tokens

    user_id = email_verification_tokens.user_id(body.token)
    user = await db.user.find_unique(where={"id": user_id}) if user_id else None
    if not user or not email_verification_tokens.verify(body.token, user):
        raise HTTPException(
            status.HTTP_400_BAD_REQUEST,
            "This confirmation link has expired or is for a different email. Send a new one from your account page.",
        )
    if not getattr(user, "emailVerifiedAt", None):
        await db.user.update(where={"id": user.id}, data={"emailVerifiedAt": datetime.now(timezone.utc)})
    return {"message": "Email confirmed.", "email": user.email}
