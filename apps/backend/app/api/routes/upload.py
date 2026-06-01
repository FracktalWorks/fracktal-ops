import os
import uuid
from typing import List
from fastapi import APIRouter, UploadFile, File, HTTPException, status
from app.api.core.supabase import supabase

router = APIRouter()

ALLOWED_EXTENSIONS = {".stl", ".step", ".stp", ".3mf", ".obj", ".iges", ".igs"}
MAX_FILE_SIZE = 40 * 1024 * 1024  # 40MB
MAX_FILES_PER_UPLOAD = 50

@router.post("/upload")
async def upload_files(files: List[UploadFile] = File(...)):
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
            
            # Retrieve the public URL for the uploaded file
            public_url = supabase.storage.from_("models").get_public_url(unique_filename)
            
            uploaded_files_info.append({
                "original_name": file.filename,
                "stored_name": unique_filename,
                "url": public_url,
                "size": len(content),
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
