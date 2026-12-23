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

class MachineCreate(BaseModel):
    name: str
    model: str
    buildVolumeX: float
    buildVolumeY: float
    buildVolumeZ: float
    nozzleSizeMm: float
    costPerHour: float
    # One family per machine — a physical machine is always one process
    # type. Defaults to fdm since that's the only process with real
    # machines in the fleet today.
    family: ProcessFamily = ProcessFamily.fdm
    # FK to the Process row this machine belongs to (H2 reconciliation,
    # 2026-08-03) — validated against `family` below so a machine can never
    # be linked to a process of a different technology.
    processId: str
    isAvailable: bool = True
    # Links this row to a real apps/slicer-service printer definition id
    # ("julia_250" / "volterra_300_alf" / "twin_dragon_600"). Was on the
    # schema since H2 but had no create/update path anywhere — pricing.py's
    # resolved_machine already reads it correctly (both the explicit-
    # machineId and auto-select paths), it just had nothing to read: no
    # admin field ever wrote it, so every machine silently fell back to
    # julia_250's real printer definition regardless of which one was
    # actually selected. See docs/TEAM-TASKS.md's 2026-08-14 entry.
    slicerPrinterId: Optional[str] = None
    qualityDirName: Optional[str] = None
    heatedChamber: bool = False
    maxNozzleTempC: Optional[float] = None


class MachineUpdate(BaseModel):
    name: Optional[str] = None
    model: Optional[str] = None
    buildVolumeX: Optional[float] = None
    buildVolumeY: Optional[float] = None
    buildVolumeZ: Optional[float] = None
    nozzleSizeMm: Optional[float] = None
    costPerHour: Optional[float] = None
    family: Optional[ProcessFamily] = None
    processId: Optional[str] = None
    isAvailable: Optional[bool] = None
    slicerPrinterId: Optional[str] = None
    qualityDirName: Optional[str] = None
    heatedChamber: Optional[bool] = None
    maxNozzleTempC: Optional[float] = None


async def _validate_process(process_id: str, family: ProcessFamily) -> None:
    """Confirms processId refers to a real Process row whose own family
    matches the machine's family — the concrete integrity check that closes
    the "a machine isn't really tied to a process row" gap (H2)."""
    process = await db.process.find_unique(where={"id": process_id})
    if process is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Process with id '{process_id}' not found.",
        )
    if process.family != family:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Process '{process.name}' is a {process.family} process, not compatible with a {family} machine.",
        )


# ──────────────────────────────────────────────
# GET  /  — List all machines
# ──────────────────────────────────────────────

@router.get("/", dependencies=[Depends(require_role(["internal", "admin"]))])
async def get_machines():
    """Return every machine, newest first. Internal/admin only — unfiltered
    this leaks every machine's costPerHour to anyone; only POST/PATCH/DELETE
    on this file were role-gated before this fix."""
    try:
        machines = await db.machine.find_many(
            order={"createdAt": "desc"},
            include={"process": True},
        )
        return {"machines": machines}
    except Exception:
        raise server_error(500, "Failed to fetch machines")


# ──────────────────────────────────────────────
# POST  /  — Create a new machine
# ──────────────────────────────────────────────

@router.post("/", status_code=status.HTTP_201_CREATED)
async def create_machine(body: MachineCreate, current_user: dict = Depends(require_role(["internal", "admin"]))):
    """Create a new machine record."""
    await _validate_process(body.processId, body.family)
    try:
        async with db.tx() as tx:
            machine = await tx.machine.create(
                data={
                    "name": body.name,
                    "model": body.model,
                    "buildVolumeX": body.buildVolumeX,
                    "buildVolumeY": body.buildVolumeY,
                    "buildVolumeZ": body.buildVolumeZ,
                    "nozzleSizeMm": body.nozzleSizeMm,
                    "costPerHour": body.costPerHour,
                    "family": body.family,
                    "processId": body.processId,
                    "isAvailable": body.isAvailable,
                    "slicerPrinterId": body.slicerPrinterId,
                    "qualityDirName": body.qualityDirName,
                    "heatedChamber": body.heatedChamber,
                    "maxNozzleTempC": body.maxNozzleTempC,
                }
            )
            await write_audit(current_user.get("id"), "create", [
                {"scope": "Machine", "key": machine.name, "oldValue": None, "newValue": body.model_dump()}
            ], client=tx)
        reference_cache.invalidate("machines")
        return {"message": "Machine created successfully", "machine": machine}
    except HTTPException:
        raise
    except Exception:
        raise server_error(500, "Failed to create machine")


# ──────────────────────────────────────────────
# PATCH  /{machine_id}  — Update a machine
# ──────────────────────────────────────────────

@router.patch("/{machine_id}")
async def update_machine(machine_id: str, body: MachineUpdate, current_user: dict = Depends(require_role(["internal", "admin"]))):
    raw_data = body.model_dump(exclude_unset=True)

    if not raw_data:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="No fields provided to update.",
        )

    required_fields = (
        "name", "model", "buildVolumeX", "buildVolumeY", "buildVolumeZ",
        "nozzleSizeMm", "costPerHour", "family", "processId", "isAvailable", "heatedChamber"
    )
    for req_field in required_fields:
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
        existing = await db.machine.find_unique(where={"id": machine_id})
        if not existing:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"Machine with id '{machine_id}' not found.",
            )

        if "processId" in update_data or "family" in update_data:
            effective_process_id = update_data.get("processId", existing.processId)
            effective_family = update_data.get("family", existing.family)
            await _validate_process(effective_process_id, effective_family)

        import typing
        async with db.tx() as tx:
            machine = await tx.machine.update(
                where={"id": machine_id},
                data=typing.cast(typing.Any, update_data),
            )
            await write_audit(current_user.get("id"), "update", [
                {"scope": "Machine", "key": f"{existing.name}.{field}", "oldValue": getattr(existing, field, None), "newValue": new_value}
                for field, new_value in update_data.items()
            ], client=tx)
        reference_cache.invalidate("machines")
        return {"message": "Machine updated successfully", "machine": machine}
    except HTTPException:
        raise
    except Exception:
        raise server_error(500, "Failed to update machine")


# ──────────────────────────────────────────────
# DELETE  /{machine_id}  — Delete a machine
# ──────────────────────────────────────────────

@router.delete("/{machine_id}", status_code=status.HTTP_200_OK)
async def delete_machine(machine_id: str, current_user: dict = Depends(require_role(["internal", "admin"]))):
    """Delete a machine by its UUID."""
    try:
        existing = await db.machine.find_unique(where={"id": machine_id})
        if not existing:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"Machine with id '{machine_id}' not found.",
            )

        async with db.tx() as tx:
            await tx.machine.delete(where={"id": machine_id})
            await write_audit(current_user.get("id"), "delete", [
                {"scope": "Machine", "key": existing.name, "oldValue": {"costPerHour": existing.costPerHour}, "newValue": None}
            ], client=tx)
        reference_cache.invalidate("machines")
        return {"message": f"Machine '{existing.name}' deleted successfully."}
    except HTTPException:
        raise
    except Exception:
        raise server_error(500, "Failed to delete machine")
