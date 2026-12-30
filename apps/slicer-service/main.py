import asyncio
import glob
import logging
import os
import tempfile
import time
from contextlib import asynccontextmanager
from typing import Optional
from fastapi import FastAPI, UploadFile, File, Form, HTTPException, Request
from fastapi.responses import JSONResponse
from fastapi.middleware.cors import CORSMiddleware
from models import GeometryOutput, AnalyzeResponse
from cura_command import CURA_ENGINE_BIN
from slicer import slice_object
from geometry import (
    load_mesh,
    analyze_geometry_from_mesh,
    parse_print_statistics,
    check_slicing_feasibility,
    attempt_bounded_repair,
    ENABLE_MESH_BOUNDED_REPAIR,
    MeshTooComplexError,
    SupportComplexityError,
    TOO_COMPLEX_MESSAGE,
    get_mesh_gate_config,
    classify_mesh_complexity,
    COMPLEXITY_NORMAL,
    COMPLEXITY_HIGH,
    COMPLEXITY_REJECTED,
)
from materials import load_material
from profiles import resolve_printer_profile
import storage_source
from storage_source import (
    StorageObjectMissing,
    StorageObjectTooLarge,
    StorageUnavailable,
    is_valid_storage_key,
)

logger = logging.getLogger("uvicorn")

# --- Startup temp-file sweep (crash-cleanup mitigation) -------------------
#
# Every temp-file cleanup path in this service (uploaded STL, rotated-STL
# copy, gcode file, flattened printer/extruder def files) lives in
# try/finally, which never runs on a hard crash (SIGKILL/OOM — the exact
# failure mode this service has genuinely hit in production, 2026-08-19).
# Repeated crashes leak one of each per crashed request, accumulating disk
# debris across restarts.
#
# This sweep runs exactly once, at process startup, before this process has
# served a single request — anything matching these service-specific
# prefixes that already exists at that moment cannot belong to an in-flight
# request of THIS process (it has none yet), so deleting it can't race a
# live slice. The prefixes below are unique to this service (not "tmp",
# which could collide with unrelated system temp files); each mkstemp()
# call that creates one of these file kinds now uses the matching prefix
# (see slicer.py, def_json_resolver.py, and analyze_file() below).
_TEMP_FILE_SWEEP_PATTERNS = [
    "slicer_upload_*.stl",
    "slicer_rotated_*.stl",
    "slicer_gcode_*.gcode",
    "temp_printer_*.def.json",
    "temp_extruder_*.def.json",
]
# Well past the 60s slice timeout — only matters as extra insurance
# against a fast hot-reload racing a still-finishing prior process on a
# shared temp dir; this service runs as a single instance today, so no
# other concurrently-running copy of it should ever be sharing this
# directory in the first place.
_TEMP_FILE_SWEEP_MIN_AGE_SECONDS = 600


def _cleanup_stale_temp_files(max_age_seconds: int = _TEMP_FILE_SWEEP_MIN_AGE_SECONDS) -> None:
    tmp_dir = tempfile.gettempdir()
    now = time.time()
    removed = 0
    for pattern in _TEMP_FILE_SWEEP_PATTERNS:
        for path in glob.glob(os.path.join(tmp_dir, pattern)):
            try:
                age = now - os.path.getmtime(path)
                if age >= max_age_seconds:
                    os.remove(path)
                    removed += 1
            except OSError:
                pass
    if removed:
        logger.info("Startup cleanup: removed %d stale temp file(s) from %s", removed, tmp_dir)


@asynccontextmanager
async def lifespan(app: FastAPI):
    _cleanup_stale_temp_files()
    yield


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
    sentry_sdk.set_tag("service", os.getenv("K_SERVICE", "slicer-service"))

app = FastAPI(lifespan=lifespan)

# No size cap existed here at all previously — an unbounded stream could
# fill disk with a temp file of arbitrary size. Matches apps/dfm/main.py's
# and apps/backend/upload.py's/dfm.py's cap (50MB, decimal; originally
# Supabase's bucket file_size_limit, kept as the product limit) — see upload.py.
MAX_UPLOAD_BYTES = 50 * 1000 * 1000  # 50MB

# A "successful" (exit 0) CuraEngine slice with near-zero output is still a
# failure in every way that matters — the one specific known trigger (a
# rotated mesh landing outside the printable bed region) is already fixed
# in slicer.py's _rotate_stl(), but nothing general catches any OTHER cause
# of the same "exit 0, empty G-code" shape. A real, even tiny, printable
# part's print time and filament volume are never this low — a single
# retraction/prime move alone typically exceeds both floors — so these
# thresholds should never trigger on genuine output, only on empty/failed
# geometry silently reported as a success.
MIN_SANE_PRINT_TIME_S = 1
MIN_SANE_FILAMENT_VOLUME_MM3 = 1.0

# CORS_ALLOWED_ORIGINS (comma-separated) makes this configurable for a real
# deployment, mirroring apps/backend/main.py's pattern — unset defaults to
# "*" so local dev (and today's internal-network-only deployments) keep
# working exactly as before.
_cors_env = os.getenv("CORS_ALLOWED_ORIGINS", "")
_cors_origins = [o.strip() for o in _cors_env.split(",") if o.strip()] or ["*"]

app.add_middleware(
    CORSMiddleware,
    allow_origins=_cors_origins,
    allow_methods=["*"],
    allow_headers=["*"],
)

@app.get("/health")
def health_check():
    # Probe the binary slicing actually runs (CURA_ENGINE_BIN -- the image
    # never puts CuraEngine on PATH), without spawning it on every ping.
    if not (os.path.isfile(CURA_ENGINE_BIN) and os.access(CURA_ENGINE_BIN, os.X_OK)):
        logger.error("Health check failed: CuraEngine not executable at %s", CURA_ENGINE_BIN)
        raise HTTPException(status_code=503, detail={"status": "unhealthy", "cura_engine": "unavailable"})
    return {"status": "ok", "cura_engine": "available"}

def _storage_error(status_code: int, error_code: str, message: str) -> JSONResponse:
    """A storageKey read that failed for a storage reason, not the slicer's:
    error_code tells the backend so (it routes the part to staff and does
    not count it as a slicer outage). `detail` stays a string, as for every
    other error here."""
    return JSONResponse(status_code=status_code, content={
        "error_code": error_code, "message": message, "detail": message,
    })


def _file_too_large(cfg, size_bytes: int) -> JSONResponse:
    message = f"File exceeds the {cfg.max_file_size_bytes // (1000 * 1000)}MB limit."
    return JSONResponse(status_code=413, content={
        "error_code": "FILE_TOO_LARGE",
        "message": message,
        "detail": message,
        "measured_values": {"file_size_bytes": size_bytes},
        "configured_limits": {"max_file_size_bytes": cfg.max_file_size_bytes},
        "complexity_classification": COMPLEXITY_REJECTED,
        "remediation": "Please compress or export the STL with coarser tolerances to reduce file size below 50MB.",
    })


@app.post("/analyze", response_model=AnalyzeResponse)
async def analyze_file(
    request: Request,
    # Exactly one of these two: the file's bytes, or (from the backend, for
    # files too big for one Cloud Run request) its key in the uploads bucket,
    # quote/<sha256>.stl or order/<sha256>.stl -- see storage_source.py.
    file: Optional[UploadFile] = File(None),
    storageKey: Optional[str] = Form(None),
    printerId: str = Form("Julia"),
    infillPercent: int = Form(20),
    layerHeight: float = Form(0.2),
    qualityType: str = Form("normal"),   # e.g. 'normal', 'high', 'ultra', 'low'
    supportEnabled: bool = Form(False),  # whether to enable support structures
    materialKey: str = Form(None),       # e.g. 'pla', 'abs', 'cf-nylon' — resolves density/diameter/temps from profiles/materials
    materialDensity: float = Form(None), # g/cm³ — explicit override for materials outside the library
    nozzleSizeMm: float = Form(None),    # mm — real Machine.nozzleSizeMm override; None keeps the static-file guess
    rotationXDeg: float = Form(0.0),     # degrees — mesh is physically rotated before slicing
    rotationYDeg: float = Form(0.0),     # e.g. from DFM's auto-orient best_orientation
    rotationZDeg: float = Form(0.0),     # composition order MUST match apps/dfm's Rz*Ry*Rx convention — see slicer.py's _rotate_stl()
):
    if file is not None and storageKey is not None:
        raise HTTPException(status_code=400, detail="Send either file or storageKey, not both.")
    if file is None and storageKey is None:
        raise HTTPException(status_code=422, detail="file or storageKey is required.")
    if storageKey is not None and not is_valid_storage_key(storageKey):
        # Only the backend's own model keys; never an arbitrary object.
        return _storage_error(400, "STORAGE_KEY_INVALID", "Invalid storageKey.")
    # What the logs call this file: the upload's name, or its storage key.
    source_name = storageKey if storageKey is not None else (file.filename or "")

    filename_lower = source_name.lower()
    if filename_lower.endswith(".3mf"):
        # Both file pickers (customer + internal) list .3mf as an accepted
        # upload type, and apps/backend's upload endpoint stores it
        # successfully — but real .3mf-to-STL conversion is a bigger
        # feature this service doesn't have yet. Rejecting it here with a
        # distinct, correctly-typed 415 (rather than falling through to the
        # generic 400 below) lets apps/backend's pricing endpoint surface a
        # clean "not supported yet" message instead of turning an
        # undifferentiated 400 into its own unconditional 500. Deliberate
        # scope choice, not a fix for 3MF support itself.
        raise HTTPException(
            status_code=415,
            detail="3MF files aren't supported yet — please upload an STL.",
        )
    if not filename_lower.endswith(".stl"):
        raise HTTPException(status_code=400, detail="Only STL files are supported")


    cfg = get_mesh_gate_config()

    content_length = request.headers.get("content-length")
    if content_length and content_length.isdigit() and int(content_length) > cfg.max_file_size_bytes:
        return _file_too_large(cfg, int(content_length))

    # Validate and resolve printer profile according to Task 1 whitelist and defaults.
    # Both resolvers raise ValueError/FileNotFoundError on a bad/unknown id — caught
    # here explicitly since this runs before the main try/except below, which only
    # covers slicing itself; left uncaught this was a raw 500 instead of a clean 400.
    try:
        resolved_profile = resolve_printer_profile(printerId)

        # Validate and resolve Fracktal material physical profile dynamically from XML
        raw_mat_key = materialKey or "fracktal_pla_175"
        material_profile = load_material(
            raw_mat_key,
            printer_id=resolved_profile.definition_filename.replace(".def.json", ""),
        )
            
    except (ValueError, FileNotFoundError) as e:
        raise HTTPException(status_code=400, detail=str(e))

    mat_extra_settings = material_profile.extra_settings

    effective_nozzle = nozzleSizeMm if (nozzleSizeMm and nozzleSizeMm > 0) else None
    effective_density = materialDensity if (materialDensity and materialDensity > 0) else material_profile.density_g_cm3
    fd, temp_path = tempfile.mkstemp(suffix=".stl", prefix="slicer_upload_")
    try:
        size = 0
        if storageKey is not None:
            # Streamed from the bucket to the temp file; the object's size is
            # checked against the same cap before a byte is read.
            try:
                with os.fdopen(fd, 'wb') as f:
                    size, _ = await asyncio.to_thread(
                        storage_source.fetch_to_file, storageKey, f, cfg.max_file_size_bytes
                    )
            except StorageObjectTooLarge as e:
                return _file_too_large(cfg, e.size_bytes)
            except StorageObjectMissing:
                return _storage_error(404, "STORAGE_OBJECT_MISSING", "No stored file under that storageKey.")
            except StorageUnavailable as e:
                # The cause (bucket, permission, outage) goes to the log only.
                logger.error("Could not read %s from storage: %s", storageKey, e)
                return _storage_error(503, "STORAGE_UNAVAILABLE", "Could not read the file from storage. Try again shortly.")
        else:
            with os.fdopen(fd, 'wb') as f:
                while chunk := await file.read(1024 * 1024):
                    size += len(chunk)
                    if size > cfg.max_file_size_bytes:
                        return _file_too_large(cfg, size)
                    f.write(chunk)

        # Pre-gate (FC-2 / issues #219, #203, #232):
        # 1. Load the STL safely with pre-load triangle cap protection
        # 2. Extract full geometry properties (triangles, vertices, bounding box, area, volume, watertightness, file size)
        # 3. Classify complexity and evaluate feasibility BEFORE invoking CuraEngine
        request_id = request.headers.get("x-request-id", "")
        geometry_data = {}
        support_analysis = None
        classification = COMPLEXITY_NORMAL
        try:
            mesh = load_mesh(temp_path, config=cfg)
            if ENABLE_MESH_BOUNDED_REPAIR and not mesh.is_watertight:
                repaired = attempt_bounded_repair(mesh, config=cfg)
                if repaired is not None:
                    mesh = repaired
            geometry_data = analyze_geometry_from_mesh(mesh, file_size_bytes=size)

            support_analysis = check_slicing_feasibility(
                geometry_data,
                support_enabled=supportEnabled,
                mesh=mesh,
                rotation_x_deg=float(rotationXDeg or 0.0),
                rotation_y_deg=float(rotationYDeg or 0.0),
                rotation_z_deg=float(rotationZDeg or 0.0),
                request_id=request_id,
                config=cfg,
            )

            classification = classify_mesh_complexity(
                geometry_data,
                support_analysis=support_analysis,
                file_size_bytes=size,
                config=cfg,
            )

            logger.info(
                "fc2_gate_evaluation request_id=%s file_name=%s triangles=%d vertices=%s "
                "file_size=%d is_watertight=%s classification=%s decision=allow reason=\"Pre-gate passed\"",
                request_id or "-",
                source_name or "-",
                geometry_data.get("triangleCount", 0),
                geometry_data.get("vertexCount", 0),
                size,
                geometry_data.get("isManifold", False),
                classification,
            )

        except SupportComplexityError as e:
            analysis = getattr(e, "analysis", {})
            decision = analysis.get("decision", "provisional")
            logger.info(
                "support_complexity_outcome request_id=%s decision=%s outcome=provisional "
                "cura_invoked=False slice_duration_s=0.00 score=%.2f triangles=%d "
                "boundary_edges=%d reason=\"%s\"",
                request_id or "-",
                decision,
                analysis.get("complexity_score", 0.0),
                analysis.get("triangle_count", geometry_data.get("triangleCount", 0)),
                analysis.get("overhang_boundary_edge_count", 0),
                analysis.get("reason", str(e)),
            )
            logger.info(
                "fc2_gate_evaluation request_id=%s file_name=%s triangles=%d file_size=%d "
                "classification=rejected decision=%s reason=\"%s\" cura_invoked=False",
                request_id or "-",
                source_name or "-",
                analysis.get("triangle_count", geometry_data.get("triangleCount", 0)),
                size,
                decision,
                str(e),
            )
            payload = getattr(e, "payload", None) or {
                "error_code": "SUPPORT_COMPLEXITY_EXCEEDED",
                "message": str(e),
                "detail": str(e),
                "measured_values": {
                    "triangle_count": analysis.get("triangle_count", geometry_data.get("triangleCount", 0)),
                    "file_size_bytes": size,
                    "complexity_score": analysis.get("complexity_score", 0.0),
                },
                "configured_limits": {
                    "max_triangles": cfg.max_triangles,
                    "support_complexity_score_threshold": cfg.support_complexity_score_threshold,
                },
                "complexity_classification": COMPLEXITY_REJECTED,
                "remediation": "The part has intricate overhang surfaces that exceed the automated slicing budget. Consider re-orienting to reduce overhangs or contact support for manual review.",
                "triangles": analysis.get("triangle_count", geometry_data.get("triangleCount", 0)),
            }
            return JSONResponse(
                status_code=422,
                content=payload,
                headers={
                    "X-Slicer-Decision": decision,
                    "X-Slicer-Reason": "support_complexity",
                },
            )
        except MeshTooComplexError as e:
            triangles = geometry_data.get("triangleCount", 0) or getattr(e, "payload", {}).get("measured_values", {}).get("triangle_count", 0)
            logger.info(
                "fc2_gate_evaluation request_id=%s file_name=%s triangles=%d file_size=%d "
                "classification=rejected decision=reject reason=\"%s\" cura_invoked=False",
                request_id or "-",
                source_name or "-",
                triangles,
                size,
                str(e),
            )
            payload = getattr(e, "payload", None) or {
                "error_code": getattr(e, "error_code", "MESH_COMPLEXITY_LIMIT_EXCEEDED"),
                "message": str(e),
                "detail": str(e),
                "measured_values": {
                    "triangle_count": triangles,
                    "file_size_bytes": size,
                },
                "configured_limits": {
                    "max_triangles": cfg.max_triangles,
                    "max_vertices": cfg.max_vertices,
                    "max_file_size_bytes": cfg.max_file_size_bytes,
                    "non_watertight_triangle_limit": cfg.non_watertight_triangle_limit,
                },
                "complexity_classification": COMPLEXITY_REJECTED,
                "remediation": "Please simplify or decimate the mesh in your CAD or 3D modeling tool.",
                "triangles": triangles,
                "not watertight": "not watertight" in str(e).lower(),
            }
            return JSONResponse(status_code=422, content=payload)

        config = {
            "printerId": resolved_profile.definition_filename.replace(".def.json", ""),
            "printerProfile": resolved_profile,
            "materialKey": raw_mat_key,
            "infillPercent": infillPercent,
            "layerHeight": layerHeight,
            "qualityType": qualityType,
            "supportEnabled": supportEnabled,
            "printTemperature": material_profile.print_temperature_c or 205.0,
            "bedTemperature": material_profile.bed_temperature_c or 60.0,
            "materialSettings": mat_extra_settings,
            "nozzleSizeMm": effective_nozzle,
            "rotationXDeg": rotationXDeg,
            "rotationYDeg": rotationYDeg,
            "rotationZDeg": rotationZDeg,
        }

        # Slice the object (returns gcode path + raw logs). Offloaded to a
        # worker thread — slice_object() is a genuinely blocking, synchronous
        # subprocess.run() call against CuraEngine that can legitimately take
        # up to the configured timeout.
        slice_start_time = time.time()
        try:
            slice_result = await asyncio.to_thread(slice_object, temp_path, config, mesh)
            slice_duration = time.time() - slice_start_time
            gcode_path = slice_result["gcodePath"]

            try:
                # Parse print statistics from logs and generated G-code using auto-resolved material density
                slicer_data = parse_print_statistics(
                    slice_result["logOutput"],
                    gcode_path,
                    material_density_g_cm3=effective_density,
                    filament_diameter_mm=1.75,
                )
            finally:
                # Clean up the temporary G-code file
                if os.path.exists(gcode_path):
                    try:
                        os.remove(gcode_path)
                    except OSError:
                        pass

            logger.info(
                "fc2_slice_outcome request_id=%s outcome=success slice_duration_s=%.2f "
                "triangles=%d file_size=%d classification=%s reason=\"Slice completed\"",
                request_id or "-",
                slice_duration,
                geometry_data.get("triangleCount", 0),
                size,
                classification,
            )

            if supportEnabled and support_analysis:
                logger.info(
                    "support_complexity_outcome request_id=%s decision=%s outcome=exact_slice "
                    "cura_invoked=True slice_duration_s=%.2f score=%.2f triangles=%d "
                    "boundary_edges=%d reason=\"%s\"",
                    request_id or "-",
                    support_analysis.get("decision", "allow"),
                    slice_duration,
                    support_analysis.get("complexity_score", 0.0),
                    support_analysis.get("triangle_count", 0),
                    support_analysis.get("overhang_boundary_edge_count", 0),
                    support_analysis.get("reason", "Exact slice completed."),
                )
        except HTTPException as e:
            slice_duration = time.time() - slice_start_time
            outcome = "timeout" if e.status_code == 504 else "error"
            logger.info(
                "fc2_slice_outcome request_id=%s outcome=%s slice_duration_s=%.2f "
                "triangles=%d file_size=%d classification=%s reason=\"%s\"",
                request_id or "-",
                outcome,
                slice_duration,
                geometry_data.get("triangleCount", 0),
                size,
                classification,
                str(e.detail)[:200],
            )
            if supportEnabled and support_analysis:
                logger.info(
                    "support_complexity_outcome request_id=%s decision=%s outcome=%s "
                    "cura_invoked=True slice_duration_s=%.2f score=%.2f triangles=%d "
                    "boundary_edges=%d reason=\"%s\"",
                    request_id or "-",
                    support_analysis.get("decision", "allow"),
                    outcome,
                    slice_duration,
                    support_analysis.get("complexity_score", 0.0),
                    support_analysis.get("triangle_count", 0),
                    support_analysis.get("overhang_boundary_edge_count", 0),
                    str(e.detail)[:200],
                )
            if e.status_code == 504:
                clean_msg = "This model took too long to process. Our engineers will review it."
                if isinstance(e.detail, dict):
                    content = dict(e.detail)
                    content["message"] = clean_msg
                    content["detail"] = clean_msg
                else:
                    content = {
                        "error_code": "SLICER_TIMEOUT",
                        "message": clean_msg,
                        "detail": clean_msg,
                        "measured_values": {
                            "slice_duration_s": slice_duration,
                            "triangle_count": geometry_data.get("triangleCount", 0),
                        },
                        "configured_limits": {
                            "slice_timeout_s": cfg.slice_timeout_support_s if supportEnabled else cfg.slice_timeout_s,
                        },
                        "complexity_classification": COMPLEXITY_HIGH,
                        "remediation": "Try disabling support structures or simplifying intricate features that cause slow slicing.",
                    }
                return JSONResponse(status_code=504, content=content)
            raise
        except Exception as e:
            slice_duration = time.time() - slice_start_time
            logger.info(
                "fc2_slice_outcome request_id=%s outcome=error slice_duration_s=%.2f "
                "triangles=%d file_size=%d classification=%s reason=\"%s\"",
                request_id or "-",
                slice_duration,
                geometry_data.get("triangleCount", 0),
                size,
                classification,
                str(e)[:200],
            )
            if supportEnabled and support_analysis:
                logger.info(
                    "support_complexity_outcome request_id=%s decision=%s outcome=error "
                    "cura_invoked=True slice_duration_s=%.2f score=%.2f triangles=%d "
                    "boundary_edges=%d reason=\"%s\"",
                    request_id or "-",
                    support_analysis.get("decision", "allow"),
                    slice_duration,
                    support_analysis.get("complexity_score", 0.0),
                    support_analysis.get("triangle_count", 0),
                    support_analysis.get("overhang_boundary_edge_count", 0),
                    str(e)[:200],
                )
            raise

        # General post-slice sanity check: a "successful" (exit 0) slice
        # with near-zero print time/filament is not actually a valid quote
        # input — see MIN_SANE_* constants' comment above.
        if (
            slicer_data["printTimeSeconds"] < MIN_SANE_PRINT_TIME_S
            or slicer_data["filamentVolumeMm3"] < MIN_SANE_FILAMENT_VOLUME_MM3
        ):
            raise HTTPException(
                status_code=422,
                detail=(
                    "CuraEngine reported a successful slice but produced near-zero output "
                    f"(printTimeSeconds={slicer_data['printTimeSeconds']}, "
                    f"filamentVolumeMm3={slicer_data['filamentVolumeMm3']:.3f}). This usually means "
                    "the part landed outside the printable bed region or the geometry is otherwise "
                    "unprintable as oriented — not that the print is genuinely this small. Re-check "
                    "orientation and geometry rather than trusting this result."
                ),
            )

        return AnalyzeResponse(
            geometry=geometry_data,
            slicer=slicer_data
        )
    except HTTPException:
        raise
    except MeshTooComplexError as e:
        raise HTTPException(status_code=422, detail=str(e))
    except ValueError as e:
        # Bad input geometry (e.g. empty/corrupted mesh) — not a service bug.
        raise HTTPException(status_code=400, detail=str(e))
    except Exception as e:
        logger.exception(f"Slicer analysis failed unexpectedly for {source_name}")
        raise HTTPException(status_code=500, detail=str(e))
    finally:
        if os.path.exists(temp_path):
            try:
                os.remove(temp_path)
            except Exception:
                pass

if __name__ == "__main__":
    import uvicorn
    uvicorn.run(
        "main:app",
        host="0.0.0.0",
        port=8002,
        reload=True
    )
