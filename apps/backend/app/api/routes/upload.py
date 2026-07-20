import os
import uuid
import hashlib
import logging
from typing import List
import httpx
from fastapi import APIRouter, UploadFile, File, HTTPException, status, Request
from app.api.core.supabase import supabase
from app.api.core.db import db
from app.services.dfm_adapter import adapt_dfm_v2_to_legacy_shape

router = APIRouter()
logger = logging.getLogger("uvicorn")

ALLOWED_EXTENSIONS = {".stl", ".step", ".stp", ".3mf", ".obj", ".iges", ".igs"}
MAX_FILE_SIZE = 40 * 1024 * 1024  # 40MB
MAX_FILES_PER_UPLOAD = 50

# The live DFM thresholds — apps/dfm-v2 is the one live "dfm engine" (apps/dfm's
# DFM Checker Phase 2 consolidation); its own /analyze defaults (0.4mm) differ
# from these, so they must be passed explicitly on every call.
DFM_OVERHANG_THRESHOLD_DEG = 45.0
DFM_THIN_WALL_LIMIT_MM = 2.0

@router.post("/upload")
async def upload_files(request: Request, files: List[UploadFile] = File(...)):
    if not supabase:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Supabase client not initialized. Please check environment variables."
        )

    if len(files) > MAX_FILES_PER_UPLOAD:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Maximum {MAX_FILES_PER_UPLOAD} files allowed per upload."
        )

    uploaded_files_info = []

    for file in files:
        ext = os.path.splitext(file.filename)[1].lower() if file.filename else ""
        if ext not in ALLOWED_EXTENSIONS:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"File extension '{ext}' not allowed. Allowed extensions: {', '.join(ALLOWED_EXTENSIONS)}"
            )

        # Read content to check size and to upload
        content = await file.read()
        if len(content) > MAX_FILE_SIZE:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"File {file.filename} exceeds the maximum size of 40MB."
            )

        unique_filename = f"{uuid.uuid4()}{ext}"
        
        try:
            supabase.storage.from_("models").upload(
                path=unique_filename,
                file=content,
                file_options={"content-type": file.content_type or "application/octet-stream"}
            )
            
            # Retrieve the proxy URL for the uploaded file
            proxy_url = str(request.url_for("get_file", filename=unique_filename))
            
            # Forward the file to the slicer-service
            slicer_url = os.environ.get("SLICER_SERVICE_URL", "http://localhost:8002")
            analyze_url = f"{slicer_url}/analyze"
            
            analysis_result = None
            analysis_error = None
            try:
                async with httpx.AsyncClient() as client:
                    files_data = {
                        "file": (file.filename, content, file.content_type or "application/octet-stream")
                    }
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
                        analysis_result = response.json()
                    else:
                        analysis_error = f"Slicer service returned {response.status_code}: {response.text}"
                        logger.error(f"Failed to analyze {file.filename}: {analysis_error}")
            except Exception as e:
                analysis_error = f"Slicer service unreachable: {str(e)}"
                logger.error(f"Error calling slicer-service for {file.filename}: {str(e)}")

            # Forward STL files to the DFM engine (apps/dfm-v2) for manufacturability analysis
            dfm_result = None
            dfm_error = None
            if ext == ".stl":
                dfm_url = os.environ.get("DFM_V2_SERVICE_URL", "http://localhost:8006")
                dfm_analyze_url = f"{dfm_url}/analyze"
                try:
                    async with httpx.AsyncClient() as client:
                        dfm_files_data = {
                            "file": (file.filename, content, file.content_type or "application/octet-stream")
                        }
                        dfm_data = {
                            "overhangThreshold": str(DFM_OVERHANG_THRESHOLD_DEG),
                            "thinWallLimit": str(DFM_THIN_WALL_LIMIT_MM),
                            "autoOrient": "true",
                        }
                        # Exempts this server-to-server call from apps/dfm-v2's
                        # public per-IP rate limit — without it, every real
                        # customer upload would share apps/backend's one IP and
                        # trip the anonymous-abuse limit after ~10 uploads/min.
                        dfm_headers = {"X-Internal-Key": os.environ.get("DFM_V2_INTERNAL_KEY", "")}
                        dfm_response = await client.post(
                            dfm_analyze_url, files=dfm_files_data, data=dfm_data,
                            headers=dfm_headers, timeout=120.0
                        )
                        if dfm_response.status_code == 200:
                            dfm_result = adapt_dfm_v2_to_legacy_shape(dfm_response.json())
                        else:
                            dfm_error = f"DFM service returned {dfm_response.status_code}: {dfm_response.text}"
                            logger.error(f"DFM analysis failed for {file.filename}: {dfm_error}")
                except Exception as e:
                    dfm_error = f"DFM service unreachable: {str(e)}"
                    logger.error(f"Error calling DFM service for {file.filename}: {str(e)}")

            # Best-effort audit-trail row — never blocks the upload response if it fails.
            uploaded_file_id = None
            geometry_hash = hashlib.sha256(content).hexdigest()
            try:
                geometry = (analysis_result or {}).get("geometry") if analysis_result else None
                bbox = (geometry or {}).get("boundingBox") or []
                record = await db.uploadedfile.create(
                    data={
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
                    }
                )
                uploaded_file_id = record.id
            except Exception as e:
                logger.error(f"Failed to persist UploadedFile record for {file.filename}: {str(e)}")

            uploaded_files_info.append({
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
            })
        except Exception as e:
            raise HTTPException(
                status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                detail=f"Failed to upload {file.filename}: {str(e)}"
            )

    return {
        "message": "Files uploaded successfully",
        "files": uploaded_files_info
    }

@router.get("/{filename:path}")
async def get_file(filename: str):
    """Fetch a file from Supabase storage."""
    if not supabase:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Supabase client not initialized."
        )
    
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
