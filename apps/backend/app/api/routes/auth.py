from fastapi import APIRouter, HTTPException, status, Depends, Request
from pydantic import BaseModel, EmailStr
import bcrypt
import time
from collections import defaultdict, deque
from datetime import datetime, timedelta
from threading import Lock
import jwt
import os
from typing import Optional, List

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
ACCESS_TOKEN_EXPIRE_MINUTES = 60 * 24 * 7  # 1 week


# ──────────────────────────────────────────────
# Password helpers
# ──────────────────────────────────────────────

def verify_password(plain_password: str, hashed_password: str) -> bool:
    return bcrypt.checkpw(plain_password.encode('utf-8'), hashed_password.encode('utf-8'))

def get_password_hash(password: str) -> str:
    salt = bcrypt.gensalt()
    return bcrypt.hashpw(password.encode('utf-8'), salt).decode('utf-8')

def create_access_token(data: dict, expires_delta: Optional[timedelta] = None):
    to_encode = data.copy()
    if expires_delta:
        expire = datetime.utcnow() + expires_delta
    else:
        expire = datetime.utcnow() + timedelta(minutes=15)
    to_encode.update({"exp": expire})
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
    access_token_expires = timedelta(minutes=ACCESS_TOKEN_EXPIRE_MINUTES)
    access_token = create_access_token(
        data={"sub": new_user.id, "role": role}, expires_delta=access_token_expires
    )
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

    return {
        "id": user.id,
        "name": user.name,
        "email": user.email,
        "phone": user.phone,
        "company": user.company,
        "role": user.role,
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

class InternalRegisterRequest(BaseModel):
    name: str
    email: EmailStr
    phone: str
    password: str
    confirm_password: str

class LoginRequest(BaseModel):
    email: EmailStr
    password: str


# ──────────────────────────────────────────────
# POST /register — Customer registration
# ──────────────────────────────────────────────

@router.post("/register", status_code=status.HTTP_201_CREATED)
async def register(body: RegisterRequest):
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

    new_user, access_token = await create_user_account(
        name=body.name,
        email=str(body.email),
        password=body.password,
        role="customer",
        company=body.company,
    )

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

@router.post("/login", status_code=status.HTTP_200_OK)
async def login(body: LoginRequest, request: Request):
    _check_login_rate_limit(request, str(body.email))
    user = await db.user.find_unique(where={"email": str(body.email)})
    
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

    access_token_expires = timedelta(minutes=ACCESS_TOKEN_EXPIRE_MINUTES)
    access_token = create_access_token(
        data={"sub": user.id, "role": user.role}, expires_delta=access_token_expires
    )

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
# POST /internal/register — Internal user registration
# ──────────────────────────────────────────────

@router.post("/internal/register", status_code=status.HTTP_201_CREATED, dependencies=[Depends(require_role(["admin"]))])
async def internal_register(body: InternalRegisterRequest):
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

    hashed_password = get_password_hash(body.password)
    
    new_user = await db.user.create(
        data={
            "name": body.name,
            "email": str(body.email),
            "phone": body.phone,
            "passwordHash": hashed_password,
            "role": "internal",
        }
    )

    access_token_expires = timedelta(minutes=ACCESS_TOKEN_EXPIRE_MINUTES)
    access_token = create_access_token(
        data={"sub": new_user.id, "role": "internal"}, expires_delta=access_token_expires
    )

    return {
        "message": "Internal registration successful",
        "access_token": access_token,
        "token_type": "bearer",
        "user": {
            "id": new_user.id,
            "name": new_user.name,
            "email": new_user.email,
            "phone": new_user.phone,
            "role": new_user.role,
        }
    }


# ──────────────────────────────────────────────
# POST /internal/login — Internal user login
# ──────────────────────────────────────────────

@router.post("/internal/login", status_code=status.HTTP_200_OK)
async def internal_login(body: LoginRequest, request: Request):
    _check_login_rate_limit(request, str(body.email))
    user = await db.user.find_unique(where={"email": str(body.email)})
    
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

    # Only allow internal and admin users
    if user.role not in ("internal", "admin"):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="This account does not have internal access.",
        )

    access_token_expires = timedelta(minutes=ACCESS_TOKEN_EXPIRE_MINUTES)
    access_token = create_access_token(
        data={"sub": user.id, "role": user.role}, expires_delta=access_token_expires
    )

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
# POST /admin/register — Admin user registration
# (Same fields as internal: name, email, phone, password)
# ──────────────────────────────────────────────

@router.post("/admin/register", status_code=status.HTTP_201_CREATED, dependencies=[Depends(require_role(["admin"]))])
async def admin_register(body: InternalRegisterRequest):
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

    hashed_password = get_password_hash(body.password)
    
    new_user = await db.user.create(
        data={
            "name": body.name,
            "email": str(body.email),
            "phone": body.phone,
            "passwordHash": hashed_password,
            "role": "admin",
        }
    )

    access_token_expires = timedelta(minutes=ACCESS_TOKEN_EXPIRE_MINUTES)
    access_token = create_access_token(
        data={"sub": new_user.id, "role": "admin"}, expires_delta=access_token_expires
    )

    return {
        "message": "Admin registration successful",
        "access_token": access_token,
        "token_type": "bearer",
        "user": {
            "id": new_user.id,
            "name": new_user.name,
            "email": new_user.email,
            "phone": new_user.phone,
            "role": new_user.role,
        }
    }


# ──────────────────────────────────────────────
# POST /admin/login — Admin-only login
# ──────────────────────────────────────────────

@router.post("/admin/login", status_code=status.HTTP_200_OK)
async def admin_login(body: LoginRequest, request: Request):
    _check_login_rate_limit(request, str(body.email))
    user = await db.user.find_unique(where={"email": str(body.email)})
    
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

    # Only allow admin users
    if user.role != "admin":
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="This account does not have admin access.",
        )

    access_token_expires = timedelta(minutes=ACCESS_TOKEN_EXPIRE_MINUTES)
    access_token = create_access_token(
        data={"sub": user.id, "role": user.role}, expires_delta=access_token_expires
    )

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
# GET /me — Get current user info (protected)
# ──────────────────────────────────────────────

@router.get("/me", status_code=status.HTTP_200_OK)
async def get_me(current_user: dict = Depends(get_current_user)):
    return current_user
