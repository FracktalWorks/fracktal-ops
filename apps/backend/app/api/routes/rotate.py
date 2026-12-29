"""
rotate.py — POST /files/rotate-and-save
=========================================
Physically rotates an STL mesh by the provided degrees (Rz·Ry·Rx, exactly
matching slicer-service's _rotate_stl() composition order), saves the result
to storage as a new UploadedFile record named ``{stem}_opt.stl``, and returns
the new uploadedFileId.

Intent: the customer has seen the DFM auto-orient recommendation and clicked
"Optimise Model". From that point on the stored file IS the correctly-oriented
mesh — /pricing/calculate can slice it at rotationXDeg=0 with no further
in-flight rotation, and the shop floor can download the exact file that was
priced.

Why Rz·Ry·Rx and not Rx·Ry·Rz?
  apps/dfm/checks/orientation.py computes candidate orientations using this
  exact composition order (documented in its HOW_IT_WORKS.md §3.9).
  slicer-service/slicer.py::_rotate_stl() was fixed to match that order
  (2026-08-04 comment). Using a different order here would silently produce a
  different pose from the one DFM scored as optimal.

Re-grounding after rotation:
  An arbitrary rotation about the origin places the mesh partly or entirely
  below Z=0, which CuraEngine slices as empty G-code (exit 0, 0 filament).
  Translating so mesh.bounds[0] == [0,0,0] is the same fix _rotate_stl()
  already applies. Extended to all three axes (X, Y, Z) to handle the
  machine_center_is_zero=false convention of fdmprinter.def.json.
"""

import hashlib
import logging
import math
from io import BytesIO
from pathlib import Path
from typing import cast

import trimesh
import numpy as np

from fastapi import APIRouter, Depends, HTTPException, status, Request
from pydantic import BaseModel, Field
from starlette.concurrency import run_in_threadpool

from app.api.core.db import db
from app.core.mesh_limits import (
    MAX_TRIANGLE_COUNT,
    MeshTooComplexError,
    check_mesh_complexity_preload,
)
from app.services.storage_service import storage_service, key_from_file_url
from app.services.file_links import StoredFileUrl
from app.api.core.rate_limit import ComputeRateLimit
from app.api.core.upload_limits import large_file_detail, too_large_to_forward

router = APIRouter()
logger = logging.getLogger("uvicorn")


# ── Request / Response Models ──────────────────────────────────────────────

class RotateAndSaveRequest(BaseModel):
    # The file's link (signed or not). Its key is the file's SHA-256, so
    # holding it proves the caller was given this file -- the same rule
    # /pricing/calculate uses. Was an UploadedFile id, which (a) let anyone
    # with an id rotate/copy someone's model and (b) never matched: the page
    # sent its own random item id, so Optimise Model always 404'd (H1).
    fileUrl: StoredFileUrl
    rotationXDeg: float = Field(default=0.0, description="Rotation about X axis in degrees")
    rotationYDeg: float = Field(default=0.0, description="Rotation about Y axis in degrees")
    rotationZDeg: float = Field(default=0.0, description="Rotation about Z axis in degrees")


class RotateAndSaveResponse(BaseModel):
    uploadedFileId: str           # New UploadedFile record
    fileUrl: str                  # New file's link — use this for /pricing/calculate
    originalFileId: str           # Original file (unchanged)
    storedFilename: str           # e.g. "bracket_opt.stl"
    appliedRotation: list[float]  # [rx, ry, rz] degrees actually applied


# ── Rotation helpers (mirrors slicer-service/slicer.py exactly) ───────────

def _rotation_matrix_3x3(rx_deg: float, ry_deg: float, rz_deg: float) -> list:
    """Rz · Ry · Rx — matches apps/dfm and slicer-service exactly."""
    rx = math.radians(rx_deg)
    ry = math.radians(ry_deg)
    rz = math.radians(rz_deg)

    cx, sx = math.cos(rx), math.sin(rx)
    cy, sy = math.cos(ry), math.sin(ry)
    cz, sz = math.cos(rz), math.sin(rz)

    rx_m = [[1.0, 0.0, 0.0], [0.0, cx, -sx], [0.0, sx, cx]]
    ry_m = [[cy, 0.0, sy], [0.0, 1.0, 0.0], [-sy, 0.0, cy]]
    rz_m = [[cz, -sz, 0.0], [sz, cz, 0.0], [0.0, 0.0, 1.0]]

    def matmul(a, b):
        return [
            [sum(a[i][k] * b[k][j] for k in range(3)) for j in range(3)]
            for i in range(3)
        ]

    return matmul(matmul(rz_m, ry_m), rx_m)


def _apply_rotation_and_export(content: bytes, rx: float, ry: float, rz: float) -> bytes:
    """
    Blocking, CPU-bound. Call via run_in_threadpool.

    1. Load mesh from bytes with trimesh.
    2. Apply Rz·Ry·Rx rotation.
    3. Re-ground: translate so bounds[0] == [0,0,0] on all three axes.
    4. Export as binary STL bytes and return.
    """

    check_mesh_complexity_preload(content, max_triangles=MAX_TRIANGLE_COUNT)

    mesh = trimesh.load(BytesIO(content), file_type="stl", force="mesh")

    if mesh is None or len(getattr(mesh, "vertices", [])) == 0:
        raise ValueError(
            "The STL file has no valid geometry (empty or corrupted mesh). "
            "Re-export the STL and try again."
        )

    faces = getattr(mesh, "faces", [])
    if len(faces) == 0:
        raise ValueError(
            "The STL file has no valid faces (empty or corrupted mesh). "
            "Re-export the STL and try again."
        )

    if len(faces) > MAX_TRIANGLE_COUNT:
        raise MeshTooComplexError(
            f"This mesh has {len(faces):,} triangles, above the "
            f"{MAX_TRIANGLE_COUNT:,}-triangle limit — please simplify/decimate the mesh, "
            "or contact support if this is a legitimate part that needs to be quoted."
        )

    mat_3x3 = _rotation_matrix_3x3(rx, ry, rz)
    transform_4x4 = np.array(
        [row + [0.0] for row in mat_3x3] + [[0.0, 0.0, 0.0, 1.0]]
    )
    mesh.apply_transform(transform_4x4)

    # Re-ground to origin on all three axes — same as _rotate_stl() in
    # slicer.py (2026-08-13 fix, extended to X/Y 2026-08-17).
    mesh.apply_translation(-mesh.bounds[0])

    rotated_bytes = cast(bytes, mesh.export(file_obj=None, file_type="stl"))
    return rotated_bytes


# ── Endpoint ───────────────────────────────────────────────────────────────

# CPU-heavy (mesh load + rotate + export) and writes a new file: rate-limited
# per user / client IP like the other compute routes (H1, 2026-10-22).
@router.post("/rotate-and-save", response_model=RotateAndSaveResponse,
             dependencies=[Depends(ComputeRateLimit("rotate", 10))])
async def rotate_and_save(request: Request, body: RotateAndSaveRequest):

    """
    Physically rotate an uploaded STL by the given Euler angles (Rz·Ry·Rx),
    re-ground the mesh to the print bed, save it as a NEW UploadedFile record
    named ``{stem}_opt.stl``, and return the new uploadedFileId.

    Intended for the "Optimise Model" flow:
      1. Customer runs Full DFM (autoOrient=true) → receives best_orientation.
      2. Customer clicks "Optimise Model" → browser calls this endpoint.
      3. On success, use the returned uploadedFileId for /pricing/calculate
         with rotationXDeg=0 (rotation is already baked into the mesh).

    Constraints:
    - Only .stl files are supported (trimesh native; others need conversion).
    - At least one of rotationXDeg/YDeg/ZDeg must be non-zero.
    - The original file is never modified; the new record is independent.
    """
    rx, ry, rz = body.rotationXDeg, body.rotationYDeg, body.rotationZDeg

    # Guard: reject a zero-rotation bake.
    if not (rx or ry or rz):
        raise HTTPException(
            status.HTTP_400_BAD_REQUEST,
            "At least one of rotationXDeg/rotationYDeg/rotationZDeg must be non-zero. "
            "A zero rotation would produce an identical copy of the original file.",
        )

    # ── 1. Resolve the original UploadedFile by its link ───────────────────
    if not body.fileUrl or "/api/files/" not in body.fileUrl:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "fileUrl must be a link to an uploaded file.")
    uploaded_file = await db.uploadedfile.find_first(where={"fileUrl": body.fileUrl})
    if not uploaded_file:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "File not found.")
    file_id = uploaded_file.id

    if not uploaded_file.fileType or uploaded_file.fileType.lower() != ".stl":
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_ENTITY,
            f"Only .stl files can be rotation-baked. "
            f"This file is {uploaded_file.fileType or 'unknown type'}.",
        )

    # A direct upload too big to load here (the bake holds the whole mesh):
    # same manual-review outcome as /pricing/calculate gives it.
    if too_large_to_forward(uploaded_file.fileSizeBytes):
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, large_file_detail(uploaded_file.fileSizeBytes))

    # ── 2. Download original bytes ────────────────────────────────────────
    # Via StorageService (any provider). The key can contain a slash
    # (quote/<sha>.stl), so it is taken from everything after /api/files/.
    original_filename = key_from_file_url(uploaded_file.fileUrl)
    content, dl_err, dl_status = await run_in_threadpool(
        storage_service.get_file_content, original_filename
    )
    if content is None:
        if dl_status == 404:
            raise HTTPException(status.HTTP_404_NOT_FOUND, "Original file not found in storage.")
        logger.error(f"Rotate: could not read {original_filename}: {dl_err}")
        raise HTTPException(status.HTTP_500_INTERNAL_SERVER_ERROR, "Could not read the original file. Please try again.")
    logger.info(f"Downloaded original file {original_filename}, size {len(content)} bytes")
    # ── 3. Rotate + re-ground (CPU-bound, offloaded to thread pool) ───────
    try:
        rotated_bytes: bytes = await run_in_threadpool(
            _apply_rotation_and_export, content, rx, ry, rz
        )
        logger.info(f"Rotated model for file {original_filename}, resulting size {len(rotated_bytes)} bytes")
    except MeshTooComplexError as e:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, str(e))
    except ValueError as e:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, str(e))
    except RuntimeError as e:
        logger.error(f"Rotation bake failed for {file_id}: {e}")
        raise HTTPException(status.HTTP_500_INTERNAL_SERVER_ERROR, "Rotating the model failed. Please try again.")

    # ── 4. Derive optimised filename: {stem}_opt.stl ──────────────────────
    original_name = uploaded_file.originalName or original_filename
    stem = Path(original_name).stem          # e.g. "bracket" from "bracket.stl"
    opt_display_name = f"{stem}_opt.stl"

    # ── 5. Store to storage ───────────────────────────────────────────────
    # Same content-addressed keying as upload.py: quote/<sha256>.stl. Baking
    # the same rotation twice (or re-uploading that STL) shares one object.
    success, new_stored_name, err_msg = await run_in_threadpool(
        storage_service.store_deduped,
        rotated_bytes,
        ".stl",
        "application/octet-stream",
    )
    if not success or not new_stored_name:
        logger.error(f"Rotate: failed to store rotated file: {err_msg}")
        raise HTTPException(status.HTTP_500_INTERNAL_SERVER_ERROR, "Could not save the rotated model. Please try again.")

    # ── 6. Build proxy URL (same pattern as upload.py) ────────────────────
    proxy_url = str(request.url_for("get_file", filename=new_stored_name))

    # ── 7. Create new UploadedFile record ─────────────────────────────────
    geometry_hash = hashlib.sha256(rotated_bytes).hexdigest()
    try:
        import typing
        new_record = await db.uploadedfile.create(
            data=typing.cast(typing.Any, {
                "originalName":   opt_display_name,
                "fileUrl":        proxy_url,
                "fileSizeBytes":  len(rotated_bytes),
                "fileType":       ".stl",
                "geometryHash":   geometry_hash,
                # Geometry null — populated at /pricing/calculate time (single-slice arch).
                "volumeMm3":      None,
                "surfaceAreaMm2": None,
                "boundingBoxX":   None,
                "boundingBoxY":   None,
                "boundingBoxZ":   None,
                "triangleCount":  None,
                "isManifold":     None,
                "analysisStatus": "pending",
            })
        )
    except Exception as e:
        logger.error(f"Failed to create UploadedFile record for rotated mesh: {e}")
        raise HTTPException(status.HTTP_500_INTERNAL_SERVER_ERROR, "Could not save the rotated model. Please try again.")

    logger.info(
        f"Rotation bake: {file_id} → {new_record.id} "
        f"({opt_display_name}, rx={rx} ry={ry} rz={rz})"
    )

    return RotateAndSaveResponse(
        uploadedFileId=new_record.id,
        fileUrl=proxy_url,
        originalFileId=file_id,
        storedFilename=opt_display_name,
        appliedRotation=[rx, ry, rz],
    )
