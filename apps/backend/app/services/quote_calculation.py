"""Quote price calculation orchestration extracted from routes/pricing.py (#596).

Handles file retrieval, process/material/machine/precision resolution,
single-flight CuraEngine slicing with cache + circuit breaker, DFM analysis +
policy evaluation, UploadedFile geometry persistence, and QuoteLineItem snapshot
creation. External side-effecting dependencies are passed in via PricingDeps so
callers (and tests patching routes/pricing.py attributes) control them without
importing the global db client at module level.
"""

import asyncio
from dataclasses import dataclass
from datetime import datetime, timedelta
import logging
import os
from typing import Any, Callable, Optional, cast
import uuid

from fastapi import HTTPException, status
from prisma import Json
from prisma.enums import AnalysisStatus, ProcessFamily
from prisma.types import QuoteLineItemCreateInput

from app.api.core.errors import server_error
from app.api.core.request_context import outbound_request_id_header
from app.services.circuit_breaker import CircuitOpenError
from app.services.file_links import canonical_file_url
from app.services.money import with_paise
from app.services.order_drafts import QUOTE_VALIDITY_DAYS
from app.services.precision import normalize_precision_ref
from app.services.pricing_engine import PRICING_ENGINE_VERSION
from app.services.storage_service import key_from_file_url

logger = logging.getLogger("uvicorn")

# Process families the DFM engine has its own check set for; anything else
# falls through to its FDM checks (see DFM-Engine main.py's routing).
DFM_ENGINE_PROCESS_FAMILIES = frozenset({"fdm", "sla", "sls", "mjf"})

# Below this, a slice's support volume is extrusion noise, not a support.
SUPPORTS_REQUIRED_MIN_MM3 = 1.0


@dataclass(frozen=True)
class PricingDeps:
    db: Any
    reference_cache: Any
    storage_service: Any
    run_in_threadpool: Callable[..., Any]
    httpx_async_client: Any
    slicer_breaker: Any
    get_cloud_run_identity_token: Callable[[str], Optional[str]]
    machine_selection: Any
    evaluate_dfm_policy: Callable[..., Any]
    compute_startup_cost: Callable[[dict], dict]
    calculate_price: Callable[[dict], dict]
    build_engine_snapshot: Callable[[dict, dict], dict]
    engine_config: Any
    slice_cache: Any
    slice_outcomes: Any
    stl_bounding_box: Callable[[bytes], Optional[list[float]]]
    validate_upload_invariants: Callable[[dict, Any], Any]
    build_dfm_provenance: Callable[..., dict]
    with_provenance: Callable[[dict, dict], dict]
    resolve_by_id_or_label: Callable[..., Any]
    is_staff_caller: Callable[[Optional[dict]], bool]
    quote_display_name: Callable[[Optional[str], Any, str], Optional[str]]
    resolve_quality_type: Callable[[Optional[dict[str, Any]]], str]
    slicer_material_key: Callable[[Optional[dict[str, Any]]], str]
    resolve_support_mode: Callable[[Any, Optional[dict]], str]


async def _load_uploaded_file_and_content(
    file_id: str, deps: PricingDeps
) -> tuple[Any, str, bytes]:
    if file_id.startswith("http"):
        uploaded_file = await deps.db.uploadedfile.find_first(where={"fileUrl": file_id})
    else:
        try:
            uuid.UUID(file_id)
            uploaded_file = await deps.db.uploadedfile.find_unique(where={"id": file_id})
        except ValueError:
            raise HTTPException(
                status.HTTP_400_BAD_REQUEST,
                f"uploadedFileId must be a valid UUID or a file URL, got: {file_id}",
            )

    if not uploaded_file:
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"File {file_id} not found.")

    filename = key_from_file_url(uploaded_file.fileUrl)
    content, dl_err, dl_status = await deps.run_in_threadpool(
        deps.storage_service.get_file_content, filename
    )
    if content is None:
        if dl_status == 404:
            raise HTTPException(status.HTTP_404_NOT_FOUND, "File not found in storage.")
        raise HTTPException(status.HTTP_500_INTERNAL_SERVER_ERROR, f"Failed to download file: {dl_err}")
    return uploaded_file, filename, content


async def _resolve_process(
    process_ref: Optional[str], deps: PricingDeps
) -> tuple[Optional[dict[str, Any]], ProcessFamily]:
    effective_family: ProcessFamily = ProcessFamily.fdm
    processes = await deps.reference_cache.get_active_processes()
    if process_ref:
        proc_match = deps.resolve_by_id_or_label(processes, process_ref, label_attr="name")
        if proc_match is None:
            raise HTTPException(
                status.HTTP_400_BAD_REQUEST,
                f"Unknown process '{process_ref}' — no active Process row matches this id or name.",
            )
        effective_family = proc_match.family
        return {
            "id": proc_match.id,
            "family": proc_match.family,
            "multiplier": proc_match.multiplier,
        }, effective_family

    candidate_procs = [p for p in processes if p.family == effective_family]
    default_proc = min(candidate_procs, key=lambda p: p.createdAt) if candidate_procs else None
    if default_proc is None:
        return None, effective_family
    return {
        "id": default_proc.id,
        "family": default_proc.family,
        "multiplier": default_proc.multiplier,
    }, effective_family


async def _resolve_material(
    material_id: str, effective_family: ProcessFamily, deps: PricingDeps
) -> tuple[Any, Optional[dict[str, Any]]]:
    materials = await deps.reference_cache.get_active_materials()
    match = deps.resolve_by_id_or_label(materials, material_id, label_attr="name")
    if match is None and materials:
        raise HTTPException(
            status.HTTP_400_BAD_REQUEST,
            f"Unknown material '{material_id}' — no active Material row matches this id or name.",
        )
    if match and match.family != effective_family:
        raise HTTPException(
            status.HTTP_400_BAD_REQUEST,
            f"Material '{match.name}' is a {match.family} material, not compatible with the {effective_family} process.",
        )
    if not match:
        return None, None
    return match, {
        "ratePerGram": match.pricePerGram,
        "density": match.density or 1.24,
        "label": match.name,
        "slicerMaterialKey": match.slicerMaterialKey,
        "marginPercent": match.marginPercent,
        "pricePerArea": match.pricePerArea,
        "startupCostBase": match.startupCostBase,
        "machineCostPerHour": match.machineCostPerHour,
    }


async def _resolve_machine(
    *,
    machine_id: Optional[str],
    file_id: str,
    uploaded_file: Any,
    content: bytes,
    effective_family: ProcessFamily,
    match: Any,
    config: Any,
    deps: PricingDeps,
) -> tuple[Any, Optional[dict[str, Any]]]:
    resolved_machine: Optional[dict[str, Any]] = None
    machine_match = None

    if machine_id:
        machines = await deps.reference_cache.get_available_machines()
        machine_match = deps.resolve_by_id_or_label(machines, machine_id, label_attr="name")
        if machine_match is None:
            raise HTTPException(status.HTTP_400_BAD_REQUEST, f"Unknown machine '{machine_id}'.")
        if machine_match.family != effective_family:
            raise HTTPException(
                status.HTTP_400_BAD_REQUEST,
                f"Machine '{machine_match.name}' is a {machine_match.family} machine, not compatible with the {effective_family} process.",
            )
        resolved_machine = {
            "id": machine_match.id,
            "name": machine_match.name,
            "costPerHour": machine_match.costPerHour,
            "slicerPrinterId": machine_match.slicerPrinterId,
            "buildVolumeMm": [machine_match.buildVolumeX, machine_match.buildVolumeY, machine_match.buildVolumeZ],
        }
    else:
        if (
            uploaded_file.boundingBoxX is not None
            and uploaded_file.boundingBoxY is not None
            and uploaded_file.boundingBoxZ is not None
        ):
            upload_bbox = [
                float(uploaded_file.boundingBoxX),
                float(uploaded_file.boundingBoxY),
                float(uploaded_file.boundingBoxZ),
            ]
        else:
            upload_bbox = await asyncio.to_thread(deps.stl_bounding_box, content)
        if upload_bbox is not None:
            auto_selected = await deps.machine_selection.select_machine(
                deps.db,
                bounding_box=upload_bbox,
                process_family=effective_family,
                material_print_temp_c=match.printTemperatureC if match else None,
                material_id=match.id if match else None,
                rotation_x_deg=config.rotationXDeg,
                rotation_y_deg=config.rotationYDeg,
                rotation_z_deg=config.rotationZDeg,
                machines=await deps.reference_cache.get_available_machines(),
                machine_materials=await deps.reference_cache.get_active_machine_materials(),
                material_cost_per_hour=match.machineCostPerHour if match else None,
            )
            if auto_selected:
                resolved_machine = auto_selected
            else:
                reason = await deps.machine_selection.explain_no_fit(
                    deps.db,
                    bounding_box=upload_bbox,
                    process_family=effective_family,
                    material_print_temp_c=match.printTemperatureC if match else None,
                    rotation_x_deg=config.rotationXDeg,
                    rotation_y_deg=config.rotationYDeg,
                    rotation_z_deg=config.rotationZDeg,
                )
                logger.warning(
                    f"No machine fit for uploadedFileId={file_id} bbox={upload_bbox} "
                    f"family={effective_family} material={match.name if match else None}: {reason}"
                )
                raise HTTPException(status.HTTP_400_BAD_REQUEST, reason)

    if resolved_machine and match:
        pair_rate = deps.machine_selection.material_rate_on_machine(
            await deps.reference_cache.get_active_machine_materials(),
            resolved_machine["id"],
            match.id,
        )
        if pair_rate is not None:
            resolved_machine["costPerHour"] = pair_rate
            resolved_machine["materialRateOverride"] = True

    return machine_match, resolved_machine


async def _resolve_precision(
    precision_id: str,
    resolved_process: Optional[dict[str, Any]],
    deps: PricingDeps,
) -> Optional[dict[str, Any]]:
    resolved_precision: Optional[dict[str, Any]] = None
    precision_ref = normalize_precision_ref(precision_id)
    if not precision_ref:
        return None

    precisions = await deps.reference_cache.get_active_precision_options()
    prec_match = deps.resolve_by_id_or_label(
        precisions, precision_ref, label_attr="label", allow_substring=True
    )
    if prec_match:
        resolved_precision = {
            "id": prec_match.id,
            "label": prec_match.label,
            "multiplier": prec_match.multiplier,
            "layerHeightMm": prec_match.layerHeightMm,
        }
    if resolved_process and resolved_process.get("id"):
        all_param_sets = await deps.reference_cache.get_active_parameter_sets()
        param_sets = [p for p in all_param_sets if p.processId == str(resolved_process["id"])]
        ps_match = deps.resolve_by_id_or_label(
            param_sets, precision_ref, label_attr="label", match_id=False, allow_substring=True
        )
        if ps_match:
            resolved_precision = {
                "id": ps_match.id,
                "label": ps_match.label,
                "multiplier": ps_match.multiplier,
                "layerHeightMm": ps_match.layerHeightMm,
            }
    return resolved_precision


def _extract_dfm_thresholds(
    db_config: Any,
    process_family: str,
    mat_id: Optional[str],
    proc_id: Optional[str],
) -> tuple[Optional[float], Optional[float], float, float]:
    from app.services.config import dfm_rules_for

    resolved_rules = dfm_rules_for(db_config, process_family, mat_id, proc_id)
    overhang_threshold: Optional[float] = None
    thin_wall_limit: Optional[float] = None
    trapped_volume_limit = 1000.0
    powder_escape_limit = 3.0
    for rule in resolved_rules:
        if rule["check"] == "overhang" and rule.get("threshold") is not None:
            overhang_threshold = rule["threshold"]
        elif rule["check"] == "thin_wall" and rule.get("threshold") is not None:
            thin_wall_limit = rule["threshold"]
        elif rule["check"] == "trapped_volume" and rule.get("threshold") is not None:
            trapped_volume_limit = rule["threshold"]
        elif rule["check"] == "powder_escape" and rule.get("threshold") is not None:
            powder_escape_limit = rule["threshold"]
    return overhang_threshold, thin_wall_limit, trapped_volume_limit, powder_escape_limit


def _raise_slicer_http_error(
    slicer_response: Any,
    original_name: str,
    support_enabled: str,
    too_complex_key: str,
    deps: PricingDeps,
) -> None:
    if deps.slice_outcomes.is_part_timeout(slicer_response.status_code):
        logger.warning(
            f"Slice timed out for {original_name} "
            f"(support={support_enabled}); routed to engineers"
        )
        deps.slice_outcomes.TOO_COMPLEX.remember(too_complex_key)
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_ENTITY, deps.slice_outcomes.TOO_COMPLEX_MESSAGE
        )
    if slicer_response.status_code >= 500:
        deps.slicer_breaker.record_failure()
    try:
        detail = slicer_response.json().get("detail") or slicer_response.text
    except ValueError:
        detail = (
            f"Slicer service is temporarily unavailable "
            f"(HTTP {slicer_response.status_code}). Please try again in a moment."
        )
    logger.error(f"Slicer failed for {original_name} (HTTP {slicer_response.status_code}): {detail}")
    if slicer_response.status_code == 413:
        logger.warning(f"Slice rejected for {original_name} (HTTP 413): file exceeds size limit")
        raise HTTPException(
            status.HTTP_413_CONTENT_TOO_LARGE,
            "File is larger than 50MB. Please upload a smaller file.",
        )
    if slicer_response.status_code == 415:
        raise HTTPException(
            status.HTTP_415_UNSUPPORTED_MEDIA_TYPE,
            "Unsupported 3D file format. Please upload a valid STL or OBJ file.",
        )
    if slicer_response.status_code == 422:
        if (
            "too long to slice" in str(detail).lower()
            or "too long to process" in str(detail).lower()
            or slicer_response.headers.get("x-slicer-reason") == "support_complexity"
        ):
            deps.slice_outcomes.TOO_COMPLEX.remember(too_complex_key)
            raise HTTPException(
                status.HTTP_422_UNPROCESSABLE_ENTITY, deps.slice_outcomes.TOO_COMPLEX_MESSAGE
            )
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, detail)
    if slicer_response.status_code == 400:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, detail)
    clean_detail = str(detail)
    if "Command:" in clean_detail or "/tmp/" in clean_detail or "CuraEngine" in clean_detail:
        if "finish" in clean_detail.lower() or "timeout" in clean_detail.lower() or "too long" in clean_detail.lower():
            clean_detail = deps.slice_outcomes.TOO_COMPLEX_MESSAGE
        else:
            clean_detail = "CuraEngine error: slice failed. Our engineers will review it."
    raise HTTPException(status.HTTP_500_INTERNAL_SERVER_ERROR, f"Slicer failed: {clean_detail}")


async def _reuse_or_slice(
    *,
    cache_key: str,
    content_hash: str,
    slicer_data: dict[str, str],
    too_complex_key: str,
    uploaded_file: Any,
    content: bytes,
    legacy_slicer_url: str,
    analyze_url: str,
    deps: PricingDeps,
) -> dict:
    cached = await deps.slice_cache.lookup(cache_key)
    if cached:
        logger.info(f"Slice cache hit for {uploaded_file.originalName} ({cache_key[:8]})")
        return cached

    try:
        deps.slicer_breaker.before_call()
    except CircuitOpenError as e:
        logger.error(f"Slicer call for {uploaded_file.originalName} skipped — {e}")
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, str(e))

    try:
        async with deps.httpx_async_client() as client:
            files_data = {"file": (uploaded_file.originalName, content, "application/octet-stream")}
            headers = outbound_request_id_header()
            token = deps.get_cloud_run_identity_token(legacy_slicer_url)
            if token:
                headers["Authorization"] = f"Bearer {token}"

            slicer_response = await client.post(
                analyze_url,
                files=files_data,
                data=slicer_data,
                timeout=300.0,
                headers=headers,
            )
            if slicer_response.status_code != 200:
                _raise_slicer_http_error(
                    slicer_response,
                    uploaded_file.originalName,
                    slicer_data["supportEnabled"],
                    too_complex_key,
                    deps,
                )
            deps.slicer_breaker.record_success()
            result = slicer_response.json()
            if result.get("geometry") or result.get("slicer"):
                await deps.slice_cache.store(cache_key, content_hash, slicer_data, result)
            return result
    except HTTPException:
        raise
    except Exception as e:
        deps.slicer_breaker.record_failure()
        if isinstance(e, AttributeError) and "getpeername" in str(e):
            error_msg = "Slicer service is unreachable (Connection Refused). Is it running on the correct port?"
            status_code = status.HTTP_503_SERVICE_UNAVAILABLE
        else:
            error_msg = "The slicer is unavailable. Please try again in a moment."
            status_code = status.HTTP_500_INTERNAL_SERVER_ERROR
        logger.exception(f"Slicer service error for {uploaded_file.originalName}: {e!r}")
        raise HTTPException(status_code, error_msg)


async def _run_dfm_check(
    *,
    content: bytes,
    original_name: str,
    overhang_threshold: Optional[float],
    thin_wall_limit: Optional[float],
    trapped_volume_limit: float,
    powder_escape_limit: float,
    process_family: str,
    dfm_material_key: Optional[str],
    config: Any,
) -> tuple[Optional[dict], Optional[str], Optional[str]]:
    from app.services.dfm_engine import DfmComplexityNotice, analyze_with_dfm_engine

    try:
        result = await analyze_with_dfm_engine(
            content,
            original_name,
            "application/octet-stream",
            overhang_threshold,
            thin_wall_limit,
            False,
            trapped_volume_limit=trapped_volume_limit,
            powder_escape_limit=powder_escape_limit,
            process_family=process_family,
            material_key=dfm_material_key,
            rotation_x_deg=config.rotationXDeg,
            rotation_y_deg=config.rotationYDeg,
            rotation_z_deg=config.rotationZDeg,
        )
        return result, None, None
    except DfmComplexityNotice as e:
        logger.info(f"DFM skipped for {original_name}: {e.code} ({e.triangle_count} > {e.limit})")
        return None, str(e), e.code
    except Exception as e:
        logger.error(f"DFM analysis failed for {original_name}: {e}")
        return None, str(e), "DFM_UNAVAILABLE"


async def _refresh_retention(filename: str, deps: PricingDeps) -> None:
    try:
        await deps.run_in_threadpool(deps.storage_service.touch, filename)
    except Exception as e:
        logger.warning(f"Could not refresh retention clock for {filename}: {e}")


async def _persist_uploaded_geometry(
    uploaded_file: Any, geometry_data: dict, deps: PricingDeps
) -> None:
    if not geometry_data:
        return
    bbox = geometry_data.get("boundingBox", [])
    try:
        update_payload = {
            "originalName": uploaded_file.originalName,
            "fileUrl": uploaded_file.fileUrl,
            "fileSizeBytes": uploaded_file.fileSizeBytes,
            "fileType": uploaded_file.fileType,
            "uploadedAt": uploaded_file.uploadedAt,
            "volumeMm3": geometry_data.get("volumeMm3"),
            "surfaceAreaMm2": geometry_data.get("surfaceAreaMm2"),
            "boundingBoxX": bbox[0] if len(bbox) > 0 else None,
            "boundingBoxY": bbox[1] if len(bbox) > 1 else None,
            "boundingBoxZ": bbox[2] if len(bbox) > 2 else None,
            "triangleCount": geometry_data.get("triangleCount"),
            "isManifold": geometry_data.get("isManifold"),
            "analysisStatus": AnalysisStatus.ready,
        }
        deps.validate_upload_invariants(update_payload, AnalysisStatus.ready)
        await deps.db.uploadedfile.update(
            where={"id": uploaded_file.id},
            data=update_payload,
        )
    except Exception as e:
        logger.error(f"Failed to persist geometry to UploadedFile {uploaded_file.id}: {str(e)}")


async def _evaluate_dfm_and_charges(
    *,
    dfm_result: Optional[dict],
    dfm_error_code: Optional[str],
    dfm_score: Optional[int],
    dfm_threshold: float,
    effective_family: ProcessFamily,
    match: Any,
    uploaded_file: Any,
    deps: PricingDeps,
) -> tuple[Optional[int], Optional[str], list, list]:
    dfm_charges: list = []
    dfm_verdict: Optional[str] = None
    dfm_violations: list = []
    score_below_threshold = dfm_score is not None and dfm_score < dfm_threshold

    if dfm_result is not None and dfm_score is not None:
        manifold_val = True
        overhang_val = 0.0
        thin_wall_val = 999.0
        support_burn_val = 0.0
        oversize_val = False
        trapped_volume_val = 0.0
        powder_escape_val = 999.0
        try:
            if "manifold" in dfm_result:
                manifold_val = bool(dfm_result["manifold"].get("is_manifold", True))
            if "overhang" in dfm_result:
                overhang_val = float(dfm_result["overhang"].get("overhang_percentage", 0.0))
            if "thin_wall" in dfm_result:
                thin_wall_val = float(dfm_result["thin_wall"].get("min_wall_thickness_mm", 999.0))
            cavity = dfm_result.get("cavity") or {}
            if cavity:
                trapped_volume_val = float(cavity.get("total_trapped_volume_mm3", 0.0))
                openings = cavity.get("narrow_openings") or []
                if openings:
                    powder_escape_val = min(float(o.get("estimated_diameter_mm", 999.0)) for o in openings)
        except (ValueError, TypeError, AttributeError, KeyError):
            logger.error(f"Malformed DFM measurements for {uploaded_file.originalName}; routing to manual review")
            dfm_score = None
            score_below_threshold = False
        else:
            measurements_dict = {
                "overhang": overhang_val,
                "thin_wall": thin_wall_val,
                "manifold": not manifold_val,
                "support_burn": support_burn_val,
                "oversize": oversize_val,
                "trapped_volume": trapped_volume_val,
                "powder_escape": powder_escape_val,
            }
            process_family = effective_family.value if isinstance(effective_family, ProcessFamily) else effective_family
            mat_id = match.id if match else None

            policy_result = await deps.evaluate_dfm_policy(process_family, mat_id, measurements_dict)
            dfm_verdict = policy_result["verdict"]
            dfm_violations = policy_result["violations"]

            if policy_result.get("chargeIds"):
                charges = await deps.db.postprocessingcharge.find_many(
                    where={"id": {"in": policy_result["chargeIds"]}, "isActive": True}
                )
                dfm_charges = []
                for c in charges:
                    c_dict = c.model_dump()
                    c_dict["label"] = c.name
                    dfm_charges.append(c_dict)

    if score_below_threshold and dfm_verdict != "block":
        dfm_verdict = "block"
        dfm_violations = dfm_violations + [{
            "check": "overall_score",
            "action": "block",
            "severity": "hard",
            "threshold": dfm_threshold,
        }]
    elif dfm_score is None and dfm_verdict not in ("block", "consult"):
        dfm_verdict = "consult"
        if dfm_error_code == "DFM_TRIANGLE_LIMIT":
            dfm_violations = dfm_violations + [{
                "check": "dfm_complexity",
                "action": "consult",
                "severity": "hard",
                "code": "DFM_TRIANGLE_LIMIT",
                "message": "Automatic DFM analysis was skipped because this mesh exceeds the DFM complexity limit. Manual engineering review required.",
            }]
        else:
            dfm_violations = dfm_violations + [{
                "check": "dfm_service",
                "action": "consult",
                "severity": "hard",
                "code": dfm_error_code or "DFM_UNAVAILABLE",
                "message": "DFM analysis failed or timed out. Manual review required.",
            }]

    return dfm_score, dfm_verdict, dfm_violations, dfm_charges


async def calculate_quote_price(
    request: Any,
    current_user: Optional[dict],
    *,
    deps: PricingDeps,
) -> dict:
    """Orchestrate a single server-authoritative /pricing/calculate quote."""
    from app.services.config import get_config

    file_id = canonical_file_url(request.uploadedFileId)
    if not file_id:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Missing uploadedFileId")

    request.config.supportMode = deps.resolve_support_mode(request.config, current_user)
    request.config.supportEnabled = request.config.supportMode != "off"

    uploaded_file, filename, content = await _load_uploaded_file_and_content(file_id, deps)

    resolved_process, effective_family = await _resolve_process(request.config.processId, deps)
    match, resolved_material = await _resolve_material(request.config.materialId, effective_family, deps)
    machine_match, resolved_machine = await _resolve_machine(
        machine_id=request.config.machineId,
        file_id=file_id,
        uploaded_file=uploaded_file,
        content=content,
        effective_family=effective_family,
        match=match,
        config=request.config,
        deps=deps,
    )
    resolved_precision = await _resolve_precision(request.config.precisionId, resolved_process, deps)

    phase_a_payload: dict = {
        "config": request.config.model_dump(),
        "resolvedMaterial": resolved_material,
        "resolvedPrecision": resolved_precision,
        "resolvedConfig": await deps.engine_config.get_config(),
    }
    startup_phase_a = deps.compute_startup_cost(phase_a_payload)
    logger.debug(
        f"Phase A startup_cost={startup_phase_a['startup_cost']:.2f} ₹ "
        f"(precision_mul={startup_phase_a['precision_mul']}, qty={startup_phase_a['quantity']})"
    )

    db_config = await get_config()
    process_family = effective_family.value if isinstance(effective_family, ProcessFamily) else effective_family
    mat_id = match.id if match else None
    proc_id = str(resolved_process["id"]) if resolved_process else None

    overhang_threshold, thin_wall_limit, trapped_volume_limit, powder_escape_limit = (
        _extract_dfm_thresholds(db_config, process_family, mat_id, proc_id)
    )

    resolved_printer_id = (
        (resolved_machine.get("slicerPrinterId") if resolved_machine else None)
        or "julia_250"
    )
    resolved_layer_height = resolved_precision["layerHeightMm"] if resolved_precision else 0.2
    resolved_quality_type = deps.resolve_quality_type(resolved_precision)

    legacy_slicer_url = os.environ.get("SLICER_SERVICE_URL", "http://localhost:8002")
    analyze_url = f"{legacy_slicer_url}/analyze"
    resolved_material_key = deps.slicer_material_key(resolved_material)
    content_hash = await asyncio.to_thread(deps.slice_cache.file_hash, content)

    async def _run_legacy_slicer() -> dict:
        slicer_data = {
            "printerId": resolved_printer_id,
            "materialKey": resolved_material_key,
            "infillPercent": str(request.config.infillPercent),
            "layerHeight": str(resolved_layer_height),
            "qualityType": resolved_quality_type,
            "rotationXDeg": str(request.config.rotationXDeg),
            "rotationYDeg": str(request.config.rotationYDeg),
            "rotationZDeg": str(request.config.rotationZDeg),
            "supportEnabled": "true" if request.config.supportEnabled else "false",
        }
        too_complex_key = deps.slice_outcomes.part_key(
            str(getattr(uploaded_file, "geometryHash", None) or uploaded_file.id), slicer_data
        )
        if deps.slice_outcomes.TOO_COMPLEX.seen(too_complex_key):
            raise HTTPException(
                status.HTTP_422_UNPROCESSABLE_ENTITY, deps.slice_outcomes.TOO_COMPLEX_MESSAGE
            )
        cache_key = deps.slice_cache.key_for(content_hash, slicer_data)
        return await deps.slice_cache.single_flight(
            cache_key,
            lambda: _reuse_or_slice(
                cache_key=cache_key,
                content_hash=content_hash,
                slicer_data=slicer_data,
                too_complex_key=too_complex_key,
                uploaded_file=uploaded_file,
                content=content,
                legacy_slicer_url=legacy_slicer_url,
                analyze_url=analyze_url,
                deps=deps,
            ),
        )

    dfm_material_key = (match.slicerMaterialKey or match.name) if match else None

    legacy_result, (dfm_result, dfm_error, dfm_error_code), _ = await asyncio.gather(
        _run_legacy_slicer(),
        _run_dfm_check(
            content=content,
            original_name=uploaded_file.originalName,
            overhang_threshold=overhang_threshold,
            thin_wall_limit=thin_wall_limit,
            trapped_volume_limit=trapped_volume_limit,
            powder_escape_limit=powder_escape_limit,
            process_family=process_family,
            dfm_material_key=dfm_material_key,
            config=request.config,
        ),
        _refresh_retention(filename, deps),
    )
    slicer_result = legacy_result or {}

    dfm_score: Optional[int] = None
    if not dfm_error and dfm_result is not None:
        try:
            dfm_score = int(float(dfm_result["printability_score"]) * 100.0)
        except (KeyError, TypeError, ValueError):
            logger.error(f"Malformed DFM score for {uploaded_file.originalName}; routing to manual review")

    dfm_threshold = float(db_config.get("settings", {}).get("DFM_MIN_SCORE", 30.0))

    geometry_data = slicer_result.get("geometry", {})
    await _persist_uploaded_geometry(uploaded_file, geometry_data, deps)

    payload: dict[str, Any] = {
        "geometry": geometry_data,
        "slicer": slicer_result.get("slicer", {}),
        "config": request.config.model_dump(),
    }
    if resolved_material:
        payload["resolvedMaterial"] = resolved_material
    if resolved_machine:
        payload["resolvedMachine"] = resolved_machine
    if resolved_process:
        payload["resolvedProcess"] = resolved_process
    if resolved_precision:
        payload["resolvedPrecision"] = resolved_precision
    payload["resolvedConfig"] = await deps.engine_config.get_config()
    payload["phaseA"] = startup_phase_a

    dfm_score, dfm_verdict, dfm_violations, dfm_charges = await _evaluate_dfm_and_charges(
        dfm_result=dfm_result,
        dfm_error_code=dfm_error_code,
        dfm_score=dfm_score,
        dfm_threshold=dfm_threshold,
        effective_family=effective_family,
        match=match,
        uploaded_file=uploaded_file,
        deps=deps,
    )

    payload["dfmCharges"] = dfm_charges
    payload["dfmVerdict"] = dfm_verdict
    payload["fitReport"] = dfm_violations

    try:
        price_data = deps.calculate_price(payload)
    except Exception:
        raise server_error(500, "Failed to calculate price")

    engine_snapshot = deps.build_engine_snapshot(payload, price_data)

    display_name = deps.quote_display_name(request.config.fileName, uploaded_file, file_id)
    quote_data: dict[str, Any] = {
        "calculatedPrice": price_data["unit_price"],
        "calculatedPricePaise": price_data.get("unit_price_paise"),
        "taxAmount": price_data.get("taxAmount", 0.0),
        "taxAmountPaise": price_data.get("tax_amount_paise"),
        "shippingPrice": price_data["shipping_price"],
        "shippingPricePaise": price_data.get("shipping_price_paise"),
        "materialCost": price_data["break_down"]["material_cost"],
        "materialCostPaise": price_data["break_down"].get("material_cost_paise"),
        "machineTimeCost": price_data["break_down"]["machineTime_price"],
        "machineTimeCostPaise": price_data["break_down"].get("machineTime_price_paise"),
        "supportCost": price_data["break_down"]["support_cost"],
        "supportCostPaise": price_data["break_down"].get("support_cost_paise"),
        "laborCost": price_data["break_down"]["post_processing_cost"],
        "laborCostPaise": price_data["break_down"].get("post_processing_cost_paise"),
        "quantity": request.config.quantity,
        "color": request.config.color,
        "folderPath": uploaded_file.fileUrl,
        "materialId": match.id if match else None,
        "processId": str(resolved_process["id"]) if resolved_process else None,
        "machineId": machine_match.id if machine_match else (resolved_machine.get("id") if resolved_machine else None),
        "printTimeSeconds": int((slicer_result.get("slicer") or {}).get("printTimeSeconds", 0)),
        "filamentGrams": float((slicer_result.get("slicer") or {}).get("filamentGrams", 0)),
        "layers": int((slicer_result.get("slicer") or {}).get("layers", 0)),
        "supportVolumeMm3": float((slicer_result.get("slicer") or {}).get("supportVolumeMm3", 0)),
        "infillVolumeMm3": float((slicer_result.get("slicer") or {}).get("infillVolumeMm3", 0)),
        "shellVolumeMm3": float((slicer_result.get("slicer") or {}).get("shellVolumeMm3", 0)),
        "geometryHash": uploaded_file.geometryHash,
        "uploadedFileId": uploaded_file.id,
        "slicerJson": Json(slicer_result.get("slicer") or {}),
        "configJson": Json({
            **request.config.model_dump(exclude={"fileName"}),
            **({"fileName": display_name} if display_name else {}),
        }),
        "engineSnapshotJson": Json(engine_snapshot),
        "engineVersion": PRICING_ENGINE_VERSION,
        "dfmVerdict": dfm_verdict,
        "dfmScore": dfm_score,
        "expiresAt": datetime.utcnow() + timedelta(days=QUOTE_VALIDITY_DAYS),
        "status": "draft",
    }

    dfm_provenance = deps.build_dfm_provenance(
        material_key=dfm_material_key,
        process_family=process_family,
        rotation_deg=(request.config.rotationXDeg, request.config.rotationYDeg, request.config.rotationZDeg),
        overhang_threshold=overhang_threshold,
        thin_wall_limit=thin_wall_limit,
        trapped_volume_limit=trapped_volume_limit,
        powder_escape_limit=powder_escape_limit,
        dfm_min_score=dfm_threshold,
        release=os.getenv("SENTRY_RELEASE") or os.getenv("K_REVISION"),
        dfm_result=dfm_result,
    )
    if dfm_result:
        quote_data["dfmAnalysisJson"] = Json(deps.with_provenance(dfm_result, dfm_provenance))
    elif dfm_error:
        quote_data["dfmAnalysisJson"] = Json(deps.with_provenance({
            "status": "failed",
            "error": dfm_error,
            **({"code": dfm_error_code} if dfm_error_code else {}),
        }, dfm_provenance))

    quote_line = await deps.db.quotelineitem.create(
        data=cast(QuoteLineItemCreateInput, with_paise(quote_data))
    )

    price_data["quoteLineId"] = quote_line.id
    price_data["dfmVerdict"] = dfm_verdict
    price_data["dfmScore"] = dfm_score
    price_data["geometry"] = slicer_result.get("geometry") or {}
    price_data["slicer"] = slicer_result.get("slicer") or {}
    price_data["estimateSource"] = "slicer"
    _sl = slicer_result.get("slicer") or {}
    _support_mm3 = float(_sl.get("supportVolumeMm3") or 0.0)
    price_data["supportMode"] = request.config.supportMode
    price_data["supportsRequired"] = _support_mm3 >= SUPPORTS_REQUIRED_MIN_MM3
    price_data["supportGrams"] = round(
        _support_mm3 * float((resolved_material or {}).get("density") or 1.24) / 1000.0, 2
    )
    price_data["supportTimeSeconds"] = round(float(_sl.get("supportTimeS") or 0.0))
    price_data["provisional"] = False
    price_data["process_family"] = process_family
    if (process_family or "fdm").lower() not in DFM_ENGINE_PROCESS_FAMILIES:
        price_data["fdm_approximation_note"] = (
            f"Automatic DFM checks for {process_family} are not available yet; "
            "the results shown use FDM rules and are approximate."
        )
    if resolved_machine:
        price_data["resolvedMachine"] = {
            "id": resolved_machine.get("id"),
            "name": resolved_machine.get("name"),
            "buildVolumeMm": resolved_machine.get("buildVolumeMm"),
        }
    if not deps.is_staff_caller(current_user):
        price_data["margin_price"] = None
        price_data["margin_price_paise"] = None
        price_data["marginPercent"] = None
        price_data["resolvedMachine"] = None

    return price_data
