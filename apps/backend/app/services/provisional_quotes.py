"""Quote lines priced by the retired Tier 1 estimator (#391).

Between 2026-10-12 and 2026-10-14 production priced some parts from the
estimator's fallback ("provisional") instead of a real slice. The estimator
is gone, but those quote lines stay valid until they expire (30 days), so an
order made from one must still be held for a staff check -- the same gate
shape as the DFM check in orders.create_order_from_quote_lines. New quote
lines are never provisional; this module can be deleted once the last one
has expired (~2026-11-13).
"""

import json
import re
import typing

REVIEW_THRESHOLD_KEY = "fallback_manual_review_threshold"
DEFAULT_REVIEW_THRESHOLD = 5000.0  # INR line value


def review_threshold(config: dict) -> float:
    val = (config or {}).get("settings", {}).get(REVIEW_THRESHOLD_KEY)
    return float(val) if val is not None else DEFAULT_REVIEW_THRESHOLD


def as_snapshot_dict(snapshot: typing.Any) -> dict:
    """engineSnapshotJson as a dict; some writers store it JSON-encoded."""
    if isinstance(snapshot, str):
        try:
            snapshot = json.loads(snapshot)
        except ValueError:
            return {}
    return snapshot if isinstance(snapshot, dict) else {}


def _supports_requested(request_body: typing.Any) -> bool:
    params = ((request_body or {}).get("parameters") or {}) if isinstance(request_body, dict) else {}
    return bool(params.get("supportEnabled"))


def _plain(detail: typing.Any, limit: int = 160) -> str:
    """Words, not markup: a stored detail can be a whole HTML error page (the
    slicer's 403 on 12-13 Oct 2026), which reached the staff order page."""
    text = re.sub(r"\s+", " ", re.sub(r"<[^>]*>", " ", str(detail or ""))).strip()
    return text if len(text) <= limit else text[:limit].rstrip() + "…"


def provisional_review_reason(snapshot: typing.Any, threshold: float) -> typing.Optional[str]:
    """Why a provisional quote line must not become an order without a staff
    override, or None (also None for every real-slice quote line)."""
    snapshot = as_snapshot_dict(snapshot)
    if not snapshot.get("provisional"):
        return None
    if snapshot.get("reconciliationFlag"):
        flag = snapshot["reconciliationFlag"]
        return f"its fallback estimate disagreed with the real slice ({flag.get('summary', 'out of band')})"
    fb = snapshot.get("fallback") or {}
    value = float(fb.get("lineValue") or 0.0)
    if value > float(threshold):
        return f"it is a provisional fallback estimate worth {value:.2f}, above the manual-review threshold {float(threshold):.2f}"
    if not fb.get("retryable", True):
        return f"it is a provisional fallback estimate that cannot be re-sliced automatically ({fb.get('reason')}: {_plain(fb.get('detail'))})"
    if (_supports_requested((snapshot.get("estimate") or {}).get("request"))
            and fb.get("supportsLikely") is not False):
        return "it is a provisional fallback estimate for a part with supports"
    return None
