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
from app.api.core.upload_limits import (
    FILE_TOO_LARGE_MESSAGE,
    FORWARD_MAX_BYTES,
    auto_price_limit,
    auto_price_max_bytes,
    engines_read_from_storage,
    large_file_detail,
    too_large_to_auto_price,
)
from app.services.circuit_breaker import CircuitOpenError
from app.services.file_links import canonical_file_url
from app.services.money import with_paise
from app.services.order_drafts import QUOTE_VALIDITY_DAYS
from app.services.precision import normalize_precision_ref
from app.services.pricing_engine import PRICING_ENGINE_VERSION
from app.services.engine_storage import storage_read_failure
from app.services.stl_bbox import NotAnStl, StlStreamInspector
from app.services.storage_service import content_sha256_of_key, is_engine_readable_key, key_from_file_url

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


def _refuse_large_file(uploaded_file: Any, size_bytes: Optional[int], limit_bytes: int) -> None:
    # The 422 is the same "our engineers price this part" outcome a slice
    # timeout gets (slice_outcomes.py): the part goes to review before
    # payment. Every automatic price still comes from a real slice.
    logger.info(
        f"{uploaded_file.originalName} is {size_bytes} bytes (limit {limit_bytes}): "
        "not sliced automatically, routed to engineers"
    )
    raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, large_file_detail(size_bytes, limit_bytes))


async def _engine_storage_key(
    filename: str, size_bytes: Optional[int], deps: PricingDeps
) -> tuple[Optional[str], Optional[int]]:
    """(key, size): the key slicer-service and DFM read this file by
    themselves, or None to send its bytes as on main; size is the stored
    object's real size when it was looked up, else None.

    Only for a file over FORWARD_MAX_BYTES (31 MiB), or of unknown size: at
    or under it the bytes go in one request as they always have, flag or
    not, so the new path carries only the files that need it. Only with
    ENGINES_READ_FROM_STORAGE on and STORAGE_BACKEND=gcs (the engines read
    the bucket, never this instance's disk), and only for a
    content-addressed STL key (quote/ or order/<sha256>.stl): the one key
    shape both engines accept. The key is the object a read would serve
    (quote/ falls back to its promoted order/ copy, as get_file_content
    does).
    """
    if not engines_read_from_storage():
        return None, None
    if isinstance(size_bytes, int) and not isinstance(size_bytes, bool) and 0 < size_bytes <= FORWARD_MAX_BYTES:
        return None, None
    try:
        provider = deps.storage_service.provider_name
    except Exception as e:
        # Storage not configured (StorageConfigError): the download below
        # reports it, exactly as on main.
        logger.warning(f"Storage provider unavailable for the engines ({e}); sending bytes")
        return None, None
    if provider != "gcs":
        return None, None
    try:
        found = await deps.run_in_threadpool(deps.storage_service.resolve_readable, filename)
    except Exception as e:
        # A transient GCS metadata error (5xx, timeout) says nothing about
        # the file: ask the customer to try again rather than send a part
        # that could be priced automatically to our team as "large".
        logger.warning(f"Could not look up {filename} in storage: {e!r}")
        raise HTTPException(
            status.HTTP_503_SERVICE_UNAVAILABLE,
            "We couldn't read this file just now. Please try again in a moment.",
        )
    if not found:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "File not found in storage.")
    key, stored_size = found
    if stored_size <= FORWARD_MAX_BYTES or not is_engine_readable_key(key):
        return None, stored_size
    return key, stored_size


# A large stored file is read 8 MiB at a time, never whole (the same chunk
# as direct uploads' own check, services/direct_upload.py).
_STREAM_CHUNK_BYTES = 8 * 1024 * 1024


def _int_or_none(value: Any) -> Optional[int]:
    return value if isinstance(value, int) and not isinstance(value, bool) else None


def _stored_geometry_known(uploaded_file: Any) -> bool:
    return (
        all(isinstance(getattr(uploaded_file, f, None), (int, float)) for f in ("boundingBoxX", "boundingBoxY", "boundingBoxZ"))
        and _int_or_none(getattr(uploaded_file, "triangleCount", None)) is not None
    )


async def _ensure_stored_geometry(uploaded_file: Any, key: str, size_bytes: int, deps: PricingDeps) -> None:
    """Bounding box (machine choice) and triangle count (DFM's pre-check) for
    a file the engines read by key, without downloading it here.

    Direct uploads store both when they finish (routes/direct_upload.py).
    An older row without them is read once, 8 MiB at a time, with the same
    streaming STL check, and the result is saved on the row so the next
    Calculate doesn't read it again. A file that isn't a readable STL is
    left to the engines, which say so.
    """
    if _stored_geometry_known(uploaded_file):
        return

    def _inspect():
        inspector = StlStreamInspector(size_bytes)
        for chunk in deps.storage_service.iter_chunks(key, _STREAM_CHUNK_BYTES):
            inspector.feed(chunk)
        return inspector.finish()

    try:
        inspection = await deps.run_in_threadpool(_inspect)
    except NotAnStl as e:
        logger.warning(f"{uploaded_file.originalName} ({key}) is not a readable STL: {e}")
        return
    except Exception as e:
        logger.error(f"Could not read {key} to measure it: {e}", exc_info=True)
        raise HTTPException(
            status.HTTP_503_SERVICE_UNAVAILABLE,
            "We couldn't read this file just now. Please try again in a moment.",
        )
    data: dict[str, Any] = {"triangleCount": inspection.triangle_count}
    if inspection.bbox is not None:
        data.update(boundingBoxX=inspection.bbox[0], boundingBoxY=inspection.bbox[1], boundingBoxZ=inspection.bbox[2])
    for field, value in data.items():
        try:
            setattr(uploaded_file, field, value)
        except Exception:
            pass
    try:
        await deps.db.uploadedfile.update(where={"id": uploaded_file.id}, data=data)
    except Exception as e:
        logger.warning(f"Could not save the measured geometry of {uploaded_file.id}: {e}")


async def _load_uploaded_file_and_content(
    file_id: str, deps: PricingDeps
) -> tuple[Any, str, Optional[bytes], Optional[str]]:
    """(uploaded_file, storage filename, bytes, engine storage key).

    Exactly one of bytes and key is set: a file the engines read by key is
    never downloaded here (a 50 MB file plus its bounding-box parse took up
    to ~375 MB of this instance per request)."""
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

    # A file of AUTO_PRICE_MAX_BYTES (50 MB) or more goes to our engineers:
    # refused before anything is read, so it never enters this instance's
    # memory and is never sliced or DFM-checked (Metorite 1588).
    size_bytes = getattr(uploaded_file, "fileSizeBytes", None)
    if too_large_to_auto_price(size_bytes, auto_price_max_bytes()):
        _refuse_large_file(uploaded_file, size_bytes, auto_price_max_bytes())

    # Key = everything after /api/files/ (may contain a slash: quote/<sha>.stl).
    filename = key_from_file_url(uploaded_file.fileUrl)

    # Below that, the engines either read the file from the bucket themselves
    # (ENGINES_READ_FROM_STORAGE) or get its bytes. Bytes go in one request
    # to a Cloud Run service over HTTP/1, which refuses a body over 32 MiB:
    # sending bytes, anything over FORWARD_MAX_BYTES (31 MiB) goes to our
    # engineers too, as on main.
    engine_key, stored_size = await _engine_storage_key(filename, size_bytes, deps)
    if stored_size is not None:
        size_bytes = stored_size
    limit_bytes = auto_price_limit(engines_read_by_key=engine_key is not None)
    if too_large_to_auto_price(size_bytes, limit_bytes):
        _refuse_large_file(uploaded_file, size_bytes, limit_bytes)

    if engine_key is not None:
        await _ensure_stored_geometry(uploaded_file, engine_key, stored_size, deps)
        return uploaded_file, filename, None, engine_key

    # StorageService is synchronous (network transfer of up to a 31 MiB file) --
    # calling it directly with no await/threadpool offload blocks the whole
    # single-process event loop on the single most latency-sensitive
    # customer-facing endpoint. Offload to Starlette's threadpool instead.
    # All providers (GCS / local) go through this one path, so a
    # provider swap needs no change here. quote/<x> falls back to order/<x>
    # inside get_file_content, so a promoted file still prices after the
    # quote copy has expired.
    content, dl_err, dl_status = await deps.run_in_threadpool(
        deps.storage_service.get_file_content, filename
    )
    if content is None:
        if dl_status == 404:
            raise HTTPException(status.HTTP_404_NOT_FOUND, "File not found in storage.")
        raise HTTPException(status.HTTP_500_INTERNAL_SERVER_ERROR, f"Failed to download file: {dl_err}")
    # The row's size was missing or wrong: the bytes decide. Never send the
    # engines more than one request can carry.
    if too_large_to_auto_price(len(content), limit_bytes):
        _refuse_large_file(uploaded_file, len(content), limit_bytes)
    return uploaded_file, filename, content, engine_key


async def _resolve_process(
    process_ref: Optional[str], deps: PricingDeps
) -> tuple[Optional[dict[str, Any]], ProcessFamily]:
    # Resolve the manufacturing process family FIRST — Material/Machine
    # compatibility below is validated against it. Reads Process.family
    # directly (an admin-set enum) instead of keyword-matching name/
    # description text, which used to silently default unrecognized
    # processes to FDM pricing with no error anywhere. A processId that
    # doesn't match any Process row is now a hard 400, not a guess.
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

    # No processId supplied (the customer flow has no process picker —
    # every real caller today defaults here). Previously this left
    # resolved_process as None, meaning Process.multiplier was silently
    # NEVER applied to a real customer quote — admins editing "Base
    # Multiplier" saw no effect, since nothing populated it here.
    # Resolve the default active Process for the assumed family (fdm)
    # instead, same as an explicit selection would. Oldest-first is an
    # arbitrary but stable tiebreak for today's real case (exactly one
    # Process per family) — a real picker is backlog #21 (auto process/
    # machine selection), not solved here.
    candidate_procs = [p for p in processes if p.family == effective_family]
    if len(candidate_procs) > 1:
        # processes.py now refuses a second active process per family; rows
        # from before that still price with the oldest. Say so loudly.
        logger.error(
            f"{len(candidate_procs)} active {effective_family} processes "
            f"({', '.join(sorted(p.name for p in candidate_procs))}); quoting with the oldest. Deactivate the extra ones."
        )
    default_proc = _default_process(processes, effective_family)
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
    # Try to find the material by exact name or ID
    # Since find_first doesn't support case-insensitive easily across all Prisma DBs,
    # we fetch all active materials and do the match in Python, matching the old logic.
    materials = await deps.reference_cache.get_active_materials()
    match = deps.resolve_by_id_or_label(materials, material_id, label_attr="name")
    # An unmatched materialId used to silently fall back to materials[0] —
    # whatever the DB happened to return first — so a stale/typo'd/deleted
    # material id quoted using a COMPLETELY DIFFERENT material's rate/density/
    # margin with no error anywhere. printerId/processId below already 400 on
    # no match; materialId is now consistent with that instead of being the
    # one silent-substitution path into the price.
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
    content: Optional[bytes],
    effective_family: ProcessFamily,
    match: Any,
    config: Any,
    deps: PricingDeps,
) -> tuple[Any, Optional[dict[str, Any]]]:
    # Resolve the machine so machine cost comes from the machine's own
    # economics (Machine.costPerHour per Julia variant), not a material-level
    # constant. Matches by DB id or (case-insensitive) name.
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
        # No machineId supplied — the real customer flow's actual state
        # today, since it has no machine picker at all. Previously this
        # left resolved_machine as None, meaning every such quote silently
        # fell back to the flat EngineSetting.default_printer_cost_per_hour
        # rate regardless of the part's size or the material's real print
        # temperature. Auto-select the cheapest available machine whose
        # build volume actually fits the part and whose temperature
        # capability covers the material, when known. "Nothing fits" is
        # not an error here — resolved_machine just stays None and pricing
        # falls back exactly as it does today.
        # Bounding box: the one an earlier slice of this file stored on the
        # UploadedFile (below, after slicing), else read from the file
        # itself. Upload stores none, so a file's first Calculate used to
        # skip machine selection and price on the flat default rate and the
        # default printer, unlike every later Calculate of the same file
        # (services/stl_bbox.py). Not from the request body: PriceRequest
        # carries no geometry (a stale `request.geometry` reference here once
        # raised AttributeError on every real no-machineId call).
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
        elif content is not None:
            upload_bbox = await asyncio.to_thread(deps.stl_bounding_box, content)
        else:
            # Read by key and not a readable STL (_ensure_stored_geometry):
            # no box to choose a machine with, as for an unreadable file.
            upload_bbox = None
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
                # The same cached rows as the rest of this route: no extra
                # queries per quote (it read both tables every time).
                machines=await deps.reference_cache.get_available_machines(),
                machine_materials=await deps.reference_cache.get_active_machine_materials(),
                material_cost_per_hour=match.machineCostPerHour if match else None,
            )
            if auto_selected:
                resolved_machine = auto_selected
            else:
                # Real geometry known, checked against every available
                # machine, and genuinely nothing fits — this used to fall
                # through silently to a flat default rate, quoting a price
                # for a part that can't actually be produced on anything we
                # have. machine_selection.py's own docstring says this
                # should never be a silent fallback; this is where that
                # promise is actually kept, for the customer flow's real
                # no-machineId path.
                reason = await deps.machine_selection.explain_no_fit(
                    deps.db,
                    bounding_box=upload_bbox,
                    process_family=effective_family,
                    material_print_temp_c=match.printTemperatureC if match else None,
                    rotation_x_deg=config.rotationXDeg,
                    rotation_y_deg=config.rotationYDeg,
                    rotation_z_deg=config.rotationZDeg,
                )
                # A "nothing fits" 400 is customer-facing, but production
                # (whoever's on call) needs a traceable log line too --
                # this was previously silent server-side, indistinguishable
                # in the logs from any other 400.
                logger.warning(
                    f"No machine fit for uploadedFileId={file_id} bbox={upload_bbox} "
                    f"family={effective_family} material={match.name if match else None}: {reason}"
                )
                raise HTTPException(status.HTTP_400_BAD_REQUEST, reason)

    # else: the file's size can't be read at all (not a readable STL) —
    # a data-quality gap, not a "doesn't fit" fact, so this falls back
    # to the flat default rate rather than blocking the quote.
    if resolved_machine and match:
        pair_rate = deps.machine_selection.material_rate_on_machine(
            await deps.reference_cache.get_active_machine_materials(),
            resolved_machine["id"],
            match.id,
        )
        if pair_rate is not None:
            # Flagged so the engine ranks it above the material's own rate.
            resolved_machine["costPerHour"] = pair_rate
            resolved_machine["materialRateOverride"] = True

    return machine_match, resolved_machine


async def _resolve_precision(
    precision_id: str,
    resolved_process: Optional[dict[str, Any]],
    deps: PricingDeps,
) -> Optional[dict[str, Any]]:
    # Resolve precision against the real DB PrecisionOption record (by UUID,
    # label, or keyword) instead of pricing_engine.py's own hardcoded
    # PRECISION_FACTORS fallback — an admin editing a precision's multiplier
    # in Admin previously had zero effect on the actual quote.
    resolved_precision: Optional[dict[str, Any]] = None
    # Id, label, or a legacy "1"/"2"/"3" code (services/precision.py).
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
    # A ParameterSet scoped to this specific resolved process wins over
    # the flat, technology-agnostic PrecisionOption above when both
    # exist for the same label — real per-process quality tiers
    # (docs/PRICING-ENGINE-SPEC.md) instead of one global precision list
    # shared across every process. Falls back to the flat match above
    # (or None) when no ParameterSet has been configured for this
    # process yet, so this is additive, not a behavior change for any
    # process without one.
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
    # #270: overhang/thin-wall are sent only when an admin DfmRule sets them.
    # An explicit value beats materialKey in DFM-Engine's resolve_thresholds,
    # so the old 45 deg / 2.0 mm literals made every material score on generic
    # thresholds. None -> DFM-Engine resolves material -> process -> global.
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


def _default_process(processes: list, family: Any) -> Any:
    """The process a quote uses when no processId is given: the oldest
    active one of the family (see _resolve_process)."""
    candidates = [p for p in processes if p.family == family]
    return min(candidates, key=lambda p: p.createdAt) if candidates else None


async def dfm_thresholds_for_material(
    material_id: Optional[str],
    material_key: Optional[str],
    process_family: str,
) -> Optional[tuple[Optional[float], Optional[float], float, float]]:
    """The DFM thresholds /pricing/calculate sends for this material, so the
    part card's /api/dfm/analyze call scores the part the same way and hits
    the same DFM cache entry. Resolves the material and process from the same
    catalog cache pricing reads: the material by id first (as pricing does),
    else by slicer key or name; the process as the family's default. None
    when no active material matches. Raises if the catalog can't be read."""
    from app.services import reference_cache
    from app.services.config import get_config
    from app.services.resolve import resolve_by_id_or_label

    materials = await reference_cache.get_active_materials()
    match = resolve_by_id_or_label(materials, material_id, label_attr="name") if material_id else None
    if match is None and material_key and material_key.strip():
        key = material_key.strip().lower()
        match = next(
            (
                m for m in materials
                if key in ((m.slicerMaterialKey or "").strip().lower(), (m.name or "").strip().lower())
            ),
            None,
        )
    if match is None:
        return None
    family = (process_family or "fdm").strip().lower()
    process = _default_process(await reference_cache.get_active_processes(), family)
    return _extract_dfm_thresholds(await get_config(), family, match.id, process.id if process else None)


def _raise_slicer_http_error(
    slicer_response: Any,
    original_name: str,
    support_enabled: str,
    too_complex_key: str,
    deps: PricingDeps,
    storage_key: Optional[str] = None,
) -> None:
    # A real slicer-service error is JSON with a "detail" field.
    # A platform-level failure (the hosting platform's own 502
    # proxy page while the service restarts) is a full HTML
    # document instead -- previously passed straight through,
    # dumping a wall of raw HTML + base64 font data into the
    # customer-facing UI as the error message. Found live
    # 2026-08-19 during a real slicer-service restart.
    if deps.slice_outcomes.is_part_timeout(slicer_response.status_code):
        # CuraEngine's per-part time limit: the slicer is healthy,
        # this part needs an engineer. Not a breaker failure, and
        # the raw detail (it carries the CuraEngine command line)
        # never reaches the customer (#232).
        logger.warning(
            f"Slice timed out for {original_name} "
            f"(support={support_enabled}); routed to engineers"
        )
        deps.slice_outcomes.TOO_COMPLEX.remember(too_complex_key)
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_ENTITY, deps.slice_outcomes.TOO_COMPLEX_MESSAGE
        )
    if slicer_response.status_code >= 500:
        # 5xx means slicer-service itself is unhealthy --
        # counts toward the breaker. A 4xx means it's up
        # and rejecting this specific request.
        deps.slicer_breaker.record_failure()
    try:
        detail = slicer_response.json().get("detail") or slicer_response.text
    except ValueError:
        detail = (
            f"Slicer service is temporarily unavailable "
            f"(HTTP {slicer_response.status_code}). Please try again in a moment."
        )
    logger.error(f"Slicer failed for {original_name} (HTTP {slicer_response.status_code}): {detail}")
    if storage_key and slicer_response.status_code == 413:
        # Read from the bucket, the file is over the slicer's own
        # SLICER_MAX_FILE_SIZE_BYTES (set below AUTO_PRICE_MAX_BYTES): our
        # engineers price it, like any other file too large to slice.
        try:
            measured = slicer_response.json()["measured_values"]["file_size_bytes"]
        except (ValueError, KeyError, TypeError):
            measured = None
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_ENTITY,
            large_file_detail(measured if isinstance(measured, int) else None, auto_price_max_bytes()),
        )
    if slicer_response.status_code == 413:
        logger.warning(f"Slice rejected for {original_name} (HTTP 413): file exceeds size limit")
        raise HTTPException(
            status.HTTP_413_CONTENT_TOO_LARGE,
            FILE_TOO_LARGE_MESSAGE,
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
    content: Optional[bytes],
    legacy_slicer_url: str,
    analyze_url: str,
    deps: PricingDeps,
    storage_key: Optional[str] = None,
) -> dict:
    # Runs once per key at a time and can outlive the request that
    # started it (slice_cache.single_flight), so it opens its own client
    # and turns every failure into an HTTPException itself: the breaker
    # then counts one failure per slice, not one per waiting request.
    cached = await deps.slice_cache.lookup(cache_key)
    if cached:
        logger.info(f"Slice cache hit for {uploaded_file.originalName} ({cache_key[:8]})")
        return cached

    # Circuit breaker, checked after the cache so a stored slice is still
    # served while the slicer is down. After repeated consecutive
    # slicer-service failures, fail fast with a clear 503 instead of making this
    # (the single most latency-sensitive customer-facing endpoint)
    # wait out the full 300s timeout on a service that's already known
    # to be down. Shared breaker instance with upload.py/slicer.py's
    # own slicer-service calls -- one outage should trip it for all
    # callers, not just whichever one happened to notice first.
    try:
        deps.slicer_breaker.before_call()
    except CircuitOpenError as e:
        logger.error(f"Slicer call for {uploaded_file.originalName} skipped — {e}")
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, str(e))

    try:
        async with deps.httpx_async_client() as client:
            # The bucket key instead of the bytes when the slicer reads
            # storage itself (ENGINES_READ_FROM_STORAGE): one Cloud Run
            # request can't carry more than 32 MiB. Never part of the slice
            # cache key: the same content under quote/ or order/ is the same slice.
            if storage_key:
                files_data = None
                form = {**slicer_data, "storageKey": storage_key}
            else:
                files_data = {"file": (uploaded_file.originalName, content, "application/octet-stream")}
                form = slicer_data
            headers = outbound_request_id_header()
            token = deps.get_cloud_run_identity_token(legacy_slicer_url)
            if token:
                headers["Authorization"] = f"Bearer {token}"

            slicer_response = await client.post(
                analyze_url,
                files=files_data,
                data=form,
                timeout=300.0,
                headers=headers,
            )
            if slicer_response.status_code != 200 and storage_key:
                reason = storage_read_failure(slicer_response)
                if reason:
                    # The slicer is up but can't read the bucket (GCS_BUCKET
                    # or access missing, object gone) or predates storageKey.
                    # Not an outage: the breaker doesn't count it. The file
                    # is over 31 MiB (only those go by key), too big to
                    # resend as bytes, so our engineers price it.
                    logger.warning(
                        f"Slicer could not read {uploaded_file.originalName} from storage "
                        f"(HTTP {slicer_response.status_code}, {reason}): routed to engineers"
                    )
                    raise HTTPException(
                        status.HTTP_422_UNPROCESSABLE_ENTITY,
                        large_file_detail(getattr(uploaded_file, "fileSizeBytes", None), FORWARD_MAX_BYTES + 1),
                    )
            if slicer_response.status_code != 200:
                _raise_slicer_http_error(
                    slicer_response,
                    uploaded_file.originalName,
                    slicer_data["supportEnabled"],
                    too_complex_key,
                    deps,
                    storage_key=storage_key,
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
        # Catch the known anyio connection-refused bug masquerading as an AttributeError
        if isinstance(e, AttributeError) and "getpeername" in str(e):
            error_msg = "Slicer service is unreachable (Connection Refused). Is it running on the correct port?"
            status_code = status.HTTP_503_SERVICE_UNAVAILABLE
        else:
            # The detail (repr(e)) goes to the log only, never the customer (H2).
            error_msg = "The slicer is unavailable. Please try again in a moment."
            status_code = status.HTTP_500_INTERNAL_SERVER_ERROR
        logger.exception(f"Slicer service error for {uploaded_file.originalName}: {e!r}")
        raise HTTPException(status_code, error_msg)


async def _run_dfm_check(
    *,
    content: Optional[bytes],
    original_name: str,
    overhang_threshold: Optional[float],
    thin_wall_limit: Optional[float],
    trapped_volume_limit: float,
    powder_escape_limit: float,
    process_family: str,
    dfm_material_key: Optional[str],
    config: Any,
    storage_key: Optional[str] = None,
    content_sha256: Optional[str] = None,
    triangle_count: Optional[int] = None,
) -> tuple[Optional[dict], Optional[str], Optional[str]]:
    """(result, error, error code). Never raises for a DFM failure: the
    slice runs alongside, and a part without a DFM score goes to manual
    review (verdict "consult") with its real price. That includes the
    engine failing to read the storage key it was sent (DFM_STORAGE_UNAVAILABLE):
    the slice still prices the part, so it is a DFM failure like any other,
    not a whole-part LARGE_FILE."""
    from app.services.dfm_engine import (
        DfmComplexityNotice,
        DfmStorageReadFailed,
        analyze_with_dfm_engine,
    )

    try:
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
                storage_key=storage_key,
                content_sha256=content_sha256,
                triangle_count=triangle_count,
            )
        except DfmStorageReadFailed as e:
            logger.warning(f"DFM can't read {original_name} from storage ({e.reason}): manual review")
            return None, str(e), "DFM_STORAGE_UNAVAILABLE"
        return result, None, None
    except HTTPException:
        raise
    except DfmComplexityNotice as e:
        logger.info(f"DFM skipped for {original_name}: {e.code} ({e.triangle_count} > {e.limit})")
        return None, str(e), e.code
    except Exception as e:
        logger.error(f"DFM analysis failed for {original_name}: {e}")
        return None, str(e), "DFM_UNAVAILABLE"


async def _refresh_retention(filename: str, deps: PricingDeps) -> None:
    # Creating a quote re-references the file: restart its retention clock
    # (GCS customTime) so the file outlives the quote it backs. Without
    # this, a file uploaded on day 0 and priced on day 20 would be
    # lifecycle-deleted on day 35 while its quote is valid until day 50,
    # and order creation would find nothing to promote. Runs inside the
    # gather below (so it adds no latency next to the multi-second slicer/
    # DFM calls); no-op on local disk; a failure is logged, never
    # raised -- it must not fail pricing.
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
        # We also pass the base properties as requested (originalName, fileUrl, etc.)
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
    # Previously this raised a hard HTTPException(400) right here, before any
    # price was ever computed -- the customer got a bare error string ("DFM
    # score 22 is below the acceptable threshold (30.0)."), no price, no
    # print-time/mass, nothing to act on. Contrast every OTHER "needs manual
    # review" outcome from dfm_policy.py below (e.g. a `manifold` rule firing
    # a `consult` verdict at score 45): those return a normal 200 with the
    # computed price/dfmVerdict, and the frontend (InlinePartCard.tsx) shows
    # the full breakdown with Confirm disabled and Get Help promoted -- the
    # graceful path. Git history (a1b63149, 2026-08-08) shows this hard gate
    # was added in the same PR that first wired dfm_score into pricing, with
    # no rationale recorded for why it bypasses the verdict system entirely;
    # dfm_policy.py already existed by then (2026-07-18). Folding it into the
    # same verdict system below instead of a second, cruder gate: a
    # below-threshold score now forces dfm_verdict to "block" (the same worst
    # action dfm_policy.py itself uses) but still lets the request fall
    # through to calculate_price() and return 200.
    score_below_threshold = dfm_score is not None and dfm_score < dfm_threshold

    # #187: the DFM policy rules are evaluated on this endpoint's own DFM
    # measurements only; request.dfmMeasurements is no longer read. Besides
    # being spoofable, the client's `thin_wall` was thin_wall_percentage (a
    # share of the part, 0-100) while the rule compares a thickness in mm,
    # so a clean part (0) warned and a thin one passed. dfm_result's
    # min_wall_thickness_mm is the unit the rule expects. With no usable
    # server result, no rule runs and dfm_score is None -> "consult" below.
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
            # Malformed measurements: don't guess, and don't 500 the quote.
            # Dropping the score routes the line to manual review below.
            logger.error(f"Malformed DFM measurements for {uploaded_file.originalName}; routing to manual review")
            dfm_score = None
            score_below_threshold = False
        else:
            measurements_dict = {
                "overhang": overhang_val,
                "thin_wall": thin_wall_val,
                "manifold": not manifold_val,  # True means it violates the rule (is not manifold)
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
                # DFM Rules integration
                dfm_charges = []
                for c in charges:
                    c_dict = c.model_dump()
                    c_dict["label"] = c.name  # Map name to label for frontend compatibility
                    dfm_charges.append(c_dict)

    # Merge the score-based gate into the same verdict severity system dfm_
    # policy.py uses, rather than a separate hardcoded check (see the
    # score_below_threshold comment above). "block" is already the most
    # severe action dfm_policy.py itself produces, so this only escalates,
    # never downgrades, whatever the rule-based evaluation found.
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
                "message": "This model is too detailed for our automatic printability check, so an engineer will review it.",
            }]
        else:
            dfm_violations = dfm_violations + [{
                "check": "dfm_service",
                "action": "consult",
                "severity": "hard",
                "code": dfm_error_code or "DFM_UNAVAILABLE",
                "message": "We could not finish the automatic printability check, so an engineer will review this part.",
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

    # A file link from the client may carry a signature; rows store it plain.
    file_id = canonical_file_url(request.uploadedFileId)
    if not file_id:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Missing uploadedFileId")

    # Resolved once, written back so every later use (slicer,
    # engine snapshot) sees the same server-decided value.
    request.config.supportMode = deps.resolve_support_mode(request.config, current_user)
    request.config.supportEnabled = request.config.supportMode != "off"
    # Only staff pick the machine. Anyone else is auto-selected, which also
    # checks build volume, print temperature and material qualification; an
    # explicit pick skipped those and priced on that machine's rate.
    if not deps.is_staff_caller(current_user):
        request.config.machineId = None

    uploaded_file, filename, content, engine_key = await _load_uploaded_file_and_content(file_id, deps)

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

    # ── Phase A: Validation-time startup cost ──────────────────────────
    # Runs before the slicer call because it depends only on already-resolved
    # configuration — no geometry or slicer output needed.
    # Formula: (startup_cost_base × precision_mul) / quantity
    # Result is injected into the pricing payload so calculate_price() reuses
    # it (Phase B) instead of recomputing the same value a second time.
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

    # 2. Resolve custom DFM thresholds — computed before the two network
    # calls below since it depends only on already-resolved process/material
    # context (not on the slicer's response), so both calls can start with
    # everything they need.
    overhang_threshold, thin_wall_limit, trapped_volume_limit, powder_escape_limit = (
        _extract_dfm_thresholds(db_config, process_family, mat_id, proc_id)
    )

    # "clearance" removed 2026-08-20 — see dfm_policy.py's
    # _BELOW_THRESHOLD_CHECKS comment; it was a dead field with no real
    # measurement ever backing it.
    # 3. Run the estimate + DFM concurrently — the ONE real estimate for this
    # quote (single-slice architecture: this response's geometry/slicer
    # stats are also returned to the caller below so the frontend never
    # needs its own separate pre-price slicerAnalyze() call, which used to
    # slice the same part twice with two chances for the preview and the
    # priced result to diverge) alongside the real server-side DFM
    # measurement. The two calls are independent — DFM analyzes the same
    # raw file bytes and doesn't depend on the estimate — so they're
    # gathered concurrently instead of run as two sequential `await`s,
    # mirroring upload.py's process_single_file.
    #
    # The price comes from a real CuraEngine slice (slicer-service /analyze).
    # The Tier 1 estimator that sat in front of it was retired 2026-10-16
    # (#391): the real slice is the price.
    #
    # printerId MUST be resolved_machine's real slicerPrinterId
    # ("julia_250"/"volterra_300_alf"), never its DB display name
    # ("Julia 250"/"Volterra 300 ALF") — the vendored .def.json files and
    # slicer.py's _PRINTER_QUALITY_DIR dict are keyed by the lowercase id,
    # not the human-readable Machine.name. Same class of bug as
    # materialKey (display label vs. real key) and the exact thing that
    # would have 500'd every auto-selected quote once real per-machine
    # definitions existed.
    #
    # materialKey: the Material row's slicerMaterialKey is now sent as-is.
    # This route used to prefix "fracktal_" and stop, producing e.g.
    # "fracktal_cf-nylon" — neither a bare key nor the full
    # "fracktal_cf-nylon_175" stem — which slicer-service 400s (issue #248).
    resolved_printer_id = (
        (resolved_machine.get("slicerPrinterId") if resolved_machine else None)
        or "julia_250"
    )
    # qualityType was never sent alongside layerHeight — slicer-service's
    # main.py defaults it to "normal" (main.py:48), so every real quote
    # got its correct numeric layer height (0.3/0.2/0.12mm from the DB
    # PrecisionOption) but was internally validated/nozzle-selected as if
    # it were always a "normal"-tier job, regardless of whether the
    # customer picked Draft or High. See _resolve_quality_type()'s
    # docstring above for the tier-classification landmine this replaced.
    resolved_layer_height = resolved_precision["layerHeightMm"] if resolved_precision else 0.2
    resolved_quality_type = deps.resolve_quality_type(resolved_precision)

    # Prices from a real slice: slicer-service /analyze.
    legacy_slicer_url = os.environ.get("SLICER_SERVICE_URL", "http://localhost:8002")
    analyze_url = f"{legacy_slicer_url}/analyze"
    resolved_material_key = deps.slicer_material_key(resolved_material)
    # The same file with the same slicer settings reuses its slice
    # (services/slice_cache.py): still a real slice, without the wait.
    # Read by key, the file isn't here: its key is named after that hash.
    content_hash = (
        content_sha256_of_key(engine_key)
        if engine_key
        else await asyncio.to_thread(deps.slice_cache.file_hash, content)
    )

    async def _run_legacy_slicer() -> dict:
        slicer_data = {
            "printerId": resolved_printer_id,
            "materialKey": resolved_material_key,
            "infillPercent": str(request.config.infillPercent),
            "layerHeight": str(resolved_layer_height),
            "qualityType": resolved_quality_type,
            # MUST be rotationXDeg/YDeg/ZDeg — apps/slicer-service's
            # main.py declares its Form params with that exact name
            # (see AnalyzeParams in api.ts, which sends both names
            # defensively). The old "rotationX"/"rotationY"/"rotationZ"
            # keys here never matched anything on the receiving end —
            # FastAPI just silently defaulted them to 0.0, meaning this
            # backend's own re-slice call NEVER actually rotated the
            # mesh, regardless of what the frontend sent. Found live
            # 2026-08-08 by slicing the same rotation twice and getting
            # byte-identical print time/layers both times.
            "rotationXDeg": str(request.config.rotationXDeg),
            "rotationYDeg": str(request.config.rotationYDeg),
            "rotationZDeg": str(request.config.rotationZDeg),
            "supportEnabled": "true" if request.config.supportEnabled else "false",
        }
        # This part timed out with these exact settings recently:
        # don't burn another full slice budget on it (#232).
        too_complex_key = deps.slice_outcomes.part_key(
            str(getattr(uploaded_file, "geometryHash", None) or uploaded_file.id), slicer_data
        )
        if deps.slice_outcomes.TOO_COMPLEX.seen(too_complex_key):
            raise HTTPException(
                status.HTTP_422_UNPROCESSABLE_ENTITY, deps.slice_outcomes.TOO_COMPLEX_MESSAGE
            )
        cache_key = deps.slice_cache.key_for(content_hash, slicer_data)
        # Identical requests arriving together (a double-click, a second
        # tab, a retry while the first is still slicing) share one slice.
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
                storage_key=engine_key,
            ),
        )

    # The material key DFM is run with; also recorded in the stored report's
    # provenance, so the two can never disagree.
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
            storage_key=engine_key,
            content_sha256=content_hash,
            triangle_count=_int_or_none(getattr(uploaded_file, "triangleCount", None)) if engine_key else None,
        ),
        _refresh_retention(filename, deps),
    )
    slicer_result = legacy_result or {}

    # #187: the score comes from this endpoint's own DFM call only. A
    # client-supplied dfmMeasurements.score is never used -- it was the
    # override hole (send score 95, skip the gate). The server call scores
    # the customer's chosen rotation (rotation_*_deg in _run_dfm), so the
    # old reason for preferring the client's number (it saw the rotated
    # part, the server didn't) no longer applies. No usable server result
    # (#188: failed/timed out, or malformed) leaves dfm_score None, which
    # forces dfmVerdict="consult" below: manual review, never a silent pass.
    dfm_score: Optional[int] = None
    if not dfm_error and dfm_result is not None:
        try:
            dfm_score = round(float(dfm_result["printability_score"]) * 100.0)
        except (KeyError, TypeError, ValueError):
            logger.error(f"Malformed DFM score for {uploaded_file.originalName}; routing to manual review")

    # Server-Side DFM Gate — reads EngineSetting.DFM_MIN_SCORE via the same
    # db_config already resolved above, matching the pattern
    # orders.py/customer.py's checkout gate already uses, instead of a
    # hardcoded 30. Before this fix, the four DFM-threshold call sites
    # (this gate, projects.py's DFM_LEAD_THRESHOLD, and orders.py/
    # customer.py's checkout gate) only agreed by coincidence — the seeded
    # EngineSetting default happens to be 30 — so editing DFM_MIN_SCORE via
    # the fully-supported admin console would silently make quote
    # calculation and project-routing diverge from what checkout actually
    # enforces.
    dfm_threshold = float(db_config.get("settings", {}).get("DFM_MIN_SCORE", 30.0))

    # Store the calculated geometry values back to the UploadedFile table.
    # We update unconditionally to capture the latest rotation/configuration changes.
    geometry_data = slicer_result.get("geometry", {})
    await _persist_uploaded_geometry(uploaded_file, geometry_data, deps)

    # Construct payload for calculate_price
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
    # DB-configured engine settings + process params (cached; falls back to
    # the engine's code defaults if config is empty/unavailable).
    payload["resolvedConfig"] = await deps.engine_config.get_config()
    # ── Phase A result injected here so calculate_price() reuses it ────────
    # Phase B (surface_area_cost + dfm_surcharge_total) is computed inside
    # calculate_price() after geometry is available from the slicer output.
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

    # Contract §4 item 2: mark a fallback line provisional. The schema has
    # no provisional/source column (and schema.prisma is Track A's), so the
    # estimate metadata is merged into the same engineSnapshotJson #230/#233
    # already write — additive keys only (estimateSource/provisional/
    # estimate/fallback), none of build_engine_snapshot's own keys touched,
    # so orders.py's result.total_price read is unaffected. Queryable as
    # "engineSnapshotJson"->>'estimateSource' (see routes/estimates.py).
    engine_snapshot = deps.build_engine_snapshot(payload, price_data)

    display_name = deps.quote_display_name(request.config.fileName, uploaded_file, file_id)
    # 4. Save QuoteLineItem snapshot
    # QuoteLineItem.calculatedPrice is the ONLY price field this model has --
    # orders.py's create_order_from_quote_lines multiplies it directly by
    # quantity for the real order total, and every internal quote view
    # (InternalDashboard/InternalQuotesList/InternalQuoteDetail) displays it
    # verbatim. It must be the price the customer was actually quoted.
    # price_data["calculatedPrice"] is pricing_engine.py's PRE-minimum-floor
    # value (calculated_unit, before max(calculated_unit, min_unit_price));
    # price_data["unit_price"] is the real, floor-applied price already
    # shown correctly on-screen during live configuration. Persisting the
    # pre-floor value here meant the minimum_unit_price floor was enforced
    # only for the on-screen number and silently dropped the moment a quote
    # became a real order -- a customer's part priced below the floor
    # (e.g. a tiny/quick print) would checkout at the un-floored price.
    # Found live 2026-08-12 while verifying every EngineSetting actually
    # affects a real price end-to-end, not assumed from the on-screen total.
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
        # Never set here before -- every real QuoteLineItem's folderPath (and
        # therefore every OrderItem's, since create_order_from_quote_lines
        # just copies it forward) was silently None. Internal's "Approve &
        # Create Quote" / re-Analyze flow reads this to re-fetch the original
        # file; with it always null, InternalQuoteBuilder.tsx fell back to
        # uploadedFileId=item.file.name (a bare filename, not a UUID or URL),
        # which pricing.py's own uuid.UUID(file_id) parse then 400s on, and
        # handleAnalyzeItem couldn't extract a stored filename at all ("Could
        # not determine the stored filename from the file URL"). Found live
        # 2026-08-12 via issue #132's follow-on internal-side symptoms.
        "folderPath": uploaded_file.fileUrl,
        "materialId": match.id if match else None,
        "processId": str(resolved_process["id"]) if resolved_process else None,
        # machine_match is only set on an explicit machineId; an
        # auto-selected machine (the real customer-flow path) previously
        # left this null even though a machine WAS chosen and priced —
        # the snapshot should reflect what actually determined the price.
        "machineId": machine_match.id if machine_match else (resolved_machine.get("id") if resolved_machine else None),
        "printTimeSeconds": int((slicer_result.get("slicer") or {}).get("printTimeSeconds", 0)),
        "filamentGrams": float((slicer_result.get("slicer") or {}).get("filamentGrams", 0)),
        "layers": int((slicer_result.get("slicer") or {}).get("layers", 0)),
        "supportVolumeMm3": float((slicer_result.get("slicer") or {}).get("supportVolumeMm3", 0)),
        "infillVolumeMm3": float((slicer_result.get("slicer") or {}).get("infillVolumeMm3", 0)),
        "shellVolumeMm3": float((slicer_result.get("slicer") or {}).get("shellVolumeMm3", 0)),
        "geometryHash": uploaded_file.geometryHash,
        # Direct FK to the exact UploadedFile row that was priced. Replaces the
        # non-deterministic find_first(geometryHash) fallback in orders.py and
        # customer.py that could return another customer's row when two customers
        # upload geometry-identical STLs (pre-launch audit 2026-09-18).
        "uploadedFileId": uploaded_file.id,
        "slicerJson": Json(slicer_result.get("slicer") or {}),
        # fileName snapshots the name of the EXACT UploadedFile row this caller
        # priced (looked up by id), so it is scoped to this quote line. Later
        # displays must use it rather than a fileUrl/geometryHash lookup: with
        # content-addressed dedupe those match other customers' rows too
        # (services/file_names.py). Not snapshotted when the row was found by
        # fileUrl (ambiguous which customer's row that is).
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

    # How this DFM result was produced: inputs, gate threshold, release.
    # Stored with the report so a score can be explained after the engine,
    # an admin DfmRule or a material's thresholds change.
    dfm_provenance = deps.build_dfm_provenance(
        # #270: score against the chosen material's DFM thresholds
        # (docs/contracts/dfm.md: materialKey must be sent). None for
        # an unmatched material -> process defaults, never PLA's.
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

    # with_paise: the engine sends no tax paise, so taxAmountPaise was left
    # empty while taxAmount was set (#449 M2).
    quote_line = await deps.db.quotelineitem.create(
        data=cast(QuoteLineItemCreateInput, with_paise(quote_data))
    )

    price_data["quoteLineId"] = quote_line.id
    price_data["dfmVerdict"] = dfm_verdict
    price_data["dfmScore"] = dfm_score
    # Single-slice architecture: hand back this request's own real geometry
    # + slicer stats so the frontend can render the viewer/debug panel from
    # THIS slice instead of running its own separate one beforehand.
    price_data["geometry"] = slicer_result.get("geometry") or {}
    price_data["slicer"] = slicer_result.get("slicer") or {}
    # Additive (contract §4 item 2): lets a client show a fallback line as
    # "estimated, pending confirmation". No existing consumer reads them;
    # the order-time review gate (orders.py) does not depend on the client.
    price_data["estimateSource"] = "slicer"  # always a real slice since #391
    _sl = slicer_result.get("slicer") or {}
    _support_mm3 = float(_sl.get("supportVolumeMm3") or 0.0)
    price_data["supportMode"] = request.config.supportMode
    price_data["supportsRequired"] = _support_mm3 >= SUPPORTS_REQUIRED_MIN_MM3
    price_data["supportGrams"] = round(
        _support_mm3 * float((resolved_material or {}).get("density") or 1.24) / 1000.0, 2
    )
    price_data["supportTimeSeconds"] = round(float(_sl.get("supportTimeS") or 0.0))
    price_data["provisional"] = False
    # The DFM engine routes fdm / sla / sls / mjf to their own check sets
    # (DFM-Engine #3). Any other family (polyjet, vacuum casting, dmls, ...)
    # still gets the FDM check set, so say so rather than presenting FDM
    # results as if they applied to that process.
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
    # Margin and the resolved machine are shop-floor/business detail, not
    # something a customer needs or should be able to see — this endpoint
    # has no auth requirement (guest checkout has to reach it), so this is
    # the only place that can actually enforce it; hiding these two fields
    # in the frontend alone would still leave them readable in the raw
    # network response to anyone opening devtools.
    if not deps.is_staff_caller(current_user):
        price_data["margin_price"] = None
        price_data["margin_price_paise"] = None
        price_data["marginPercent"] = None
        price_data["resolvedMachine"] = None

    return price_data
