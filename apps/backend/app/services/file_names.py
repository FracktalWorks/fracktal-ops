"""
Which original file name may be shown for a quote line?

UploadedFile has no owner column, and with content-addressed dedupe (see
storage_service.py) every upload of identical bytes -- by ANY customer --
shares one `fileUrl` and one `geometryHash`. So "find the UploadedFile with
this fileUrl/geometryHash and show its originalName" can return another
customer's file name. This module is the one place that decides what is safe,
in priority order:

1. The name snapshotted onto the quote line itself at quote creation
   (`configJson["fileName"]`, written by /pricing/calculate from the exact
   UploadedFile row the caller priced). Scoped to the quote by construction.
2. The UploadedFile rows for the quote's `folderPath` (== fileUrl), but ONLY
   if they all agree on one originalName. That covers legacy uuid-keyed
   uploads (one row per fileUrl) and identical names; it can never pick between
   different people's names.
3. Nothing (None) -- callers fall back to a neutral label / their own
   order-item name. Never guess.

`db` is passed in by the caller (each route module keeps its own `db` import
that tests patch), so this module has no DB import of its own.
"""

import typing
from typing import Any, Dict, Iterable, List, Optional

SNAPSHOT_KEY = "fileName"


def snapshot_file_name(item: Any) -> Optional[str]:
    """`configJson["fileName"]` written at quote creation, if present."""
    cfg = getattr(item, "configJson", None)
    if isinstance(cfg, dict):
        name = cfg.get(SNAPSHOT_KEY)
        if isinstance(name, str) and name.strip():
            return name
    return None


def unambiguous_name(rows: Iterable[Any]) -> Optional[str]:
    """The originalName shared by every row, or None if rows disagree/are empty."""
    names = {r.originalName for r in rows if getattr(r, "originalName", None)}
    return next(iter(names)) if len(names) == 1 else None


async def resolve_file_names(db: Any, items: typing.Sequence[Any]) -> Dict[str, Optional[str]]:
    """
    {quote_line_id: safe display name or None} for `items`, with one bounded
    query (only the fileUrls of items lacking a snapshot -- never a full-table
    scan).
    """
    result: Dict[str, Optional[str]] = {}
    pending: List[Any] = []
    for it in items:
        snap = snapshot_file_name(it)
        if snap:
            result[it.id] = snap
        else:
            result[it.id] = None
            if isinstance(getattr(it, "folderPath", None), str) and it.folderPath:
                pending.append(it)

    if pending:
        urls = sorted({it.folderPath for it in pending})
        rows = await db.uploadedfile.find_many(where={"fileUrl": {"in": urls}})
        by_url: Dict[str, List[Any]] = {}
        for r in rows:
            by_url.setdefault(r.fileUrl, []).append(r)
        for it in pending:
            result[it.id] = unambiguous_name(by_url.get(it.folderPath, []))
    return result
