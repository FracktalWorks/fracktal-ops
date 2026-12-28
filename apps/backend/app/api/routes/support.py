import logging
import json
from datetime import datetime
from typing import Optional, List, Dict, Any
from fastapi import APIRouter, HTTPException, Depends, Request, status
from pydantic import BaseModel
from app.services.project_names import display_name_of
from app.services.file_links import canonical_file_url
from app.services.money import with_paise
from app.api.core.db import db
from app.api.routes.auth import require_role, get_current_user_optional
from app.api.routes.projects import _project_token_matches, PROJECT_TOKEN_HEADER
from app.services.workflow_service import validate_support_request_transition
from app.services.email import send_email_async
from prisma.enums import ProjectStatus

logger = logging.getLogger("uvicorn")

router = APIRouter()


# ── Auth & Access Helpers ───────────────────────────────────────────────────

def _is_staff(user: Optional[Any]) -> bool:
    if not user:
        return False
    role = user.get("role") if isinstance(user, dict) else getattr(user, "role", None)
    return role in ("admin", "internal")


def _get_user_id(user: Optional[Any]) -> Optional[str]:
    if not user:
        return None
    if isinstance(user, dict):
        return user.get("id") or user.get("sub")
    return getattr(user, "id", None)


def _assert_project_access(project: Any, request: Request, user: Optional[Any]) -> None:
    """
    Allow access if:
    1. Caller is staff (admin/internal)
    2. Caller is the logged-in customer who owns the project (matching userId)
    3. Caller provides a valid X-Project-Token matching project.id (guest access, #302)
    Otherwise raise 404 to avoid confirming resource existence.
    """
    if _is_staff(user):
        return

    user_id = _get_user_id(user)
    project_user_id = getattr(project, "userId", None) or (project.get("userId") if isinstance(project, dict) else None)
    if user_id and project_user_id and user_id == project_user_id:
        return

    project_id = str(getattr(project, "id", None) or (project.get("id") if isinstance(project, dict) else ""))
    token = request.headers.get(PROJECT_TOKEN_HEADER)
    if _project_token_matches(token, project_id):
        return

    raise HTTPException(
        status_code=status.HTTP_404_NOT_FOUND,
        detail="Support request not found"
    )


# ── Response Sanitization (No Password Hashes, Redacted Staff Notes) ────────

def _get_field(obj: Any, field: str, default: Any = None) -> Any:
    if obj is None:
        return default
    if isinstance(obj, dict):
        return obj.get(field, default)
    return getattr(obj, field, default)


def _serialize_user_summary(user: Any) -> Optional[Dict[str, Any]]:
    if not user:
        return None
    return {
        "id": str(_get_field(user, "id")) if _get_field(user, "id") else None,
        "name": _get_field(user, "name"),
        "email": _get_field(user, "email"),
        "role": _get_field(user, "role"),
    }


def _serialize_activity_log(log: Any) -> Dict[str, Any]:
    user_data = _get_field(log, "user")
    details = _get_field(log, "details")
    if isinstance(details, str):
        try:
            details = json.loads(details)
        except Exception:
            pass

    return {
        "id": str(_get_field(log, "id")) if _get_field(log, "id") else None,
        "projectId": str(_get_field(log, "projectId")) if _get_field(log, "projectId") else None,
        "quoteLineId": str(_get_field(log, "quoteLineId")) if _get_field(log, "quoteLineId") else None,
        "orderId": str(_get_field(log, "orderId")) if _get_field(log, "orderId") else None,
        "userId": str(_get_field(log, "userId")) if _get_field(log, "userId") else None,
        "action": _get_field(log, "action"),
        "details": details,
        "createdAt": _get_field(log, "createdAt"),
        "user": _serialize_user_summary(user_data),
    }


def _serialize_support_request(project: Any, is_staff: bool = False) -> Dict[str, Any]:
    # Extract dictionary representation
    if hasattr(project, "model_dump"):
        d = project.model_dump()
    elif hasattr(project, "dict"):
        d = project.dict()
    elif isinstance(project, dict):
        d = dict(project)
    else:
        d = {k: v for k, v in project.__dict__.items() if not k.startswith("_")}

    d["displayName"] = display_name_of(project)

    # Sanitize User objects: eliminate passwordHash
    d["user"] = _serialize_user_summary(d.get("user"))
    d["assignedTo"] = _serialize_user_summary(d.get("assignedTo"))

    # Strip staff-only data for customer / guest
    if not is_staff:
        d["internalNotes"] = None
        # The guest resume link's one-time nonce (projects.py); never needed here.
        d.pop("resumeTokenNonce", None)
        # Quote lines as the customer sees them in GET /api/quotes/{id}: no
        # cost breakdown, staff notes or snapshots, and never a draft.
        raw_lines = project.get("quoteLineItems") if isinstance(project, dict) else getattr(project, "quoteLineItems", None)
        if raw_lines is not None:
            from app.api.routes.quotes import _serialize_line_item
            d["quoteLineItems"] = [
                _serialize_line_item(q, for_customer=True)
                for q in raw_lines
                if q is not None and (q.get("status") if isinstance(q, dict) else getattr(q, "status", None)) != "draft"
            ]

    # Filter activity logs
    raw_logs = d.get("activityLogs") or []
    filtered_logs = []
    for log in raw_logs:
        s_log = _serialize_activity_log(log)
        if not is_staff:
            details = s_log.get("details")
            if isinstance(details, dict) and details.get("internal"):
                continue
        filtered_logs.append(s_log)
    d["activityLogs"] = filtered_logs

    return d


# ── Activity Logger ─────────────────────────────────────────────────────────

async def log_activity(
    project_id: str,
    action: str,
    user_id: Optional[str],
    details: Optional[Dict[str, Any]] = None
):
    try:
        await db.activitylog.create(
            data={
                "projectId": project_id,
                "action": action,
                "userId": user_id,
                "details": json.dumps(details) if details else None
            }
        )
    except Exception as e:
        logger.warning(f"Failed to log activity for project {project_id}: {e}")


# ── Request / Response Bodies ───────────────────────────────────────────────

class SupportRequestTransition(BaseModel):
    status: str
    note: Optional[str] = None

class SupportRequestNote(BaseModel):
    internal: bool = False
    note: str

class RequestInformationBody(BaseModel):
    message: str

class CreateQuoteBody(BaseModel):
    items: List[Dict[str, Any]]
    note: Optional[str] = None


# ── Routes ──────────────────────────────────────────────────────────────────

@router.get("/")
async def list_support_requests(
    user=Depends(require_role(["admin", "internal"]))
):
    """List all support requests for internal staff."""
    projects = await db.project.find_many(
        where={
            "status": {
                "in": [
                    ProjectStatus.needs_help,
                    ProjectStatus.in_review,
                    ProjectStatus.waiting_for_customer,
                    ProjectStatus.quoted,
                    ProjectStatus.quote_accepted,
                    ProjectStatus.quote_rejected,
                    ProjectStatus.closed
                ]
            }
        },
        include={
            "items": True,
            "user": True,
            "assignedTo": True
        },
        order={"updatedAt": "desc"}
    )
    return [_serialize_support_request(p, is_staff=True) for p in projects]


@router.get("/{id}")
async def get_support_request(
    id: str,
    request: Request,
    user=Depends(get_current_user_optional)
):
    """Get a single support request (redacting sensitive fields for non-staff)."""
    project = await db.project.find_unique(
        where={"id": id},
        include={
            "items": True,
            "quoteLineItems": True,
            "activityLogs": {"order": {"createdAt": "desc"}, "include": {"user": True}},
            "user": True,
            "assignedTo": True
        }
    )
    if not project:
        raise HTTPException(status_code=404, detail="Support request not found")

    _assert_project_access(project, request, user)

    is_staff = _is_staff(user)
    return _serialize_support_request(project, is_staff=is_staff)


@router.post("/{id}/transition")
async def transition_support_request(
    id: str,
    body: SupportRequestTransition,
    request: Request,
    user=Depends(get_current_user_optional)
):
    """Change status of a support request adhering to state machine rules."""
    project = await db.project.find_unique(where={"id": id})
    if not project:
        raise HTTPException(status_code=404, detail="Support request not found")

    _assert_project_access(project, request, user)

    is_staff = _is_staff(user)
    is_customer = not is_staff

    try:
        target_status = ProjectStatus(body.status)
    except ValueError:
        raise HTTPException(status_code=400, detail=f"Invalid status '{body.status}'")

    try:
        validate_support_request_transition(project.status, target_status, is_customer)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))

    update_data: Dict[str, Any] = {"status": target_status}
    if body.note:
        if is_customer:
            new_notes = (project.notes + "\n" + body.note) if project.notes else body.note
            update_data["notes"] = new_notes
        else:
            new_notes = (project.internalNotes + "\n" + body.note) if project.internalNotes else body.note
            update_data["internalNotes"] = new_notes

    updated = await db.project.update(
        where={"id": id},
        data=update_data,
        include={"user": True, "assignedTo": True}
    )

    await log_activity(
        project_id=id,
        action="status_changed",
        user_id=_get_user_id(user),
        # A staff note goes to internalNotes, so its log entry is internal too:
        # customers read activity logs (GET /{id}, /{id}/activity).
        details={"from": project.status, "to": target_status, "note": body.note, "internal": is_staff}
    )

    return _serialize_support_request(updated, is_staff=is_staff)


@router.post("/{id}/notes")
async def add_note(
    id: str,
    body: SupportRequestNote,
    request: Request,
    user=Depends(get_current_user_optional)
):
    """Add a customer note or internal staff note."""
    project = await db.project.find_unique(where={"id": id})
    if not project:
        raise HTTPException(status_code=404, detail="Support request not found")

    _assert_project_access(project, request, user)

    is_staff = _is_staff(user)
    if body.internal and not is_staff:
        raise HTTPException(status_code=403, detail="Customers cannot add internal notes")

    update_data: Dict[str, Any] = {}
    if body.internal:
        new_notes = (project.internalNotes + "\n" + body.note) if project.internalNotes else body.note
        update_data["internalNotes"] = new_notes
    else:
        new_notes = (project.notes + "\n" + body.note) if project.notes else body.note
        update_data["notes"] = new_notes

    updated = await db.project.update(
        where={"id": id},
        data=update_data,
        include={"user": True, "assignedTo": True}
    )

    await log_activity(
        project_id=id,
        action="note_added",
        user_id=_get_user_id(user),
        details={"internal": body.internal, "note": body.note}
    )

    return _serialize_support_request(updated, is_staff=is_staff)


@router.patch("/{id}")
async def update_support_request(
    id: str,
    body: dict,
    user=Depends(require_role(["admin", "internal"]))
):
    """Assign or update support request details (Staff only)."""
    project = await db.project.find_unique(where={"id": id})
    if not project:
        raise HTTPException(status_code=404, detail="Support request not found")

    update_data: Dict[str, Any] = {}
    if "assignedToId" in body:
        update_data["assignedToId"] = body["assignedToId"]

    if not update_data:
        return _serialize_support_request(project, is_staff=True)

    updated = await db.project.update(
        where={"id": id},
        data=update_data,
        include={"user": True, "assignedTo": True}
    )

    await log_activity(
        project_id=id,
        action="updated",
        user_id=_get_user_id(user),
        details=update_data
    )

    return _serialize_support_request(updated, is_staff=True)


@router.post("/{id}/request-information")
async def request_information(
    id: str,
    body: RequestInformationBody,
    user=Depends(require_role(["admin", "internal"]))
):
    """Staff request for more information from customer with email notification."""
    # Items included for the project's display name in the email.
    project = await db.project.find_unique(where={"id": id}, include={"items": True})
    if not project:
        raise HTTPException(status_code=404, detail="Support request not found")

    try:
        validate_support_request_transition(project.status, ProjectStatus.waiting_for_customer, False)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))

    new_notes = (project.notes + "\n[Staff Request]: " + body.message) if project.notes else body.message

    updated = await db.project.update(
        where={"id": id},
        data={
            "status": ProjectStatus.waiting_for_customer,
            "notes": new_notes
        },
        include={"user": True, "assignedTo": True}
    )

    await log_activity(
        project_id=id,
        action="information_requested",
        user_id=_get_user_id(user),
        details={"message": body.message}
    )

    # Send email notification to customer if configured
    customer_email = project.customerEmail
    if not customer_email and project.userId:
        cust_user = await db.user.find_unique(where={"id": project.userId})
        if cust_user:
            customer_email = cust_user.email

    if customer_email:
        subject = f"We need a few details about {display_name_of(project)}"
        email_body = (
            f"Hello,\n\n"
            f"Our team needs some more information to proceed with your support request ({display_name_of(project)}).\n\n"
            f"Message from staff:\n{body.message}\n\n"
            f"Please reply to this email or update your request on the portal.\n\n"
            f"Thank you,\nFracktal Works"
        )
        try:
            await send_email_async(
                to=customer_email,
                subject=subject,
                body=email_body
            )
        except Exception as e:
            logger.error(f"Failed to send email to {customer_email}: {e}")

    return _serialize_support_request(updated, is_staff=True)


@router.post("/{id}/create-quote")
async def create_quote(
    id: str,
    body: CreateQuoteBody,
    user=Depends(require_role(["admin", "internal"]))
):
    """Handoff support request to quoted status and generate quote lines (Staff only)."""
    project = await db.project.find_unique(where={"id": id})
    if not project:
        raise HTTPException(status_code=404, detail="Support request not found")

    try:
        validate_support_request_transition(project.status, ProjectStatus.quoted, False)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))

    for item in body.items:
        await db.quotelineitem.create(
            data=with_paise({
                "projectId": id,
                "status": "draft",
                "calculatedPrice": item.get("calculatedPrice", 0.0),
                "quantity": item.get("quantity", 1),
                "folderPath": canonical_file_url(item.get("folderPath")),
                "materialId": item.get("materialId"),
                "processId": item.get("processId"),
                "color": item.get("color"),
            })
        )

    new_notes = project.notes
    if body.note:
        new_notes = (project.notes + "\n[Staff]: " + body.note) if project.notes else body.note

    updated = await db.project.update(
        where={"id": id},
        data={
            "status": ProjectStatus.quoted,
            "notes": new_notes
        },
        include={"user": True, "assignedTo": True}
    )

    await log_activity(
        project_id=id,
        action="quote_created",
        user_id=_get_user_id(user),
        details={"note": body.note, "items_count": len(body.items)}
    )

    return _serialize_support_request(updated, is_staff=True)


@router.get("/{id}/activity")
async def get_activity(
    id: str,
    request: Request,
    user=Depends(get_current_user_optional)
):
    """Get activity logs for a support request (redacting internal notes for non-staff)."""
    project = await db.project.find_unique(where={"id": id})
    if not project:
        raise HTTPException(status_code=404, detail="Support request not found")

    _assert_project_access(project, request, user)

    is_staff = _is_staff(user)

    logs = await db.activitylog.find_many(
        where={"projectId": id},
        order={"createdAt": "desc"},
        include={"user": True}
    )

    serialized = []
    for log in logs:
        s_log = _serialize_activity_log(log)
        if not is_staff:
            details = s_log.get("details")
            if isinstance(details, dict) and details.get("internal"):
                continue
        serialized.append(s_log)

    return serialized
