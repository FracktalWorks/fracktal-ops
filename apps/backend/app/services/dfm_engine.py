"""
dfm_engine.py — calls apps/dfm (the DFM engine) and adapts its response.
================================================================================
Shared by upload.py's best-effort DFM check (part of the combined
upload+slice+dfm flow, whose dfm result the frontend doesn't actually read
today) and the standalone /api/dfm/analyze endpoint (the fast, DFM-only check
CustomerHomePage.tsx calls before upload, for immediate UI feedback).

The standalone route exists specifically so the browser never has to call
apps/dfm directly: its public per-IP rate limit (meant to blunt anonymous
abuse of the public /dfm-check tool) would otherwise throttle real customer
uploads the same way, and a shared secret can't safely live in frontend JS to
exempt it there. Routing through apps/backend lets this reuse the same
internal-key exemption upload.py already relies on.

Investigated 2026-08-24 — "DFM called twice, does apps/dfm's own cache
already solve it?": upload.py's analyze_dfm (preview, at upload time) and
pricing.py's _run_dfm (the real, pricing-determining call) both send the
same uploaded file's raw bytes here. Read apps/dfm/analysis_cache.py and
main.py (read-only — that's a separate repo/submodule, not this one) to
trace the cache key: it's `hash_file(data)`, the SHA-256 of the raw upload
bytes ONLY — no threshold/autoOrient/materialKey component. The two real
backend call sites differ in overhang/thin-wall thresholds (upload.py
hardcodes 45deg/2mm; pricing.py resolves DB-configured DfmRule values,
which can differ) and in `auto_orient` (True at upload, False at
calculate) — NEITHER difference matters: apps/dfm's /analyze recomputes
every threshold-dependent check (overhang, wall thickness, support risk,
warping) fresh on every call regardless of cache hit/miss, using THAT
call's own threshold args; only the expensive, threshold-independent work
(mesh parse, mesh integrity, cavity, sharp corners, and auto-orient's
candidate search) is reused from the cache. So as long as both calls land
within the 15-minute TTL (analysis_cache.CACHE_TTL_SECONDS) — true for the
real upload-then-configure customer flow — the second call already hits
the cache with zero backend-side change needed. No fix applied here; this
was a real "investigate before inventing a fix" case, and the audit's
concern turned out to be unfounded.
"""

import copy
import hashlib
import logging
import os
import time
from collections import OrderedDict
from typing import Optional

import httpx

from app.services.dfm_adapter import adapt_dfm_response_to_legacy_shape
from app.services.engine_storage import storage_read_failure
from app.services.circuit_breaker import DFM_SERVICE_BREAKER, CircuitOpenError
from app.api.core.request_context import outbound_request_id_header
from app.api.core.gcp_auth import get_cloud_run_identity_token
from app.api.core.upload_limits import MAX_UPLOAD_BYTES, FILE_TOO_LARGE_MESSAGE

# DFM's own triangle cap, not the slicer's 3M (app/core/mesh_limits.py): DFM
# needs ~4.6 KB of RAM per triangle, and one legal 996k-triangle upload
# OOM-killed the 4 GiB service (#203, measured 2026-09-30 -- see DFM-Engine's
# checks/mesh_limits.py). A part over the cap is still priced (the slicer
# takes it); only its DFM check is skipped, which routes the order to staff
# review exactly like any other DFM failure.
#
# Since DFM-Engine #11 the engine no longer refuses a mesh over its own
# 250k analysis budget: it checks a simplified copy, and refuses only above
# its DFM_MAX_LOAD_TRIANGLES (1.5M). This backend still stops at 250k by
# default, so most files over ~12 MB never reach DFM. To DFM-check files up
# to 50 MB (about 1M triangles), a person sets DFM_MAX_LOAD_TRIANGLES on the
# backend to DFM's own load ceiling once the dfm service has the memory for
# it (docs/operations/DIRECT-UPLOADS.md, "Automatic prices up to 50 MB").
# Unset, DFM_MAX_TRIANGLES (the old name) is read as before.
def _dfm_max_triangles_from_env() -> int:
    return int(os.environ.get("DFM_MAX_LOAD_TRIANGLES") or os.environ.get("DFM_MAX_TRIANGLES", "250000"))


DFM_MAX_TRIANGLES = _dfm_max_triangles_from_env()

logger = logging.getLogger("uvicorn")

# One DFM engine run per unique (file, material, process, pose, thresholds)
# (#340). The part card asks for the full report as soon as the customer
# leaves the material step; /pricing/calculate asks again moments later with
# the same file and settings, and again on every recalculation after a
# quantity/colour change, none of which can change the result. Cached here,
# in the backend that both calls go through, so only the first one reaches
# the engine. In-process and best-effort (the backend runs one instance; a
# miss just costs one extra engine run). Only successful reports are cached.
DFM_CACHE_TTL_S = float(os.environ.get("DFM_CACHE_TTL_S", "900"))
DFM_CACHE_MAX_ENTRIES = int(os.environ.get("DFM_CACHE_MAX_ENTRIES", "64"))
# key -> (stored_at, had_auto_orient, raw engine report)
_raw_report_cache: "OrderedDict[str, tuple[float, bool, dict]]" = OrderedDict()


def clear_dfm_cache() -> None:
    _raw_report_cache.clear()


def _dfm_cache_key(
    content_sha256: str,
    material_key: Optional[str],
    process_family: Optional[str],
    overhang_threshold: Optional[float],
    thin_wall_limit: Optional[float],
    trapped_volume_limit: Optional[float],
    powder_escape_limit: Optional[float],
    rotation: "tuple[Optional[float], Optional[float], Optional[float]]",
) -> str:
    def num(v: Optional[float]) -> str:
        return "-" if v is None else f"{float(v):.3f}"

    return "|".join([
        content_sha256,
        (material_key or "").strip().lower(),
        (process_family or "fdm").strip().lower(),
        num(overhang_threshold), num(thin_wall_limit),
        num(trapped_volume_limit), num(powder_escape_limit),
        *(num(r or 0.0) for r in rotation),
    ])


def _cache_get(key: str, need_auto_orient: bool) -> Optional[dict]:
    hit = _raw_report_cache.get(key)
    if not hit:
        return None
    stored_at, had_auto_orient, report = hit
    if time.monotonic() - stored_at > DFM_CACHE_TTL_S:
        _raw_report_cache.pop(key, None)
        return None
    # A report computed with auto-orient answers a later call without it
    # (pricing), never the reverse (the card needs the orientation data).
    if need_auto_orient and not had_auto_orient:
        return None
    _raw_report_cache.move_to_end(key)
    return copy.deepcopy(report)


def _cache_put(key: str, had_auto_orient: bool, report: dict) -> None:
    if DFM_CACHE_TTL_S <= 0:
        return
    _raw_report_cache[key] = (time.monotonic(), had_auto_orient, copy.deepcopy(report))
    _raw_report_cache.move_to_end(key)
    while len(_raw_report_cache) > DFM_CACHE_MAX_ENTRIES:
        _raw_report_cache.popitem(last=False)


class DfmComplexityNotice(RuntimeError):
    """
    DFM could not analyze the mesh because it exceeded its safe triangle cap (DFM_MAX_TRIANGLES).
    Subclasses RuntimeError for backwards-compatibility with callers treating DFM failures as generic errors.
    """

    code = "DFM_TRIANGLE_LIMIT"
    requires_manual_review = True

    def __init__(self, message: str, triangle_count: Optional[int] = None, limit: Optional[int] = None, code: Optional[str] = None):
        super().__init__(message)
        self.triangle_count = triangle_count
        self.limit = limit
        if code:
            self.code = code


class DfmStorageReadFailed(RuntimeError):
    """The engine could not read the storageKey it was sent: a storage
    error_code (bucket unset or not allowed, object gone, key or internal key
    refused) or an engine from before storageKey. Not a DFM outage: the
    breaker doesn't count it. The caller sends the part to staff."""

    def __init__(self, message: str, reason: str):
        super().__init__(message)
        self.reason = reason


class DfmFileRejected(RuntimeError):
    """The DFM engine answered 400: it could not read this file. Subclasses
    RuntimeError so callers that treat any DFM failure alike are unchanged."""


async def analyze_with_dfm_engine(*args, **kwargs) -> dict:
    """analyze_raw_with_dfm_engine(), adapted to the legacy quote-flow shape
    (pricing.py and the legacy /api/dfm/analyze response). Same arguments."""
    return adapt_dfm_response_to_legacy_shape(await analyze_raw_with_dfm_engine(*args, **kwargs))


async def analyze_raw_with_dfm_engine(
    content: bytes,
    filename: str,
    content_type: str = "application/octet-stream",
    # None = let apps/dfm resolve from materialKey → processFamily → global
    # default (45°/2mm). An explicit value is only passed when an admin DfmRule
    # actually sets one for this process/material, so the material-specific
    # lookup in material_thresholds.py is not bypassed for every other part.
    overhang_threshold: Optional[float] = None,
    thin_wall_limit: Optional[float] = None,
    auto_orient: bool = True,
    timeout: float = 120.0,
    # Powder-bed checks: no entry in material_thresholds.py, so defaults live
    # here as None and apps/dfm falls back to its own internal defaults when
    # these fields are omitted.
    trapped_volume_limit: Optional[float] = None,
    powder_escape_limit: Optional[float] = None,
    material_key: Optional[str] = None,
    process_family: Optional[str] = None,
    rotation_x_deg: float = 0.0,
    rotation_y_deg: float = 0.0,
    rotation_z_deg: float = 0.0,
    # The file's key in the uploads bucket (quote/<sha256>.stl): sent
    # instead of the bytes when the engine reads storage itself
    # (ENGINES_READ_FROM_STORAGE, files over 31 MiB). Then `content` is None
    # -- the backend never downloads such a file -- and the cache key and
    # triangle pre-check use these two instead: the content hash (the key's
    # own, checked when the file was stored) and the stored triangle count.
    storage_key: Optional[str] = None,
    content_sha256: Optional[str] = None,
    triangle_count: Optional[int] = None,
) -> dict:
    """Calls apps/dfm's /analyze with the internal-key exemption and
    returns apps/dfm's own report (the part card's shape; see
    analyze_with_dfm_engine for the legacy one), through the cache above.
    Always raises RuntimeError
    with a fully-formed message on failure — callers decide whether that's
    fatal or best-effort.

    material_key (added 2026-08-20, first live caller wired via PR #273):
    forwarded as apps/dfm's own `materialKey` form field, which resolves
    material-specific thin-wall/overhang thresholds in material_thresholds.py
    instead of the generic defaults. This only works when overhang_threshold
    and thin_wall_limit are NOT sent as explicit fields — if they are present
    in the form body, apps/dfm's resolve_thresholds() gives them precedence
    over materialKey. pricing.py now leaves both as None unless an admin
    DfmRule explicitly sets a value for this process/material combination,
    which is the correct semantics: admin rules override materials, not
    vice-versa.

    upload.py omits overhang_threshold and thin_wall_limit entirely (they
    keep their None defaults), so it also benefits from materialKey resolution
    going forward.

    A `clearance_limit` param used to live here too, sent as a
    `clearanceLimit` form field — removed 2026-08-20. apps/dfm/main.py's
    real /analyze signature never declared that field (or `powderEscapeLimit`,
    which is a separate, still-open gap — both were silently dropped by
    FastAPI's Form parsing on the receiving end), and the `clearance` DFM
    check itself was removed as a dead field on the pricing.py/dfm_policy.py
    side the same day — see dfm_policy.py's _BELOW_THRESHOLD_CHECKS comment
    for the full reasoning. Keeping a parameter here that named a check that
    no longer exists, wired to a field the receiving service never read
    anyway, wasn't worth preserving.
    """
    dfm_url = os.environ.get("DFM_SERVICE_URL", "http://localhost:8006")
    if content is None and not (storage_key and content_sha256):
        raise ValueError("DFM needs the file's bytes, or its storage key and content hash.")
    files = None if storage_key else {"file": (filename, content, content_type)}
    data = {
        # Only include overhangThreshold/thinWallLimit when explicitly set by
        # an admin DfmRule. When None, the field is omitted from the form body
        # and apps/dfm resolves from materialKey → processFamily → global
        # default — the fix for the #273 partial-fix described in the bug report.
        "overhangThreshold": str(overhang_threshold) if overhang_threshold is not None else None,
        "thinWallLimit": str(thin_wall_limit) if thin_wall_limit is not None else None,
        "autoOrient": str(auto_orient),
        "powderEscapeLimit": str(powder_escape_limit) if powder_escape_limit is not None else None,
        "materialKey": material_key,
        "processFamily": process_family,
        "rotationXDeg": str(rotation_x_deg) if rotation_x_deg else None,
        "rotationYDeg": str(rotation_y_deg) if rotation_y_deg else None,
        "rotationZDeg": str(rotation_z_deg) if rotation_z_deg else None,
        "storageKey": storage_key or None,
    }
    # Filter out None values
    data = {k: v for k, v in data.items() if v is not None}
    headers = {
        "X-Internal-Key": os.environ.get("DFM_INTERNAL_KEY", ""),
        **outbound_request_id_header(),
    }
    # Cloud Run identity token, as for the slicer: once the dfm service is
    # private (#456) only this backend's service account may call it. None
    # off Cloud Run (local dev, tests), where no token is needed.
    token = get_cloud_run_identity_token(dfm_url)
    if token:
        headers["Authorization"] = f"Bearer {token}"

    from app.core.mesh_limits import check_mesh_complexity_preload, MeshTooComplexError
    try:
        if content is not None:
            check_mesh_complexity_preload(content, max_triangles=DFM_MAX_TRIANGLES)
        elif isinstance(triangle_count, int) and triangle_count > DFM_MAX_TRIANGLES:
            raise MeshTooComplexError(
                f"This mesh has {triangle_count:,} triangles, above the "
                f"{DFM_MAX_TRIANGLES:,}-triangle limit of the printability check.",
                triangle_count=triangle_count,
                limit=DFM_MAX_TRIANGLES,
            )
    except MeshTooComplexError as e:
        logger.warning(f"DFM pre-check rejected mesh {filename}: {e}")
        raise DfmComplexityNotice(
            str(e),
            triangle_count=e.triangle_count,
            limit=e.limit or DFM_MAX_TRIANGLES,
        ) from e

    cache_key = _dfm_cache_key(
        content_sha256 or hashlib.sha256(content).hexdigest(), material_key, process_family, overhang_threshold, thin_wall_limit,
        trapped_volume_limit, powder_escape_limit, (rotation_x_deg, rotation_y_deg, rotation_z_deg),
    )
    cached = _cache_get(cache_key, need_auto_orient=auto_orient)
    if cached is not None:
        logger.info(f"DFM cache hit for {filename} (no engine call)")
        return cached

    # Circuit breaker: after repeated consecutive failures, fail fast
    # instead of waiting out the full `timeout` on a service that's
    # already known to be down — this already turned one real DFM-service
    # outage into every in-flight backend request hanging for the full
    # timeout instead of failing fast (see CLAUDE.md's DFM incident note).
    try:
        DFM_SERVICE_BREAKER.before_call()
    except CircuitOpenError as e:
        logger.error(f"DFM call for {filename} skipped — {e}")
        raise RuntimeError(str(e))

    try:
        async with httpx.AsyncClient() as client:
            response = await client.post(
                f"{dfm_url}/analyze", files=files, data=data, headers=headers, timeout=timeout
            )
    except Exception as e:
        DFM_SERVICE_BREAKER.record_failure()
        raise RuntimeError(f"DFM service unreachable: {e}")

    if response.status_code != 200 and storage_key:
        reason = storage_read_failure(response)
        if reason:
            # Checked before the breaker below: the engine is up, it just
            # can't read the bucket (or doesn't know storageKey yet).
            logger.warning(f"DFM could not read {filename} from storage (HTTP {response.status_code}, {reason})")
            raise DfmStorageReadFailed(
                f"DFM service could not read the file from storage (HTTP {response.status_code}, {reason})",
                reason,
            )

    if response.status_code != 200:
        # A real DFM-Engine error is JSON with a "detail" field. A
        # platform-level failure (a proxy's own HTML error page while the
        # service restarts) is a full HTML document instead -- previously
        # passed straight through as the exception message. Same class of
        # bug fixed the same day in pricing.py/slicer.py's slicer-service
        # error handling.
        if response.status_code >= 500:
            # A 5xx (including a proxy's own restart page) means the
            # service itself is unhealthy -- counts toward the breaker.
            # A 4xx means the service is up and rejecting THIS request
            # (bad input), which isn't evidence the service is down.
            DFM_SERVICE_BREAKER.record_failure()
        try:
            detail = response.json().get("detail") or response.text
        except ValueError:
            detail = f"DFM service is temporarily unavailable (HTTP {response.status_code}). Please try again in a moment."
        if response.status_code == 413:
            raise DfmComplexityNotice(
                FILE_TOO_LARGE_MESSAGE,
                triangle_count=0,
                limit=MAX_UPLOAD_BYTES,
                code="FILE_TOO_LARGE",
            )
        if response.status_code == 400:
            # The engine could not read the file itself (unparseable STL,
            # unreadable upload). Not a service fault; retrying can't help.
            raise DfmFileRejected(f"DFM service returned 400: {detail}")
        raise RuntimeError(f"DFM service returned {response.status_code}: {detail}")

    DFM_SERVICE_BREAKER.record_success()
    report = response.json()
    _cache_put(cache_key, auto_orient, report)
    return report
