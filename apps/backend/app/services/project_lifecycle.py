"""
What happens to a customer's project when parts of it are ordered.

A project is the customer's workspace: parts being configured, and parts
they sent to our engineers. Once parts are ORDERED they live on the order,
so they leave the project. The project is "ordered" (done, shown under
Orders) only when nothing is left in it; parts still with the engineers
keep it open with their support request.

Before this, checkout set the WHOLE project to "ordered". In a mixed project
(#343: ready parts checked out, flagged parts sent to engineers in the same
step) that overwrote the "needs_help" status the engineers' queue filters on,
so the flagged parts vanished for staff and for the customer.
"""

import logging
import typing
from typing import Iterable, Optional, Set

from app.api.core.db import db
from app.services.file_links import canonical_file_url

logger = logging.getLogger("uvicorn")

# Orders that don't count as placed: the pre-checkout one created by Continue,
# and cancelled ones.
_NOT_PLACED = ("model_confirmed", "cancelled")


async def placed_quote_line_ids(quote_line_ids: Iterable[Optional[str]]) -> Set[str]:
    """The quote lines among these that belong to a placed (not pre-checkout,
    not cancelled) order."""
    ids = sorted({q for q in quote_line_ids if q})
    if not ids:
        return set()
    rows = await db.orderitem.find_many(where={"quoteLineId": {"in": ids}}, include={"order": True})
    return {
        r.quoteLineId for r in rows
        if r.quoteLineId and getattr(getattr(r, "order", None), "status", None) not in _NOT_PLACED
    }


async def settle_project_after_order(project_id: str, order: typing.Any) -> Optional[str]:
    """Move the parts just ordered out of the project; returns its new status.

    Parts are matched by quote line (ProjectItem.quoteLineId == OrderItem
    .quoteLineId). A legacy project whose items carry no quote line ids keeps
    the old behaviour (status 'ordered'), unless parts in it are with the
    engineers -- that status is never overwritten.
    """
    project = await db.project.find_unique(where={"id": project_id}, include={"items": True})
    if not project:
        return None
    order_items = getattr(order, "items", None)
    if order_items is None:
        order_items = await db.orderitem.find_many(where={"orderId": order.id})
    ordered_ids = {oi.quoteLineId for oi in order_items if getattr(oi, "quoteLineId", None)}
    # Parts submitted for review without a price have no quote line: matched
    # by their file link instead (review before payment, #390).
    unpriced_urls = {
        canonical_file_url(oi.folderPath) for oi in order_items
        if not getattr(oi, "quoteLineId", None) and getattr(oi, "folderPath", None)
    }

    items = list(project.items or [])
    # A staff quote for this project (built from the parts sent to our
    # engineers) gets new quote lines, so those parts can't be matched by id:
    # paying that quote is what orders them.
    staff_quote_for_project = False
    if ordered_ids:
        lines = await db.quotelineitem.find_many(where={"id": {"in": sorted(ordered_ids)}})
        staff_quote_for_project = any(
            getattr(q, "projectId", None) == project_id
            and (getattr(q, "sentById", None) or getattr(q, "statusActorId", None))  # sent by staff
            for q in lines
        )
    ordered = [
        i for i in items
        if (i.quoteLineId and i.quoteLineId in ordered_ids)
        or (not i.quoteLineId and getattr(i, "fileUrl", None) and canonical_file_url(i.fileUrl) in unpriced_urls)
        or (staff_quote_for_project and getattr(i, "helpRequested", False))
    ]
    ordered_ids_set = {i.id for i in ordered}
    remaining = [i for i in items if i.id not in ordered_ids_set]

    if ordered:
        await db.projectitem.delete_many(where={"id": {"in": [i.id for i in ordered]}})
    elif any(getattr(i, "helpRequested", False) for i in items):
        # Legacy (no quote line ids) but parts are with the engineers: leave it.
        return project.status
    else:
        remaining = []  # legacy: the whole project was the order

    if remaining:
        return project.status  # still open: configuring, or with the engineers
    await db.project.update(where={"id": project_id}, data=typing.cast(typing.Any, {"status": "ordered"}))
    return "ordered"
