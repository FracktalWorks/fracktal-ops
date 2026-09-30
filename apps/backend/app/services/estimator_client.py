"""
estimator_client.py — the caller side of `docs/contracts/estimate.md`
=====================================================================

`/pricing/calculate` used to POST straight to `apps/slicer-service`'s
`/analyze`. It now calls `apps/estimator`'s `POST /estimate` with
`backend=auto` (contract §1: "The binding quote calls with backend=auto"),
which runs CuraEngine (Tier 2) and falls back to the Tier 1 geometry
estimator on a slicer failure, saying so in a `fallback` block.

This module owns everything about that call that is not route plumbing:

  - `build_estimate_request` — the contract §2 body, from the config the
    route has already resolved (machine / material / precision).
  - `to_legacy_shapes` — the §3 response mapped back onto the
    `{"geometry": ..., "slicer": ...}` dicts `calculate_price()`, the
    QuoteLineItem snapshot columns and `PriceResponse.geometry/.slicer`
    have always consumed, so neither the pricing engine nor the frontend
    changes shape.
  - the contract §4 caller obligations: `apply_fallback_margin_buffer`
    (item 1), `estimate_snapshot` (item 2, stored in
    `QuoteLineItem.engineSnapshotJson` because the schema has no
    provisional column and schema.prisma is Track A's), and
    `provisional_review_reason` (item 3, enforced at order creation by
    orders.py). Item 4 (retry + reconcile) is
    `app/api/routes/estimates.py`, built on `compare_to_tier2`.

What the backend deliberately does NOT send: `wallCount`, `topLayers`,
`bottomLayers`, the per-feature speeds, support angle/density/pattern,
adhesion, line width, initial layer height. Tier 2 cannot take them —
slicer-service's `/analyze` has no field for any of them; they come from
the FC-1 machine-class record + the material XML (see
apps/estimator/tier2_settings.py's docstring) — and the backend has no
admin-owned copy of that record yet (FC-1: "admin-editable JSON column on
Machine later (Track A schema)"). Sending a guessed value would be either a
no-op (it matches the record) or a contract §5 409 that blocks the quote.
The estimator models its fallback at the record's values
(apps/estimator/main.py `_fallback_request`) so both tiers price the same
job. What the backend DOES own it now sends — and these close real
ESTIMATION-ENGINE.md §6.1 gaps: the material key in a shape that resolves
(issue #248), the machine's real nozzle diameter, the mesh orientation
(applied to the mesh, contract §2.1), and an explicit scale block.
"""

from __future__ import annotations

import json
import logging
import math
import os
import time
from typing import Any, Optional

import httpx
from starlette.concurrency import run_in_threadpool

from app.api.core.request_context import outbound_request_id_header
from app.services.circuit_breaker import ESTIMATOR_SERVICE_BREAKER, CircuitOpenError

logger = logging.getLogger("uvicorn")

# ── EngineSetting keys (seed_config.py seeds both; admin-editable) ──────────
FALLBACK_MARGIN_BUFFER_KEY = "fallback_margin_buffer_percent"
FALLBACK_REVIEW_THRESHOLD_KEY = "fallback_manual_review_threshold"
DEFAULT_FALLBACK_MARGIN_BUFFER_PERCENT = 10.0   # contract §4 item 1's default
DEFAULT_FALLBACK_REVIEW_THRESHOLD = 5000.0      # INR line value; no contract default

# Families the estimator's §4.2 volume path models. PolyJet / vacuum
# casting have no estimator model; their prices come entirely from
# process_models.py over `geometry`, which is process-independent, so the
# geometry is requested through the SLA volume path (layerHeightMm only).
_ESTIMATOR_PROCESSES = {"fdm", "sla", "dlp", "sls", "mjf", "dmls"}
_GEOMETRY_ONLY_PROCESS = "sla"

FILAMENT_DIAMETER_MM = 1.75  # every Fracktal FDM material is 1.75 mm stock


def is_configured() -> bool:
    """The estimator path is opt-in: with ESTIMATOR_SERVICE_URL unset,
    /pricing/calculate keeps calling slicer-service directly (pre-FC-5
    behaviour), so a backend release can precede the estimator's deploy."""
    return bool(os.environ.get("ESTIMATOR_SERVICE_URL", "").strip())


def estimator_url() -> str:
    return os.environ.get("ESTIMATOR_SERVICE_URL", "http://localhost:8003")


def tier2_timeout_ms() -> int:
    """How long the estimator may wait on CuraEngine before falling back.
    Contract §2 default (120 s)."""
    return int(os.environ.get("ESTIMATOR_TIER2_TIMEOUT_MS", "120000"))


class EstimatorError(Exception):
    """A non-200 from /estimate (or no answer at all). `status_code` is what
    the /pricing/calculate caller should see."""

    def __init__(self, status_code: int, detail: str):
        super().__init__(detail)
        self.status_code = status_code
        self.detail = detail


# ── request ─────────────────────────────────────────────────────────────────

def estimator_process_for(family: str) -> str:
    return family if family in _ESTIMATOR_PROCESSES else _GEOMETRY_ONLY_PROCESS


def build_estimate_request(
    *,
    family: str,
    quantity: int,
    rotation_deg: tuple[float, float, float],
    layer_height_mm: float,
    infill_percent: float,
    support_enabled: bool,
    slicer_printer_id: str,
    quality_type: str,
    resolved_machine: Optional[dict],
    nozzle_diameter_mm: Optional[float],
    resolved_material: Optional[dict],
    material_id: Optional[str],
    density_g_cm3: float,
    backend: str = "auto",
    calibration: Optional[dict] = None,
) -> dict:
    """
    The contract §2 body for one quote line.

    - `scale`: the live flow has no units concept (RISKS G-1 — every upload
      is treated as millimetres, exactly as the direct slicer call did). It
      is sent explicitly because the contract forbids an implicit default;
      real unit handling is a separate ticket.
    - `orientation`: echoed only. The caller rotates the mesh itself
      (§2.1) — see `rotate_mesh_for_estimate`.
    - `material.slicerMaterialKey`: the Material row's own slicerMaterialKey
      (else its name), sent as-is. The old `fracktal_` prefixing produced
      `fracktal_cf-nylon`, which slicer-service 400s (issue #248); the
      estimator resolves bare keys, names and full stems.
    - `wasteFactor` 0 / no `startupTimeS`: pricing_engine.py prices waste
      and startup itself (startup_cost_base); letting the estimator add them
      too would double-count.
    """
    process = estimator_process_for(family)
    rx, ry, rz = rotation_deg
    body: dict[str, Any] = {
        "fileFormat": "stl",
        "scale": {"unit": "mm", "factor": 1.0},
        "orientation": {"rotationXDeg": rx, "rotationYDeg": ry, "rotationZDeg": rz},
        "process": process,
        "quantity": max(int(quantity), 1),
        "backend": backend,
        "timeoutMs": tier2_timeout_ms(),
    }
    machine: dict[str, Any] = {}
    if resolved_machine:
        if resolved_machine.get("id"):
            machine["machineId"] = str(resolved_machine["id"])
        if resolved_machine.get("buildVolumeMm"):
            machine["buildVolumeMm"] = [float(v) for v in resolved_machine["buildVolumeMm"]]
    material: dict[str, Any] = {"densityGCm3": float(density_g_cm3), "wasteFactor": 0.0}
    if material_id:
        material["materialId"] = str(material_id)

    if process == "fdm":
        body["parameters"] = {
            "layerHeightMm": float(layer_height_mm),
            "infillPercent": float(infill_percent),
            "supportEnabled": bool(support_enabled),
        }
        machine["slicerPrinterId"] = slicer_printer_id
        machine["estimatorProfileKey"] = slicer_printer_id
        machine["qualityProfileKey"] = quality_type
        if nozzle_diameter_mm:
            machine["nozzleDiameterMm"] = float(nozzle_diameter_mm)
        material["slicerMaterialKey"] = (
            (resolved_material or {}).get("slicerMaterialKey")
            or (resolved_material or {}).get("label")
            or "PLA"
        )
    else:
        # Contract §3.0: FDM keys on a volume-path request are a 400.
        body["parameters"] = {"layerHeightMm": float(layer_height_mm)}

    body["machine"] = machine
    body["material"] = material
    if calibration:
        body["calibration"] = {
            "timeA": float(calibration.get("timeA", 1.0)),
            "timeB": float(calibration.get("timeB", 0.0)),
            "massA": float(calibration.get("massA", 1.0)),
            "samples": int(calibration.get("samples", 0)),
            "residualPercent": calibration.get("residualPercent"),
            "envelope": calibration.get("envelope", {})
        }
    return body


def rotate_mesh_for_estimate(content: bytes, rx: float, ry: float, rz: float) -> bytes:
    """Contract §2.1: the caller applies the rotation. Blocking (trimesh) —
    run in a threadpool. Same Rz·Ry·Rx + re-ground as slicer-service's
    _rotate_stl and rotate.py, so the pose is the one DFM scored. A zero
    rotation returns the bytes untouched."""
    if not (rx or ry or rz):
        return content
    from app.api.routes.rotate import _apply_rotation_and_export
    return _apply_rotation_and_export(content, rx, ry, rz)


# ── auth ────────────────────────────────────────────────────────────────────
#
# The estimator runs as a private Cloud Run service (--no-allow-unauthenticated,
# GCP-CLOUD-RUN-DEPLOY.md §12): every call needs a Google identity token whose
# audience is the service URL, minted from the metadata server of the backend's
# own service account (which needs roles/run.invoker on the estimator). Local
# http:// URLs (dev, tests) get no token. Tokens live ~1 h; cached for 50 min.
_ID_TOKEN_CACHE: dict = {"token": None, "audience": None, "expires": 0.0}
_ID_TOKEN_TTL_S = 50 * 60


def _fetch_id_token(audience: str) -> str:
    import google.auth.transport.requests
    import google.oauth2.id_token
    return google.oauth2.id_token.fetch_id_token(google.auth.transport.requests.Request(), audience)


async def _auth_headers() -> dict:
    url = estimator_url()
    if not url.startswith("https://"):
        return {}
    audience = os.environ.get("ESTIMATOR_OIDC_AUDIENCE", "").strip() or url.rstrip("/")
    now = time.monotonic()
    cache = _ID_TOKEN_CACHE
    if not (cache["token"] and cache["audience"] == audience and cache["expires"] > now):
        token = await run_in_threadpool(_fetch_id_token, audience)
        cache.update(token=token, audience=audience, expires=now + _ID_TOKEN_TTL_S)
    return {"Authorization": f"Bearer {cache['token']}"}


# ── call ────────────────────────────────────────────────────────────────────

async def call_estimate(content: bytes, filename: str, body: dict) -> dict:
    """POST /estimate (multipart: `file` + JSON `payload`). Returns the
    parsed §3 response or raises EstimatorError."""
    try:
        ESTIMATOR_SERVICE_BREAKER.before_call()
    except CircuitOpenError as e:
        raise EstimatorError(503, str(e))

    # The estimator may legitimately wait `timeoutMs` on CuraEngine and then
    # run Tier 1; give it that plus headroom before giving up on it.
    timeout_s = body.get("timeoutMs", tier2_timeout_ms()) / 1000.0 + 60.0
    try:
        headers = {**outbound_request_id_header(), **(await _auth_headers())}
        async with httpx.AsyncClient() as client:
            resp = await client.post(
                f"{estimator_url()}/estimate",
                files={"file": (filename or "part.stl", content, "application/octet-stream")},
                data={"payload": json.dumps(body)},
                timeout=timeout_s,
                headers=headers,
            )
    except Exception as e:  # connection refused, timeout, ...
        ESTIMATOR_SERVICE_BREAKER.record_failure()
        raise EstimatorError(503, f"Estimator service error: {e!r}")

    if resp.status_code == 200:
        ESTIMATOR_SERVICE_BREAKER.record_success()
        try:
            return resp.json()
        except ValueError:
            raise EstimatorError(502, "Estimator returned a 200 that is not JSON.")

    if resp.status_code >= 500:
        ESTIMATOR_SERVICE_BREAKER.record_failure()
    try:
        detail = resp.json().get("detail") or resp.text
    except ValueError:
        # A platform proxy page (Cloud Run 502 HTML), never dumped raw into
        # the customer UI — same guard the direct slicer call had.
        detail = f"Estimator is temporarily unavailable (HTTP {resp.status_code}). Please try again in a moment."
    # Contract §6 caller actions: 413/422 are about the customer's mesh and
    # pass through; 400 (a bug in this call) and 409 (settings verification
    # failed — "do not price; alert") are server-side; 503/504 only occur
    # for backend=slicer (the reconcile path).
    if resp.status_code in (413, 422):
        raise EstimatorError(resp.status_code, str(detail))
    if resp.status_code in (503, 504):
        raise EstimatorError(503, str(detail))
    raise EstimatorError(500, f"Estimate failed (HTTP {resp.status_code}): {detail}")


# ── response mapping ────────────────────────────────────────────────────────

def to_legacy_shapes(resp: dict, density_g_cm3: float) -> tuple[dict, dict]:
    """
    Map a §3 response onto the `(geometry, slicer)` dicts slicer-service's
    /analyze used to return. Verified against a real captured pair: the
    cube_20 /analyze body (apps/estimator/test_slicer_backend.py
    REAL_CUBE20_ANALYZE) round-trips through the estimator and back here to
    the same printTimeSeconds / filamentVolumeMm3 / filamentMeters / layers /
    infill / shell volumes.
    """
    g = resp.get("geometry") or {}
    e = resp.get("estimate") or {}
    geometry = {
        "volumeMm3": g.get("volumeMm3"),
        "surfaceAreaMm2": g.get("surfaceAreaMm2"),
        "boundingBox": g.get("boundingBoxMm") or [],
        "triangleCount": g.get("triangleCount"),
        # slicer-service's isManifold was trimesh's is_watertight too.
        "isManifold": g.get("isWatertight"),
    }

    vbf = e.get("volumeByFeature") or {}
    tbf = e.get("timeByFeature") or {}
    part_v = e.get("partVolumeMm3")
    support_v = float(e.get("supportVolumeMm3") or 0.0)
    fdm_like = e.get("printTimeSeconds") is not None

    if fdm_like:
        filament_v = float(part_v or 0.0) + support_v
        grams = float(e.get("massGrams") or 0.0) + float(e.get("supportMassGrams") or 0.0)
        print_time = float(e.get("printTimeSeconds") or 0.0)
    else:
        # Volume path (SLA/SLS/...): no extrusion. The part is solid, so its
        # mass is volume x density — what shipping weight and the snapshot
        # columns need; the price itself comes from process_models.py.
        filament_v = float(part_v if part_v is not None else (g.get("volumeMm3") or 0.0))
        grams = filament_v * density_g_cm3 / 1000.0
        print_time = float(e.get("estimatedMachineTimeSeconds") or 0.0)

    area = math.pi * (FILAMENT_DIAMETER_MM / 2.0) ** 2
    slicer = {
        "printTimeSeconds": print_time,
        "filamentGrams": grams,
        "filamentMeters": (filament_v / area / 1000.0) if fdm_like else 0.0,
        "filamentVolumeMm3": filament_v,
        "massGrams": grams,
        "layers": int(e.get("layers") or 0),
        "supportVolumeMm3": support_v,
        "infillVolumeMm3": float(vbf.get("infill") or 0.0),
        # Tier 2's `wall` bucket is slicer-service's shell (walls + skin +
        # skirt/brim); Tier 1 splits it, so recombine.
        "shellVolumeMm3": float(vbf.get("wall") or 0.0) + float(vbf.get("skin") or 0.0)
        + float(vbf.get("adhesion") or 0.0),
        "wallTimeS": float(tbf.get("wall") or 0.0) + float(tbf.get("skin") or 0.0),
        "infillTimeS": float(tbf.get("infill") or 0.0),
        "supportTimeS": float(tbf.get("support") or 0.0),
        "skirtTimeS": float(tbf.get("adhesion") or 0.0),
    }
    return geometry, slicer


# ── contract §4 obligations ─────────────────────────────────────────────────

def is_fallback(resp: dict) -> bool:
    return resp.get("source") == "estimator" and bool(resp.get("fallback"))


def _setting(config: dict, key: str, default: float) -> float:
    val = (config or {}).get("settings", {}).get(key)
    return float(val) if val is not None else default


def margin_buffer_percent(config: dict) -> float:
    return _setting(config, FALLBACK_MARGIN_BUFFER_KEY, DEFAULT_FALLBACK_MARGIN_BUFFER_PERCENT)


def review_threshold(config: dict) -> float:
    return _setting(config, FALLBACK_REVIEW_THRESHOLD_KEY, DEFAULT_FALLBACK_REVIEW_THRESHOLD)


# The slicer-dict inputs calculate_price() turns into cost: material (volume
# -> grams), machine time, support material. Buffering these — not the final
# price — makes every downstream term (machine cost, margin, the minimum
# floor comparison, shipping weight) see the buffered job.
_BUFFERED_KEYS = ("printTimeSeconds", "filamentVolumeMm3", "filamentGrams", "massGrams", "supportVolumeMm3")


def apply_fallback_margin_buffer(slicer: dict, percent: float) -> dict:
    """Contract §4 item 1. Returns a copy; the input is left untouched."""
    k = 1.0 + max(float(percent), 0.0) / 100.0
    out = dict(slicer)
    for key in _BUFFERED_KEYS:
        if out.get(key) is not None:
            out[key] = float(out[key]) * k
    return out


def estimate_snapshot(
    resp: dict,
    request_body: dict,
    *,
    buffer_percent: Optional[float],
    line_value: float,
    threshold: float,
    supports_likely: Optional[bool] = None,
) -> dict:
    """
    The keys merged into `QuoteLineItem.engineSnapshotJson` (additive to
    build_engine_snapshot's own; none of its keys are reused). Queryable as
    `"engineSnapshotJson"->>'estimateSource'`.

      estimateSource  "slicer" | "estimator" — the reconcile endpoint's filter
      provisional     true on a fallback line until reconciled
      estimate        what answered, its confidence band and the exact §2
                      request (the reconcile path re-sends it with
                      backend=slicer)
      fallback        the contract §4 block verbatim + what this backend did
                      with it (buffer applied, review decision at quote time)
    """
    e = resp.get("estimate") or {}
    snap: dict[str, Any] = {
        "estimateSource": resp.get("source"),
        "provisional": is_fallback(resp),
        "estimate": {
            "engineVersion": resp.get("engineVersion"),
            "source": resp.get("source"),
            "confidence": resp.get("confidence"),
            "settingsEcho": resp.get("settingsEcho"),
            "geometryHash": (resp.get("geometry") or {}).get("geometryHash"),
            "printTimeSeconds": e.get("printTimeSeconds"),
            "partVolumeMm3": e.get("partVolumeMm3"),
            "supportVolumeMm3": e.get("supportVolumeMm3"),
            "layers": e.get("layers"),
            "request": request_body,
        },
    }
    if is_fallback(resp):
        fb = dict(resp["fallback"])
        fb["marginBufferPercent"] = buffer_percent
        fb["lineValue"] = round(float(line_value), 2)
        fb["reviewThreshold"] = threshold
        # Supports are automatic (always allowed), so what matters is whether
        # this part needs any: DFM's overhang result says so; unknown (no DFM
        # answer) counts as needed.
        fb["supportsLikely"] = supports_likely
        fb["reviewRequired"] = _needs_review(
            line_value, threshold, fb,
            _supports_requested(request_body) and supports_likely is not False)
        snap["fallback"] = fb
    return snap


def _supports_requested(request_body: Any) -> bool:
    params = (request_body or {}).get("parameters") or {} if isinstance(request_body, dict) else {}
    return bool(params.get("supportEnabled"))


def _needs_review(line_value: float, threshold: float, fallback: dict, supports: bool = False) -> bool:
    # Contract §4 item 3, plus two judgment calls: a non-retryable fallback
    # (a configuration error — unknown printer/material, verification
    # unavailable) can never be promoted by the reconcile job, so it always
    # needs a human, whatever its value. And a supported part is never priced
    # from the estimate alone (FDM-COSTING-RESEARCH.md: "price supports from
    # the Tier 2 slice or a bounded surcharge, never from the estimate");
    # measured 2026-09-29, Tier 1's support material was 0 % of the slicer's
    # on 6 of 6 tree-supported parts.
    return (float(line_value) > float(threshold)
            or not bool(fallback.get("retryable", True))
            or supports)


def as_snapshot_dict(snapshot: Any) -> dict:
    """engineSnapshotJson as a dict. Some writers store it JSON-encoded as a
    string (quotes.py's staff create path wraps json.dumps in Json), so a
    string is parsed rather than treated as 'no snapshot'."""
    if isinstance(snapshot, str):
        try:
            snapshot = json.loads(snapshot)
        except ValueError:
            return {}
    return snapshot if isinstance(snapshot, dict) else {}


def provisional_review_reason(snapshot: Any, threshold: float) -> Optional[str]:
    """
    Why a quote line must not become an order without a staff override, or
    None. Read by orders.create_order_from_quote_lines — the same gate shape
    as the DFM score check next to it. Re-evaluated against the CURRENT
    threshold (an admin raising/lowering it takes effect immediately), from
    the line value stored at quote time.
    """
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
        return f"it is a provisional fallback estimate that cannot be re-sliced automatically ({fb.get('reason')}: {fb.get('detail')})"
    if (_supports_requested((snapshot.get("estimate") or {}).get("request"))
            and fb.get("supportsLikely") is not False):
        return "it is a provisional fallback estimate for a part with supports, which the estimator can't price"
    return None


def compare_to_tier2(original: dict, tier2_resp: dict) -> dict:
    """
    Contract §4 item 4's comparison: is the real slice inside the original
    estimate's confidence band? The band is the original response's
    `confidence.expectedErrorPercent`, applied to both print time and
    extruded volume (part + support) — the two inputs that price an FDM line.
    """
    band = float(((original.get("confidence") or {}).get("expectedErrorPercent")) or 0.0)
    e2 = tier2_resp.get("estimate") or {}

    def rel(orig: Optional[float], measured: Optional[float]) -> Optional[float]:
        if orig is None or measured is None or float(measured) <= 0:
            return None
        return (float(orig) - float(measured)) / float(measured) * 100.0

    orig_vol = float(original.get("partVolumeMm3") or 0.0) + float(original.get("supportVolumeMm3") or 0.0)
    t2_vol = float(e2.get("partVolumeMm3") or 0.0) + float(e2.get("supportVolumeMm3") or 0.0)
    d_time = rel(original.get("printTimeSeconds"), e2.get("printTimeSeconds"))
    d_vol = rel(orig_vol, t2_vol)
    deltas = [d for d in (d_time, d_vol) if d is not None]
    in_band = bool(deltas) and all(abs(d) <= band for d in deltas)
    return {
        "bandPercent": band,
        "timeDeltaPercent": None if d_time is None else round(d_time, 2),
        "volumeDeltaPercent": None if d_vol is None else round(d_vol, 2),
        "tier2PrintTimeSeconds": e2.get("printTimeSeconds"),
        "tier2FilamentVolumeMm3": t2_vol,
        "inBand": in_band,
    }
