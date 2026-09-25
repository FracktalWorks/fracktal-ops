"""
Wire models for `POST /estimate` — `docs/contracts/estimate.md` §2 and §3.

The validation rules here are not incidental; three of them are named in the
contract as the specific failure modes to design against:

  - **`scale` and `orientation` are mandatory.** No implicit default, no
    guessing (§2.1, prevents G-1: an inch STL quotes 16,387x wrong).
  - **`slicerMaterialKey` is required for FDM.** Omitting it is a 400, "not a
    silent PLA default" — the exact bug that survived for months.
  - **Unknown keys in `parameters` are a 400.** "Silent-ignore is the failure
    mode that hid the materialKey bug" (§2.1 / G-11). Pydantic's
    `extra="forbid"` is what implements this, and it is applied to every
    nested block, not just `parameters`, because a typo'd `machine` field is
    the same class of silent mispricing.

`process` also gates which parameters are legal: "Sending FDM keys such as
`wallCount` or `infillPercent` on an SLS request is a `400`" (§3.0).
"""

from __future__ import annotations

from typing import Annotated, Any, Literal, Optional

from pydantic import BaseModel, ConfigDict, Field, model_validator

Process = Literal["fdm", "sla", "dlp", "sls", "mjf", "dmls"]
Backend = Literal["auto", "estimator", "slicer"]
Mode = Literal["fast", "exact"]
FileFormat = Literal["stl", "obj", "3mf", "step", "iges", "stp", "igs"]

# Everything in `parameters` other than these is FDM-only. Contract §3.0:
# the volume path "reduces to layerHeightMm plus any process-specific
# toggles".
VOLUME_PATH_PARAMETERS = frozenset({"layerHeightMm", "initialLayerHeightMm"})


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Scale(Strict):
    unit: Literal["mm", "cm", "m", "in"]
    factor: float = Field(default=1.0, gt=0)


class Orientation(Strict):
    rotationXDeg: float = 0.0
    rotationYDeg: float = 0.0
    rotationZDeg: float = 0.0


class Parameters(Strict):
    layerHeightMm: float = Field(gt=0)
    initialLayerHeightMm: Optional[float] = Field(default=None, gt=0)
    lineWidthMm: Optional[float] = Field(default=None, gt=0)
    wallCount: Optional[int] = Field(default=None, ge=0)
    topLayers: Optional[int] = Field(default=None, ge=0)
    bottomLayers: Optional[int] = Field(default=None, ge=0)
    infillPercent: Optional[float] = Field(default=None, ge=0, le=100)
    infillPattern: Optional[str] = None
    supportEnabled: Optional[bool] = None
    supportAngleDeg: Optional[float] = Field(default=None, ge=0, le=90)
    supportDensityPercent: Optional[float] = Field(default=None, ge=0, le=100)
    supportPattern: Optional[str] = None
    supportType: Optional[Literal["normal", "tree"]] = None
    adhesionType: Optional[Literal["skirt", "brim", "raft", "none"]] = None


class Speeds(Strict):
    wall: Optional[float] = Field(default=None, gt=0)
    innerWall: Optional[float] = Field(default=None, gt=0)
    skin: Optional[float] = Field(default=None, gt=0)
    infill: Optional[float] = Field(default=None, gt=0)
    support: Optional[float] = Field(default=None, gt=0)
    travel: Optional[float] = Field(default=None, gt=0)
    # Additions the FC-1 machine-class record carries that contract v1.0's
    # `machine.speeds` does not list yet — see settings.build_fdm_settings.
    firstLayerPrint: Optional[float] = Field(default=None, gt=0)
    firstLayerTravel: Optional[float] = Field(default=None, gt=0)


class Machine(Strict):
    machineId: Optional[str] = None
    slicerPrinterId: Optional[str] = None
    estimatorProfileKey: Optional[str] = None
    qualityProfileKey: Optional[str] = None
    nozzleDiameterMm: Optional[float] = Field(default=None, gt=0)
    buildVolumeMm: Optional[list[float]] = None
    speeds: Speeds = Field(default_factory=Speeds)
    accelerationMmS2: Optional[float] = Field(default=None, gt=0)
    jerkMmS: Optional[float] = Field(default=None, gt=0)
    minLayerTimeS: Optional[float] = Field(default=None, ge=0)
    startupTimeS: Optional[float] = Field(default=None, ge=0)

    # --- FC-1 machine-class record fields, optional (see settings.py) ------
    minSpeedMmS: Optional[float] = Field(default=None, ge=0)
    brimLineCount: Optional[int] = Field(default=None, ge=0)
    retractionMm: Optional[float] = Field(default=None, ge=0)
    retractionSpeedMmS: Optional[float] = Field(default=None, gt=0)
    primeSpeedMmS: Optional[float] = Field(default=None, gt=0)
    initialLayerLineWidthFactor: Optional[float] = Field(default=None, gt=0)

    # --- Cura settings the model reads that have no contract home yet ------
    skinOverlapPercent: Optional[float] = Field(default=None, ge=0, le=100)
    skinRemovalWidthMm: Optional[float] = Field(default=None, ge=0)
    skinExpandDistanceMm: Optional[float] = Field(default=None, ge=0)
    supportXyDistanceMm: Optional[float] = Field(default=None, ge=0)
    supportJoinDistanceMm: Optional[float] = Field(default=None, ge=0)
    supportInterfaceLayers: Optional[int] = Field(default=None, ge=0)
    supportInterfaceEnabled: Optional[bool] = None
    minimumSupportAreaMm2: Optional[float] = Field(default=None, ge=0)

    # --- volume-path rates (§4.2.3 / §4.2.5) -------------------------------
    packingEfficiency: Optional[float] = Field(default=None, gt=0, le=1)
    timePerLayerSeconds: Optional[float] = Field(default=None, ge=0)
    timePerCcSeconds: Optional[float] = Field(default=None, ge=0)
    setupTimeSeconds: Optional[float] = Field(default=None, ge=0)


class Material(Strict):
    materialId: Optional[str] = None
    slicerMaterialKey: Optional[str] = None
    densityGCm3: float = Field(gt=0)
    wasteFactor: float = Field(default=0.0, ge=0)
    speedMultiplier: float = Field(default=1.0, gt=0)
    printTempC: Optional[float] = None
    bedTempC: Optional[float] = None


class CalibrationEnvelope(Strict):
    maxHeightMm: Optional[float] = Field(default=None, gt=0)
    maxVolumeMm3: Optional[float] = Field(default=None, gt=0)


class CalibrationBlock(Strict):
    timeA: float = 1.0
    timeB: float = 0.0
    massA: float = 1.0
    samples: int = Field(default=0, ge=0)
    envelope: CalibrationEnvelope = Field(default_factory=CalibrationEnvelope)
    residualPercent: Optional[float] = Field(default=None, ge=0)


class EstimateRequest(Strict):
    fileRef: Optional[str] = None
    fileFormat: Optional[FileFormat] = None

    # Mandatory. The contract is explicit that there is no implicit default.
    scale: Scale
    orientation: Orientation

    process: Process = "fdm"
    quantity: int = Field(default=1, ge=1)

    parameters: Parameters
    machine: Machine = Field(default_factory=Machine)
    material: Material
    calibration: Optional[CalibrationBlock] = None

    mode: Mode = "fast"
    backend: Backend = "auto"
    timeoutMs: int = Field(default=120_000, gt=0)
    idempotencyKey: Optional[str] = None

    @model_validator(mode="after")
    def _contract_rules(self) -> "EstimateRequest":
        if self.process == "fdm":
            if not self.material.slicerMaterialKey:
                raise ValueError(
                    "material.slicerMaterialKey is required for FDM — omitting it "
                    "is a 400, not a silent PLA default (contracts/estimate.md §2.1)"
                )
        else:
            supplied = {
                name
                for name, value in self.parameters.model_dump(exclude_unset=True).items()
                if value is not None
            }
            fdm_only = sorted(supplied - VOLUME_PATH_PARAMETERS)
            if fdm_only:
                raise ValueError(
                    f"FDM-only parameter(s) {fdm_only} sent on a '{self.process}' "
                    "request; the volume path takes layerHeightMm only "
                    "(contracts/estimate.md §3.0)"
                )
            if self.backend == "slicer":
                raise ValueError(
                    f"backend='slicer' is FDM only; '{self.process}' has no slicer "
                    "to call (contracts/estimate.md §1)"
                )
        return self


# --------------------------------------------------------------------- output


class GeometryOut(BaseModel):
    volumeMm3: float
    surfaceAreaMm2: float
    boundingBoxMm: list[float]
    boundingBoxVolumeMm3: float
    orientedBoundingBoxMm: list[float]
    orientedBoundingBoxVolumeMm3: float
    heightMm: float
    packingRatio: float
    triangleCount: int
    isWatertight: bool
    geometryHash: str
    unitWarning: Optional[str] = None


class EstimateOut(BaseModel):
    printTimeSeconds: Optional[float] = None
    layers: int = 0
    partVolumeMm3: Optional[float] = None
    supportVolumeMm3: Optional[float] = None
    massGrams: Optional[float] = None
    supportMassGrams: Optional[float] = None
    buildSharePercent: Optional[float] = None
    partsPerBuild: Optional[int] = None
    estimatedMachineTimeSeconds: Optional[float] = None
    timeByFeature: Optional[dict[str, float]] = None
    volumeByFeature: Optional[dict[str, float]] = None


class FallbackOut(BaseModel):
    attemptedBackend: str
    reason: Literal["timeout", "unavailable", "error", "invalid_output"]
    detail: str
    retryable: bool
    retryAfterS: Optional[int] = None


class ConfidenceOut(BaseModel):
    level: Literal["measured", "calibrated", "uncalibrated", "extrapolating"]
    expectedErrorPercent: float
    calibrationSamples: int
    warnings: list[str] = Field(default_factory=list)


class SettingsEchoOut(BaseModel):
    verified: bool
    divergences: list[dict[str, Any]] = Field(default_factory=list)


class EstimateResponse(BaseModel):
    geometry: GeometryOut
    estimate: EstimateOut
    source: Literal["slicer", "estimator"]
    fallback: Optional[FallbackOut] = None
    confidence: ConfidenceOut
    settingsEcho: Optional[SettingsEchoOut] = None
    engineVersion: str
    computeMs: float
    cacheHit: bool = False


class ProfilesResponse(BaseModel):
    slicerPrinterIds: list[str]
    estimatorProfileKeys: list[str]
    qualityProfileKeys: list[str]
    materialKeys: list[str]
    slicerHealthy: bool
    # Additive to contract §7: which machine-class seed each printer's
    # settings come from (both tiers share it).
    machineClassByPrinter: dict[str, str] = Field(default_factory=dict)


Quantity = Annotated[int, Field(ge=1)]
