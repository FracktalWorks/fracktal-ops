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
from app.services.money import with_paise
from app.services.dfm_provenance import build_dfm_provenance, with_provenance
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
from app.services.stl_bbox import stl_bounding_box
from app.services import slice_outcomes
from app.services import slice_cache
from app.services.precision import normalize_precision_ref
from app.services.circuit_breaker import SLICER_SERVICE_BREAKER, CircuitOpenError
from app.api.core.request_context import outbound_request_id_header
from app.services.resolve import resolve_by_id_or_label
from app.services import reference_cache
from prisma.enums import ProcessFamily, AnalysisStatus
from prisma.types import QuoteLineItemCreateInput
from app.services.workflow_service import validate_upload_invariants
from typing import Any, Literal, Optional, cast
from app.api.routes.auth import get_current_user_optional
from app.api.core.errors import server_error
from app.services.order_drafts import QUOTE_VALIDITY_DAYS
from app.services.quote_calculation import PricingDeps, calculate_quote_price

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
    # Kept for response compatibility: always "slicer" / false since the
    # Tier 1 estimator was retired (#391); every price is a real slice.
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
    """Calculate the price for a 3D-printed part via server-authoritative pricing."""
    deps = PricingDeps(
        db=db,
        reference_cache=reference_cache,
        storage_service=storage_service,
        run_in_threadpool=run_in_threadpool,
        httpx_async_client=httpx.AsyncClient,
        slicer_breaker=SLICER_SERVICE_BREAKER,
        get_cloud_run_identity_token=get_cloud_run_identity_token,
        machine_selection=machine_selection,
        evaluate_dfm_policy=evaluate_dfm_policy,
        compute_startup_cost=compute_startup_cost,
        calculate_price=calculate_price,
        build_engine_snapshot=build_engine_snapshot,
        engine_config=engine_config,
        slice_cache=slice_cache,
        slice_outcomes=slice_outcomes,
        stl_bounding_box=stl_bounding_box,
        validate_upload_invariants=validate_upload_invariants,
        build_dfm_provenance=build_dfm_provenance,
        with_provenance=with_provenance,
        resolve_by_id_or_label=resolve_by_id_or_label,
        is_staff_caller=_is_staff_caller,
        quote_display_name=quote_display_name,
        resolve_quality_type=_resolve_quality_type,
        slicer_material_key=_slicer_material_key,
        resolve_support_mode=resolve_support_mode,
    )
    price_data = await calculate_quote_price(request, current_user, deps=deps)
    return PriceResponse(**price_data)
