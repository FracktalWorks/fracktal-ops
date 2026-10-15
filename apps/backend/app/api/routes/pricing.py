import asyncio
import logging
import os
from enum import Enum
import httpx
from fastapi import APIRouter, Depends, HTTPException, status
from app.api.core.rate_limit import ComputeRateLimit
from app.api.core.gcp_auth import get_cloud_run_identity_token
from starlette.concurrency import run_in_threadpool
from pydantic import BaseModel, Field
from app.services.file_links import canonical_file_url
from app.api.core.db import db
from app.services.storage_service import storage_service, key_from_file_url
from app.services.pricing_engine import (
    calculate_price,
    compute_startup_cost,
    build_engine_snapshot,
    PRICING_ENGINE_VERSION
)
from app.services import config as engine_config
from app.services.dfm_policy import evaluate as evaluate_dfm_policy
from app.services import machine_selection
from app.services import estimator_client, slice_outcomes
from app.services.circuit_breaker import SLICER_SERVICE_BREAKER, CircuitOpenError
from app.api.core.request_context import outbound_request_id_header
from app.services.resolve import resolve_by_id_or_label
from app.services import reference_cache
from prisma.enums import ProcessFamily, AnalysisStatus
from prisma.types import QuoteLineItemCreateInput
from typing import Any, Literal, Optional, cast
from app.api.routes.auth import get_current_user_optional
from app.api.routes.calibration import get_calibration_fit

router = APIRouter()
logger = logging.getLogger("uvicorn")

# ── Pydantic Models ────────────────────────────────────────────────────────

class GeometryInput(BaseModel):
    # ge=0 on every physical quantity below: without it a negative volume/area
    # (a malformed upload, a buggy caller) flows straight into arithmetic and
    # silently produces a negative material_cost / discounted price instead of
    # a 400 — see process_models.py's per-part cost models, which trust these
    # values as-is.
    volumeMm3: float = Field(ge=0)
    surfaceAreaMm2: float = Field(ge=0)
    boundingBox: list[float]
    triangleCount: int = Field(ge=0)
    isManifold: bool


class SlicerInput(BaseModel):
    printTimeSeconds: float = Field(ge=0)
    filamentGrams: float = Field(ge=0)
    filamentMeters: float = Field(ge=0)
    # Density-independent extruded volume from the slicer — preferred mass basis.
    # Optional so older cached slicer results keep working (falls back to filamentGrams).
    filamentVolumeMm3: Optional[float] = Field(default=None, ge=0)
    layers: int = Field(ge=0)
    supportVolumeMm3: float = Field(ge=0)
    infillVolumeMm3: float = Field(ge=0)
    shellVolumeMm3: float = Field(ge=0)
    # Per-TYPE time breakdown derived from G-code distance/modal-feedrate —
    # see geometry.py::parse_print_statistics in apps/slicer-service.
    # Optional/additive plumbing for a future pricing refinement; not yet
    # consumed by calculate_price()'s cost formula.
    wallTimeS: Optional[float] = Field(default=None, ge=0)
    infillTimeS: Optional[float] = Field(default=None, ge=0)
    supportTimeS: Optional[float] = Field(default=None, ge=0)
    skirtTimeS: Optional[float] = Field(default=None, ge=0)


class JobConfig(BaseModel):
    materialId: str = Field(default="PLA", description="Material ID or Name")
    infillPercent: int = Field(default=20, ge=0, le=100, description="Infill percentage (0-100)")
    precisionId: str = Field(default="standard", description="Precision level (draft, standard, high)")
    quantity: int = Field(default=1, ge=1, le=1000, description="Number of copies")
    machineId: Optional[str] = Field(default=None, description="Machine ID or name — machine cost comes from its costPerHour")
    processId: Optional[str] = Field(default=None, description="Process ID, name, or keyword (FDM/SLA/DLP/SLS/MJF/PolyJet/Vacuum Casting). Defaults to FDM.")
    rotationXDeg: float = Field(default=0.0, description="Rotation X in degrees")
    rotationYDeg: float = Field(default=0.0, description="Rotation Y in degrees")
    rotationZDeg: float = Field(default=0.0, description="Rotation Z in degrees")
    supportMode: Optional[Literal["auto", "off"]] = Field(
        default=None,
        description="'auto' (default): supports are generated wherever an overhang needs them, "
                    "as Fracktory does with Generate Support on -- a part that needs none prints "
                    "and prices exactly as without. 'off': print without supports; staff only, "
                    "a customer request is always treated as 'auto'.")
    supportEnabled: Optional[bool] = Field(
        default=None, description="Deprecated: use supportMode. Staff only; false = 'off'.")
    color: Optional[str] = Field(default=None, description="Color name or hex code")
    fileName: Optional[str] = Field(
        default=None, max_length=255,
        description="The customer's own name for this file. Snapshotted on the quote line so "
                    "quotes, orders and the staff views show it, not the storage hash.")


def quote_display_name(requested: Optional[str], uploaded_file: Any, file_id: str) -> Optional[str]:
    """The file name to snapshot on a quote line (configJson["fileName"]).

    The caller's own name for the file wins: it's their name for their part,
    so it can't leak anyone else's. The customer UI sends the stored file's
    URL as uploadedFileId, and a URL is shared by every upload of identical
    bytes (content-addressed storage), so the UploadedFile row found by URL
    may belong to another customer -- its originalName is used only when the
    row was looked up by its own id. Without either, nothing is snapshotted
    and services/file_names.py decides (which can end at the geometry hash:
    the "06c56dc2...ce" names seen on quotes and orders before this).
    """
    if requested:
        name = requested.replace("\\", "/").split("/")[-1]
        name = "".join(ch for ch in name if ch.isprintable()).strip()[:255]
        if name:
            return name
    if not file_id.startswith("http") and getattr(uploaded_file, "originalName", None):
        return uploaded_file.originalName
    return None


class DfmMeasurements(BaseModel):
    overhang: float = 0.0
    thin_wall: float = 0.0
    manifold: bool = True
    support_burn: float = 0.0
    oversize: bool = False
    trapped_volume: float = 0.0
    powder_escape: float = 9999.0
    score: Optional[float] = None
    # "clearance" field removed 2026-08-20 — no caller (frontend or
    # otherwise) ever populated it with a real measurement; it was always
    # the hardcoded 999.0 default that could never violate any threshold.
    # See dfm_policy.py's _BELOW_THRESHOLD_CHECKS comment for the full
    # reasoning. A caller that still sends "clearance" in its JSON body
    # (none do today) has it silently ignored by Pydantic rather than
    # rejected, so this is not a breaking change for any existing client.


class PriceRequest(BaseModel):
    uploadedFileId: str
    config: JobConfig
    # Accepted so existing clients don't 422, but ignored since #187: the
    # DFM score and rules use this endpoint's own server-side DFM call only.
    dfmMeasurements: Optional[DfmMeasurements] = None


class BreakDown(BaseModel):
    material_cost:    float
    material_cost_paise: Optional[int] = None
    machineTime_price: float
    machineTime_price_paise: Optional[int] = None
    support_cost:     float
    support_cost_paise: Optional[int] = None
    post_processing_cost: float
    post_processing_cost_paise: Optional[int] = None


class PriceResponse(BaseModel):
    quoteLineId: str
    total_price:    float
    total_price_paise: Optional[int] = None
    unit_price:     float
    unit_price_paise: Optional[int] = None
    shipping_price: float
    shipping_price_paise: Optional[int] = None
    break_down:     BreakDown
    # Absent (not zero) for a non-staff caller — see calculate_price_endpoint's
    # staff check below. Margin is the shop's own markup, never sent to a
    # customer/guest caller regardless of what the frontend chooses to render,
    # since this endpoint has no auth requirement and a network-inspecting
    # customer could otherwise read it straight off the response body.
    margin_price:   Optional[float] = None
    margin_price_paise: Optional[int] = None
    marginPercent:  Optional[float] = None
    calculatedPrice: float
    calculated_price_paise: Optional[int] = None
    minimumApplied:  bool
    # Additive, optional — real per-process cost detail (e.g. vacuum casting's
    # mold amortization, SLS's powder refresh) that the generic break_down
    # buckets above collapse away. None for FDM; every existing consumer of
    # break_down.* is unaffected since that shape is untouched.
    processBreakdown: Optional[dict] = None
    dfmVerdict: Optional[str] = None
    # Missing from this model despite the endpoint always setting
    # price_data["dfmScore"] below (twice) — the exact same
    # declared-dict-vs-model-field gap the resolvedMachine comment above
    # already hit once. Pydantic's default extra="ignore" silently dropped
    # it from every real response with no error anywhere, so
    # `pricing.dfmScore` on the frontend (customerJobStore.ts,
    # CustomerHomePage.tsx's handlePriceCalculated, GetHelpModal.tsx) has
    # always been undefined. Found 2026-09-12 while wiring an OpenAPI-
    # generated frontend type for this response — comparing the declared
    # schema against every field the frontend already expected surfaced
    # this immediately. The real order-confirmation DFM gate
    # (CustomerHomePage.tsx's failingDfmItems) reads dfmVerdict, not this
    # field, so it was never actually bypassed — this only fixes a blank
    # score in GetHelpModal's display.
    dfmScore: Optional[int] = None
    # Automatic supports: what this quote was priced with, and whether the
    # slice actually needed any (a part without overhangs slices identically
    # with supports allowed). Support cost is break_down.support_cost.
    supportMode: Optional[str] = None
    supportsRequired: Optional[bool] = None
    supportGrams: Optional[float] = None
    supportTimeSeconds: Optional[int] = None
    charges: Optional[list] = None
    fitReport: Optional[list] = None
    # The real slice's own geometry + slicer stats — added so /calculate is
    # the single authoritative slice for a quote. The frontend previously
    # made its own separate slicerAnalyze() call before this one purely to
    # get these numbers for the viewer/debug panel, slicing the same part
    # twice with two chances for the preview and the priced result to
    # diverge (and no way to keep applied rotation in sync between them).
    geometry: Optional[dict] = None
    slicer: Optional[dict] = None
    # Which real machine (auto-selected or explicit) this price and slice
    # are actually based on. {"id", "name", "buildVolumeMm"} when resolved
    # AND the caller is staff; None both in the data-quality-gap case
    # (upload-time geometry incomplete — a genuine "nothing fits" is a 400,
    # not a null here) and, deliberately, for every non-staff caller — see
    # calculate_price_endpoint's staff check below. Which machine actually
    # produces a part is shop-floor/operational detail, not something a
    # customer needs or should see; internal/admin still gets it, e.g. when
    # re-running a quote in the internal builder.
    # Re-declared 2026-08-17 -- was dropped from this model while the code
    # below kept setting it, so response_model=PriceResponse (Pydantic's
    # default "strip unknown fields" behavior) silently discarded it from
    # every real response with no error anywhere.
    resolvedMachine: Optional[dict] = None
    # Additive, optional (FC-5/E11, contracts/estimate.md §4 item 2):
    # "slicer" when CuraEngine priced this line, "estimator" when the slicer
    # was unavailable and the Tier 1 estimate was used; `provisional` is
    # true exactly in that fallback case (priced with the fallback margin
    # buffer, pending re-slice via /api/internal/estimates/reconcile-
    # provisional). Existing clients ignore both.
    estimateSource: Optional[str] = None
    provisional: Optional[bool] = None
    fdm_approximation_note: Optional[str] = None
    process_family: Optional[str] = None


# Process families the DFM engine has its own check set for; anything else
# falls through to its FDM checks (see DFM-Engine main.py's routing).
DFM_ENGINE_PROCESS_FAMILIES = frozenset({"fdm", "sla", "sls", "mjf"})


# ── Endpoints ──────────────────────────────────────────────────────────────

def _is_staff_caller(current_user: Optional[dict]) -> bool:
    """True only for an authenticated internal/admin caller. Anonymous
    (no token) and an authenticated customer both return False — margin and
    resolvedMachine are staff-only regardless of whether the caller happens
    to be logged in as an ordinary customer."""
    return bool(current_user) and current_user.get("role") in ("internal", "admin")


# Below this, a slice's support volume is extrusion noise, not a support.
SUPPORTS_REQUIRED_MIN_MM3 = 1.0


def _dfm_supports_likely(dfm_result: Optional[dict]) -> Optional[bool]:
    """Whether DFM saw any overhang needing support; None when DFM gave no
    usable answer. Used where no real slice exists (a Tier 1 fallback)."""
    overhang = (dfm_result or {}).get("overhang") if isinstance(dfm_result, dict) else None
    if not isinstance(overhang, dict) or overhang.get("overhang_percentage") is None:
        return None
    try:
        return float(overhang["overhang_percentage"]) > 0.0
    except (TypeError, ValueError):
        return None


def resolve_support_mode(config: "JobConfig", current_user: Optional[dict]) -> Literal["auto", "off"]:
    """The support mode this quote is priced with. Supports are automatic:
    CuraEngine adds them only where an overhang exceeds the machine record's
    support angle, the same rule Fracktory applies once Generate Support is
    ticked, and a part that needs none slices identically. Only staff may
    turn them off (a part designed to print unsupported); a customer or guest
    request is always 'auto', whatever it sends, so a customer can't buy a
    cheaper quote for a print that will fail."""
    if not _is_staff_caller(current_user):
        return "auto"
    if config.supportMode:
        return config.supportMode
    if config.supportEnabled is False:
        return "off"
    return "auto"


def _slicer_material_key(resolved_material: Optional[dict[str, Any]]) -> str:
    """The `materialKey` to send slicer-service's /analyze (issue #248).

    Send the key exactly as stored on `Material.slicerMaterialKey` -- the bare
    form (`pla`, `cf-nylon`) -- and never invent a `fracktal_` prefix.
    slicer-service (`materials.py::load_material`) resolves a bare key or the
    full canonical stem (`fracktal_pla_175`); the half-prefixed shape this
    function used to build (`fracktal_pla`) matches neither, and the live
    slicer answers it with `400 Invalid material id ... No matching XML
    configuration found` -- so every /pricing/calculate for a material that
    has a `slicerMaterialKey` failed. Verified against the live service
    2026-09-24: `pla`, `cf-nylon`, `fracktal_pla_175` -> 200;
    `fracktal_pla`, `fracktal_cf-nylon` -> 400.

    Falls back to the material's display label, then to PLA, exactly as
    before, when no key is stored.
    """
    key = (
        (resolved_material.get("slicerMaterialKey") if resolved_material else None)
        or (resolved_material.get("label") if resolved_material else None)
        or "PLA"
    )
    return str(key).strip()


_QUALITY_TIER_KEYWORDS: dict[str, str] = {
    "ultra": "ultra",
    "high": "high",
    "fine": "high",
    "standard": "standard",
    "normal": "normal",
    "medium": "normal",
    "low": "low",
    "draft": "draft",
    "fast": "low",
}



def _resolve_quality_type(resolved_precision: Optional[dict[str, Any]]) -> str:
    """The slicer-service quality tier ('low'|'normal'|'high'|'ultra').

    The DB PrecisionOption label is a display string ("Standard 0.2",
    "High 0.15"), not a tier, so it is mapped by keyword. Falls back to
    "normal" if the precision is missing or the label is unmappable.
    """
    label = (resolved_precision or {}).get("label") or ""
    for word in str(label).lower().replace("-", " ").split():
        tier = _QUALITY_TIER_KEYWORDS.get(word)
        if tier:
            return tier
    return "normal"


@router.post("/calculate", response_model=PriceResponse, dependencies=[Depends(ComputeRateLimit("calculate", 20))])
async def calculate_price_endpoint(
    request: PriceRequest,
    current_user: Optional[dict] = Depends(get_current_user_optional),
):
    """
    Calculate the price for a 3D-printed part via Server-Authoritative pricing.
    """
    # A file link from the client may carry a signature; rows store it plain.
    file_id = canonical_file_url(request.uploadedFileId)
    if not file_id:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Missing uploadedFileId")

    # Resolved once, written back so every later use (slicer, estimator,
    # engine snapshot) sees the same server-decided value.
    request.config.supportMode = resolve_support_mode(request.config, current_user)
    request.config.supportEnabled = request.config.supportMode != "off"

    uploaded_file = None
    if file_id.startswith("http"):
        uploaded_file = await db.uploadedfile.find_first(where={"fileUrl": file_id})
    else:
        import uuid
        try:
            uuid.UUID(file_id)
            uploaded_file = await db.uploadedfile.find_unique(where={"id": file_id})
        except ValueError:
            raise HTTPException(status.HTTP_400_BAD_REQUEST, f"uploadedFileId must be a valid UUID or a file URL, got: {file_id}")

    if not uploaded_file:
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"File {file_id} not found.")

    # Key = everything after /api/files/ (may contain a slash: quote/<sha>.stl).
    filename = key_from_file_url(uploaded_file.fileUrl)
    # StorageService is synchronous (network transfer of up to a 50MB file) --
    # calling it directly with no await/threadpool offload blocks the whole
    # single-process event loop on the single most latency-sensitive
    # customer-facing endpoint. Offload to Starlette's threadpool instead.
    # All providers (GCS / local) go through this one path, so a
    # provider swap needs no change here. quote/<x> falls back to order/<x>
    # inside get_file_content, so a promoted file still prices after the
    # quote copy has expired.
    content, dl_err, dl_status = await run_in_threadpool(storage_service.get_file_content, filename)
    if content is None:
        if dl_status == 404:
            raise HTTPException(status.HTTP_404_NOT_FOUND, "File not found in storage.")
        raise HTTPException(status.HTTP_500_INTERNAL_SERVER_ERROR, f"Failed to download file: {dl_err}")

    material_id = request.config.materialId

    # Resolve the manufacturing process family FIRST — Material/Machine
    # compatibility below is validated against it. Reads Process.family
    # directly (an admin-set enum) instead of keyword-matching name/
    # description text, which used to silently default unrecognized
    # processes to FDM pricing with no error anywhere. A processId that
    # doesn't match any Process row is now a hard 400, not a guess.
    resolved_process: Optional[dict[str, Any]] = None
    effective_family: ProcessFamily = ProcessFamily.fdm
    process_ref = request.config.processId
    if process_ref:
        processes = await reference_cache.get_active_processes()
        proc_match = resolve_by_id_or_label(processes, process_ref, label_attr="name")
        if proc_match is None:
            raise HTTPException(
                status.HTTP_400_BAD_REQUEST,
                f"Unknown process '{process_ref}' — no active Process row matches this id or name.",
            )
        effective_family = proc_match.family
        resolved_process = {"id": proc_match.id, "family": proc_match.family, "multiplier": proc_match.multiplier}
    else:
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
        candidate_procs = [p for p in await reference_cache.get_active_processes() if p.family == effective_family]
        default_proc = min(candidate_procs, key=lambda p: p.createdAt) if candidate_procs else None
        if default_proc is not None:
            resolved_process = {"id": default_proc.id, "family": default_proc.family, "multiplier": default_proc.multiplier}

    # Try to find the material by exact name or ID
    # Since find_first doesn't support case-insensitive easily across all Prisma DBs,
    # we fetch all active materials and do the match in Python, matching the old logic.
    materials = await reference_cache.get_active_materials()

    match = resolve_by_id_or_label(materials, material_id, label_attr="name")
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

    resolved_material: Optional[dict[str, Any]] = None
    if match:
        resolved_material = {
            "ratePerGram":        match.pricePerGram,
            "density":            match.density or 1.24,
            "label":              match.name,
            "slicerMaterialKey":  match.slicerMaterialKey,
            "marginPercent":      match.marginPercent,
            "pricePerArea":       match.pricePerArea,
            "startupCostBase":    match.startupCostBase,
            "machineCostPerHour": match.machineCostPerHour,
        }

    # Resolve the machine so machine cost comes from the machine's own
    # economics (Machine.costPerHour per Julia variant), not a material-level
    # constant. Matches by DB id or (case-insensitive) name.
    resolved_machine: Optional[dict[str, Any]] = None
    machine_match = None
    machine_id = request.config.machineId
    if machine_id:
        machines = await reference_cache.get_available_machines()
        machine_match = resolve_by_id_or_label(machines, machine_id, label_attr="name")
        if machine_match is None:
            raise HTTPException(status.HTTP_400_BAD_REQUEST, f"Unknown machine '{machine_id}'.")
        if machine_match.family != effective_family:
            raise HTTPException(
                status.HTTP_400_BAD_REQUEST,
                f"Machine '{machine_match.name}' is a {machine_match.family} machine, not compatible with the {effective_family} process.",
            )
        resolved_machine = {
            "id":              machine_match.id,
            "name":            machine_match.name,
            "costPerHour":     machine_match.costPerHour,
            "slicerPrinterId": machine_match.slicerPrinterId,
            "buildVolumeMm":   [machine_match.buildVolumeX, machine_match.buildVolumeY, machine_match.buildVolumeZ],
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
        # Bounding box comes from the UploadedFile's own upload-time
        # analysis (upload.py persists boundingBoxX/Y/Z), not the request
        # body — this is a single-slice pipeline now, so there's no
        # pre-slice geometry on PriceRequest to read (it only carries
        # uploadedFileId/config/dfmMeasurements; a stale `request.geometry`
        # reference here used to raise AttributeError on every real
        # no-machineId call, since PriceRequest was never given that field).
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
            auto_selected = await machine_selection.select_machine(
                db,
                bounding_box=upload_bbox,
                process_family=effective_family,
                material_print_temp_c=match.printTemperatureC if match else None,
                material_id=match.id if match else None,
                rotation_x_deg=request.config.rotationXDeg,
                rotation_y_deg=request.config.rotationYDeg,
                rotation_z_deg=request.config.rotationZDeg,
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
                reason = await machine_selection.explain_no_fit(
                    db,
                    bounding_box=upload_bbox,
                    process_family=effective_family,
                    material_print_temp_c=match.printTemperatureC if match else None,
                    rotation_x_deg=request.config.rotationXDeg,
                    rotation_y_deg=request.config.rotationYDeg,
                    rotation_z_deg=request.config.rotationZDeg,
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
        # else: bbox genuinely unknown (upload-time analysis incomplete) —
        # a data-quality gap, not a "doesn't fit" fact, so this falls back
        # to the flat default rate exactly as before rather than blocking
        # the quote on missing data.

    if resolved_machine and match:
        cached_overrides = await reference_cache.get_active_machine_materials()
        override = next(
            (o for o in cached_overrides if o.machineId == resolved_machine["id"] and o.materialId == match.id),
            None,
        )
        if override and override.isActive and override.costPerHourOverride is not None:
            resolved_machine["costPerHour"] = override.costPerHourOverride

    # Resolve precision against the real DB PrecisionOption record (by UUID,
    # label, or keyword) instead of pricing_engine.py's own hardcoded
    # PRECISION_FACTORS fallback — an admin editing a precision's multiplier
    # in Admin previously had zero effect on the actual quote.
    resolved_precision: Optional[dict[str, Any]] = None
    precision_ref = request.config.precisionId
    if precision_ref:
        precisions = await reference_cache.get_active_precision_options()
        prec_match = resolve_by_id_or_label(precisions, precision_ref, label_attr="label", allow_substring=True)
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
            all_param_sets = await reference_cache.get_active_parameter_sets()
            param_sets = [p for p in all_param_sets if p.processId == str(resolved_process["id"])]
            ps_match = resolve_by_id_or_label(
                param_sets, precision_ref, label_attr="label", match_id=False, allow_substring=True
            )
            if ps_match:
                resolved_precision = {
                    "id": ps_match.id,
                    "label": ps_match.label,
                    "multiplier": ps_match.multiplier,
                    "layerHeightMm": ps_match.layerHeightMm,
                }

    # ── Phase A: Validation-time startup cost ──────────────────────────
    # Runs before the slicer call because it depends only on already-resolved
    # configuration — no geometry or slicer output needed.
    # Formula: (startup_cost_base × precision_mul) / quantity
    # Result is injected into the pricing payload so calculate_price() reuses
    # it (Phase B) instead of recomputing the same value a second time.
    phase_a_payload: dict = {
        "config":           request.config.model_dump(),
        "resolvedMaterial":  resolved_material,
        "resolvedPrecision": resolved_precision,
        "resolvedConfig":    await engine_config.get_config(),
    }
    startup_phase_a = compute_startup_cost(phase_a_payload)
    logger.debug(
        f"Phase A startup_cost={startup_phase_a['startup_cost']:.2f} ₹ "
        f"(precision_mul={startup_phase_a['precision_mul']}, qty={startup_phase_a['quantity']})"
    )

    # 2. Resolve custom DFM thresholds — computed before the two network
    # calls below since it depends only on already-resolved process/material
    # context (not on the slicer's response), so both calls can start with
    # everything they need.
    from app.services.dfm_engine import analyze_with_dfm_engine, DfmComplexityNotice
    from app.services.config import get_config, dfm_rules_for

    db_config = await get_config()
    process_family = effective_family.value if isinstance(effective_family, ProcessFamily) else effective_family
    mat_id = match.id if match else None
    proc_id = str(resolved_process["id"]) if resolved_process else None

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
    # FC-5/E11: this used to POST straight to slicer-service's /analyze. It
    # now calls apps/estimator's POST /estimate (docs/contracts/estimate.md)
    # with backend=auto — CuraEngine (Tier 2) is still the binding FDM
    # number, but a slicer outage/timeout now yields a Tier 1 estimate with
    # a `fallback` block instead of a 500, and the contract §4 obligations
    # below (margin buffer, provisional marking, review gate, reconcile)
    # apply. See app/services/estimator_client.py for the request mapping
    # and what is (and deliberately is not) sent.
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
    # The estimator resolves bare keys, display names and full stems to the
    # exact shape slicer-service loads (apps/estimator/tier2_settings.py
    # resolve_material).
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
    resolved_quality_type = _resolve_quality_type(resolved_precision)

    # Estimator-only request prep: skipped entirely while ESTIMATOR_SERVICE_URL
    # is unset, so the legacy slicer path is byte-for-byte what it was.
    estimate_request: Optional[dict] = None
    if estimator_client.is_configured():
        # The machine's real nozzle (ESTIMATION-ENGINE.md §6.1 "nozzle diameter"
        # gap). An auto-selected machine's dict from machine_selection carries
        # no nozzleSizeMm, so it is looked up from the same cached machine list.
        nozzle_mm: Optional[float] = None
        if machine_match is not None and isinstance(getattr(machine_match, "nozzleSizeMm", None), (int, float)):
            nozzle_mm = float(machine_match.nozzleSizeMm)
        elif resolved_machine and resolved_machine.get("id"):
            try:
                cached_machine = next(
                    (m for m in await reference_cache.get_available_machines() if m.id == resolved_machine["id"]),
                    None,
                )
                if cached_machine is not None and isinstance(getattr(cached_machine, "nozzleSizeMm", None), (int, float)):
                    nozzle_mm = float(cached_machine.nozzleSizeMm)
            except Exception as e:  # a lookup gap must not fail the quote
                logger.warning(f"Could not resolve nozzle for machine {resolved_machine.get('id')}: {e}")

        calibration_fit = None
        if resolved_printer_id and match and getattr(match, "slicerMaterialKey", None):
            try:
                calibration_fit = await get_calibration_fit(
                    machine_key=resolved_printer_id,
                    material_key=match.slicerMaterialKey
                )
            except Exception as e:
                logger.warning(f"Could not fetch calibration fit: {e}")

        estimate_request = estimator_client.build_estimate_request(
            family=effective_family.value if isinstance(effective_family, ProcessFamily) else str(effective_family),
            quantity=request.config.quantity,
            rotation_deg=(request.config.rotationXDeg, request.config.rotationYDeg, request.config.rotationZDeg),
            layer_height_mm=resolved_layer_height,
            infill_percent=request.config.infillPercent,
            support_enabled=request.config.supportEnabled,
            slicer_printer_id=resolved_printer_id,
            quality_type=resolved_quality_type,
            resolved_machine=resolved_machine,
            nozzle_diameter_mm=nozzle_mm,
            resolved_material=resolved_material,
            material_id=match.id if match else None,
            density_g_cm3=float((resolved_material or {}).get("density") or 1.24),
            calibration=calibration_fit,
        )

    async def _run_estimate() -> Optional[dict]:
        try:
            # Contract §2.1: the caller rotates the mesh; the estimator only
            # records the orientation block. CPU-bound -> threadpool.
            mesh_bytes = await run_in_threadpool(
                estimator_client.rotate_mesh_for_estimate, content,
                request.config.rotationXDeg, request.config.rotationYDeg, request.config.rotationZDeg,
            )
        except ValueError as e:
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, str(e))
        try:
            return await estimator_client.call_estimate(mesh_bytes, uploaded_file.originalName, estimate_request)
        except estimator_client.EstimatorError as e:
            logger.error(
                f"Estimate failed for {uploaded_file.originalName} (HTTP {e.status_code}): {e.detail}"
            )
            if e.status_code >= 500:
                # The estimator itself is unavailable (down, timed out, circuit
                # open, auth misconfigured): price from slicer-service directly,
                # as before FC-5, instead of failing the quote. A 4xx is about
                # the part/request and is still the customer's answer.
                return None
            raise HTTPException(e.status_code, e.detail)

    # Legacy path: used only while ESTIMATOR_SERVICE_URL is unset (estimator not
    # deployed yet). Calls slicer-service directly, exactly as before FC-5.
    legacy_slicer_url = os.environ.get("SLICER_SERVICE_URL", "http://localhost:8002")
    analyze_url = f"{legacy_slicer_url}/analyze"
    resolved_material_key = _slicer_material_key(resolved_material)
    async def _run_legacy_slicer() -> dict:
        # Circuit breaker: after repeated consecutive slicer-service
        # failures, fail fast with a clear 503 instead of making this
        # (the single most latency-sensitive customer-facing endpoint)
        # wait out the full 300s timeout on a service that's already known
        # to be down. Shared breaker instance with upload.py/slicer.py's
        # own slicer-service calls -- one outage should trip it for all
        # callers, not just whichever one happened to notice first.
        try:
            SLICER_SERVICE_BREAKER.before_call()
        except CircuitOpenError as e:
            logger.error(f"Slicer call for {uploaded_file.originalName} skipped — {e}")
            raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, str(e))
        try:
            async with httpx.AsyncClient() as client:
                files_data = {"file": (uploaded_file.originalName, content, "application/octet-stream")}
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
                    "supportEnabled": "true" if request.config.supportEnabled else "false"
                }
                # This part timed out with these exact settings recently:
                # don't burn another full slice budget on it (#232).
                too_complex_key = slice_outcomes.part_key(
                    str(getattr(uploaded_file, "geometryHash", None) or uploaded_file.id), slicer_data
                )
                if slice_outcomes.TOO_COMPLEX.seen(too_complex_key):
                    raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, slice_outcomes.TOO_COMPLEX_MESSAGE)
                headers = outbound_request_id_header()
                token = get_cloud_run_identity_token(legacy_slicer_url)
                if token:
                    headers["Authorization"] = f"Bearer {token}"

                slicer_response = await client.post(
                    analyze_url, files=files_data, data=slicer_data, timeout=300.0,
                    headers=headers,
                )
                if slicer_response.status_code != 200:
                    # A real slicer-service error is JSON with a "detail" field.
                    # A platform-level failure (the hosting platform's own 502
                    # proxy page while the service restarts) is a full HTML
                    # document instead -- previously passed straight through,
                    # dumping a wall of raw HTML + base64 font data into the
                    # customer-facing UI as the error message. Found live
                    # 2026-08-19 during a real slicer-service restart.
                    if slice_outcomes.is_part_timeout(slicer_response.status_code):
                        # CuraEngine's per-part time limit: the slicer is healthy,
                        # this part needs an engineer. Not a breaker failure, and
                        # the raw detail (it carries the CuraEngine command line)
                        # never reaches the customer (#232).
                        logger.warning(
                            f"Slice timed out for {uploaded_file.originalName} "
                            f"(support={slicer_data['supportEnabled']}); routed to engineers"
                        )
                        slice_outcomes.TOO_COMPLEX.remember(too_complex_key)
                        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, slice_outcomes.TOO_COMPLEX_MESSAGE)
                    if slicer_response.status_code >= 500:
                        # 5xx means slicer-service itself is unhealthy --
                        # counts toward the breaker. A 4xx means it's up
                        # and rejecting this specific request.
                        SLICER_SERVICE_BREAKER.record_failure()
                    try:
                        detail = slicer_response.json().get("detail") or slicer_response.text
                    except ValueError:
                        detail = f"Slicer service is temporarily unavailable (HTTP {slicer_response.status_code}). Please try again in a moment."
                    logger.error(
                        f"Slicer failed for {uploaded_file.originalName} "
                        f"(HTTP {slicer_response.status_code}): {detail}"
                    )
                    if slicer_response.status_code == 422:
                        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, detail)
                    if slicer_response.status_code == 400:
                        raise HTTPException(status.HTTP_400_BAD_REQUEST, detail)
                    raise HTTPException(status.HTTP_500_INTERNAL_SERVER_ERROR, f"Slicer failed: {detail}")
                SLICER_SERVICE_BREAKER.record_success()
                return slicer_response.json()
        except HTTPException:
            raise
        except Exception as e:
            SLICER_SERVICE_BREAKER.record_failure()
            # Catch the known anyio connection-refused bug masquerading as an AttributeError
            if isinstance(e, AttributeError) and "getpeername" in str(e):
                error_msg = "Slicer service is unreachable (Connection Refused). Is it running on the correct port?"
                status_code = status.HTTP_503_SERVICE_UNAVAILABLE
            else:
                error_msg = f"Slicer service error: {repr(e)}"
                status_code = status.HTTP_500_INTERNAL_SERVER_ERROR

            logger.exception(f"Slicer service error for {uploaded_file.originalName}: {error_msg}")
            raise HTTPException(status_code, error_msg)

    async def _run_dfm() -> "tuple[Optional[dict], Optional[str], Optional[str]]":
        try:
            result = await analyze_with_dfm_engine(
                content, uploaded_file.originalName, "application/octet-stream",
                overhang_threshold, thin_wall_limit, False,
                trapped_volume_limit=trapped_volume_limit,
                powder_escape_limit=powder_escape_limit,
                process_family=process_family,
                # #270: score against the chosen material's DFM thresholds
                # (docs/contracts/dfm.md: materialKey must be sent). None for
                # an unmatched material -> process defaults, never PLA's.
                material_key=((match.slicerMaterialKey or match.name) if match else None),
                rotation_x_deg=request.config.rotationXDeg,
                rotation_y_deg=request.config.rotationYDeg,
                rotation_z_deg=request.config.rotationZDeg,
            )
            return result, None, None
        except DfmComplexityNotice as e:
            logger.info(f"DFM skipped for {uploaded_file.originalName}: {e.code} ({e.triangle_count} > {e.limit})")
            return None, str(e), e.code
        except Exception as e:
            logger.error(f"DFM analysis failed for {uploaded_file.originalName}: {e}")
            return None, str(e), "DFM_UNAVAILABLE"


    async def _refresh_retention() -> None:
        # Creating a quote re-references the file: restart its retention clock
        # (GCS customTime) so the file outlives the quote it backs. Without
        # this, a file uploaded on day 0 and priced on day 20 would be
        # lifecycle-deleted on day 35 while its quote is valid until day 50,
        # and order creation would find nothing to promote. Runs inside the
        # gather below (so it adds no latency next to the multi-second slicer/
        # DFM calls); no-op on local disk; a failure is logged, never
        # raised -- it must not fail pricing.
        try:
            await run_in_threadpool(storage_service.touch, filename)
        except Exception as e:
            logger.warning(f"Could not refresh retention clock for {filename}: {e}")

    estimate_resp: Optional[dict] = None
    legacy_result: Optional[dict] = None
    if estimator_client.is_configured():
        estimate_resp, (dfm_result, dfm_error, dfm_error_code), _ = await asyncio.gather(
            _run_estimate(), _run_dfm(), _refresh_retention()
        )
        if estimate_resp is None:
            logger.warning(f"Estimator unavailable for {uploaded_file.originalName}; pricing from slicer-service directly")
            legacy_result = await _run_legacy_slicer()
    else:
        legacy_result, (dfm_result, dfm_error, dfm_error_code), _ = await asyncio.gather(
            _run_legacy_slicer(), _run_dfm(), _refresh_retention()
        )
        estimate_resp = None

    is_fallback_estimate = False
    fallback_buffer_pct: Optional[float] = None
    if estimate_resp is None:
        slicer_result = legacy_result or {}
    else:
        # Map the contract §3 response back onto the geometry/slicer dicts every
        # consumer below (calculate_price, the UploadedFile write-back, the
        # QuoteLineItem columns, PriceResponse.geometry/.slicer) already reads.
        geometry_out, slicer_measured = estimator_client.to_legacy_shapes(
            estimate_resp, float((resolved_material or {}).get("density") or 1.24)
        )
        # Contract §4 item 1: a Tier 1 fallback must never be systematically
        # cheaper than a sliced quote. The buffer scales the estimate's
        # time/material/support INPUTS, so machine cost, material cost, support
        # cost, margin, the minimum-price floor and shipping weight are all
        # computed from the buffered job — not a top-up on the final number.
        # These buffered values are what priced the line, so they are what the
        # snapshot columns/slicerJson/response carry; the raw estimate is kept
        # in engineSnapshotJson["estimate"] for the reconcile comparison.
        is_fallback_estimate = estimator_client.is_fallback(estimate_resp)
        fallback_buffer_pct = estimator_client.margin_buffer_percent(db_config) if is_fallback_estimate else None
        if is_fallback_estimate:
            logger.warning(
                f"Estimate for {uploaded_file.originalName} fell back to Tier 1 "
                f"({estimate_resp['fallback'].get('reason')}: {estimate_resp['fallback'].get('detail')}); "
                f"pricing provisionally with a {fallback_buffer_pct}% margin buffer"
            )
            slicer_priced = estimator_client.apply_fallback_margin_buffer(slicer_measured, fallback_buffer_pct or 0.0)
        else:
            slicer_priced = slicer_measured
        slicer_result = {"geometry": geometry_out, "slicer": slicer_priced}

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
            dfm_score = int(float(dfm_result["printability_score"]) * 100.0)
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

    # Construct payload for calculate_price
    payload = {
        "geometry": slicer_result.get("geometry", {}),
        "slicer": slicer_result.get("slicer", {}),
        "config": request.config.model_dump()
    }

    # Store the calculated geometry values back to the UploadedFile table.
    # We update unconditionally to capture the latest rotation/configuration changes.
    geometry_data = slicer_result.get("geometry", {})
    if geometry_data:
        bbox = geometry_data.get("boundingBox", [])
        try:
            # We also pass the base properties as requested (originalName, fileUrl, etc.)
            await db.uploadedfile.update(
                where={"id": uploaded_file.id},
                data={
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
                    "analysisStatus": AnalysisStatus.ready
                }
            )
        except Exception as e:
            logger.error(f"Failed to persist geometry to UploadedFile {uploaded_file.id}: {str(e)}")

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
    payload["resolvedConfig"] = await engine_config.get_config()

    # ── Phase A result injected here so calculate_price() reuses it ────────
    # Phase B (surface_area_cost + dfm_surcharge_total) is computed inside
    # calculate_price() after geometry is available from the slicer output.
    payload["phaseA"] = startup_phase_a

    # DFM Rules integration
    dfm_charges = []
    dfm_verdict = None
    dfm_violations = []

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

            policy_result = await evaluate_dfm_policy(process_family, mat_id, measurements_dict)
            dfm_verdict = policy_result["verdict"]
            dfm_violations = policy_result["violations"]

            if policy_result.get("chargeIds"):
                charges = await db.postprocessingcharge.find_many(
                    where={"id": {"in": policy_result["chargeIds"]}, "isActive": True}
                )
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
                "message": "Automatic DFM analysis was skipped because this mesh exceeds the DFM complexity limit. Manual engineering review required.",
            }]
        else:
            dfm_violations = dfm_violations + [{
                "check": "dfm_service",
                "action": "consult",
                "severity": "hard",
                "code": dfm_error_code or "DFM_UNAVAILABLE",
                "message": "DFM analysis failed or timed out. Manual review required."
            }]

    payload["dfmCharges"] = dfm_charges
    payload["dfmVerdict"] = dfm_verdict
    payload["fitReport"] = dfm_violations

    try:
        price_data = calculate_price(payload)
    except Exception as e:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Failed to calculate price: {str(e)}",
        )

    from datetime import datetime, timedelta
    from prisma import Json

    # Contract §4 item 2: mark a fallback line provisional. The schema has
    # no provisional/source column (and schema.prisma is Track A's), so the
    # estimate metadata is merged into the same engineSnapshotJson #230/#233
    # already write — additive keys only (estimateSource/provisional/
    # estimate/fallback), none of build_engine_snapshot's own keys touched,
    # so orders.py's result.total_price read is unaffected. Queryable as
    # "engineSnapshotJson"->>'estimateSource' (see routes/estimates.py).
    engine_snapshot = build_engine_snapshot(payload, price_data)
    if estimate_resp is not None and estimate_request is not None:
        engine_snapshot.update(estimator_client.estimate_snapshot(
            estimate_resp,
            estimate_request,
            buffer_percent=fallback_buffer_pct,
            line_value=float(price_data.get("total_price") or 0.0),
            threshold=estimator_client.review_threshold(db_config),
            supports_likely=_dfm_supports_likely(dfm_result),
        ))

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
    quote_data = {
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
            **({"fileName": display_name} if (display_name := quote_display_name(request.config.fileName, uploaded_file, file_id)) else {}),
        }),
        "engineSnapshotJson": Json(engine_snapshot),
        "engineVersion": PRICING_ENGINE_VERSION,
        "dfmVerdict": dfm_verdict,
        "dfmScore": dfm_score,
        "expiresAt": datetime.utcnow() + timedelta(days=30),
        "status": "draft"
    }
    if dfm_result:
        quote_data["dfmAnalysisJson"] = Json(dfm_result)
    elif dfm_error:
        quote_data["dfmAnalysisJson"] = Json({
            "status": "failed",
            "error": dfm_error,
            **({"code": dfm_error_code} if dfm_error_code else {}),
        })

    quote_line = await db.quotelineitem.create(data=cast(QuoteLineItemCreateInput, quote_data))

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
    price_data["estimateSource"] = estimate_resp.get("source") if estimate_resp else "slicer"
    _sl = slicer_result.get("slicer") or {}
    _support_mm3 = float(_sl.get("supportVolumeMm3") or 0.0)
    price_data["supportMode"] = request.config.supportMode
    price_data["supportsRequired"] = _support_mm3 >= SUPPORTS_REQUIRED_MIN_MM3
    price_data["supportGrams"] = round(_support_mm3 * float((resolved_material or {}).get("density") or 1.24) / 1000.0, 2)
    price_data["supportTimeSeconds"] = round(float(_sl.get("supportTimeS") or 0.0))
    price_data["provisional"] = is_fallback_estimate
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
    if not _is_staff_caller(current_user):
        price_data["margin_price"] = None
        price_data["margin_price_paise"] = None
        price_data["marginPercent"] = None
        price_data["resolvedMachine"] = None
    return PriceResponse(**price_data)
