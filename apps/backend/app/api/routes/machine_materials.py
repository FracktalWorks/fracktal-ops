from fastapi import APIRouter, HTTPException, Depends, status
from pydantic import BaseModel
from typing import List, Optional
from app.api.core.db import db
from app.api.routes.auth import get_current_user

router = APIRouter()

class MachineMaterialCreate(BaseModel):
    machineId: str
    materialId: str
    costPerHourOverride: Optional[float] = None
    isActive: bool = True

class MachineMaterialUpdate(BaseModel):
    costPerHourOverride: Optional[float] = None
    isActive: Optional[bool] = None

# Require authenticated staff user for these admin routes
def require_admin(current_user: dict = Depends(get_current_user)):
    if current_user.get("role") not in ["admin", "internal"]:
        raise HTTPException(status.HTTP_403_FORBIDDEN, detail="Not authorized")
    return current_user


@router.get("/", dependencies=[Depends(require_admin)])
async def get_machine_materials():
    """Get all machine-material overrides."""
    mappings = await db.machinematerial.find_many(
        include={
            "machine": True,
            "material": True
        }
    )
    return mappings


@router.post("/", dependencies=[Depends(require_admin)])
async def create_machine_material(data: MachineMaterialCreate):
    """Create a new machine-material override."""
    # Check if exists
    existing = await db.machinematerial.find_first(
        where={
            "machineId": data.machineId,
            "materialId": data.materialId
        }
    )
    if existing:
        raise HTTPException(
            status.HTTP_400_BAD_REQUEST, 
            detail="An override for this machine and material already exists."
        )

    mapping = await db.machinematerial.create(
        data={
            "machineId": data.machineId,
            "materialId": data.materialId,
            "costPerHourOverride": data.costPerHourOverride,
            "isActive": data.isActive
        },
        include={
            "machine": True,
            "material": True
        }
    )
    return mapping


@router.patch("/{mapping_id}", dependencies=[Depends(require_admin)])
async def update_machine_material(mapping_id: str, data: MachineMaterialUpdate):
    """Update an existing override."""
    from prisma.types import MachineMaterialUpdateInput
    update_data: MachineMaterialUpdateInput = {}
    if data.costPerHourOverride is not None:
        update_data["costPerHourOverride"] = data.costPerHourOverride
    if data.costPerHourOverride is None and "costPerHourOverride" in data.model_fields_set:
        # Allow clearing the override
        update_data["costPerHourOverride"] = None
    if data.isActive is not None:
        update_data["isActive"] = data.isActive

    try:
        mapping = await db.machinematerial.update(
            where={"id": mapping_id},
            data=update_data,
            include={
                "machine": True,
                "material": True
            }
        )
        return mapping
    except Exception:
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail="Override not found")


@router.delete("/{mapping_id}", dependencies=[Depends(require_admin)])
async def delete_machine_material(mapping_id: str):
    """Delete an override."""
    try:
        await db.machinematerial.delete(where={"id": mapping_id})
        return {"success": True}
    except Exception:
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail="Override not found")
