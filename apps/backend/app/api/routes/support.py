import logging
from typing import Optional, List, Dict, Any
from fastapi import APIRouter, HTTPException, Depends
from pydantic import BaseModel
from app.api.core.db import db
from app.api.routes.auth import require_role, get_current_user_optional
from app.services.workflow_service import validate_support_request_transition
from app.services.email import send_email_async
from prisma.enums import ProjectStatus, UserRole
import json

logger = logging.getLogger("uvicorn")

router = APIRouter()

class SupportRequestTransition(BaseModel):
    status: str
    note: Optional[str] = None

class SupportRequestNote(BaseModel):
    internal: bool = False
    note: str

class RequestInformationBody(BaseModel):
    message: str

# Helper to log activity
async def log_activity(project_id: str, action: str, user_id: Optional[str], details: Dict[str, Any] = None):
    await db.activitylog.create(
        data={
            "projectId": project_id,
            "action": action,
            "userId": user_id,
            "details": json.dumps(details) if details else None
        }
    )

@router.get("/")
async def list_support_requests(
    user=Depends(require_role(["admin", "internal"]))
):
    """List all support requests (projects with needs_help, in_review, etc.)"""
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
    return projects

@router.get("/{id}")
async def get_support_request(
    id: str,
    user=Depends(get_current_user_optional)
):
    """Get a single support request"""
    project = await db.project.find_unique(
        where={"id": id},
        include={
            "items": True,
            "quoteLineItems": True,
            "activityLogs": {"order": {"createdAt": "desc"}},
            "user": True,
            "assignedTo": True
        }
    )
    if not project:
        raise HTTPException(status_code=404, detail="Support request not found")
    
    # Check permissions
    if not user or user.role not in [UserRole.admin, UserRole.internal]:
        if not user or project.userId != user.id:
            # Maybe it's a guest project? Need resumeTokenNonce check if we support it.
            # For now, restrict to owner or internal.
            # We would typically check token here, but following user-based auth for now.
            raise HTTPException(status_code=403, detail="Not authorized")

    return project

@router.post("/{id}/transition")
async def transition_support_request(
    id: str,
    body: SupportRequestTransition,
    user=Depends(get_current_user_optional)
):
    """Change status of a support request"""
    project = await db.project.find_unique(where={"id": id})
    if not project:
        raise HTTPException(status_code=404, detail="Support request not found")

    is_customer = True
    if user and user.role in [UserRole.admin, UserRole.internal]:
        is_customer = False
    
    if is_customer and (not user or project.userId != user.id):
        raise HTTPException(status_code=403, detail="Not authorized")

    target_status = ProjectStatus(body.status)
    try:
        validate_support_request_transition(project.status, target_status, is_customer)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))

    update_data = {"status": target_status}
    if body.note:
        if is_customer:
            # Append to customer notes
            new_notes = (project.notes + "\n" + body.note) if project.notes else body.note
            update_data["notes"] = new_notes
        else:
            # Append to internal notes
            new_notes = (project.internalNotes + "\n" + body.note) if project.internalNotes else body.note
            update_data["internalNotes"] = new_notes

    updated = await db.project.update(
        where={"id": id},
        data=update_data
    )

    await log_activity(
        project_id=id,
        action="status_changed",
        user_id=user.id if user else None,
        details={"from": project.status, "to": target_status, "note": body.note}
    )

    return updated

@router.post("/{id}/notes")
async def add_note(
    id: str,
    body: SupportRequestNote,
    user=Depends(require_role(["admin", "internal", "customer", "user"]))
):
    project = await db.project.find_unique(where={"id": id})
    if not project:
        raise HTTPException(status_code=404, detail="Support request not found")

    is_internal_user = user.role in [UserRole.admin, UserRole.internal]
    if not is_internal_user and project.userId != user.id:
        raise HTTPException(status_code=403, detail="Not authorized")

    if body.internal and not is_internal_user:
        raise HTTPException(status_code=403, detail="Customers cannot add internal notes")

    update_data = {}
    if body.internal:
        new_notes = (project.internalNotes + "\n" + body.note) if project.internalNotes else body.note
        update_data["internalNotes"] = new_notes
    else:
        new_notes = (project.notes + "\n" + body.note) if project.notes else body.note
        update_data["notes"] = new_notes

    updated = await db.project.update(
        where={"id": id},
        data=update_data
    )

    await log_activity(
        project_id=id,
        action="note_added",
        user_id=user.id,
        details={"internal": body.internal, "note": body.note}
    )

    return updated

@router.patch("/{id}")
async def update_support_request(
    id: str,
    body: dict,
    user=Depends(require_role(["admin", "internal"]))
):
    """Assign or update support request details"""
    project = await db.project.find_unique(where={"id": id})
    if not project:
        raise HTTPException(status_code=404, detail="Support request not found")

    update_data = {}
    if "assignedToId" in body:
        update_data["assignedToId"] = body["assignedToId"]

    if not update_data:
        return project

    updated = await db.project.update(
        where={"id": id},
        data=update_data
    )

    await log_activity(
        project_id=id,
        action="updated",
        user_id=user.id,
        details=update_data
    )

    return updated

@router.post("/{id}/request-information")
async def request_information(
    id: str,
    body: RequestInformationBody,
    user=Depends(require_role(["admin", "internal"]))
):
    project = await db.project.find_unique(where={"id": id})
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
        }
    )

    await log_activity(
        project_id=id,
        action="information_requested",
        user_id=user.id,
        details={"message": body.message}
    )
    
    # Send email notification to customer
    if project.customerEmail:
        subject = f"Information Requested: Support Request #{project.id[:8]}"
        email_body = (
            f"Hello,\n\n"
            f"Our team needs some more information to proceed with your support request ({project.name}).\n\n"
            f"Message from staff:\n{body.message}\n\n"
            f"Please reply to this email or update your request on the portal.\n\n"
            f"Thank you,\nFracktal Support"
        )
        try:
            await send_email_async(
                to=project.customerEmail,
                subject=subject,
                body=email_body
            )
        except Exception as e:
            logger.error(f"Failed to send email to {project.customerEmail}: {e}")
    
    return updated

class CreateQuoteBody(BaseModel):
    # This expects quote line items data
    items: List[Dict[str, Any]]
    note: Optional[str] = None

@router.post("/{id}/create-quote")
async def create_quote(
    id: str,
    body: CreateQuoteBody,
    user=Depends(require_role(["admin", "internal"]))
):
    project = await db.project.find_unique(where={"id": id})
    if not project:
        raise HTTPException(status_code=404, detail="Support request not found")

    try:
        validate_support_request_transition(project.status, ProjectStatus.quoted, False)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))

    # Here we would typically create the quote line items.
    # For now, we assume the items are just passed and we create them.
    for item in body.items:
        await db.quotelineitem.create(
            data={
                "projectId": id,
                "status": "draft",
                # Extract pricing and fields from item payload
                "calculatedPrice": item.get("calculatedPrice", 0.0),
                "quantity": item.get("quantity", 1),
                "folderPath": item.get("folderPath"),
                "materialId": item.get("materialId"),
                "processId": item.get("processId"),
                "color": item.get("color"),
            }
        )

    new_notes = project.notes
    if body.note:
        new_notes = (project.notes + "\n[Staff]: " + body.note) if project.notes else body.note

    updated = await db.project.update(
        where={"id": id},
        data={
            "status": ProjectStatus.quoted,
            "notes": new_notes
        }
    )

    await log_activity(
        project_id=id,
        action="quote_created",
        user_id=user.id,
        details={"note": body.note, "items_count": len(body.items)}
    )

    return updated

@router.get("/{id}/activity")
async def get_activity(
    id: str,
    user=Depends(get_current_user_optional)
):
    project = await db.project.find_unique(where={"id": id})
    if not project:
        raise HTTPException(status_code=404, detail="Support request not found")

    is_internal_user = user and user.role in [UserRole.admin, UserRole.internal]
    if not is_internal_user and (not user or project.userId != user.id):
        raise HTTPException(status_code=403, detail="Not authorized")

    logs = await db.activitylog.find_many(
        where={"projectId": id},
        order={"createdAt": "desc"},
        include={"user": True}
    )
    
    # Filter out internal notes or sensitive activity if customer
    if not is_internal_user:
        filtered_logs = []
        for log in logs:
            try:
                details = json.loads(log.details) if log.details else {}
                if log.action == "note_added" and details.get("internal"):
                    continue
                filtered_logs.append(log)
            except:
                filtered_logs.append(log)
        return filtered_logs

    return logs
