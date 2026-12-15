"""GET /api/internal/follow-ups -- what is waiting on the customer (#592).

Staff only. See app/services/follow_ups.py for what is listed and when an
entry needs a follow-up. Read-only: nothing here changes an order.
"""

from fastapi import APIRouter, Depends

from app.api.core.db import db
from app.api.core.errors import server_error
from app.api.routes.auth import require_role
from app.services.follow_ups import follow_up_threshold, waiting_on_customer

router = APIRouter(dependencies=[Depends(require_role(["internal", "admin"]))])


@router.get("/")
async def list_follow_ups():
    try:
        threshold = await follow_up_threshold()
        found = await waiting_on_customer(db, threshold=threshold)
    except Exception:
        raise server_error(500, "Failed to load follow-ups")
    items = found["items"]
    return {
        "items": items,
        "truncated": found["truncated"],
        "thresholdBusinessDays": threshold,
        "needsFollowUp": sum(1 for i in items if i["needsFollowUp"]),
    }
