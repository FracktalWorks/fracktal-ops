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

from fastapi import APIRouter, HTTPException, status, Depends
from pydantic import BaseModel
from app.api.core.db import db
from app.api.routes.auth import require_role
from app.services import config as engine_config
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


def _audit_row(row, *, is_admin: bool):
    changes = row.changes if isinstance(row.changes, list) else []
    if not is_admin:
        changes = [c for c in changes
                   if not (isinstance(c, dict) and c.get("scope") in _ADMIN_ONLY_SCOPES)]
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
async def list_audit_log(limit: int = 100,
                         current_user: dict = Depends(require_role(["internal", "admin"]))):
    rows = await db.engineconfigaudit.find_many(
        order={"createdAt": "desc"},
        take=min(limit, 500),
        include={"user": True},
    )
    is_admin = current_user.get("role") == "admin"
    shaped = (_audit_row(r, is_admin=is_admin) for r in rows)
    return {"audit": [r for r in shaped if r is not None]}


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
