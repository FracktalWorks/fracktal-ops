from typing import Optional, List
from fastapi import APIRouter, Depends, HTTPException, status
import typing
import json
from prisma.models import Material
from pydantic import BaseModel, field_validator

from app.api.core.db import db      # shared connected Prisma instance
from app.api.routes.auth import require_role, get_current_user_optional
from app.api.routes.engine_shared import write_audit
from app.services import reference_cache
from prisma.enums import ProcessFamily
from prisma.types import MaterialWhereInput
from app.api.core.errors import server_error

router = APIRouter()

# Public router — no auth required (customer-facing). The live customer
# flow had no way to fetch the material catalog at all before this; every
# other route on this file is admin-gated.
public_router = APIRouter()

# Shop-floor/business internals — never belonged on the public catalog
# response. Mirrors pricing.py's PriceResponse redaction pattern (see
# _is_staff_caller there): margin is the shop's own markup, never sent to
# an anonymous/customer caller regardless of what the frontend renders,
# since a network-inspecting visitor could otherwise read it straight off
# this "public" response body. Found live 2026-08-20 — this endpoint was
# returning every one of these fields, unredacted, to anyone, no auth at
# all required to call it.
_STAFF_ONLY_FIELDS = ("marginPercent", "pricePerArea", "startupCostBase", "machineCostPerHour")


def _is_staff_caller(current_user: Optional[dict]) -> bool:
    return bool(current_user) and current_user.get("role") in ("internal", "admin")


@public_router.get("/")
async def get_materials_public(current_user: Optional[dict] = Depends(get_current_user_optional)):
    """Return active material records (or all records for staff), newest
    first (public, no auth required to call — but cost/margin internals
    are redacted for non-staff callers, same idea as pricing.py's
    PriceResponse).

    fetchMaterialsApi (frontend) points every caller, staff included, at
    this one public route (api.ts, 2026-08-27 fix for the customer-401
    bug) — there's no separate staff-only materials list in the live app
    any more, so a staff caller filtered down to isActive-only here would
    never see an inactive material to re-enable it. Staff get an
    unfiltered where clause instead; non-staff keep the isActive filter.
    """
    try:
        is_staff = _is_staff_caller(current_user)
        where_clause = typing.cast(MaterialWhereInput, {} if is_staff else {"isActive": True})
        # Alphabetical, the same for every caller. Newest-first put whatever
        # was added last at the top of the customer's list (ULTEM-1010 on
        # production, 2026-10-23); a new part's default is the cheapest one,
        # chosen on the client (lib/defaultMaterial.ts).
        materials = await db.material.find_many(
            where=where_clause,
            order={"name": "asc"},
        )
        for mat in materials:
            if hasattr(mat, 'colors') and isinstance(mat.colors, str):
                mat.colors = json.loads(mat.colors)
            if not is_staff:
                for field in _STAFF_ONLY_FIELDS:
                    if hasattr(mat, field):
                        setattr(mat, field, None)
        return {"materials": materials}
    except Exception:
        raise server_error(500, "Failed to fetch materials")


# ──────────────────────────────────────────────
# Pydantic Schemas
# ──────────────────────────────────────────────

def _clean_name(value: typing.Optional[str]) -> typing.Optional[str]:
    """Names are matched and shown everywhere: "PLA " and "PLA" were two
    different materials to the database, and the space reached customers."""
    if value is None:
        return None
    value = value.strip()
    if not value:
        raise ValueError("Material name can't be empty.")
    return value


def _clean_colors(value: typing.Optional[List[str]]) -> typing.Optional[List[str]]:
    """Trimmed, blanks dropped, each colour once (first spelling kept)."""
    if value is None:
        return None
    seen: set = set()
    cleaned = []
    for color in value:
        color = color.strip()
        if color and color.lower() not in seen:
            seen.add(color.lower())
            cleaned.append(color)
    return cleaned


class MaterialCreate(BaseModel):
    name: str
    colors: List[str]               # multiple values e.g. ["White", "Black", "Gray"]
    density: Optional[float] = None  # g/cm³ e.g. 1.24
    pricePerGram: int                # price in ₹ per gram
    description: Optional[str] = None
    isActive: bool = True
    # One family per material (a resin is SLA/DLP, a filament is FDM, etc).
    # Defaults to fdm since every existing material today is a real FDM
    # material. Validated at quote time (/pricing/calculate 400s on a
    # process/material family mismatch) — see routes/pricing.py.
    family: ProcessFamily = ProcessFamily.fdm
    # Per-material pricing overrides — omit/null to fall back to pricing_engine's global defaults
    marginPercent: Optional[float] = None
    pricePerArea: Optional[float] = None
    startupCostBase: Optional[float] = None
    machineCostPerHour: Optional[float] = None

    @field_validator("name")
    @classmethod
    def clean_name(cls, v):
        return _clean_name(v)

    @field_validator("colors")
    @classmethod
    def clean_colors(cls, v):
        return _clean_colors(v)


class MaterialUpdate(BaseModel):
    name: Optional[str] = None
    colors: Optional[List[str]] = None   # full replacement list of colors
    density: Optional[float] = None
    pricePerGram: Optional[int] = None
    description: Optional[str] = None
    isActive: Optional[bool] = None
    family: Optional[ProcessFamily] = None
    marginPercent: Optional[float] = None
    pricePerArea: Optional[float] = None
    startupCostBase: Optional[float] = None
    machineCostPerHour: Optional[float] = None

    @field_validator("name")
    @classmethod
    def clean_name(cls, v):
        return _clean_name(v)

    @field_validator("colors")
    @classmethod
    def clean_colors(cls, v):
        return _clean_colors(v)


# ──────────────────────────────────────────────
# GET  /  — List all materials
# ──────────────────────────────────────────────

@router.get("/", dependencies=[Depends(require_role(["internal", "admin"]))])
async def get_materials():
    """Return every material record, alphabetically. Internal/admin only —
    unfiltered this leaks every material's marginPercent/pricePerArea/
    startupCostBase/machineCostPerHour to anyone; only POST/PATCH/DELETE
    on this file were role-gated before this fix."""
    try:
        materials = await db.material.find_many(
            order={"name": "asc"},
        )
        for mat in materials:
            if hasattr(mat, 'colors') and isinstance(mat.colors, str):
                mat.colors = json.loads(mat.colors)
        return {"materials": materials}
    except Exception:
        raise server_error(500, "Failed to fetch materials")


# ──────────────────────────────────────────────
# POST  /  — Create a new material
# ──────────────────────────────────────────────

@router.post("/", status_code=status.HTTP_201_CREATED)
async def create_material(body: MaterialCreate, current_user: dict = Depends(require_role(["internal", "admin"]))):
    """
    Create a new material.

    Body fields:
    - **name** (str, required) — unique material name e.g. "PLA"
    - **colors** (list[str], required) — one or more color options e.g. ["White", "Black"]
    - **density** (float, optional) — density in g/cm³ e.g. 1.24
    - **pricePerGram** (int, required) — price in ₹ per gram
    - **description** (str, optional) — short description
    - **isActive** (bool, default true)
    """
    try:
        async with db.tx() as tx:
            material = await tx.material.create(
                data=typing.cast(typing.Any, {
                    "name": body.name,
                    "colors": body.colors,
                    "density": body.density,
                    "pricePerGram": body.pricePerGram,
                    "description": body.description,
                    "isActive": body.isActive,
                    "family": body.family,
                    "marginPercent": body.marginPercent,
                    "pricePerArea": body.pricePerArea,
                    "startupCostBase": body.startupCostBase,
                    "machineCostPerHour": body.machineCostPerHour,
                    })
            )
            if material and hasattr(material, 'colors') and isinstance(material.colors, str):
                setattr(material, 'colors', json.loads(material.colors))
            await write_audit(current_user.get("id"), "create", [
                {"scope": "Material", "key": material.name, "oldValue": None, "newValue": body.model_dump()}
            ], client=tx)
        reference_cache.invalidate("materials")
        return {"message": "Material created successfully", "material": material}
    except Exception as e:
        if "Unique constraint" in str(e):
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=f"A material with the name '{body.name}' already exists.",
            )
        raise server_error(500, "Failed to create material")


# ──────────────────────────────────────────────
# PATCH  /{material_id}  — Edit a material
# ──────────────────────────────────────────────

@router.patch("/{material_id}")
async def update_material(material_id: str, body: MaterialUpdate, current_user: dict = Depends(require_role(["internal", "admin"]))):
    """
    Partially update an existing material.
    Only the fields you include in the request body will be changed.

    - **colors** accepts a full replacement list e.g. ["White", "Black", "Red"]
    - All other fields are optional
    """
    # exclude_none=True previously stripped an explicit `null` (e.g.
    # {"marginPercent": null} to clear a per-material override back to
    # "use the global default") before it ever reached update_data,
    # so a legitimate clear-the-override request always 400'd with
    # "No fields provided to update." exclude_unset alone still omits
    # fields the caller didn't send at all, which is what PATCH needs.
    update_data = body.model_dump(exclude_unset=True)

    if not update_data:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="No fields provided to update.",
        )

    for req_field in ("name", "pricePerGram", "family"):
        if req_field in update_data and update_data[req_field] is None:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail=f"Field '{req_field}' cannot be explicitly set to null.",
            )
    if "name" in update_data and update_data["name"] is not None and not str(update_data["name"]).strip():
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="Field 'name' cannot be empty.",
        )

    try:
        existing = await db.material.find_unique(where={"id": material_id})
        if not existing:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"Material with id '{material_id}' not found.",
            )

        async with db.tx() as tx:
            material = await tx.material.update(
                where={"id": material_id},
                data=typing.cast(typing.Any, update_data),
            )
            if material and hasattr(material, 'colors') and getattr(material, 'colors') and isinstance(getattr(material, 'colors'), str):
                setattr(material, 'colors', json.loads(getattr(material, 'colors')))
            await write_audit(current_user.get("id"), "update", [
                {"scope": "Material", "key": f"{existing.name}.{field}", "oldValue": getattr(existing, field, None), "newValue": new_value}
                for field, new_value in update_data.items()
            ], client=tx)
        reference_cache.invalidate("materials")
        return {"message": "Material updated successfully", "material": material}
    except HTTPException:
        raise
    except Exception as e:
        if "Unique constraint" in str(e):
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="A material with this name already exists.",
            )
        raise server_error(500, "Failed to update material")


# ──────────────────────────────────────────────
# DELETE  /{material_id}  — Delete a material
# ──────────────────────────────────────────────

@router.delete("/{material_id}", status_code=status.HTTP_200_OK)
async def delete_material(material_id: str, current_user: dict = Depends(require_role(["internal", "admin"]))):
    """Delete a material by its UUID."""
    try:
        existing = await db.material.find_unique(where={"id": material_id})
        if not existing:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"Material with id '{material_id}' not found.",
            )

        quote_line_item_count = await db.quotelineitem.count(where={"materialId": material_id})
        dfm_rule_count = await db.dfmrule.count(where={"materialId": material_id})
        machine_material_count = await db.machinematerial.count(where={"materialId": material_id})

        if quote_line_item_count > 0 or dfm_rule_count > 0 or machine_material_count > 0:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=f"Material '{existing.name}' cannot be deleted because it is still in use by {quote_line_item_count} quote line item(s), {dfm_rule_count} DFM rule(s), and {machine_material_count} machine-material mapping(s). Remove or reassign those references first."
            )

        async with db.tx() as tx:
            await tx.material.delete(where={"id": material_id})
            await write_audit(current_user.get("id"), "delete", [
                {"scope": "Material", "key": existing.name, "oldValue": {"pricePerGram": existing.pricePerGram}, "newValue": None}
            ], client=tx)
        reference_cache.invalidate("materials")
        return {"message": f"Material '{existing.name}' deleted successfully."}
    except HTTPException:
        raise
    except Exception:
        raise server_error(500, "Failed to delete material")
