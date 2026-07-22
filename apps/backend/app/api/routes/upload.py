import os
import uuid
import hashlib
import logging
import asyncio
from typing import List
import httpx
from fastapi import APIRouter, UploadFile, File, HTTPException, status, Request
from app.api.core.supabase import supabase
from app.api.core.db import db

router = APIRouter()
logger = logging.getLogger("uvicorn")

ALLOWED_EXTENSIONS = {".stl", ".step", ".stp", ".3mf", ".obj", ".iges", ".igs"}
MAX_FILE_SIZE = 40 * 1024 * 1024  # 40MB
MAX_FILES_PER_UPLOAD = 50

async def analyze_slicer(filename, content, content_type):
    slicer_url = os.environ.get("SLICER_SERVICE_URL", "http://localhost:8002")
    analyze_url = f"{slicer_url}/analyze"
    try:
        async with httpx.AsyncClient() as client:
            files_data = {"file": (filename, content, content_type)}
            data = {
                "printerId": os.environ.get("SLICER_DEFAULT_PRINTER_ID", "julia_basic"),
                "infillPercent": "20",
                "layerHeight": "0.2"
            }
            # Slicing can take some time, keep timeout generous
            response = await client.post(analyze_url, files=files_data, data=data, timeout=300.0)
            if response.status_code == 200:
                return response.json(), None
            else:
                return None, f"Slicer service returned {response.status_code}: {response.text}"
    except Exception as e:
        return None, f"Slicer service unreachable: {str(e)}"

async def analyze_dfm(filename, content, content_type, ext):
    if ext != ".stl":
        return None, None
        
    dfm_url = os.environ.get("DFM_SERVICE_URL", "http://localhost:8005")
    dfm_analyze_url = f"{dfm_url}/analyze"
    try:
        async with httpx.AsyncClient() as client:
            dfm_files_data = {"file": (filename, content, content_type)}
            dfm_data = {
                "overhangThreshold": "45",
                "thinWallLimit": "2",
                "autoOrient": "true",
            }
            # PERMANENT FIX: Reduce timeout from 60s to 3s. If DFM service is not running, it fails fast instead of hanging the upload.
            response = await client.post(dfm_analyze_url, files=dfm_files_data, data=dfm_data, timeout=3.0)
            if response.status_code == 200:
                return response.json(), None
            else:
                return None, f"DFM service returned {response.status_code}: {response.text}"
    except Exception as e:
        return None, f"DFM service unreachable: {str(e)}"

async def process_single_file(file: UploadFile, request: Request):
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
            detail=f"File {file.filename} exceeds the maximum size of 40MB."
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
            # Permanent Solution: Local storage fallback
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
    
    # Run Slicer and DFM concurrently
    (analysis_result, analysis_error), (dfm_result, dfm_error) = await asyncio.gather(
        analyze_slicer(file.filename, content, content_type),
        analyze_dfm(file.filename, content, content_type, ext)
    )
    
    if analysis_error:
        logger.error(f"Failed to analyze {file.filename}: {analysis_error}")
    if dfm_error:
        logger.error(f"DFM analysis failed for {file.filename}: {dfm_error}")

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

    # PERMANENT FIX: Process all uploaded files concurrently
    try:
        results = await asyncio.gather(*(process_single_file(f, request) for f in files))
    except HTTPException as e:
        raise e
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
    """Fetch a file from Supabase storage or local fallback."""
    if not supabase:
        local_path = os.path.join("uploads", filename)
        if not os.path.exists(local_path):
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
