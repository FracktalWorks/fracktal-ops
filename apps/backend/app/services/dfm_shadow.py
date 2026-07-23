"""
dfm_shadow.py — DORMANT. Shadow-mode comparison from the pre-consolidation era.
================================================================================
Historical note: at the time this ran, today's apps/dfm was a separate service
named apps/dfm-v2, being evaluated in shadow mode against the DFM engine that
existed at the old apps/dfm path (since deleted). References to "apps/dfm-v2"
and "apps/dfm" below describe that now-past arrangement, not current directory
names — see docs plan "DFM Checker" Phase 2 for the full rename/consolidation.

No longer called from upload.py — once the evaluated engine became the one
live DFM engine, comparing it against itself would be meaningless. This module
and the DfmShadowResult table it wrote to are kept, unremoved, only because
the 15 real comparisons already collected here were the actual evidence behind
that cutover decision (11 clean agreements; the remaining 4 explained by
since-fixed bugs, not a real verdict conflict) — deleting them destroys the
audit trail for why the promotion happened. Slated for removal in a later
cleanup pass.
"""

import logging
import os
from typing import Any, Optional

import httpx
from prisma import Json

from app.api.core.db import db

logger = logging.getLogger("uvicorn")

# dfm-v2 overhang is flagged in 10%-buckets in the live UI (InlinePartCard);
# reuse the same cutoff here so "agrees" means the same thing a human would see.
_OVERHANG_FLAG_THRESHOLD_PCT = 10.0


def _live_verdict(live_dfm: dict) -> dict:
    """Extract the same three pass/fail signals apps/dfm-v2 reports, from the
    live apps/dfm response shape (DFMAnalysisResponse)."""
    manifold = live_dfm.get("manifold") or {}
    overhang = live_dfm.get("overhang") or {}
    thin_wall = live_dfm.get("thin_wall") or {}
    return {
        "is_manifold": manifold.get("is_manifold"),
        "overhang_flagged": (overhang.get("overhang_percentage") or 0.0) >= _OVERHANG_FLAG_THRESHOLD_PCT,
        "has_thin_walls": thin_wall.get("has_thin_walls"),
    }


def _shadow_verdict(report: dict) -> dict:
    """Same three signals from dfm-v2's DFMReport shape."""
    mesh_integrity = report.get("mesh_integrity") or {}
    overhang = report.get("overhang") or {}
    wall_thickness = report.get("wall_thickness") or {}
    return {
        "is_manifold": mesh_integrity.get("is_manifold"),
        "overhang_flagged": (overhang.get("overhang_percentage") or 0.0) >= _OVERHANG_FLAG_THRESHOLD_PCT,
        "has_thin_walls": wall_thickness.get("has_thin_walls"),
    }


def _worst_verdict(checks: list[dict]) -> str:
    verdicts = {c.get("verdict") for c in checks}
    if "fail" in verdicts:
        return "fail"
    if "warn" in verdicts:
        return "warn"
    return "pass"


async def run_shadow_analysis(
    file_content: bytes,
    filename: str,
    uploaded_file_id: Optional[str],
    live_dfm_result: Optional[dict],
    overhang_threshold_deg: float,
    thin_wall_limit_mm: float,
) -> None:
    """Best-effort: call apps/dfm-v2, compare against the live apps/dfm result
    for the same upload, and persist a DfmShadowResult row. Any failure here
    is logged and swallowed — this must never surface to the customer or
    affect the already-sent upload response.

    overhang_threshold_deg/thin_wall_limit_mm must be the SAME values the
    caller passed to the live apps/dfm call — otherwise a threshold mismatch
    looks like a real engine disagreement when it's really just an
    apples-to-oranges parameter diff (caught live: apps/dfm was called with a
    2mm thin-wall limit while this used its own 0.4mm default, which made an
    identical part disagree for no real reason)."""
    dfm_v2_url = os.environ.get("DFM_SERVICE_URL", "http://localhost:8006")
    analyze_url = f"{dfm_v2_url}/analyze"

    report: Optional[dict[str, Any]] = None
    error: Optional[str] = None
    try:
        async with httpx.AsyncClient() as client:
            files = {"file": (filename, file_content, "application/octet-stream")}
            data = {
                "overhangThreshold": str(overhang_threshold_deg),
                "thinWallLimit": str(thin_wall_limit_mm),
                "autoOrient": "false",
            }
            response = await client.post(analyze_url, files=files, data=data, timeout=120.0)
            if response.status_code == 200:
                report = response.json()
            else:
                error = f"dfm-v2 returned {response.status_code}: {response.text}"
    except Exception as e:
        error = f"dfm-v2 unreachable: {str(e)}"

    if error:
        logger.warning(f"[dfm-shadow] {filename}: {error}")

    agrees_with_live = False
    if report and live_dfm_result:
        agrees_with_live = _shadow_verdict(report) == _live_verdict(live_dfm_result)

    try:
        await db.dfmshadowresult.create(
            data={
                "uploadedFileId": uploaded_file_id,
                "verdict": _worst_verdict(report.get("checks", [])) if report else "fail",
                "score": report.get("score", 0) if report else 0,
                "checksJson": Json(report.get("checks", []) if report else []),
                "agreesWithLive": agrees_with_live,
                "liveDfmJson": Json(live_dfm_result) if live_dfm_result is not None else Json(None),
                "error": error,
            }
        )
    except Exception as e:
        # Comparison data is nice-to-have, not critical — never let a DB
        # hiccup here surface anywhere the customer or the real flow can see.
        logger.error(f"[dfm-shadow] failed to persist result for {filename}: {str(e)}")
