"""
estimates.py — POST /api/internal/estimates/reconcile-provisional
==================================================================

Contract §4 item 4 (docs/contracts/estimate.md): "Enqueue an async retry.
On success, compare: within the confidence band -> silently promote to
sliced, keep the price; outside the band -> flag for review before
production; if an order already exists, notify internal staff with the
delta. Item 4 is not optional. Without it a brief outage permanently
degrades every quote made during it." (RISKS-AND-GOTCHAS G-5)

This backend has no job queue, so the "async retry" is this idempotent,
batch-limited endpoint, meant to be called on a schedule (a Cloud Scheduler
job, same shape as the slicer-service-warmup ping in
docs/GCP-CLOUD-RUN-DEPLOY.md §4) or by staff on demand. Each run:

  1. finds QuoteLineItem rows whose engineSnapshotJson says
     estimateSource = 'estimator' (set by pricing.py on a fallback quote),
     not already flagged, and either still inside their expiresAt window or
     already converted to an order (an ordered provisional line is going to
     production, so it must be reconciled even after the quote window);
  2. re-sends the exact contract §2 request stored at quote time with
     backend=slicer (Tier 2 only — a still-down slicer is a 503 and the
     line simply stays provisional for the next run);
  3. compares the real slice to the original estimate within that
     estimate's own confidence band (estimator_client.compare_to_tier2):
       - in band  -> estimateSource='slicer', provisional=false, price kept;
       - out of band -> engineSnapshotJson.reconciliationFlag, which blocks
         order creation (orders.py's provisional gate) and, when an order
         already exists, an ERROR log with line id / order id / deltas —
         the same "log what staff must act on" pattern as orders.py's
         failed file promotion.
"""

import logging
from datetime import datetime, timezone
from typing import Any, Optional

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field
from starlette.concurrency import run_in_threadpool

from app.api.core.db import db
from app.api.routes.auth import require_role
from app.services import estimator_client
from app.services.storage_service import storage_service, key_from_file_url

router = APIRouter(dependencies=[Depends(require_role(["internal", "admin"]))])
logger = logging.getLogger("uvicorn")


class ReconcileRequest(BaseModel):
    limit: int = Field(default=25, ge=1, le=200, description="Max provisional lines to re-slice this run")


_SELECT_PROVISIONAL = '''
    SELECT q.id
    FROM "quote_line_items" q
    WHERE q."engineSnapshotJson"->>'estimateSource' = 'estimator'
      AND (q."engineSnapshotJson"->'reconciliationFlag') IS NULL
      AND (q."orderId" IS NOT NULL OR q."expiresAt" IS NULL OR q."expiresAt" > NOW())
    ORDER BY q."createdAt" ASC
    LIMIT $1
'''


async def _order_id_for(quote: Any) -> Optional[str]:
    if getattr(quote, "orderId", None):
        return quote.orderId
    item = await db.orderitem.find_first(where={"quoteLineId": quote.id})
    return item.orderId if item else None


@router.post("/reconcile-provisional")
async def reconcile_provisional(body: Optional[ReconcileRequest] = None) -> dict:
    from prisma import Json

    limit = (body or ReconcileRequest()).limit
    rows = await db.query_raw(_SELECT_PROVISIONAL, limit)
    promoted: list[dict] = []
    flagged: list[dict] = []
    errors: list[dict] = []

    for row in rows:
        line_id = row["id"]
        quote = await db.quotelineitem.find_unique(where={"id": line_id})
        if quote is None:
            continue
        snap = estimator_client.as_snapshot_dict(quote.engineSnapshotJson)
        original = snap.get("estimate") or {}
        request_body = original.get("request")
        if snap.get("estimateSource") != "estimator" or not isinstance(request_body, dict):
            errors.append({"quoteLineId": line_id, "error": "no stored estimate request to re-send"})
            continue

        key = key_from_file_url(quote.folderPath) if isinstance(quote.folderPath, str) and quote.folderPath else ""
        if not key:
            errors.append({"quoteLineId": line_id, "error": "quote line has no stored file"})
            continue
        content, dl_err, _dl_status = await run_in_threadpool(storage_service.get_file_content, key)
        if content is None:
            errors.append({"quoteLineId": line_id, "error": f"file unavailable: {dl_err}"})
            continue

        o = request_body.get("orientation") or {}
        rx, ry, rz = (float(o.get("rotationXDeg") or 0.0), float(o.get("rotationYDeg") or 0.0),
                      float(o.get("rotationZDeg") or 0.0))
        try:
            mesh = await run_in_threadpool(estimator_client.rotate_mesh_for_estimate, content, rx, ry, rz)
            tier2 = await estimator_client.call_estimate(mesh, key.rsplit("/", 1)[-1], {**request_body, "backend": "slicer"})
        except estimator_client.EstimatorError as e:
            # 503 = slicer still down: stays provisional, next run retries.
            logger.warning(f"Reconcile: re-slice of quote line {line_id} failed (HTTP {e.status_code}): {e.detail}")
            errors.append({"quoteLineId": line_id, "error": e.detail, "status": e.status_code})
            continue
        except ValueError as e:
            errors.append({"quoteLineId": line_id, "error": str(e)})
            continue
        if tier2.get("source") != "slicer":
            errors.append({"quoteLineId": line_id, "error": f"re-check answered from {tier2.get('source')!r}, not the slicer"})
            continue

        cmp = estimator_client.compare_to_tier2(original, tier2)
        cmp["tier2EngineVersion"] = tier2.get("engineVersion")
        cmp["at"] = datetime.now(timezone.utc).isoformat()
        order_id = await _order_id_for(quote)

        if cmp["inBand"]:
            # Silently promote, keep the price (contract §4 item 4, bullet 1).
            snap["estimateSource"] = "slicer"
            snap["provisional"] = False
            snap["reconciliation"] = {"status": "promoted", **cmp}
            await db.quotelineitem.update(where={"id": line_id}, data={"engineSnapshotJson": Json(snap)})
            promoted.append({"quoteLineId": line_id, "orderId": order_id, **cmp})
            continue

        summary = (
            f"time {cmp['timeDeltaPercent']}% / volume {cmp['volumeDeltaPercent']}% "
            f"vs the estimate's ±{cmp['bandPercent']:g}% band"
        )
        snap["reconciliationFlag"] = {"summary": summary, "orderId": order_id, **cmp}
        await db.quotelineitem.update(where={"id": line_id}, data={"engineSnapshotJson": Json(snap)})
        flagged.append({"quoteLineId": line_id, "orderId": order_id, "summary": summary, **cmp})
        if order_id:
            logger.error(
                f"Provisional quote line {line_id} is already on order {order_id} but its real slice "
                f"is outside the fallback estimate's band ({summary}; estimate "
                f"{original.get('printTimeSeconds')}s -> slice {cmp['tier2PrintTimeSeconds']}s, "
                f"filament {cmp['tier2FilamentVolumeMm3']} mm3). Review the price before production."
            )
        else:
            logger.warning(
                f"Provisional quote line {line_id} flagged for review: real slice outside the "
                f"fallback estimate's band ({summary}). Ordering it now requires a staff override."
            )

    return {
        "checked": len(rows),
        "promoted": promoted,
        "flagged": flagged,
        "errors": errors,
    }
