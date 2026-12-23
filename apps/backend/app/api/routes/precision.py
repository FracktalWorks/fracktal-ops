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
# GET  /  — Public list of active precision levels
# ──────────────────────────────────────────────

@public_router.get("/")
async def get_precision_options_public():
    """Return all active precision levels ordered by layerHeightMm ascending (public, no auth)."""
    try:
        precision_levels = sorted(await reference_cache.get_active_precision_options(), key=lambda o: o.layerHeightMm)
        return {"precisionLevels": precision_levels}
    except Exception:
        raise server_error(500, "Failed to fetch precision levels")


# ──────────────────────────────────────────────
# Pydantic Schemas
# ──────────────────────────────────────────────

class PrecisionCreate(BaseModel):
    name: str                          # human-readable label  e.g. "Draft", "Standard", "Fine"
    sizeInMm: float                    # layer height in mm    e.g. 0.3, 0.2, 0.1
    description: Optional[str] = None # short description     e.g. "Fast printing, visible layers"
    multiplier: float = 1.0           # price multiplier      e.g. 1.0, 1.5, 2.0
    isActive: bool = True


class PrecisionUpdate(BaseModel):
    name: Optional[str] = None
    sizeInMm: Optional[float] = None
    description: Optional[str] = None
    multiplier: Optional[float] = None
    isActive: Optional[bool] = None


# ──────────────────────────────────────────────
# GET  /  — List all precision levels
# ──────────────────────────────────────────────

@router.get("/", dependencies=[Depends(require_role(["internal", "admin"]))])
async def get_precision_levels():
    """Return every precision level, ordered by layer height ascending
    (coarsest → finest). Internal/admin only, for consistency with the rest
    of this admin CRUD router — only POST/PATCH/DELETE were role-gated
    before this fix. The separate public_router above (no cost/margin
    fields to leak) is unaffected."""
    try:
        precision_levels = await db.precisionoption.find_many(
            order={"layerHeightMm": "asc"},
        )
        return {"precisionLevels": precision_levels}
    except Exception:
        raise server_error(500, "Failed to fetch precision levels")


# ──────────────────────────────────────────────
# POST  /  — Create a new precision level
# ──────────────────────────────────────────────

@router.post("/", status_code=status.HTTP_201_CREATED)
async def create_precision_level(body: PrecisionCreate, current_user: dict = Depends(require_role(["internal", "admin"]))):
    """
    Create a new precision level.

    Body fields:
    - **name** (str, required) — unique display name e.g. \"Draft\", \"Standard\", \"Fine\"
    - **sizeInMm** (float, required) — layer height in mm e.g. 0.3, 0.2, 0.1
    - **description** (str, optional) — short description shown to customers
    - **multiplier** (float, default 1.0) — price multiplier applied to base cost
    - **isActive** (bool, default true)
    """
    try:
        async with db.tx() as tx:
            precision_level = await tx.precisionoption.create(
                data={
                    "label": body.name,
                    "description": body.description,
                    "layerHeightMm": body.sizeInMm,
                    "multiplier": body.multiplier,
                    "isActive": body.isActive,
                }
            )
            await write_audit(current_user.get("id"), "create", [
                {"scope": "Precision", "key": precision_level.label, "oldValue": None, "newValue": body.model_dump()}
            ], client=tx)
        reference_cache.invalidate("precision_options")
        return {
            "message": "Precision level created successfully",
            "precisionLevel": precision_level,
        }
    except Exception as e:
        if "Unique constraint" in str(e):
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=f"A precision level with the name '{body.name}' already exists.",
            )
        raise server_error(500, "Failed to create precision level")


# ──────────────────────────────────────────────
# PATCH  /{precision_id}  — Partially update a precision level
# ──────────────────────────────────────────────

@router.patch("/{precision_id}")
async def update_precision_level(precision_id: str, body: PrecisionUpdate, current_user: dict = Depends(require_role(["internal", "admin"]))):
    """
    Partially update an existing precision level.
    Only the fields you include in the request body will be changed —
    any field you omit is left untouched in the database.

    - **name** — new display name (must remain unique)
    - **sizeInMm** — new layer height in mm
    - **description** — updated description
    - **multiplier** — new price multiplier
    - **isActive** — toggle active state
    """
    raw = body.model_dump(exclude_unset=True)

    if not raw:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="No fields provided to update.",
        )

    for req_field in ("name", "sizeInMm", "multiplier", "isActive"):
        if req_field in raw and raw[req_field] is None:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail=f"Field '{req_field}' cannot be explicitly set to null.",
            )
    if "name" in raw and raw["name"] is not None and not str(raw["name"]).strip():
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="Field 'name' cannot be empty.",
        )

    # Map frontend field names → Prisma model field names
    update_data: dict = {}
    if "name" in raw:
        update_data["label"] = raw["name"]
    if "description" in raw:
        update_data["description"] = raw["description"]
    if "sizeInMm" in raw:
        update_data["layerHeightMm"] = raw["sizeInMm"]
    if "multiplier" in raw:
        update_data["multiplier"] = raw["multiplier"]
    if "isActive" in raw:
        update_data["isActive"] = raw["isActive"]

    try:
        existing = await db.precisionoption.find_unique(where={"id": precision_id})
        if not existing:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"Precision level with id '{precision_id}' not found.",
            )

        import typing
        async with db.tx() as tx:
            precision_level = await tx.precisionoption.update(
                where={"id": precision_id},
                data=typing.cast(typing.Any, update_data),
            )
            await write_audit(current_user.get("id"), "update", [
                {"scope": "Precision", "key": f"{existing.label}.{field}", "oldValue": getattr(existing, field, None), "newValue": new_value}
                for field, new_value in update_data.items()
            ], client=tx)
        reference_cache.invalidate("precision_options")
        return {
            "message": "Precision level updated successfully",
            "precisionLevel": precision_level,
        }
    except HTTPException:
        raise
    except Exception as e:
        if "Unique constraint" in str(e):
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="A precision level with this name already exists.",
            )
        raise server_error(500, "Failed to update precision level")


# ──────────────────────────────────────────────
# DELETE  /{precision_id}  — Delete a precision level
# ──────────────────────────────────────────────

@router.delete("/{precision_id}", status_code=status.HTTP_200_OK)
async def delete_precision_level(precision_id: str, current_user: dict = Depends(require_role(["internal", "admin"]))):
    """Delete a precision level by its UUID."""
    try:
        existing = await db.precisionoption.find_unique(where={"id": precision_id})
        if not existing:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"Precision level with id '{precision_id}' not found.",
            )

        async with db.tx() as tx:
            await tx.precisionoption.delete(where={"id": precision_id})
            await write_audit(current_user.get("id"), "delete", [
                {"scope": "Precision", "key": existing.label, "oldValue": {"multiplier": existing.multiplier, "layerHeightMm": existing.layerHeightMm}, "newValue": None}
            ], client=tx)
        reference_cache.invalidate("precision_options")
        return {"message": f"Precision level '{existing.label}' deleted successfully."}
    except HTTPException:
        raise
    except Exception:
        raise server_error(500, "Failed to delete precision level")
