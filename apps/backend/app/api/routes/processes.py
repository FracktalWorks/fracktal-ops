from typing import Optional
from fastapi import APIRouter, HTTPException, status, Depends
from pydantic import BaseModel
from app.api.core.db import db      # shared connected Prisma instance
from app.api.routes.auth import require_role
from app.api.routes.engine_shared import write_audit
from app.services import reference_cache
from prisma.enums import ProcessFamily
from app.api.core.errors import server_error

router = APIRouter()


# ──────────────────────────────────────────────
# Pydantic Schemas
# ──────────────────────────────────────────────

class ProcessCreate(BaseModel):
    name: str
    description: Optional[str] = None
    # Required, no default — this is what actually selects the cost model
    # (process_models.py) at quote time. No more inferring it from name/
    # description text, which used to silently default unrecognized
    # processes to FDM pricing.
    family: ProcessFamily
    multiplier: float = 1.0
    isActive: bool = True


class ProcessUpdate(BaseModel):
    name: Optional[str] = None
    description: Optional[str] = None
    family: Optional[ProcessFamily] = None
    multiplier: Optional[float] = None
    isActive: Optional[bool] = None


# ──────────────────────────────────────────────
# GET  /  — List all processes
# ──────────────────────────────────────────────

@router.get("/", dependencies=[Depends(require_role(["internal", "admin"]))])
async def get_processes():
    """Return every process, newest first. Internal/admin only, for
    consistency with the rest of this admin CRUD router — only
    POST/PATCH/DELETE were role-gated before this fix (see the same finding
    applied across materials.py/machines.py/infill.py/precision.py)."""
    try:
        processes = await db.process.find_many(
            order={"createdAt": "desc"},
        )
        return {"processes": processes}
    except Exception:
        raise server_error(500, "Failed to fetch processes")


async def _refuse_second_active(family, *, excluding_id: Optional[str] = None) -> None:
    """One active process per family. A quote that names no process uses the
    family's active process (quote_calculation._resolve_process), and staff
    and customers must price with the same one; a second active FDM row
    ("FDM v0.1", 2026-12-23) split them. Deactivate or edit the existing one."""
    where: dict = {"family": family, "isActive": True}
    if excluding_id:
        where["NOT"] = {"id": excluding_id}
    other = await db.process.find_first(where=where)
    if other:
        name = getattr(family, "value", family)
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"'{other.name}' is already the active {name} process. Edit it, or deactivate it first.",
        )


# ──────────────────────────────────────────────
# POST  /  — Create a new process
# ──────────────────────────────────────────────

@router.post("/", status_code=status.HTTP_201_CREATED)
async def create_process(body: ProcessCreate, current_user: dict = Depends(require_role(["internal", "admin"]))):
    """Create a new process record."""
    if body.isActive:
        await _refuse_second_active(body.family)
    try:
        async with db.tx() as tx:
            process = await tx.process.create(
                data={
                    "name": body.name,
                    "description": body.description,
                    "family": body.family,
                    "multiplier": body.multiplier,
                    "isActive": body.isActive,
                }
            )
            await write_audit(current_user.get("id"), "create", [
                {"scope": "Process", "key": process.name, "oldValue": None, "newValue": body.model_dump()}
            ], client=tx)
        reference_cache.invalidate("processes")
        return {"message": "Process created successfully", "process": process}
    except Exception as e:
        if "Unique constraint" in str(e):
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=f"A process with the name '{body.name}' already exists.",
            )
        raise server_error(500, "Failed to create process")


# ──────────────────────────────────────────────
# PATCH  /{process_id}  — Update a process
# ──────────────────────────────────────────────

@router.patch("/{process_id}")
async def update_process(process_id: str, body: ProcessUpdate, current_user: dict = Depends(require_role(["internal", "admin"]))):
    """Partially update an existing process."""
    raw_data = body.model_dump(exclude_unset=True)

    if not raw_data:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="No fields provided to update.",
        )

    for req_field in ("name", "family", "multiplier", "isActive"):
        if req_field in raw_data and raw_data[req_field] is None:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail=f"Field '{req_field}' cannot be explicitly set to null.",
            )
    if "name" in raw_data and raw_data["name"] is not None and not str(raw_data["name"]).strip():
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="Field 'name' cannot be empty.",
        )

    update_data = raw_data

    try:
        existing = await db.process.find_unique(where={"id": process_id})
        if not existing:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"Process with id '{process_id}' not found.",
            )

        # Turning a process on, or moving an active one to another family,
        # must not make a second active process in that family.
        becomes_active = raw_data.get("isActive") is True and not existing.isActive
        changes_family = "family" in raw_data and raw_data["family"] != existing.family
        if (becomes_active or changes_family) and raw_data.get("isActive", existing.isActive):
            await _refuse_second_active(raw_data.get("family", existing.family), excluding_id=process_id)

        import typing
        async with db.tx() as tx:
            process = await tx.process.update(
                where={"id": process_id},
                data=typing.cast(typing.Any, update_data),
            )
            await write_audit(current_user.get("id"), "update", [
                {"scope": "Process", "key": f"{existing.name}.{field}", "oldValue": getattr(existing, field, None), "newValue": new_value}
                for field, new_value in update_data.items()
            ], client=tx)
        reference_cache.invalidate("processes")
        return {"message": "Process updated successfully", "process": process}
    except HTTPException:
        raise
    except Exception as e:
        if "Unique constraint" in str(e):
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=f"A process with this name already exists.",
            )
        raise server_error(500, "Failed to update process")


# ──────────────────────────────────────────────
# DELETE  /{process_id}  — Delete a process
# ──────────────────────────────────────────────

@router.delete("/{process_id}", status_code=status.HTTP_200_OK)
async def delete_process(process_id: str, current_user: dict = Depends(require_role(["internal", "admin"]))):
    """Delete a process by its UUID."""
    try:
        existing = await db.process.find_unique(where={"id": process_id})
        if not existing:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"Process with id '{process_id}' not found.",
            )

        async with db.tx() as tx:
            await tx.process.delete(where={"id": process_id})
            await write_audit(current_user.get("id"), "delete", [
                {"scope": "Process", "key": existing.name, "oldValue": {"multiplier": existing.multiplier}, "newValue": None}
            ], client=tx)
        reference_cache.invalidate("processes")
        return {"message": f"Process '{existing.name}' deleted successfully."}
    except HTTPException:
        raise
    except Exception:
        raise server_error(500, "Failed to delete process")
