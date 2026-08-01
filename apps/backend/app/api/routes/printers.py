from typing import Optional
from fastapi import APIRouter, HTTPException, status, Depends
from pydantic import BaseModel
from app.api.core.db import db      # shared connected Prisma instance
from app.api.routes.auth import require_role
from prisma.enums import ProcessFamily

router = APIRouter()


# ──────────────────────────────────────────────
# Pydantic Schemas
# ──────────────────────────────────────────────

class PrinterCreate(BaseModel):
    name: str
    model: str
    buildVolumeX: float
    buildVolumeY: float
    buildVolumeZ: float
    nozzleSizeMm: float
    costPerHour: float
    # One family per printer — a physical machine is always one process
    # type. Defaults to fdm since that's the only process with real
    # machines in the fleet today.
    family: ProcessFamily = ProcessFamily.fdm
    isAvailable: bool = True


class PrinterUpdate(BaseModel):
    name: Optional[str] = None
    model: Optional[str] = None
    buildVolumeX: Optional[float] = None
    buildVolumeY: Optional[float] = None
    buildVolumeZ: Optional[float] = None
    nozzleSizeMm: Optional[float] = None
    costPerHour: Optional[float] = None
    family: Optional[ProcessFamily] = None
    isAvailable: Optional[bool] = None


# ──────────────────────────────────────────────
# GET  /  — List all printers
# ──────────────────────────────────────────────

@router.get("/")
async def get_printers():
    """Return every printer, newest first."""
    try:
        printers = await db.printer.find_many(
            order={"createdAt": "desc"},
        )
        return {"printers": printers}
    except Exception as e:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Failed to fetch printers: {str(e)}",
        )


# ──────────────────────────────────────────────
# POST  /  — Create a new printer
# ──────────────────────────────────────────────

@router.post("/", status_code=status.HTTP_201_CREATED, dependencies=[Depends(require_role(["admin"]))])
async def create_printer(body: PrinterCreate):
    """Create a new printer record."""
    try:
        printer = await db.printer.create(
            data={
                "name": body.name,
                "model": body.model,
                "buildVolumeX": body.buildVolumeX,
                "buildVolumeY": body.buildVolumeY,
                "buildVolumeZ": body.buildVolumeZ,
                "nozzleSizeMm": body.nozzleSizeMm,
                "costPerHour": body.costPerHour,
                "family": body.family,
                "isAvailable": body.isAvailable,
            }
        )
        return {"message": "Printer created successfully", "printer": printer}
    except Exception as e:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Failed to create printer: {str(e)}",
        )


# ──────────────────────────────────────────────
# PATCH  /{printer_id}  — Update a printer
# ──────────────────────────────────────────────

@router.patch("/{printer_id}", dependencies=[Depends(require_role(["admin"]))])
async def update_printer(printer_id: str, body: PrinterUpdate):
    """Partially update an existing printer."""
    update_data = body.model_dump(exclude_unset=True, exclude_none=True)

    if not update_data:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="No fields provided to update.",
        )

    try:
        existing = await db.printer.find_unique(where={"id": printer_id})
        if not existing:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"Printer with id '{printer_id}' not found.",
            )

        import typing
        printer = await db.printer.update(
            where={"id": printer_id},
            data=typing.cast(typing.Any, update_data),
        )
        return {"message": "Printer updated successfully", "printer": printer}
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Failed to update printer: {str(e)}",
        )


# ──────────────────────────────────────────────
# DELETE  /{printer_id}  — Delete a printer
# ──────────────────────────────────────────────

@router.delete("/{printer_id}", status_code=status.HTTP_200_OK, dependencies=[Depends(require_role(["admin"]))])
async def delete_printer(printer_id: str):
    """Delete a printer by its UUID."""
    try:
        existing = await db.printer.find_unique(where={"id": printer_id})
        if not existing:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"Printer with id '{printer_id}' not found.",
            )

        await db.printer.delete(where={"id": printer_id})
        return {"message": f"Printer '{existing.name}' deleted successfully."}
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Failed to delete printer: {str(e)}",
        )
