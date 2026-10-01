from fastapi import HTTPException, UploadFile

_CHUNK_BYTES = 1024 * 1024


async def read_upload_capped(file: UploadFile, max_bytes: int, too_large_detail: str, content_length: str | None = None) -> bytes:
    """Read an upload in 1 MB chunks, failing with 413 as soon as it passes
    max_bytes -- the whole body is never held in memory past the cap.

    Accumulates into a bytearray: `content += chunk` on bytes copies the
    whole buffer each time (quadratic, ~1.25 GB of copying for a 50 MB file).
    """
    if content_length and content_length.isdigit() and int(content_length) > max_bytes:
        raise HTTPException(status_code=413, detail=too_large_detail)

    buf = bytearray()
    while chunk := await file.read(_CHUNK_BYTES):
        buf += chunk
        if len(buf) > max_bytes:
            raise HTTPException(status_code=413, detail=too_large_detail)
    return bytes(buf)
