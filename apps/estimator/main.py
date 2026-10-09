"""
apps/estimator — Tier 1 geometry estimator service.
====================================================

One endpoint, `POST /estimate`, implementing `docs/contracts/estimate.md`
exactly. Two backends behind it (contract §1):

| `backend`   | Behaviour |
|---|---|
| `estimator` | Tier 1 only. Always available. Used for live preview and every non-FDM process. |
| `slicer`    | Tier 2 only. FDM only. 503 if unavailable. |
| `auto`      | FDM: try Tier 2, fall back to Tier 1 with a `fallback` block. Non-FDM: Tier 1 directly. |

Tier 2 (E11) is a real HTTP call to `apps/slicer-service` (`slicer_backend.py`),
with contract §5 settings verification before and after the slice
(`tier2_settings.py`): a pricing-relevant divergence is a 409, never a
confidently wrong 200. Every successful Tier 2 slice is also logged as a
Tier 1 calibration sample (`ESTIMATION-ENGINE.md` §1.0 / §7.1's "free,
continuous accuracy signal") — see `_tier2()`.
"""

from __future__ import annotations

import asyncio
import dataclasses
import json
import logging
import os
import tempfile
import time
from typing import Optional

import shapely
from fastapi import FastAPI, File, Form, HTTPException, Request, UploadFile, BackgroundTasks
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse

import geometry as geo
from cache import ResultCache, cache_key
from calibration import (
    UNCALIBRATED_MASS_ERROR_PERCENT,
    Calibration,
    Sample as CalibrationSample,
    bias_percent as calibration_bias,
    fit as calibration_fit_from,
    async_submit_sample,
    async_submit_alert,
    get_calibration_fit_async,
)
from fdm_model import estimate_fdm
from models import (
    ConfidenceOut,
    EstimateOut,
    EstimateRequest,
    EstimateResponse,
    GeometryOut,
    ProfilesResponse,
    SettingsEchoOut,
)
from sections import SIMPLIFY_TOLERANCE_MM, compute_layer_profile, layer_heights, to_multipolygon
from settings import build_fdm_settings
import tier2_settings as tier2
from slicer_backend import SlicerUnavailable, default_backend
from volume_model import VOLUME_PROCESSES, estimate_volume_path

logger = logging.getLogger("uvicorn")

# Contract §3.1: this is part of the cache key, so bumping it invalidates
# every cached answer. Bump it on ANY change that can move a number.
# 1.1.0 (E11): `backend=auto|slicer` now reaches a real Tier 2 — the same
# request can return a different (sliced) answer than 1.0.0 did.
# 1.1.1: an `auto` FDM fallback models the Tier 2 plan's applied settings
# (see `_fallback_request`) instead of the raw, possibly sparse, request.
ENGINE_VERSION = "estimator-1.1.1"

MAX_UPLOAD_BYTES = int(os.environ.get("ESTIMATOR_MAX_UPLOAD_BYTES", 200 * 1024 * 1024))
ALLOW_LOCAL_FILEREF = os.environ.get("ESTIMATOR_ALLOW_LOCAL_FILEREF", "0") == "1"

# ── Sentry (error tracking, #201) ────────────────────────────────────────
# No-op unless SENTRY_DSN is set (local dev, tests). On Cloud Run the DSN is
# attached once per service by scripts/ops/setup_sentry.sh; deploys only swap
# the image, so it survives every release. Unhandled exceptions and every
# logger.error() become Sentry events.
if os.getenv("SENTRY_DSN"):
    import sentry_sdk
    from sentry_sdk.integrations.logging import LoggingIntegration

    sentry_sdk.init(
        dsn=os.environ["SENTRY_DSN"],
        environment=os.getenv("SENTRY_ENVIRONMENT", "development"),
        # Cloud Run sets K_REVISION per deploy, so each release is told apart.
        release=os.getenv("SENTRY_RELEASE") or os.getenv("K_REVISION"),
        traces_sample_rate=float(os.getenv("SENTRY_TRACES_SAMPLE_RATE", "0.0")),
        integrations=[LoggingIntegration(level=logging.INFO, event_level=logging.ERROR)],
    )
    sentry_sdk.set_tag("service", os.getenv("K_SERVICE", "estimator"))

app = FastAPI(title="Fracktal Estimator", version=ENGINE_VERSION)

result_cache = ResultCache(
    ttl_seconds=int(os.environ.get("ESTIMATOR_CACHE_TTL_S", 3600)),
    max_entries=int(os.environ.get("ESTIMATOR_CACHE_MAX_ENTRIES", 256)),
)
slicer = default_backend()


@app.exception_handler(RequestValidationError)
async def _validation_is_400(_request: Request, exc: RequestValidationError):
    """
    Contract §6: an invalid input — "unknown parameter, missing
    `scale`/`orientation`, missing `slicerMaterialKey`" — is a **400**, and
    the caller should read it as a bug in their call. FastAPI's default for a
    body-validation failure is 422, which §6 reserves for "mesh unusable", so
    the two must not be conflated.
    """
    return JSONResponse(
        status_code=400,
        content={"detail": "invalid request", "errors": exc.errors()},
    )


@app.get("/health")
def health() -> dict:
    return {
        "status": "ok",
        "engineVersion": ENGINE_VERSION,
        "cache": result_cache.stats(),
        "slicerHealthy": slicer.healthy(),
    }


@app.get("/estimator/profiles", response_model=ProfilesResponse)
def estimator_profiles() -> ProfilesResponse:
    """
    Contract §7. Every key listed here is one `tier2_settings.resolve()` —
    the same resolution the Tier 2 call and its settings verification use —
    accepts, so an admin form backed by this cannot save a key the engines
    cannot run:

      - `slicerPrinterIds`: printer models with a definition + 0.4 mm
        variant on disk (what slicer-service's `resolve_printer_profile`
        needs) whose machine class has a seed record.
      - `estimatorProfileKeys`: Tier 1 is stateless — it takes kinematics
        from the request — so a key "resolves" for Tier 1 exactly when its
        machine-class seed does. Same list; `machineClassByPrinter` says
        which seed each printer borrows (today every printer borrows
        julia_250's, per slicer-service's MACHINE_CLASS_MAP).
      - `qualityProfileKeys`: tiers with a REAL seed file. 'low' resolves on
        the slicer but silently uses normal.json's speeds, so it is omitted.
      - `materialKeys`: bare keys that resolve to a material file by
        slicer-service's filename rules (issue #248's half-prefixed
        `fracktal_<key>` shape never appears here).
    """
    printers: list[str] = []
    by_printer: dict[str, str] = {}
    tiers: list[str] = []
    materials: list[str] = []
    try:
        tiers = tier2.quality_tiers_with_seed()
        for pid in tier2.printer_ids():
            mclass = tier2.machine_class_for(pid)
            try:
                tier2.load_seed(mclass, "normal")
            except tier2.Tier2CatalogUnavailable:
                continue
            printers.append(pid)
            by_printer[pid] = mclass
        materials = tier2.material_keys()
    except tier2.Tier2CatalogUnavailable as exc:
        logger.warning("profile catalogue unavailable: %s", exc)
    return ProfilesResponse(
        slicerPrinterIds=printers,
        estimatorProfileKeys=list(printers),
        qualityProfileKeys=tiers,
        materialKeys=materials,
        slicerHealthy=slicer.healthy(),
        machineClassByPrinter=by_printer,
    )


# ------------------------------------------------------- calibration (FC-7)
#
# NOT part of `contracts/estimate.md`. The contract deliberately passes
# calibration coefficients IN with every estimate so a Tier 1 answer is
# reproducible from its own recorded inputs, and `/estimate` never consults
# the store below. These two endpoints are the other half of FC-7's loop:
# somewhere to accumulate labelled `(geometry, parameters) -> (time, mass)`
# samples and to read back the fit they imply, so the backend can put those
# coefficients into the next request.
#
# Real Tier 2 slices feed this store automatically (`_log_calibration_sample`):
# every verified slice is stored next to what Tier 1 estimates for the same
# mesh at the settings the slicer actually applied. POST below remains for
# shop-floor actuals.


@app.post("/calibration/samples")
async def add_calibration_sample(sample: dict) -> dict:
    try:
        row = CalibrationSample(
            machine_key=str(sample["machineKey"]),
            material_key=str(sample["materialKey"]),
            model_time_s=float(sample["modelTimeSeconds"]),
            actual_time_s=float(sample["actualTimeSeconds"]),
            model_mass_g=float(sample["modelMassGrams"]),
            actual_mass_g=float(sample["actualMassGrams"]),
            height_mm=float(sample["heightMm"]),
            volume_mm3=float(sample["volumeMm3"]),
            geometry_hash=str(sample.get("geometryHash", "")),
        )
    except (KeyError, TypeError, ValueError) as exc:
        raise HTTPException(status_code=400, detail=f"bad calibration sample: {exc}") from exc
    await async_submit_sample(row)
    return {"stored": True}


@app.get("/calibration/{machine_key}/{material_key}")
async def calibration_fit(machine_key: str, material_key: str) -> dict:
    cal = await get_calibration_fit_async(machine_key, material_key)
    return {
        "machineKey": machine_key,
        "materialKey": material_key,
        "samples": cal.samples,
        "applied": cal.is_fitted,
        "timeA": cal.time_a,
        "timeB": cal.time_b,
        "massA": cal.mass_a,
        "residualPercent": cal.residual_percent,
        "rawModelBiasPercent": 0.0, # Not easily computable without loading all samples, removed from response effectively
        "envelope": {
            "maxHeightMm": cal.envelope.max_height_mm,
            "maxVolumeMm3": cal.envelope.max_volume_mm3,
        },
    }


# --------------------------------------------------------------- file intake


def _materialise(req: EstimateRequest, upload_path: Optional[str]) -> str:
    """Resolve the request's mesh to a path on disk."""
    if upload_path:
        return upload_path
    ref = req.fileRef
    if not ref:
        raise HTTPException(
            status_code=400,
            detail="no mesh supplied — send `fileRef` or a multipart `file`",
        )
    if ref.startswith(("http://", "https://")):
        try:
            import httpx

            with httpx.stream("GET", ref, timeout=req.timeoutMs / 1000.0) as r:
                r.raise_for_status()
                suffix = "." + (req.fileFormat or "stl")
                fd, path = tempfile.mkstemp(suffix=suffix)
                size = 0
                with os.fdopen(fd, "wb") as fh:
                    for chunk in r.iter_bytes():
                        size += len(chunk)
                        if size > MAX_UPLOAD_BYTES:
                            raise HTTPException(
                                status_code=413,
                                detail=f"mesh exceeds {MAX_UPLOAD_BYTES} bytes",
                            )
                        fh.write(chunk)
            return path
        except HTTPException:
            raise
        except Exception as exc:  # noqa: BLE001 - surfaced to the caller as 400
            raise HTTPException(
                status_code=400, detail=f"could not fetch fileRef: {exc}"
            ) from exc
    if ALLOW_LOCAL_FILEREF and os.path.isfile(ref):
        return ref
    raise HTTPException(
        status_code=400,
        detail="fileRef must be an http(s) URL (local paths need "
        "ESTIMATOR_ALLOW_LOCAL_FILEREF=1)",
    )


# ------------------------------------------------------------------ estimating


def _run_estimator(req: EstimateRequest, mesh, summary: dict) -> tuple[EstimateOut, list[str]]:
    """Tier 1. Dispatches on process: layer profile for FDM, §4.2 for the rest."""
    warnings: list[str] = list(summary.get("_warnings", []))
    params = req.parameters.model_dump(exclude_none=True)
    machine = req.machine.model_dump(exclude_none=True)
    machine["speeds"] = req.machine.speeds.model_dump(exclude_none=True)
    material = req.material.model_dump(exclude_none=True)

    if req.process in VOLUME_PROCESSES:
        vr = estimate_volume_path(req.process, summary, params, machine, req.quantity)
        warnings.extend(vr.warnings)
        return (
            EstimateOut(
                printTimeSeconds=None,
                layers=vr.layers,
                partVolumeMm3=vr.part_volume_mm3,
                supportVolumeMm3=None,
                massGrams=None,
                supportMassGrams=None,
                buildSharePercent=vr.build_share_percent,
                partsPerBuild=vr.parts_per_build,
                estimatedMachineTimeSeconds=vr.estimated_machine_time_s,
                timeByFeature=None,
                volumeByFeature=None,
            ),
            warnings,
        )

    s = build_fdm_settings(params, machine, material)
    zs = layer_heights(summary["heightMm"], s.layer_h, s.initial_layer_h)
    # `mode` does NOT switch plane sampling on and off: research §7.2
    # amendment 1 dropped sampling outright ("every layer is cheap once
    # slicing is vectorised, and skin/support recursions need every layer
    # anyway"). Both modes section every layer. What it does control is the
    # contour simplification tolerance — `fast` uses a twentieth of a line
    # width, which cannot move a path length by more than ~0.05 % but
    # roughly halves the work on a high-triangle curved part (measured:
    # 10.9 s -> 5.6 s on the corpus's 327k sphere).
    tolerance = (s.line_width / 20.0) if req.mode == "fast" else SIMPLIFY_TOLERANCE_MM
    lp = compute_layer_profile(mesh, zs, simplify_tolerance=tolerance)
    stats = lp.stats
    if stats.open_dropped:
        warnings.append(
            f"{stats.open_dropped} open contour(s) could not be stitched and were "
            "dropped — the section profile is incomplete"
        )
    if stats.forced_closed:
        warnings.append(
            f"{stats.forced_closed} contour(s) were force-closed after the "
            "stitching ladder — treat the estimate as provisional"
        )

    try:
        fr = estimate_fdm(lp, s, mesh_volume_mm3=summary["volumeMm3"])
    except shapely.errors.GEOSException as exc:
        # #286: a stitched section can be topologically invalid (a hole
        # touching its shell, a self-touching ring) and GEOS then refuses a
        # wall offset or support intersection. Repair every layer once and
        # retry; if that still fails, answer a clear 422, never a bare 500.
        logger.warning("Tier 1 hit invalid section geometry (%s); repairing with make_valid", exc)
        repaired = dataclasses.replace(
            lp, polygons=[to_multipolygon(shapely.make_valid(p)) for p in lp.polygons]
        )
        try:
            fr = estimate_fdm(repaired, s, mesh_volume_mm3=summary["volumeMm3"])
        except shapely.errors.GEOSException as exc2:
            logger.exception("Tier 1 geometry still invalid after make_valid")
            raise HTTPException(
                status_code=422,
                detail=f"mesh cross-sections are topologically invalid and could not be repaired: {exc2}",
            ) from exc2
        warnings.append(
            "invalid section geometry was repaired (make_valid) before estimating "
            "— treat the estimate as provisional"
        )
    warnings.extend(fr.warnings)

    cal = Calibration.from_request(
        req.calibration.model_dump() if req.calibration else None
    )
    time_s = cal.apply_time(fr.print_time_s)

    density = s.density_g_cm3 / 1000.0
    waste = 1.0 + s.waste_factor
    mass = cal.apply_mass(fr.part_volume_mm3 * density * waste)
    support_mass = cal.apply_mass(fr.volume_support_mm3 * density * waste)

    # Time is calibrated as a whole; the per-feature split is reported at the
    # same scale so the parts still sum to the total.
    scale = time_s / fr.print_time_s if fr.print_time_s > 0 else 1.0
    return (
        EstimateOut(
            printTimeSeconds=time_s,
            layers=fr.layers,
            partVolumeMm3=fr.part_volume_mm3,
            supportVolumeMm3=fr.volume_support_mm3,
            massGrams=mass,
            supportMassGrams=support_mass,
            buildSharePercent=None,
            partsPerBuild=None,
            estimatedMachineTimeSeconds=None,
            timeByFeature={
                "wall": fr.time_wall_s * scale,
                "skin": fr.time_skin_s * scale,
                "infill": fr.time_infill_s * scale,
                "support": fr.time_support_s * scale,
                "travel": (fr.time_travel_s + fr.time_retract_s) * scale,
                "adhesion": fr.time_adhesion_s * scale,
            },
            volumeByFeature={
                "wall": fr.volume_wall_mm3,
                "skin": fr.volume_skin_mm3,
                "infill": fr.volume_infill_mm3,
                "adhesion": fr.volume_adhesion_mm3,
                "support": fr.volume_support_mm3,
            },
        ),
        warnings,
    )


@app.post("/estimate", response_model=EstimateResponse)
async def estimate(
    request: Request,
    background_tasks: BackgroundTasks,
    file: Optional[UploadFile] = File(default=None),
    payload: Optional[str] = Form(default=None),
) -> EstimateResponse:
    """
    `POST /estimate`.

    Accepts either a JSON body (with `fileRef`) or `multipart/form-data` with
    a `file` part and the same JSON as a `payload` field.
    """
    started = time.perf_counter()

    if file is not None:
        if payload is None:
            raise HTTPException(
                status_code=400,
                detail="multipart form must carry the request JSON in `payload`",
            )
        try:
            body = json.loads(payload)
        except json.JSONDecodeError as exc:
            raise HTTPException(status_code=400, detail=f"bad payload JSON: {exc}") from exc
    else:
        try:
            body = await request.json()
        except Exception as exc:  # noqa: BLE001
            raise HTTPException(status_code=400, detail=f"bad JSON body: {exc}") from exc

    try:
        req = EstimateRequest.model_validate(body)
    except Exception as exc:  # pydantic ValidationError
        raise HTTPException(status_code=400, detail=_format_validation(exc)) from exc

    upload_path = None
    tmp_to_clean: list[str] = []
    if file is not None:
        suffix = os.path.splitext(file.filename or "")[1] or ".stl"
        fd, upload_path = tempfile.mkstemp(suffix=suffix)
        size = 0
        with os.fdopen(fd, "wb") as fh:
            while chunk := await file.read(1024 * 1024):
                size += len(chunk)
                if size > MAX_UPLOAD_BYTES:
                    os.unlink(upload_path)
                    raise HTTPException(
                        status_code=413, detail=f"mesh exceeds {MAX_UPLOAD_BYTES} bytes"
                    )
                fh.write(chunk)
        tmp_to_clean.append(upload_path)

    try:
        path = _materialise(req, upload_path)
        if path not in tmp_to_clean and path != req.fileRef:
            tmp_to_clean.append(path)
        # Off the event loop: a Tier 2 call can legitimately wait minutes on
        # CuraEngine, and Tier 1 on a large mesh is seconds of CPU. Inline,
        # either one would stall /health for the whole duration.
        bg_actions = []
        resp = await asyncio.to_thread(_estimate_from_path, req, path, started, bg_actions)
        for action, data in bg_actions:
            if action == "sample":
                background_tasks.add_task(async_submit_sample, data)
            elif action == "alert":
                background_tasks.add_task(async_submit_alert, data)
        return resp
    finally:
        for p in tmp_to_clean:
            try:
                os.unlink(p)
            except OSError:
                pass


def _format_validation(exc: Exception) -> str:
    errors = getattr(exc, "errors", None)
    if not callable(errors):
        return str(exc)
    bits = []
    for e in errors():
        loc = ".".join(str(x) for x in e.get("loc", ()))
        bits.append(f"{loc}: {e.get('msg')}")
    return "; ".join(bits)


def _estimate_from_path(req: EstimateRequest, path: str, started: float, bg_actions: list) -> EstimateResponse:
    try:
        raw = geo.load_mesh(path)
    except geo.MeshUnusableError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc

    mesh = geo.apply_scale(raw, geo.scale_factor(req.scale.model_dump()))
    if geo.ENABLE_MESH_BOUNDED_REPAIR and not mesh.is_watertight:
        repaired = geo.attempt_bounded_repair(mesh)
        if repaired is not None:
            mesh = repaired
    # Gate and key on the CHEAP facts first. The full summary includes a
    # convex hull and an oriented bounding box (~3 s on a 327k-triangle
    # mesh); computing it before the cache lookup made a cache hit on that
    # part cost 7.9 s, which defeats the cache.
    try:
        geo.check_feasibility(
            {"triangleCount": int(len(mesh.faces)), "isWatertight": bool(mesh.is_watertight)},
            mesh=mesh,
        )
    except geo.MeshTooComplexError as exc:
        raise HTTPException(status_code=413, detail=str(exc)) from exc
    geometry_hash = geo.geometry_hash(mesh)

    machine_block = req.machine.model_dump(exclude_none=True)
    machine_block["speeds"] = req.machine.speeds.model_dump(exclude_none=True)
    key = cache_key(
        geometry_hash=geometry_hash,
        scale=req.scale.model_dump(),
        orientation=req.orientation.model_dump(),
        parameters=req.parameters.model_dump(exclude_none=True),
        machine=machine_block,
        material_key=req.material.slicerMaterialKey or req.material.materialId or "",
        process=req.process,
        mode=req.mode,
        backend=req.backend,
        engine_version=ENGINE_VERSION,
        calibration=req.calibration.model_dump() if req.calibration else None,
        material_params={"densityGCm3": req.material.densityGCm3, "wasteFactor": req.material.wasteFactor},
    )
    cached = result_cache.get(key)
    if cached is not None:
        hit = cached.model_copy(deep=True)
        hit.cacheHit = True
        hit.computeMs = (time.perf_counter() - started) * 1000.0
        return hit

    summary = geo.geometry_summary(mesh)

    source = "estimator"
    fallback = None
    settings_echo = None
    estimate_out: Optional[EstimateOut] = None
    warnings: list[str] = []

    if req.process == "fdm" and req.backend in ("slicer", "auto"):
        try:
            estimate_out, settings_echo, warnings = _tier2(req, mesh, summary, geometry_hash, bg_actions)
            source = "slicer"
        except SettingsDivergence as exc:
            # Contract §5/§6: a pricing-relevant divergence fails the request
            # in BOTH modes. Falling back to Tier 1 here would price the
            # requested settings while the configuration the caller holds is
            # one Tier 2 cannot run — the alert is the point.
            return JSONResponse(status_code=409, content=exc.body())
        except tier2.Tier2RequestError as exc:
            if req.backend == "slicer":
                # The call itself cannot be expressed as a slice — a bug in
                # the caller's configuration, not an outage.
                raise HTTPException(status_code=400, detail=str(exc)) from exc
            fallback = SlicerUnavailable(str(exc), reason="error", retryable=False).as_fallback()
            logger.warning("Tier 2 request invalid, falling back to Tier 1: %s", exc)
        except SlicerUnavailable as exc:
            if req.backend == "slicer":
                # Contract §6: 503 when Tier 2 was demanded and is
                # unavailable, 504 when it timed out.
                raise HTTPException(status_code=exc.http_status, detail=exc.detail) from exc
            fallback = exc.as_fallback()
            logger.warning("Tier 2 unavailable (%s), falling back to Tier 1: %s", exc.reason, exc)

    if estimate_out is None:
        if req.process != "fdm":
            tier1_req, fallback_note = req, None
        elif fallback is not None:
            tier1_req, fallback_note = _fallback_request(req)
        else:
            tier1_req, fallback_note = _tier1_request(req)
        estimate_out, warnings = _run_estimator(tier1_req, mesh, summary)
        if fallback_note:
            warnings = list(warnings) + [fallback_note]

    cal = Calibration.from_request(
        req.calibration.model_dump() if req.calibration else None
    )
    confidence = cal.confidence(
        height_mm=summary["heightMm"],
        volume_mm3=summary["volumeMm3"],
        source=source,
        volume_path=req.process in VOLUME_PROCESSES,
    )
    confidence["warnings"] = list(confidence["warnings"]) + warnings
    if summary.get("unitWarning"):
        confidence["warnings"].append(summary["unitWarning"])
    if source == "estimator" and req.process == "fdm" and not cal.is_fitted:
        # §7.2's uncalibrated bands are asymmetric: mass is much tighter than
        # time. Say so rather than let one number stand for both.
        confidence["warnings"].append(
            f"uncalibrated: mass band is ±{UNCALIBRATED_MASS_ERROR_PERCENT:g}%, "
            f"time band is ±{confidence['expectedErrorPercent']:g}%"
        )

    response = EstimateResponse(
        geometry=GeometryOut(**{k: v for k, v in summary.items() if not k.startswith("_")}),
        estimate=estimate_out,
        source=source,
        fallback=fallback,
        confidence=ConfidenceOut(**confidence),
        settingsEcho=settings_echo,
        engineVersion=ENGINE_VERSION,
        computeMs=(time.perf_counter() - started) * 1000.0,
        cacheHit=False,
    )
    # A fallback answer is NOT cached. Contract §4 obliges the caller to
    # retry a fallback asynchronously; serving that retry the cached
    # fallback for the next hour would turn a brief outage back into the
    # permanent degradation G-5 describes.
    if fallback is None:
        result_cache.put(key, response)
    return response


# --------------------------------------------------------------------- Tier 2


class SettingsDivergence(Exception):
    """Contract §5: a pricing-relevant setting was not (or would not be)
    applied by Tier 2. Becomes a 409."""

    def __init__(self, divergences: list[dict], stage: str):
        super().__init__(f"{len(divergences)} settings divergence(s) at {stage}")
        self.divergences = divergences
        self.stage = stage

    def body(self) -> dict:
        blocking = [d for d in self.divergences if d.get("pricingRelevant")]
        keys = ", ".join(sorted({d["key"] for d in blocking}))
        return {
            "detail": (
                f"settings verification failed ({self.stage}): Tier 2 would not run "
                f"the requested {keys} — do not price this; fix the machine/material "
                "configuration (contracts/estimate.md §5)"
            ),
            "settingsEcho": {"verified": False, "divergences": self.divergences},
        }


def _grounded_stl(mesh) -> str:
    """
    The scaled mesh, translated so its bounding box starts at (0, 0, 0), as a
    temp STL for slicer-service.

    Two reasons it cannot just forward the uploaded file:
      - `scale` is applied here (contract §2.1); the file on disk is still in
        the caller's units, so an inch part would slice 25.4x small.
      - slicer-service only re-grounds a mesh when it rotates it
        (`slicer._rotate_stl`). Verified on the real service: a 10 mm cube
        centred on the origin slices as 24 layers / 195 s / 361 mm³ — only
        the half above z = 0 — versus 49 layers / 358 s / 603 mm³ grounded.
        X/Y are grounded too for the same reason `_rotate_stl` does it
        (`machine_center_is_zero` is false).
    """
    m = mesh.copy()
    m.apply_translation(-m.bounds[0])
    fd, path = tempfile.mkstemp(suffix=".stl", prefix="estimator_t2_")
    os.close(fd)
    m.export(path, file_type="stl")
    return path


def _request_at_plan(
    req: EstimateRequest, plan: "tier2.Tier2Plan", *, keep_calibration: bool
) -> EstimateRequest:
    """`req` re-expressed at the settings the Tier 2 plan applies (the FC-1
    machine-class record + material overrides), as a Tier 1 request."""
    params, machine = tier2.shadow_blocks(plan, req)
    machine["primeSpeedMmS"] = round(machine["retractionSpeedMmS"] * 0.75, 3)
    body = req.model_dump(exclude_none=True)
    body.update(parameters=params, machine=machine, backend="estimator")
    if not keep_calibration:
        body.pop("calibration", None)
    return EstimateRequest.model_validate(body)


def _shadow_tier1(req: EstimateRequest, plan: "tier2.Tier2Plan", mesh, summary: dict) -> Optional[EstimateOut]:
    """
    Tier 1 at the settings Tier 2 actually applied, uncalibrated — the
    `model_*` half of a calibration sample and the reference for the
    post-slice infill check. Never allowed to fail the response.
    """
    try:
        shadow_req = _request_at_plan(req, plan, keep_calibration=False)
        out, _w = _run_estimator(shadow_req, mesh, summary)
        return out
    except Exception:  # noqa: BLE001 - a shadow failure must not fail a real slice
        logger.exception("Tier 1 shadow estimate failed; calibration sample skipped")
        return None


def _fallback_request(req: EstimateRequest) -> tuple[EstimateRequest, Optional[str]]:
    """
    The Tier 1 request an `auto` FDM fallback runs.

    Contract §2 lets a caller leave `wallCount`/`topLayers`/speeds/... unset,
    and `apps/backend` has to today: those values live only in the FC-1
    machine-class record slicer-service applies, with no admin-owned copy
    (see `tier2_settings` module docstring). Tier 1 on the raw request then
    models 0 walls, 0 skin and stock speeds — measured on a 30 mm cube:
    1609 s / 5927 mm3 vs 2763 s / 9733 mm3 at the seed values, -42 % time
    and -39 % material. A fallback that far under the slice it replaces
    breaks contract §4's premise (the caller's margin buffer is ~10 %) and
    makes the §4 reconciliation compare two different jobs.

    So when the Tier 2 plan still resolves (slicer down / timed out / bad
    output — the plan is pure and needs no network), the fallback models the
    job Tier 2 would have run. Explicit request values already equal the
    applied ones, else resolve() would have 409'd before slicing. Keeps the
    request's calibration (this is a priced answer, not a sample). When the
    plan itself cannot resolve (unknown printer/material — a configuration
    error, `retryable=false`), the raw request is used and a warning says so.
    """
    try:
        plan = tier2.resolve(req)
    except (tier2.Tier2RequestError, tier2.Tier2CatalogUnavailable) as exc:
        return req, f"fallback modelled on the request as sent (Tier 2 plan did not resolve: {exc})"
    if plan.blocking:  # unreachable via _tier2 (it 409s first); defensive
        return req, "fallback modelled on the request as sent (Tier 2 plan diverges)"
    try:
        return _request_at_plan(req, plan, keep_calibration=True), (
            "fallback modelled at the settings Tier 2 would have applied "
            f"({plan.machine_class}/{plan.quality_tier} machine-class record)"
        )
    except Exception as exc:  # noqa: BLE001 - never fail the fallback itself
        logger.exception("could not build the plan-settings fallback request")
        return req, f"fallback modelled on the request as sent ({exc})"


def _tier1_request(req: EstimateRequest) -> tuple[EstimateRequest, Optional[str]]:
    """
    The request a Tier 1-only (`backend=estimator`) FDM call runs (#285).

    Same gap `_fallback_request` closes, on the path it didn't cover: the
    backend never sends wallCount/topLayers/speeds, and Tier 1 on the raw
    request models 0 walls and 0 skin (measured on 20 real parts: -50 %
    time, -54 % material vs the production slicer). Every setting the
    caller left unset comes from the FC-1 machine-class record the Tier 2
    plan resolves; explicit request values still win, because unlike the
    fallback path nothing here has checked them against the record.
    """
    try:
        plan = tier2.resolve(req)
        at_plan = _request_at_plan(req, plan, keep_calibration=True)
    except Exception as exc:  # noqa: BLE001 - an unresolvable plan must not fail Tier 1
        return req, (
            f"no machine-class record resolved ({exc}); unset walls/skin/speeds "
            "fall back to 0 or stock values and the estimate is unreliable"
        )
    body = at_plan.model_dump(exclude_none=True)
    explicit_params = req.parameters.model_dump(exclude_none=True)
    explicit_machine = req.machine.model_dump(exclude_none=True)
    explicit_speeds = explicit_machine.pop("speeds", None) or {}
    body["parameters"].update(explicit_params)
    speeds = dict(body["machine"].get("speeds") or {})
    speeds.update(explicit_speeds)
    body["machine"].update(explicit_machine)
    body["machine"]["speeds"] = speeds
    return EstimateRequest.model_validate(body), (
        f"unset settings taken from the {plan.machine_class}/{plan.quality_tier} machine-class record"
    )


def _log_calibration_sample(
    req: EstimateRequest,
    plan: "tier2.Tier2Plan",
    shadow: EstimateOut,
    measured: EstimateOut,
    summary: dict,
    geometry_hash: str,
    bg_actions: list,
) -> None:
    """FC-7's real data path: Tier 2 (measured) vs Tier 1 (model), same mesh,
    same applied settings. Mass is part + support on both sides so the fit
    sees like with like."""
    try:
        sample = CalibrationSample(
            machine_key=req.machine.estimatorProfileKey or plan.form["printerId"],
            material_key=plan.material.normalized_key if plan.material else plan.form["materialKey"],
            model_time_s=float(shadow.printTimeSeconds or 0.0),
            actual_time_s=float(measured.printTimeSeconds or 0.0),
            model_mass_g=float((shadow.massGrams or 0.0) + (shadow.supportMassGrams or 0.0)),
            actual_mass_g=float((measured.massGrams or 0.0) + (measured.supportMassGrams or 0.0)),
            height_mm=float(summary["heightMm"]),
            volume_mm3=float(summary["volumeMm3"]),
            geometry_hash=geometry_hash,
            settings_hash=plan.settings_hash(),
            source="tier2",
        )
        bg_actions.append(("sample", sample))

        cal = Calibration.from_request(req.calibration.model_dump() if req.calibration else None)
        conf = cal.confidence(sample.height_mm, sample.volume_mm3, "estimator", False)
        band = conf["expectedErrorPercent"]

        t_model = cal.apply_time(sample.model_time_s)
        t_act = sample.actual_time_s
        m_model = cal.apply_mass(sample.model_mass_g)
        m_act = sample.actual_mass_g

        t_delta = (t_model - t_act) / t_act * 100.0 if t_act > 0 else 0.0
        m_delta = (m_model - m_act) / m_act * 100.0 if m_act > 0 else 0.0

        t_out = abs(t_delta) > band
        m_out = abs(m_delta) > band

        if t_out or m_out:
            reasons = []
            if t_out:
                reasons.append(f"time difference of {abs(t_delta):.1f}% exceeds the {band}% band")
            if m_out:
                reasons.append(f"mass difference of {abs(m_delta):.1f}% exceeds the {band}% band")
            
            alert_payload = {
                "machine_key": sample.machine_key,
                "material_key": sample.material_key,
                "geometry_hash": sample.geometry_hash,
                "settings_hash": sample.settings_hash,
                "time_delta_percent": t_delta,
                "mass_delta_percent": m_delta,
                "expected_error_band": band,
                "time_is_out": t_out,
                "mass_is_out": m_out,
                "reason": " and ".join(reasons),
                "estimator_version": ENGINE_VERSION,
            }
            bg_actions.append(("alert", alert_payload))

    except Exception:  # noqa: BLE001 - logging a sample must not fail a slice
        logger.exception("could not prepare Tier 2 calibration sample or alert")


def _tier2(req: EstimateRequest, mesh, summary: dict, geometry_hash: str, bg_actions: list):
    """
    One real Tier 2 estimate: resolve + verify the settings, slice, verify
    the output, map it onto the contract, log the calibration sample.

    Raises `SlicerUnavailable` (-> fallback / 503 / 504),
    `tier2.Tier2RequestError` (-> fallback / 400) or `SettingsDivergence`
    (-> 409).
    """
    if not slicer.base_url:
        raise SlicerUnavailable(
            "no SLICER_SERVICE_URL configured", reason="unavailable", retryable=False
        )
    try:
        plan = tier2.resolve(req)
    except tier2.Tier2CatalogUnavailable as exc:
        raise SlicerUnavailable(
            f"cannot verify Tier 2 settings: {exc}", reason="error", retryable=False
        ) from exc
    if plan.blocking:
        raise SettingsDivergence(plan.divergences, stage="before slicing")

    stl_path = _grounded_stl(mesh)
    try:
        result = slicer.slice(stl_path, plan.form, timeout_s=req.timeoutMs / 1000.0)
    finally:
        try:
            os.unlink(stl_path)
        except OSError:
            pass

    s = result.slicer
    shadow = _shadow_tier1(req, plan, mesh, summary)
    shadow_infill = (shadow.volumeByFeature or {}).get("infill") if shadow else None
    observed = tier2.observe(plan, s, float(summary["heightMm"]), shadow_infill)
    divergences = plan.divergences + observed
    if any(d.get("pricingRelevant") for d in observed):
        raise SettingsDivergence(divergences, stage="after slicing")

    startup = float(req.machine.startupTimeS or 0.0)
    slice_time = float(s["printTimeSeconds"])
    support_v = float(s["supportVolumeMm3"])
    part_v = max(float(s["filamentVolumeMm3"]) - support_v, 0.0)
    density = float(req.material.densityGCm3) / 1000.0
    waste = 1.0 + float(req.material.wasteFactor or 0.0)

    # slicer-service's per-type times are distance / modal feedrate from the
    # G-code (no acceleration), so they do not sum to CuraEngine's own total.
    # Scaled onto it so the parts add up, the same way Tier 1 scales its
    # split onto the calibrated total. Skin is inside `wall` and travel inside
    # the feature it serves — slicer-service does not separate them.
    raw = {
        "wall": float(s.get("wallTimeS") or 0.0),
        "infill": float(s.get("infillTimeS") or 0.0),
        "support": float(s.get("supportTimeS") or 0.0),
        "adhesion": float(s.get("skirtTimeS") or 0.0),
    }
    total_raw = sum(raw.values())
    k = slice_time / total_raw if total_raw > 0 else 0.0

    measured = EstimateOut(
        # Same semantics as Tier 1, which adds machine.startupTimeS.
        printTimeSeconds=slice_time + startup,
        layers=int(s["layers"]),
        partVolumeMm3=part_v,
        supportVolumeMm3=support_v,
        massGrams=part_v * density * waste,
        supportMassGrams=support_v * density * waste,
        buildSharePercent=None,
        partsPerBuild=None,
        estimatedMachineTimeSeconds=None,
        timeByFeature={f: v * k for f, v in raw.items()} if total_raw > 0 else None,
        # `wall` is the slicer's shell bucket: walls + skin + skirt/brim.
        volumeByFeature={
            "wall": float(s["shellVolumeMm3"]),
            "infill": float(s["infillVolumeMm3"]),
            "support": support_v,
        },
    )

    warnings: list[str] = []
    if shadow is not None:
        _log_calibration_sample(req, plan, shadow, measured, summary, geometry_hash, bg_actions)
    else:
        warnings.append("Tier 1 shadow estimate failed — no calibration sample logged, infill not cross-checked")

    echo = SettingsEchoOut(verified=not divergences, divergences=divergences)
    return measured, echo, warnings


if __name__ == "__main__":  # pragma: no cover
    import uvicorn

    uvicorn.run(app, host="0.0.0.0", port=int(os.environ.get("PORT", 8003)))
