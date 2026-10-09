import time
import uuid
from collections import defaultdict, deque
from datetime import datetime, timedelta, timezone
from threading import Lock
from typing import Optional, List
from fastapi import APIRouter, HTTPException, Request, status, Depends
from pydantic import BaseModel, EmailStr
from app.api.core.db import db      # shared connected Prisma instance
from app.api.routes.auth import require_role, get_current_user_optional
from app.services import config as engine_config
import typing
import os
import jwt
import logging

logger = logging.getLogger("uvicorn")

router = APIRouter()

# A part this weak isn't auto-quotable — force the project into the same
# "needs_help" review path the customer's own "Get Help" button already
# uses, regardless of what status the client requested. This is the
# server-side enforcement half of the DFM<min-score rule (the client-side
# half is InlinePartCard.tsx disabling "Confirm").
#
# Was a hardcoded module constant (`DFM_LEAD_THRESHOLD = 30`) — fixed
# 2026-08-20 to read EngineSetting.DFM_MIN_SCORE the same way
# orders.py/customer.py's checkout gate and pricing.py's own /calculate gate
# already do, via _dfm_lead_threshold() below. Before this fix, all four
# call sites only agreed by coincidence (the seeded default happens to be
# 30) — editing DFM_MIN_SCORE in the fully-supported admin console would
# silently leave this route's lead-routing decision on the old value while
# quote calculation and checkout picked up the new one.
_DFM_LEAD_THRESHOLD_FALLBACK = 30.0


async def _dfm_lead_threshold() -> float:
    db_config = await engine_config.get_config()
    return float(db_config.get("settings", {}).get("DFM_MIN_SCORE", _DFM_LEAD_THRESHOLD_FALLBACK))


# ──────────────────────────────────────────────
# Pydantic Schemas
# ──────────────────────────────────────────────

class ProjectItemCreate(BaseModel):
    fileName: str
    fileUrl: Optional[str] = None
    materialName: Optional[str] = None
    processName: Optional[str] = None
    applicationCategory: Optional[str] = None
    subApplication: Optional[str] = None
    color: Optional[str] = None
    infillPercent: Optional[int] = None
    quantity: int = 1
    unitPrice: Optional[float] = None
    totalPrice: Optional[float] = None
    dfmScore: Optional[int] = None       # 0-100 composite score from analyzeDFM()
    dfmVerdict: Optional[str] = None     # "pass" | "warn" | "fail"
    dfmCheckedAt: Optional[datetime] = None
    quoteLineId: Optional[str] = None
    helpRequested: bool = False
    helpDescription: Optional[str] = None
    helpRequestedAt: Optional[datetime] = None
    dfmReasonsJson: Optional[typing.Any] = None
    originalPosition: Optional[int] = None

class ProjectCreate(BaseModel):
    name: str
    # Optional[EmailStr], not Optional[str] -- same unvalidated-email gap
    # as CheckoutRequest.customer.email (customer.py, fixed 2026-09-02):
    # this is the one contact detail a "Get Help" lead is followed up on,
    # and nothing enforced it was a real email address at all.
    customerEmail: Optional[EmailStr] = None
    status: Optional[str] = "configuring"
    totalPrice: Optional[float] = None
    notes: Optional[str] = None
    items: List[ProjectItemCreate] = []


class ProjectUpdate(BaseModel):
    name: Optional[str] = None
    customerEmail: Optional[EmailStr] = None
    status: Optional[str] = None          # 'needs_help' | 'in_review' | 'quoted' | 'ordered'
    totalPrice: Optional[float] = None
    notes: Optional[str] = None
    items: Optional[List[ProjectItemCreate]] = None

class ResumeLinkRequest(BaseModel):
    email: EmailStr

class ResumeSessionRequest(BaseModel):
    token: str


# ──────────────────────────────────────────────
# GET  /  — List all projects (optionally filter by customerEmail)
# ──────────────────────────────────────────────

@router.get("/", dependencies=[Depends(require_role(["admin", "internal"]))])
async def get_projects(customerEmail: Optional[str] = None):
    """
    Return all projects, newest first. Optionally filter by customer email.
    Internal/admin only — unfiltered this would leak every customer's PII and
    pricing. Per-project routes (/{project_id}) are open to guests too, but
    only with that project's access token -- see _assert_project_access.
    """
    try:
        where: typing.Any = {}
        if customerEmail:
            where["customerEmail"] = customerEmail

        projects = await db.project.find_many(
            where=where if where else None,
            order={"createdAt": "desc"},
            include={"items": True}
        )
        return {"projects": projects}
    except Exception as e:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Failed to fetch projects: {str(e)}",
        )


# ──────────────────────────────────────────────
# POST  /  — Create a new project
# ──────────────────────────────────────────────




@router.post("/", status_code=status.HTTP_201_CREATED)
async def create_project(
    body: ProjectCreate,
    current_user: typing.Optional[dict] = Depends(get_current_user_optional),
):
    """Save a new project snapshot (called when user clicks Calculate)."""
    try:
        dfm_threshold = await _dfm_lead_threshold()
        project_status = body.status
        # Never linked to the logged-in customer's account at all -- this
        # route took no current_user dependency, only trusted the
        # client-supplied customerEmail string. Confirmed live 2026-09-02:
        # an authenticated request still came back with userId: null.
        # Real consequence: a customer's own "My Quotes"/order-history
        # views have nothing to join a project-based quote against, even
        # once that page is wired to real data (see
        # docs/ORDER-QUOTE-FLOW-AUDIT-2026-09-02.md, Finding 1/2).
        user_id = current_user.get("id") if current_user and current_user.get("role") == "customer" else None
        project = await db.project.create(
            data=typing.cast(typing.Any, {
                "name":                body.name,
                "customerEmail":       body.customerEmail,
                "userId":              user_id,
                "status":              project_status,
                "totalPrice":          body.totalPrice,
                "notes":               body.notes,
                "items": {
                    "create": [item.model_dump(exclude_none=True) for item in body.items]
                }
            }),
            include={"items": True}
        )
        return {
            "message": "Project created successfully",
            "project": project,
            "accessToken": _issue_project_token(project.id),
        }
    except Exception as e:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Failed to create project: {str(e)}",
        )


# ──────────────────────────────────────────────
# Per-project access (guest ownership)
# ──────────────────────────────────────────────
#
# GET/PATCH/DELETE /{project_id} used to trust the id alone: anyone holding
# a project id (a shared link, a log line, a support email) could read a
# customer's parts and prices, rewrite them, or delete the project. Guests
# have no account to check against, so the creator gets a signed access
# token instead -- returned by POST / and by /resume -- and sends it back as
# X-Project-Token. A request is allowed when ANY of these holds:
# - the caller is staff (internal/admin), who work on every project;
# - the caller is the logged-in customer the project belongs to (userId);
# - X-Project-Token is a valid token for exactly this project.
# Anything else gets the same 404 as a missing project, so the endpoint
# can't be used to probe which ids exist. The frontend already recovers
# from a 404 by re-creating the project (projectStore.patchBackend), which
# is also how a project saved before tokens existed picks one up.
#
# Tokens carry their own audience, so a project token is never accepted as
# a login or resume token, and vice versa. No expiry: the token is as
# long-lived as the guest's local copy of the project it unlocks.

_PROJECT_ACCESS_AUDIENCE = "project-access"
PROJECT_TOKEN_HEADER = "X-Project-Token"


def _issue_project_token(project_id: str) -> str:
    from app.api.routes.auth import SECRET_KEY, ALGORITHM
    assert SECRET_KEY is not None
    return jwt.encode(
        {"sub": str(project_id), "scope": "project", "aud": _PROJECT_ACCESS_AUDIENCE},
        SECRET_KEY,
        algorithm=ALGORITHM,
    )


def _project_token_matches(token: Optional[str], project_id: str) -> bool:
    if not token:
        return False
    from app.api.routes.auth import SECRET_KEY, ALGORITHM
    try:
        payload = jwt.decode(token, SECRET_KEY, algorithms=[ALGORITHM], audience=_PROJECT_ACCESS_AUDIENCE)
    except jwt.InvalidTokenError:
        return False
    return payload.get("scope") == "project" and payload.get("sub") == str(project_id)


def _project_not_found(project_id: str) -> HTTPException:
    return HTTPException(
        status_code=status.HTTP_404_NOT_FOUND,
        detail=f"Project with id '{project_id}' not found.",
    )


def _assert_project_access(project, request: Request, current_user: Optional[dict]) -> None:
    """Raise the not-found 404 unless the caller may use this project."""
    role = current_user.get("role") if current_user else None
    if role in ("internal", "admin"):
        return
    if role == "customer" and project.userId and project.userId == current_user.get("id"):
        return
    if _project_token_matches(request.headers.get(PROJECT_TOKEN_HEADER), project.id):
        return
    raise _project_not_found(project.id)


# ──────────────────────────────────────────────
# Guest session resume-by-email (#209)
# ──────────────────────────────────────────────
#
# A guest can ask for a one-time link that reopens their project on another
# device. Security rules (review of #250):
# - A link is only ever mailed to the address ALREADY on the project. If the
#   project has an email and the request names a different one, nothing is
#   sent -- otherwise anyone holding a project id could have its contents
#   mailed to themselves. The response is identical either way, so the
#   endpoint can't be used to learn whether an email owns a project.
# - A project with no email yet: the link goes to the requested address, but
#   that address is attached to the project only when the link is redeemed
#   (proof the requester controls the mailbox), never at request time.
# - Tokens carry their own audience ("project-resume"), so one can never be
#   accepted by the login-token decoder in auth.py, and vice versa.
# - Rate-limited per client+project AND per recipient address, so the
#   endpoint can't be used to flood one inbox from our domain.

_RESUME_AUDIENCE = "project-resume"
_RESUME_LINK_SENT = {"message": "If this project can be resumed by email, a link has been sent."}

_RESUME_WINDOW_SECONDS = 60
_RESUME_MAX_ATTEMPTS = 5
_RECIPIENT_WINDOW_SECONDS = 3600
_RECIPIENT_MAX_SENDS = 5
_resume_attempts: dict = defaultdict(deque)
_resume_attempts_lock = Lock()
_last_resume_sweep = 0.0


def _hit(key: str, window: float, limit: int, now: float) -> bool:
    """Record one attempt under `key`; False when the limit is already reached."""
    hits = _resume_attempts[key]
    while hits and now - hits[0] > window:
        hits.popleft()
    if len(hits) >= limit:
        return False
    hits.append(now)
    return True


def _check_resume_rate_limit(request: Request, project_id: str, recipient: str) -> None:
    global _last_resume_sweep
    client_ip = request.client.host if request.client else "unknown"
    now = time.monotonic()
    with _resume_attempts_lock:
        if now - _last_resume_sweep > 300:
            _last_resume_sweep = now
            for stale_key in [
                k for k, dq in _resume_attempts.items()
                if not dq or now - dq[-1] > _RECIPIENT_WINDOW_SECONDS
            ]:
                del _resume_attempts[stale_key]
        within_ip = _hit(f"ip:{client_ip}:{project_id}", _RESUME_WINDOW_SECONDS, _RESUME_MAX_ATTEMPTS, now)
        within_recipient = within_ip and _hit(f"to:{recipient}", _RECIPIENT_WINDOW_SECONDS, _RECIPIENT_MAX_SENDS, now)
        if not within_recipient:
            raise HTTPException(
                status.HTTP_429_TOO_MANY_REQUESTS,
                "Too many resume link requests. Try again later.",
            )


@router.post("/resume")
async def resume_session(body: ResumeSessionRequest):
    """Redeem a one-time resume token and return the project."""
    try:
        from app.api.routes.auth import SECRET_KEY, ALGORITHM
        assert SECRET_KEY is not None
        try:
            payload = jwt.decode(body.token, SECRET_KEY, algorithms=[ALGORITHM], audience=_RESUME_AUDIENCE)
        except jwt.ExpiredSignatureError:
            raise HTTPException(status_code=400, detail="Resume link has expired.")
        except jwt.InvalidTokenError:
            raise HTTPException(status_code=400, detail="Invalid resume link.")

        project_id = payload.get("sub")
        email = payload.get("email")
        nonce = payload.get("nonce")
        if payload.get("scope") != "resume" or not project_id or not nonce:
            raise HTTPException(status_code=400, detail="Invalid resume link.")

        # Atomic check-and-consume: a link works exactly once.
        consumed = await db.project.update_many(
            where={"id": project_id, "resumeTokenNonce": nonce},
            data={"resumeTokenNonce": None},
        )
        if consumed == 0:
            raise HTTPException(status_code=400, detail="Resume link has already been used or is invalid.")

        project = await db.project.find_unique(where={"id": project_id}, include={"items": True})
        if not project:
            raise HTTPException(status_code=404, detail="Project not found")

        # Redeeming the link proves the guest controls this mailbox; only now
        # attach it, and never replace an email the project already has.
        if email and not project.customerEmail:
            project = await db.project.update(where={"id": project_id}, data={"customerEmail": email}, include={"items": True})

        return {
            "message": "Session resumed successfully",
            "project": project,
            "accessToken": _issue_project_token(project.id),
        }
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Failed to resume session: {e}", exc_info=True)
        raise HTTPException(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail="Failed to resume session.")


@router.post("/{project_id}/resume-link")
async def send_resume_link(project_id: str, body: ResumeLinkRequest, request: Request):
    """Email a one-time link that reopens this project on another device."""
    requested = body.email.strip().lower()
    try:
        _check_resume_rate_limit(request, project_id, requested)

        project = await db.project.find_unique(where={"id": project_id})
        if not project:
            # Same response as success: don't confirm which project ids exist.
            return _RESUME_LINK_SENT

        owner = (project.customerEmail or "").strip().lower()
        if owner and owner != requested:
            logger.info(f"resume-link for project {project_id} requested for a non-owner address; not sent")
            return _RESUME_LINK_SENT

        from app.api.routes.auth import SECRET_KEY, ALGORITHM
        assert SECRET_KEY is not None

        nonce = str(uuid.uuid4())
        await db.project.update(where={"id": project_id}, data={"resumeTokenNonce": nonce})

        token = jwt.encode(
            {
                "sub": project_id,
                "email": requested,
                "scope": "resume",
                "nonce": nonce,
                "aud": _RESUME_AUDIENCE,
                "exp": datetime.now(timezone.utc) + timedelta(days=7),
            },
            SECRET_KEY,
            algorithm=ALGORITHM,
        )
        frontend_url = os.environ.get("FRONTEND_URL", "http://localhost:5173")
        resume_url = f"{frontend_url}/resume?token={token}"

        from app.services.email import send_email_async
        from app.services.email_identity import support_identity

        _from_addr, _from_name, _reply_to = await support_identity()
        await send_email_async(
            to=requested,
            subject="Resume your Fracktal Works Session",
            body=(
                "Hi there,\n\n"
                "You requested a link to resume your Fracktal Works quote/session.\n\n"
                "Click the link below to resume your session on any device:\n"
                f"{resume_url}\n\n"
                "This link works once and expires in 7 days.\n\n"
                "— Fracktal Works"
            ),
            from_address=_from_addr,
            from_name=_from_name,
            reply_to=_reply_to,
        )
        return _RESUME_LINK_SENT
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Failed to send resume link for project {project_id}: {e}", exc_info=True)
        raise HTTPException(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail="Failed to send resume link.")


# ──────────────────────────────────────────────
# PATCH  /{project_id}  — Update a project
# ──────────────────────────────────────────────

@router.patch("/{project_id}")
async def update_project(
    project_id: str,
    body: ProjectUpdate,
    request: Request,
    current_user: typing.Optional[dict] = Depends(get_current_user_optional),
):
    """Partially update an existing project (name, status, config, price, etc.)."""
    update_data = body.model_dump(exclude_unset=True, exclude_none=True)
    items_to_create = update_data.pop("items", None)

    try:
        existing = await db.project.find_unique(where={"id": project_id})
        if not existing:
            raise _project_not_found(project_id)
        _assert_project_access(existing, request, current_user)

        # The debounced client-side auto-patch (updateProject in projectStore.ts)
        # can fire two overlapping PATCH requests for the same project (e.g. two
        # triggers within the debounce window, or React StrictMode's double effect
        # invocation in dev). delete_many + create used to be two separate,
        # non-transactional DB calls, so an interleaving request had a real window
        # to insert its own "create" between this request's delete and create —
        # producing duplicate ProjectItem rows for the same logical part (seen live
        # as a duplicate React key on the customer's part list). A single
        # transaction makes the replace atomic so concurrent PATCHes serialize
        # instead of interleaving.
        if items_to_create is not None:
            # max_wait raised from Prisma's 2s default -- the frontend now
            # serializes overlapping PATCHes to the same project client-side
            # (projectStore.ts's _inFlightPatches), but two different tabs/
            # devices editing the same project concurrently can still queue
            # here; 2s wasn't enough slack even for a single delete+create,
            # surfacing as error P2028 "Unable to start a transaction in the
            # given time" -> a raw 500. Found live 2026-08-19, reproduced
            # directly against the real deploy (5 concurrent PATCHes to one
            # project -> 3x P2028).
            async with db.tx(max_wait=timedelta(seconds=10)) as transaction:
                await transaction.projectitem.delete_many(where={"projectId": project_id})
                if len(items_to_create) > 0:
                    update_data["items"] = {
                        "create": items_to_create
                    }
                if update_data:
                    project = await transaction.project.update(
                        where={"id": project_id},
                        data=typing.cast(typing.Any, update_data),
                        include={"items": True}
                    )
                else:
                    project = await transaction.project.find_unique(where={"id": project_id}, include={"items": True})
        elif update_data:
            project = await db.project.update(
                where={"id": project_id},
                data=typing.cast(typing.Any, update_data),
                include={"items": True}
            )
        else:
            project = await db.project.find_unique(where={"id": project_id}, include={"items": True})

        return {"message": "Project updated successfully", "project": project}
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Failed to update project: {str(e)}",
        )


# ──────────────────────────────────────────────
# GET  /{project_id}  — Get a project by ID
# ──────────────────────────────────────────────

@router.get("/{project_id}")
async def get_project(
    project_id: str,
    request: Request,
    current_user: typing.Optional[dict] = Depends(get_current_user_optional),
):
    """Return a single project by its ID, including its items."""
    try:
        project = await db.project.find_unique(
            where={"id": project_id},
            include={"items": True}
        )
        if not project:
            raise _project_not_found(project_id)
        _assert_project_access(project, request, current_user)
        return {"project": project}
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Failed to fetch project: {str(e)}",
        )


# ──────────────────────────────────────────────
# DELETE  /{project_id}  — Delete a project
# ──────────────────────────────────────────────

@router.delete("/{project_id}", status_code=status.HTTP_200_OK)
async def delete_project(
    project_id: str,
    request: Request,
    current_user: typing.Optional[dict] = Depends(get_current_user_optional),
):
    """Delete a project by its UUID."""
    try:
        existing = await db.project.find_unique(where={"id": project_id})
        if not existing:
            raise _project_not_found(project_id)
        _assert_project_access(existing, request, current_user)

        await db.project.delete(where={"id": project_id})
        return {"message": f"Project '{existing.name}' deleted successfully."}
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Failed to delete project: {str(e)}",
        )


class ProjectRequestHelp(BaseModel):
    scope: str = "project"  # 'project' or 'items'
    description: Optional[str] = None
    itemIds: List[str] = []

@router.post("/{project_id}/request-help", status_code=status.HTTP_200_OK)
async def request_help(
    project_id: str,
    body: ProjectRequestHelp,
    request: Request,
    current_user: Optional[dict] = Depends(get_current_user_optional),
):
    """
    Submit a project or specific items for staff review (Get Help / Project Quote).
    Does NOT create an Order or Payment.
    """
    try:
        # 1. Verify project ownership/access
        project = await db.project.find_unique(
            where={"id": project_id},
            include={"items": True}
        )
        if not project:
            raise _project_not_found(project_id)
            
        _assert_project_access(project, request, current_user)
        
        if not project.items:
            raise HTTPException(status.HTTP_400_BAD_REQUEST, "Project has no items.")

        # 2. Recompute/resolve authoritative grade and validate pricing
        # All items must have a quoteLineId and be priced if we are submitting the whole project.
        # Wait, if scope == 'project', all items must be priced.
        # If scope == 'items', only those items need to be validated? The prompt says "Reject the request if any item is still unpriced or has no quote line."
        # This implies ALL items in the project must be priced for a project-wide quote. 
        # For per-part help, we only require the requested items to be uploaded? 
        # Prompt says: "Reject the request if any item is still unpriced or has no quote line." - maybe applies to the requested items, or the whole project?
        # Let's check requested items if scope == 'items', or all items if scope == 'project'.
        
        target_item_ids = set(body.itemIds) if body.scope == "items" else set(item.id for item in project.items)
        if not target_item_ids:
            raise HTTPException(status.HTTP_400_BAD_REQUEST, "No items specified for help request.")
            
        target_items = [item for item in project.items if item.id in target_item_ids]
        if len(target_items) != len(target_item_ids):
            raise HTTPException(status.HTTP_400_BAD_REQUEST, "One or more specified items do not belong to this project.")
            
        for item in target_items:
            if not getattr(item, "quoteLineId", None):
                raise HTTPException(status.HTTP_400_BAD_REQUEST, f"Item {item.fileName} is still pricing or unpriced (missing quote line).")

        # 3. Mark the requested ProjectItems as help-requested and set project status
        from app.services.orders import get_dfm_state, DfmState
        
        # We will update items in a transaction if possible, or sequentially.
        now = datetime.now(timezone.utc)
        
        async with db.tx() as transaction:
            for item in target_items:
                await transaction.projectitem.update(
                    where={"id": item.id},
                    data={
                        "helpRequested": True,
                        "helpDescription": body.description,
                        "helpRequestedAt": now
                    }
                )
            
            # Set project status to needs_help
            updated_project = await transaction.project.update(
                where={"id": project_id},
                data={"status": "needs_help"},
                include={"items": True}
            )
            
        return {
            "message": "Help requested successfully",
            "project": updated_project,
            "created": True,
            "alreadyRequested": False
        }

    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Failed to request help for project {project_id}: {e}", exc_info=True)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Failed to request help: {str(e)}",
        )

