import time
import uuid
from app.services.project_lifecycle import placed_quote_line_ids
from collections import defaultdict, deque
from datetime import datetime, timedelta, timezone
from threading import Lock
from typing import Optional, List
from fastapi import APIRouter, HTTPException, Request, status, Depends
from app.api.core.rate_limit import ComputeRateLimit
from pydantic import BaseModel, EmailStr
from app.services.project_names import with_display_name
from app.services.file_links import StoredFileUrl
from app.services.money import with_paise
from app.api.core.db import db      # shared connected Prisma instance
from app.api.routes.auth import require_role, get_current_user_optional
from app.services import config as engine_config
import typing
import os
import jwt
import logging
from app.api.core.errors import server_error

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
    fileUrl: StoredFileUrl = None
    materialName: Optional[str] = None
    processName: Optional[str] = None
    applicationCategory: Optional[str] = None
    subApplication: Optional[str] = None
    color: Optional[str] = None
    infillPercent: Optional[int] = None
    quantity: int = 1
    unitPrice: Optional[float] = None
    totalPrice: Optional[float] = None
    dfmScore: Optional[int] = None       # 0-100 composite score from analyzeDFM() or quote line
    dfmVerdict: Optional[str] = None     # "pass" | "warn" | "fail" | "consult" | "block"
    dfmCheckedAt: Optional[datetime] = None
    fileId: Optional[str] = None
    quoteLineId: Optional[str] = None
    helpRequested: Optional[bool] = False
    helpRequestedAt: Optional[datetime] = None
    configuration: Optional[typing.Any] = None
    dfmReasons: Optional[typing.Any] = None
    reviewStatus: Optional[str] = None
    staffDecision: Optional[str] = None
    staffDecisionReason: Optional[str] = None


class ProjectQuoteRequest(BaseModel):
    customerEmail: Optional[EmailStr] = None
    customerName: Optional[str] = None
    customerPhone: Optional[str] = None
    notes: Optional[str] = None


class ProjectItemHelpRequest(BaseModel):
    itemId: Optional[str] = None
    fileId: Optional[str] = None
    quoteLineId: Optional[str] = None
    fileName: Optional[str] = None
    description: Optional[str] = None
    customerEmail: Optional[EmailStr] = None
    customerName: Optional[str] = None
    customerPhone: Optional[str] = None


class ProjectCreate(BaseModel):
    name: str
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
        return {"projects": [with_display_name(p) for p in projects]}
    except Exception:
        raise server_error(500, "Failed to fetch projects")


# ──────────────────────────────────────────────
# POST  /  — Create a new project
# ──────────────────────────────────────────────




# Rate-limited per user / client IP: on 2026-10-05 one browser tab stuck in
# a create -> 404 -> create loop made 5,332 identical projects in 22 minutes.
@router.post("/", status_code=status.HTTP_201_CREATED, dependencies=[Depends(ComputeRateLimit("project_create", 20))])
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
        item_creates = []
        for item in body.items:
            item_dict = item.model_dump(exclude_none=True)
            if item.quoteLineId:
                quote_line = await db.quotelineitem.find_unique(where={"id": item.quoteLineId})
                if quote_line:
                    item_dict["dfmVerdict"] = quote_line.dfmVerdict
                    item_dict["dfmScore"] = quote_line.dfmScore
                    if quote_line.calculatedPrice is not None:
                        item_dict["unitPrice"] = quote_line.calculatedPrice
                        item_dict["totalPrice"] = quote_line.calculatedPrice * item.quantity
            item_creates.append(with_paise(item_dict))

        project = await db.project.create(
            data=typing.cast(typing.Any, with_paise({
                "name":                body.name,
                "customerEmail":       body.customerEmail,
                "userId":              user_id,
                "status":              project_status,
                "totalPrice":          body.totalPrice,
                "notes":               body.notes,
                "items": {
                    "create": item_creates
                }
            })),
            include={"items": True}
        )
        return {
            "message": "Project created successfully",
            "project": project,
            "accessToken": _issue_project_token(project.id),
        }
    except Exception:
        raise server_error(500, "Failed to create project")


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

        from app.services.email import EmailDeliveryUnavailable, send_email_async
        from app.services.email_identity import support_identity

        _from_addr, _from_name, _reply_to = await support_identity()
        try:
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
        except EmailDeliveryUnavailable as mail_err:
            # Keep the uniform 200 response even if Cloud Run has no email
            # provider configured yet, so owner vs. non-owner emails don't diverge.
            logger.warning(f"Resume link email skipped for project {project_id}: {mail_err}")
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
    update_data = with_paise(body.model_dump(exclude_unset=True, exclude_none=True))
    items_to_create = update_data.pop("items", None)
    # Project status is the server's: the help endpoints, staff and checkout
    # set it. A customer's browser setting it (e.g. 'ordered' after checkout)
    # overwrote 'needs_help' and dropped flagged parts from the engineers' queue.
    if not (current_user and current_user.get("role") in ("internal", "admin")):
        update_data.pop("status", None)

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
            resolved_items = []
            for item in items_to_create:
                item_dict = dict(item) if isinstance(item, dict) else item.model_dump(exclude_none=True)
                quote_line_id = item_dict.get("quoteLineId")
                if quote_line_id:
                    quote_line = await db.quotelineitem.find_unique(where={"id": quote_line_id})
                    if quote_line:
                        item_dict["dfmVerdict"] = quote_line.dfmVerdict
                        item_dict["dfmScore"] = quote_line.dfmScore
                        if quote_line.calculatedPrice is not None:
                            qty = item_dict.get("quantity", 1)
                            item_dict["unitPrice"] = quote_line.calculatedPrice
                            item_dict["totalPrice"] = quote_line.calculatedPrice * qty
                resolved_items.append(with_paise(item_dict))
            # Parts already on a placed order live there: a stale browser copy
            # must not put them back into the project.
            already_ordered = await placed_quote_line_ids(i.get("quoteLineId") for i in resolved_items)
            items_to_create = [i for i in resolved_items if i.get("quoteLineId") not in already_ordered]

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
    except Exception:
        raise server_error(500, "Failed to update project")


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
        return {"project": with_display_name(project)}
    except HTTPException:
        raise
    except Exception:
        raise server_error(500, "Failed to fetch project")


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
    except Exception:
        raise server_error(500, "Failed to delete project")


# ──────────────────────────────────────────────
# POST  /{project_id}/request-quote  — Request whole-project quote (Issue #343)
# ──────────────────────────────────────────────

@router.post("/{project_id}/request-quote")
async def request_project_quote(
    project_id: str,
    request: Request,
    body: Optional[ProjectQuoteRequest] = None,
    current_user: typing.Optional[dict] = Depends(get_current_user_optional),
):
    """
    Submit an entire project for internal engineering review and quote preparation.
    Always available when all parts have finished pricing, even if some have consult/block verdicts.
    NEVER creates an order and NEVER creates a payment intent.
    Idempotent: updates existing project to needs_help rather than duplicating.
    """
    try:
        project = await db.project.find_unique(where={"id": project_id}, include={"items": True})
        if not project:
            raise _project_not_found(project_id)
        _assert_project_access(project, request, current_user)

        if not project.items:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Project contains no parts to quote. Please configure at least one part.",
            )

        # Validate that all items are priced
        unpriced_items = [
            item for item in project.items
            if item.totalPrice is None and item.unitPrice is None and not item.quoteLineId
        ]
        if unpriced_items:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"Project contains {len(unpriced_items)} unpriced part(s). All parts must complete pricing before requesting a project quote.",
            )

        update_data: dict = {
            "status": "needs_help",
        }
        if body:
            if body.customerEmail and not project.customerEmail:
                update_data["customerEmail"] = body.customerEmail
            if body.customerName and not project.customerName:
                update_data["customerName"] = body.customerName
            if body.customerPhone and not project.customerPhone:
                update_data["customerPhone"] = body.customerPhone
            if body.notes:
                current_notes = project.notes or ""
                update_data["notes"] = f"{current_notes}\n{body.notes}".strip() if current_notes else body.notes

        updated_project = await db.project.update(
            where={"id": project_id},
            data=update_data,
            include={"items": True},
        )

        user_id = current_user.get("id") if current_user else None
        try:
            await db.activitylog.create(
                data={
                    "projectId": project_id,
                    "userId": user_id,
                    "action": "PROJECT_QUOTE_REQUESTED",
                    "details": {
                        "itemCount": len(project.items),
                        "totalPrice": project.totalPrice,
                        "notes": body.notes if body else None,
                    },
                }
            )
        except Exception as log_err:
            logger.warning(f"Failed to record activity log for project {project_id}: {log_err}")

        return {
            "message": "Project quote requested successfully. Our engineering team will review your project.",
            "project": updated_project,
        }
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Failed to request project quote for {project_id}: {e}", exc_info=True)
        raise server_error(500, "Failed to request project quote")


# ──────────────────────────────────────────────
# POST  /{project_id}/request-help  — Request help for part in project (Issue #343)
# ──────────────────────────────────────────────

@router.post("/{project_id}/request-help")
async def request_project_help(
    project_id: str,
    body: ProjectItemHelpRequest,
    request: Request,
    current_user: typing.Optional[dict] = Depends(get_current_user_optional),
):
    """
    Request engineering help for a specific part (or entire project).
    Attaches help request to the specified project without creating a new project.
    Sets helpRequested: true on the target item and updates project status to needs_help.
    Idempotent: safe to call repeatedly for same or different parts.
    """
    try:
        project = await db.project.find_unique(where={"id": project_id}, include={"items": True})
        if not project:
            raise _project_not_found(project_id)
        _assert_project_access(project, request, current_user)

        target_item = None
        now_dt = datetime.now(timezone.utc)

        # Find target item if specified
        if project.items:
            for item in project.items:
                if (
                    (body.itemId and item.id == body.itemId)
                    or (body.fileId and item.fileId == body.fileId)
                    or (body.quoteLineId and item.quoteLineId == body.quoteLineId)
                    or (body.fileName and (item.fileName == body.fileName or item.fileName == body.fileName.replace('.stl', '')))
                ):
                    target_item = item
                    break

        if target_item:
            await db.projectitem.update(
                where={"id": target_item.id},
                data={
                    "helpRequested": True,
                    "helpRequestedAt": now_dt,
                },
            )
        elif len(project.items) == 1 and not body.itemId:
            target_item = project.items[0]
            await db.projectitem.update(
                where={"id": target_item.id},
                data={
                    "helpRequested": True,
                    "helpRequestedAt": now_dt,
                },
            )
        elif body.itemId:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"Item '{body.itemId}' not found in project '{project_id}'",
            )

        project_updates: dict = {"status": "needs_help"}
        if body.customerEmail and not project.customerEmail:
            project_updates["customerEmail"] = body.customerEmail
        if body.customerName and not project.customerName:
            project_updates["customerName"] = body.customerName
        if body.customerPhone and not project.customerPhone:
            project_updates["customerPhone"] = body.customerPhone
        if body.description:
            item_desc = f"Help requested for {target_item.fileName if target_item else 'part'}: {body.description}"
            current_notes = project.notes or ""
            project_updates["notes"] = f"{current_notes}\n{item_desc}".strip() if current_notes else item_desc

        updated_project = await db.project.update(
            where={"id": project_id},
            data=project_updates,
            include={"items": True},
        )

        user_id = current_user.get("id") if current_user else None
        try:
            await db.activitylog.create(
                data={
                    "projectId": project_id,
                    "userId": user_id,
                    "action": "PART_HELP_REQUESTED",
                    "details": {
                        "itemId": target_item.id if target_item else body.itemId,
                        "fileName": target_item.fileName if target_item else body.fileName,
                        "description": body.description,
                    },
                }
            )
        except Exception as log_err:
            logger.warning(f"Failed to record activity log for project {project_id}: {log_err}")

        # Note: No dedicated Lead model exists in schema.prisma; the Project record
        # with status="needs_help" and customer contact fields serves as the lead/request record.
        try:
            from app.services.notifications import process_event, publish_project_help_event

            request_key = (target_item.id if target_item else body.itemId) or "project"
            payload = {
                "projectId": project_id,
                "projectName": updated_project.name,
                "customerEmail": updated_project.customerEmail,
                "customerName": updated_project.customerName,
                "description": body.description,
                "itemId": target_item.id if target_item else body.itemId,
            }
            help_evt = await publish_project_help_event(
                project_id=project_id,
                request_id=request_key,
                payload=payload,
                actor_user_id=user_id,
            )
            if help_evt:
                await process_event(help_evt.id)
        except Exception as notif_err:
            logger.warning(f"Failed to process project help requested notification event: {notif_err}")

        return {
            "message": "Help request recorded successfully. Our team will review this part.",
            "project": updated_project,
        }
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Failed to record help request for {project_id}: {e}", exc_info=True)
        raise server_error(500, "Failed to record help request")

