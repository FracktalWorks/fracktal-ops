"""
engine_ops.py — engine observability/diagnostics: audit log, backtest, cache metrics
========================================================================
Split from engine_config.py 2026-09-12 — see engine_shared.py's docstring
for why. Grouped together because these three are operational/diagnostic
endpoints, not config resource CRUD like the other split-out files —
reading history, simulating a price, and inspecting cache health are a
different kind of thing than editing a setting. Still mounted at
/api/internal/engine (main.py) — no URL moved.
"""

import uuid
from datetime import datetime, timezone
from typing import Optional

from fastapi import APIRouter, HTTPException, status, Depends, Query
from pydantic import BaseModel
from app.api.core.db import db
from app.api.routes.auth import require_role
from app.services import config as engine_config
from app.services import reference_cache
from app.services.machine_selection import material_rate_on_machine
from app.services.pricing_engine import calculate_price
from app.api.core.errors import server_error

router = APIRouter(dependencies=[Depends(require_role(["internal", "admin"]))])


# ── Audit trail (read) ────────────────────────────────────────────────────────

# Who made a change, as staff should see it. The audit row's linked User
# record also carries passwordHash; dumping it whole sent every editor's
# password hash to any internal account that called this route.
_AUDIT_USER_FIELDS = ("id", "name", "email", "role")

# App settings (handoff email, sender identity, checkout mode, retention)
# are admin-only to read and change, so their history is too.
_ADMIN_ONLY_SCOPES = {"AppSetting"}


# Every scope write_audit records (#611). The Change history page offers
# these as its "Area" filter; anything else is a typo, not an empty result.
AUDIT_SCOPES = {
    "Material", "Machine", "MachineMaterial", "Process", "Precision", "Infill",
    "EngineSetting", "ProcessParameter", "DfmRule", "PostProcessingCharge",
    "ParameterSet", "AppSetting",
}

# The scope filter looks inside each row's `changes` JSON array, which
# prisma-client-py can't filter on (its Json filter is equals/not only), so
# rows are read in pages and filtered here. Config edits are rare, so a
# bounded scan is cheap; when it hits the cap the caller gets nextCursor
# and can keep looking.
_SCAN_BATCH = 200
_SCAN_CAP = 2000


def _audit_row(row, *, is_admin: bool, scope: Optional[str] = None):
    changes = row.changes if isinstance(row.changes, list) else []
    if not is_admin:
        changes = [c for c in changes
                   if not (isinstance(c, dict) and c.get("scope") in _ADMIN_ONLY_SCOPES)]
    if scope is not None:
        changes = [c for c in changes if isinstance(c, dict) and c.get("scope") == scope]
    if not changes:
        return None
    user = row.user
    return {
        "id": row.id,
        "userId": row.userId,
        "action": row.action,
        "reason": row.reason,
        "changes": changes,
        "idempotencyKey": row.idempotencyKey,
        "createdAt": row.createdAt,
        "user": {f: getattr(user, f, None) for f in _AUDIT_USER_FIELDS} if user else None,
    }


@router.get("/audit")
async def list_audit_log(
    limit: int = Query(100, ge=1, le=500),
    scope: Optional[str] = None,
    from_: Optional[datetime] = Query(None, alias="from"),
    to: Optional[datetime] = None,
    before: Optional[str] = None,
    current_user: dict = Depends(require_role(["internal", "admin"])),
):
    """Config change history, newest first.

    - `scope`: only changes to one area (e.g. Material, DfmRule).
    - `from` / `to`: createdAt >= from and < to.
    - `before`: the `nextCursor` of the previous page.
    Returns `nextCursor: null` once there is nothing older to show.
    """
    is_admin = current_user.get("role") == "admin"
    # A time without a zone is UTC (as Prisma reads it), so a naive and an
    # aware bound still compare instead of raising.
    if from_ is not None and from_.tzinfo is None:
        from_ = from_.replace(tzinfo=timezone.utc)
    if to is not None and to.tzinfo is None:
        to = to.replace(tzinfo=timezone.utc)
    if scope is not None and scope not in AUDIT_SCOPES:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY,
                            f"scope must be one of {sorted(AUDIT_SCOPES)}")
    if scope in _ADMIN_ONLY_SCOPES and not is_admin:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Only admins can see this history.")
    if from_ is not None and to is not None and from_ >= to:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "'from' must be before 'to'")
    if before is not None:
        try:
            uuid.UUID(before)
        except ValueError:
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "Invalid 'before' cursor")

    created: dict = {}
    if from_ is not None:
        created["gte"] = from_
    if to is not None:
        created["lt"] = to
    where = {"createdAt": created} if created else {}

    out: list = []
    scanned = 0
    cursor = before
    last_id: Optional[str] = None
    next_cursor: Optional[str] = None
    while True:
        if scanned >= _SCAN_CAP:
            next_cursor = last_id
            break
        take = min(_SCAN_BATCH, _SCAN_CAP - scanned)
        query: dict = {
            "where": where,
            "order": [{"createdAt": "desc"}, {"id": "desc"}],
            "take": take,
            "include": {"user": True},
        }
        if cursor is not None:
            query.update(cursor={"id": cursor}, skip=1)
        batch = await db.engineconfigaudit.find_many(**query)
        filled = False
        for r in batch:
            scanned += 1
            last_id = r.id
            shaped = _audit_row(r, is_admin=is_admin, scope=scope)
            if shaped is not None:
                out.append(shaped)
                if len(out) >= limit:
                    filled = True
                    break
        if filled:
            next_cursor = last_id
            break
        if len(batch) < take:
            break  # nothing older left
        cursor = last_id
    return {"audit": out, "nextCursor": next_cursor}


# ── Back-Test (Task D2) ──────────────────────────────────────────────────────

class BacktestRequest(BaseModel):
    orderItemId: str

@router.post("/backtest")
async def backtest_price(body: BacktestRequest):
    order_item = await db.orderitem.find_unique(
        where={"id": body.orderItemId},
        include={
            "order": {
                "include": {
                    "quoteLineItems": {
                        "include": {
                            "process": True,
                            "material": True,
                            "machine": True
                        }
                    }
                }
            }
        }
    )
    if not order_item:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "OrderItem not found")

    # Match slicer data from QuoteLineItem
    matched_qli = None
    if order_item.order and order_item.order.quoteLineItems:
        for qli in order_item.order.quoteLineItems:
            qli_process = qli.process.name if qli.process else None
            qli_material = qli.material.name if qli.material else None
            if (qli.folderPath == order_item.folderPath) or (qli_process == order_item.processName and qli_material == order_item.materialName):
                matched_qli = qli
                break

    if not matched_qli:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Could not match OrderItem to a QuoteLineItem for slicer data")

    # Try to find UploadedFile to get geometry
    file_data = None
    if order_item.folderPath:
        file_data = await db.uploadedfile.find_first(
            where={"fileUrl": order_item.folderPath}
        )

    geometry = {
        "volumeMm3": file_data.volumeMm3 if (file_data and file_data.volumeMm3) else 0.0,
        "surfaceAreaMm2": file_data.surfaceAreaMm2 if (file_data and file_data.surfaceAreaMm2) else 0.0,
        "boundingBox": [
            file_data.boundingBoxX if (file_data and file_data.boundingBoxX) else 0,
            file_data.boundingBoxY if (file_data and file_data.boundingBoxY) else 0,
            file_data.boundingBoxZ if (file_data and file_data.boundingBoxZ) else 0
        ],
        "triangleCount": file_data.triangleCount if (file_data and file_data.triangleCount) else 0,
        "isManifold": file_data.isManifold if (file_data and file_data.isManifold) else False
    }

    slicer = {
        "printTimeSeconds": matched_qli.printTimeSeconds or 0.0,
        "filamentGrams": matched_qli.filamentGrams or 0.0,
        "filamentMeters": 0.0,
        "filamentVolumeMm3": (matched_qli.filamentGrams * 1000.0 / 1.24) if matched_qli.filamentGrams else 0.0, # naive fallback
        "layers": matched_qli.layers or 0,
        "supportVolumeMm3": matched_qli.supportVolumeMm3 or 0.0,
        "infillVolumeMm3": matched_qli.infillVolumeMm3 or 0.0,
        "shellVolumeMm3": matched_qli.shellVolumeMm3 or 0.0,
    }

    process = matched_qli.process
    material = matched_qli.material
    machine = matched_qli.machine

    config = {
        "materialId": material.id if material else None,
        "precisionId": order_item.precisionLabel or "standard",
        "quantity": order_item.quantity,
        "machineId": machine.id if machine else None,
        "processId": process.id if process else None,
    }

    resolved_material = {
        "ratePerGram":        material.pricePerGram,
        "density":            material.density,
        "label":              material.name,
        "marginPercent":      material.marginPercent,
        "pricePerArea":       material.pricePerArea,
        "startupCostBase":    material.startupCostBase,
        "machineCostPerHour": material.machineCostPerHour,
    } if material else {}

    resolved_process = process.model_dump() if process else {}
    resolved_machine = {
        "name":        machine.name,
        "costPerHour": machine.costPerHour,
    } if machine else {}
    # The same Material × machine rate a new quote would use.
    if machine and material:
        try:
            pair_rows = await reference_cache.get_active_machine_materials()
        except Exception:
            raise server_error(500, "Failed to backtest price")
        pair_rate = material_rate_on_machine(pair_rows, machine.id, material.id)
        if pair_rate is not None:
            resolved_machine["costPerHour"] = pair_rate
            resolved_machine["materialRateOverride"] = True

    resolved_config = await engine_config.get_config()

    payload = {
        "geometry": geometry,
        "slicer": slicer,
        "config": config,
        "resolvedMaterial": resolved_material,
        "resolvedMachine": resolved_machine,
        "resolvedProcess": resolved_process,
        "resolvedConfig": resolved_config
    }

    try:
        price_data = calculate_price(payload)
        return {
            "oldPrice": order_item.totalPrice,
            "newPrice": price_data["total_price"],
            "breakdown": price_data["break_down"],
            "processBreakdown": price_data.get("processBreakdown")
        }
    except Exception:
        raise server_error(500, "Failed to backtest price")


# ── Slice Cache Telemetry ─────────────────────────────────────────────────────

@router.get("/slice-cache/metrics")
async def get_slice_cache_metrics():
    """
    Computes and returns telemetry metrics for the SliceCache.
    """
    try:
        # Total cached items (number of records)
        cached_count = await db.slicecache.count()

        # Calculate sum of hit counts using raw SQL
        sum_result = await db.query_raw('SELECT COALESCE(SUM("hitCount"), 0) as total_hits FROM "slice_cache";')
        total_hits = int(sum_result[0]["total_hits"]) if sum_result else 0

        # Misses are exactly equal to the number of records (each record represents a miss)
        total_misses = cached_count

        total_requests = total_hits + total_misses
        hit_rate = (total_hits / total_requests * 100.0) if total_requests > 0 else 0.0

        # Get the top 5 most frequently hit cache entries
        top_hits = await db.slicecache.find_many(
            order={"hitCount": "desc"},
            take=5
        )

        # Map top hits to clean response
        top_entries = []
        for entry in top_hits:
            top_entries.append({
                "id": entry.id,
                "fileHash": entry.fileHash,
                "hitCount": entry.hitCount,
                "lastAccessedAt": entry.lastAccessedAt,
                "createdAt": entry.createdAt,
                "config": entry.configJson
            })

        return {
            "cachedCount": cached_count,
            "totalHits": total_hits,
            "totalMisses": total_misses,
            "totalRequests": total_requests,
            "hitRatePercent": round(hit_rate, 2),
            "topEntries": top_entries
        }
    except Exception:
        raise server_error(500, "Failed to fetch slice cache metrics")
