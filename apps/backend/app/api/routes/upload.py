import os
from pathlib import Path
import uuid
import hashlib
import logging
import asyncio
from typing import List, Optional, Tuple
import httpx
from fastapi import APIRouter, UploadFile, File, HTTPException, status, Request
from app.api.core.supabase import supabase
from app.api.core.db import db
from app.services.dfm_engine import analyze_with_dfm_engine

router = APIRouter()
logger = logging.getLogger("uvicorn")

ALLOWED_EXTENSIONS = {".stl", ".step", ".stp", ".3mf", ".obj", ".iges", ".igs"}
MAX_FILE_SIZE = 100 * 1024 * 1024  # 100MB — must match CustomerHomePage.tsx's client-side cap, or large real STLs (dense scan meshes) pass the frontend check and then silently 400 here
MAX_FILES_PER_UPLOAD = 50

# The live DFM thresholds — apps/dfm's own /analyze defaults (0.4mm) differ
# from these, so they must be passed explicitly on every call.
DFM_OVERHANG_THRESHOLD_DEG = 45.0
DFM_THIN_WALL_LIMIT_MM = 2.0


async def analyze_slicer(filename: str, content: bytes, content_type: str) -> Tuple[Optional[dict], Optional[str]]:
    slicer_url = os.environ.get("SLICER_SERVICE_URL", "http://localhost:8002")
    analyze_url = f"{slicer_url}/analyze"
    try:
        async with httpx.AsyncClient() as client:
            files_data = {"file": (filename, content, content_type)}
            data = {
                # julia_basic: generic "fdmprinter" lacks values the vendored
                # quality profiles need (fails with roofing_layer_count error)
                "printerId": os.environ.get("SLICER_DEFAULT_PRINTER_ID", "julia_basic"),
                "infillPercent": "20",
                "layerHeight": "0.2"
            }
            # We might need a longer timeout since slicing can take some time
            response = await client.post(analyze_url, files=files_data, data=data, timeout=300.0)
            if response.status_code == 200:
                return response.json(), None
            else:
                return None, f"Slicer service returned {response.status_code}: {response.text}"
    except Exception as e:
        return None, f"Slicer service unreachable: {str(e)}"


async def analyze_dfm(filename: str, content: bytes, content_type: str, ext: str) -> Tuple[Optional[dict], Optional[str]]:
    """Forward STL files to the DFM engine (apps/dfm) for manufacturability
    analysis, via the shared analyze_with_dfm_engine() helper — this reuses
    the internal-key rate-limit exemption and the legacy-shape adapter, both
    of which a hand-rolled direct call here would silently lack."""
    if ext != ".stl":
        return None, None
    try:
        dfm_result = await analyze_with_dfm_engine(
            content, filename, content_type,
            DFM_OVERHANG_THRESHOLD_DEG, DFM_THIN_WALL_LIMIT_MM, True,
        )
        return dfm_result, None
    except RuntimeError as e:
        return None, str(e)


async def process_single_file(file: UploadFile, request: Request) -> dict:
    ext = os.path.splitext(file.filename)[1].lower() if file.filename else ""
    if ext not in ALLOWED_EXTENSIONS:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"File extension '{ext}' not allowed. Allowed extensions: {', '.join(ALLOWED_EXTENSIONS)}"
        )

    content = await file.read()
    if len(content) > MAX_FILE_SIZE:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"File {file.filename} exceeds the maximum size of {MAX_FILE_SIZE // (1024 * 1024)}MB."
        )

    unique_filename = f"{uuid.uuid4()}{ext}"
    content_type = file.content_type or "application/octet-stream"

    try:
        if supabase:
            supabase.storage.from_("models").upload(
                path=unique_filename,
                file=content,
                file_options={"content-type": content_type}
            )
        else:
            # Local storage fallback — lets uploads work without Supabase
            # credentials configured (e.g. a fresh local dev setup).
            os.makedirs("uploads", exist_ok=True)
            local_path = os.path.join("uploads", unique_filename)
            with open(local_path, "wb") as f:
                f.write(content)
    except Exception as e:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Failed to store file {file.filename}: {str(e)}"
        )

    proxy_url = str(request.url_for("get_file", filename=unique_filename))

    # Run slicer and DFM analysis concurrently — they're independent calls to
    # separate services, no reason to make one wait on the other.
    (analysis_result, analysis_error), (dfm_result, dfm_error) = await asyncio.gather(
        analyze_slicer(file.filename, content, content_type),
        analyze_dfm(file.filename, content, content_type, ext),
    )

    if analysis_error:
        logger.error(f"Failed to analyze {file.filename}: {analysis_error}")
    if dfm_error:
        logger.error(f"DFM analysis failed for {file.filename}: {dfm_error}")

    # Best-effort audit-trail row — never blocks the upload response if it fails.
    uploaded_file_id = None
    geometry_hash = hashlib.sha256(content).hexdigest()
    try:
        geometry = (analysis_result or {}).get("geometry") if analysis_result else None
        bbox = (geometry or {}).get("boundingBox") or []
        import typing
        record = await db.uploadedfile.create(
            data=typing.cast(typing.Any, {
                "originalName": file.filename or unique_filename,
                "fileUrl": proxy_url,
                "fileSizeBytes": len(content),
                "fileType": ext,
                "geometryHash": geometry_hash,
                "volumeMm3": geometry.get("volumeMm3") if geometry else None,
                "surfaceAreaMm2": geometry.get("surfaceAreaMm2") if geometry else None,
                "boundingBoxX": bbox[0] if len(bbox) > 0 else None,
                "boundingBoxY": bbox[1] if len(bbox) > 1 else None,
                "boundingBoxZ": bbox[2] if len(bbox) > 2 else None,
                "triangleCount": geometry.get("triangleCount") if geometry else None,
                "isManifold": geometry.get("isManifold") if geometry else None,
                "analysisStatus": "ready" if geometry else ("error" if analysis_error else "pending"),
            })
        )
        uploaded_file_id = record.id
    except Exception as e:
        logger.error(f"Failed to persist UploadedFile record for {file.filename}: {str(e)}")

    return {
        "original_name": file.filename,
        "stored_name": unique_filename,
        "url": proxy_url,
        "size": len(content),
        "uploadedFileId": uploaded_file_id,
        "geometryHash": geometry_hash,
        "analysis": analysis_result,
        "analysisError": analysis_error,
        "dfm": dfm_result,
        "dfmError": dfm_error,
    }


@router.post("/upload")
async def upload_files(request: Request, files: List[UploadFile] = File(...)):
    if len(files) > MAX_FILES_PER_UPLOAD:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Maximum {MAX_FILES_PER_UPLOAD} files allowed per upload."
        )

    # Process every uploaded file in this batch concurrently.
    try:
        results = await asyncio.gather(*(process_single_file(f, request) for f in files))
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Failed to process uploads: {str(e)}"
        )

    return {
        "message": "Files uploaded successfully",
        "files": results
    }


@router.get("/{filename:path}")
async def get_file(filename: str):
    """Fetch a file from Supabase storage, or the local fallback path if
    Supabase isn't configured."""
    if not supabase:
        uploads_dir = Path("uploads").resolve()
        local_path = (uploads_dir / filename).resolve()
        if uploads_dir not in local_path.parents and local_path != uploads_dir:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Invalid filename."
            )
        if not local_path.exists():
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="File not found locally."
            )
        from fastapi.responses import FileResponse
        return FileResponse(local_path)

    try:
        # Download directly using the Supabase client to bypass public url / CORS issues
        res = supabase.storage.from_("models").download(filename)
        if not res:
            raise HTTPException(status_code=404, detail="File not found in storage")

        from fastapi.responses import StreamingResponse
        import io

        return StreamingResponse(io.BytesIO(res), media_type="application/octet-stream", headers={"Content-Disposition": f"attachment; filename={filename}"})
    except HTTPException:
        raise
    except Exception as e:
        import traceback
        traceback.print_exc()

        # Check if it's a Supabase Storage API error indicating file not found
        error_msg = str(e)
        if "StorageApiError" in type(e).__name__ or "not_found" in error_msg or "not found" in error_msg.lower():
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="File not found in storage"
            )

        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Failed to fetch file: {type(e).__name__} - {str(e)}"
        )
