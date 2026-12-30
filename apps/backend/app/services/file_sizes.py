"""Stored file sizes for part lists the browser rebuilds (Metorite 1569).

A part reloaded from a project or an order has no File in the browser, so
the frontend can't tell a 300 MB direct upload from a small one. Without a
size it loaded the 3D preview (a full download and parse) and Calculate
downloaded the file before the server's "priced by our team" 422. These
lookups put the stored size (UploadedFile.fileSizeBytes, written at upload)
on each item as ``fileSizeBytes``.

Best-effort: a failed lookup leaves the field out (the frontend then treats
the size as unknown and, with direct uploads on, doesn't preview it).
"""

import logging
from typing import Any, Dict, Iterable, MutableMapping, Optional

from app.services.file_links import canonical_file_url

logger = logging.getLogger("uvicorn")


async def stored_file_sizes(db: Any, urls: Iterable[Optional[str]]) -> Dict[str, int]:
    """{plain file link: size in bytes} for the links that have an UploadedFile row."""
    plain = sorted({u for u in (canonical_file_url(x) for x in urls) if u})
    if not plain:
        return {}
    try:
        rows = await db.uploadedfile.find_many(where={"fileUrl": {"in": plain}})
    except Exception as e:
        logger.warning(f"Could not look up stored file sizes: {type(e).__name__}")
        return {}
    sizes: Dict[str, int] = {}
    for row in rows or []:
        url = getattr(row, "fileUrl", None)
        size = getattr(row, "fileSizeBytes", None)
        if url and isinstance(size, int) and size > 0:
            # Rows sharing one stored file all hold the same bytes.
            sizes[url] = max(size, sizes.get(url, 0))
    return sizes


async def add_file_sizes(db: Any, items: Iterable[MutableMapping[str, Any]], url_key: str) -> None:
    """Set ``fileSizeBytes`` on every item whose ``url_key`` link is known."""
    items = [i for i in items if isinstance(i, dict)]
    sizes = await stored_file_sizes(db, (i.get(url_key) for i in items))
    for item in items:
        size = sizes.get(canonical_file_url(item.get(url_key)) or "")
        if size:
            item["fileSizeBytes"] = size
