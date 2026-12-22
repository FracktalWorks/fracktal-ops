from typing import Optional
from fastapi import APIRouter, HTTPException, status, Depends
from pydantic import BaseModel
from app.api.core.db import db      # shared connected Prisma instance
from app.api.routes.auth import require_role
from app.api.routes.engine_shared import write_audit
from app.services import reference_cache
from app.api.core.errors import server_error

router = APIRouter()

# Public router — no auth required (customer-facing)
public_router = APIRouter()


# ──────────────────────────────────────────────
# GET  /  — Public list of active infill options
# ──────────────────────────────────────────────

@public_router.get("/")
async def get_infill_options_public():
    """Return all active infill options ordered by percent ascending (public, no auth)."""
    try:
        infill_options = sorted(await reference_cache.get_active_infill_options(), key=lambda o: o.percent)
        return {"infillOptions": infill_options}
    except Exception:
        raise server_error(500, "Failed to fetch infill options")


# ──────────────────────────────────────────────
# Pydantic Schemas
# ──────────────────────────────────────────────

class InfillCreate(BaseModel):
    label: str                        # human-readable name e.g. "Light (10%)"
    description: Optional[str] = None # short description e.g. "Good for non-structural parts"
    percent: int                      # infill percentage e.g. 10, 20, 50, 100
    isActive: bool = True


class InfillUpdate(BaseModel):
    label: Optional[str] = None
    description: Optional[str] = None
    percent: Optional[int] = None
    isActive: Optional[bool] = None


# ──────────────────────────────────────────────
# GET  /  — List all infill options
# ──────────────────────────────────────────────

@router.get("/", dependencies=[Depends(require_role(["internal", "admin"]))])
async def get_infill_options():
    """Return every infill option, ordered by percent ascending.
    Internal/admin only, for consistency with the rest of this admin CRUD
    router — only POST/PATCH/DELETE were role-gated before this fix. The
    separate public_router above (no cost/margin fields to leak) is
    unaffected."""
    try:
        infill_options = await db.infilloption.find_many(
            order={"percent": "asc"},
        )
        return {"infillOptions": infill_options}
    except Exception:
        raise server_error(500, "Failed to fetch infill options")


# ──────────────────────────────────────────────
# POST  /  — Create a new infill option
# ──────────────────────────────────────────────

@router.post("/", status_code=status.HTTP_201_CREATED)
async def create_infill_option(body: InfillCreate, current_user: dict = Depends(require_role(["internal", "admin"]))):
    """
    Create a new infill option.

    Body fields:
    - **label** (str, required) — unique display name e.g. \"Light (10%)\"
    - **description** (str, optional) — short description
    - **percent** (int, required) — infill percentage e.g. 10, 20, 50, 100
    - **isActive** (bool, default true)
    """
    try:
        async with db.tx() as tx:
            infill_option = await tx.infilloption.create(
                data={
                    "label": body.label,
                    "description": body.description,
                    "percent": body.percent,
                    "isActive": body.isActive,
                }
            )
            await write_audit(current_user.get("id"), "create", [
                {"scope": "Infill", "key": infill_option.label, "oldValue": None, "newValue": body.model_dump()}
            ], client=tx)
        reference_cache.invalidate("infill_options")
        return {"message": "Infill option created successfully", "infillOption": infill_option}
    except Exception as e:
        if "Unique constraint" in str(e):
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=f"An infill option with the label '{body.label}' already exists.",
            )
        raise server_error(500, "Failed to create infill option")


# ──────────────────────────────────────────────
# PATCH  /{infill_id}  — Partially update an infill option
# ──────────────────────────────────────────────

@router.patch("/{infill_id}")
async def update_infill_option(infill_id: str, body: InfillUpdate, current_user: dict = Depends(require_role(["internal", "admin"]))):
    """
    Partially update an existing infill option.
    Only the fields you include in the request body will be changed —
    any field you omit is left untouched in the database.

    - **label** — new display name (must remain unique)
    - **percent** — new percentage value
    - **isActive** — toggle active state
    """
    raw_data = body.model_dump(exclude_unset=True)

    if not raw_data:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="No fields provided to update.",
        )

    for req_field in ("label", "percent", "isActive"):
        if req_field in raw_data and raw_data[req_field] is None:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail=f"Field '{req_field}' cannot be explicitly set to null.",
            )
    if "label" in raw_data and raw_data["label"] is not None and not str(raw_data["label"]).strip():
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="Field 'label' cannot be empty.",
        )

    update_data = raw_data

    try:
        existing = await db.infilloption.find_unique(where={"id": infill_id})
        if not existing:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"Infill option with id '{infill_id}' not found.",
            )

        import typing
        async with db.tx() as tx:
            infill_option = await tx.infilloption.update(
                where={"id": infill_id},
                data=typing.cast(typing.Any, update_data),
            )
            await write_audit(current_user.get("id"), "update", [
                {"scope": "Infill", "key": f"{existing.label}.{field}", "oldValue": getattr(existing, field, None), "newValue": new_value}
                for field, new_value in update_data.items()
            ], client=tx)
        reference_cache.invalidate("infill_options")
        return {"message": "Infill option updated successfully", "infillOption": infill_option}
    except HTTPException:
        raise
    except Exception as e:
        if "Unique constraint" in str(e):
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="An infill option with this label already exists.",
            )
        raise server_error(500, "Failed to update infill option")


# ──────────────────────────────────────────────
# DELETE  /{infill_id}  — Delete an infill option
# ──────────────────────────────────────────────

@router.delete("/{infill_id}", status_code=status.HTTP_200_OK)
async def delete_infill_option(infill_id: str, current_user: dict = Depends(require_role(["internal", "admin"]))):
    """Delete an infill option by its UUID."""
    try:
        existing = await db.infilloption.find_unique(where={"id": infill_id})
        if not existing:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"Infill option with id '{infill_id}' not found.",
            )

        async with db.tx() as tx:
            await tx.infilloption.delete(where={"id": infill_id})
            await write_audit(current_user.get("id"), "delete", [
                {"scope": "Infill", "key": existing.label, "oldValue": {"percent": existing.percent}, "newValue": None}
            ], client=tx)
        reference_cache.invalidate("infill_options")
        return {"message": f"Infill option '{existing.label}' deleted successfully."}
    except HTTPException:
        raise
    except Exception:
        raise server_error(500, "Failed to delete infill option")
