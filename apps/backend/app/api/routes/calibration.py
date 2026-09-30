import logging
from typing import Any, List, Optional
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from app.api.core.db import db
from app.api.routes.auth import require_role, require_internal_key

router = APIRouter()
logger = logging.getLogger("uvicorn")

class CalibrationSampleIn(BaseModel):
    machine_key: str
    material_key: str
    model_time_s: float
    actual_time_s: float
    model_mass_g: float
    actual_mass_g: float
    height_mm: float
    volume_mm3: float
    geometry_hash: str
    settings_hash: str
    source: str = "tier2"
    estimator_parameters: dict = Field(default_factory=dict)
    estimator_version: Optional[str] = None
    slicer_version: Optional[str] = None
    orientation: Optional[str] = None
    scale: Optional[float] = None

class DisagreementAlertIn(BaseModel):
    machine_key: str
    material_key: str
    geometry_hash: str
    settings_hash: str
    time_delta_percent: float
    mass_delta_percent: float
    expected_error_band: float
    time_is_out: bool
    mass_is_out: bool
    reason: str
    estimator_version: Optional[str] = None
    slicer_version: Optional[str] = None

@router.post("/internal/calibration/samples", include_in_schema=False, dependencies=[Depends(require_internal_key)])
async def add_sample(sample: CalibrationSampleIn):
    from prisma import Json
    try:
        await db.calibrationsample.upsert(
            where={
                "machineKey_materialKey_geometryHash_settingsHash": {
                    "machineKey": sample.machine_key,
                    "materialKey": sample.material_key,
                    "geometryHash": sample.geometry_hash,
                    "settingsHash": sample.settings_hash,
                }
            },
            data={
                "create": {
                    "machineKey": sample.machine_key,
                    "materialKey": sample.material_key,
                    "process": "fdm",
                    "geometryHash": sample.geometry_hash,
                    "settingsHash": sample.settings_hash,
                    "modelTimeSeconds": sample.model_time_s,
                    "actualTimeSeconds": sample.actual_time_s,
                    "modelMassGrams": sample.model_mass_g,
                    "actualMassGrams": sample.actual_mass_g,
                    "heightMm": sample.height_mm,
                    "volumeMm3": sample.volume_mm3,
                    "estimatorParameters": Json(sample.estimator_parameters),
                    "source": sample.source,
                    "estimatorVersion": sample.estimator_version,
                    "slicerVersion": sample.slicer_version,
                    "orientation": sample.orientation,
                    "scale": sample.scale,
                },
                "update": {
                    "modelTimeSeconds": sample.model_time_s,
                    "actualTimeSeconds": sample.actual_time_s,
                    "modelMassGrams": sample.model_mass_g,
                    "actualMassGrams": sample.actual_mass_g,
                    "heightMm": sample.height_mm,
                    "volumeMm3": sample.volume_mm3,
                    "estimatorParameters": Json(sample.estimator_parameters),
                    "source": sample.source,
                }
            }
        )
        # Invalidate cache
        cache_key = f"{sample.machine_key}:{sample.material_key}"
        if cache_key in _calibration_cache:
            del _calibration_cache[cache_key]
        return {"status": "ok"}
    except Exception as e:
        logger.error(f"Error saving calibration sample: {e}", exc_info=True)
        raise HTTPException(status_code=500, detail="Internal Server Error")

@router.post("/internal/calibration/alerts", include_in_schema=False, dependencies=[Depends(require_internal_key)])
async def add_alert(alert: DisagreementAlertIn):
    try:
        await db.disagreementalert.create(
            data={
                "machineKey": alert.machine_key,
                "materialKey": alert.material_key,
                "geometryHash": alert.geometry_hash,
                "settingsHash": alert.settings_hash,
                "timeDeltaPercent": alert.time_delta_percent,
                "massDeltaPercent": alert.mass_delta_percent,
                "expectedErrorBand": alert.expected_error_band,
                "timeIsOut": alert.time_is_out,
                "massIsOut": alert.mass_is_out,
                "reason": alert.reason,
                "estimatorVersion": alert.estimator_version,
                "slicerVersion": alert.slicer_version,
            }
        )
        return {"status": "ok"}
    except Exception as e:
        logger.error(f"Error saving disagreement alert: {e}", exc_info=True)
        raise HTTPException(status_code=500, detail="Internal Server Error")

@router.get("/internal/calibration/samples/{machine_key}/{material_key}", include_in_schema=False, dependencies=[Depends(require_internal_key)])
async def get_samples_internal(machine_key: str, material_key: str):
    samples = await db.calibrationsample.find_many(
        where={
            "machineKey": machine_key,
            "materialKey": material_key
        }
    )
    return [
        {
            "machineKey": s.machineKey,
            "materialKey": s.materialKey,
            "modelTimeSeconds": s.modelTimeSeconds,
            "actualTimeSeconds": s.actualTimeSeconds,
            "modelMassGrams": s.modelMassGrams,
            "actualMassGrams": s.actualMassGrams,
            "heightMm": s.heightMm,
            "volumeMm3": s.volumeMm3,
            "geometryHash": s.geometryHash,
            "settingsHash": s.settingsHash,
            "source": s.source
        }
        for s in samples
    ]

import time
_calibration_cache = {}
_calibration_cache_expiry = {}
CACHE_TTL = 300  # 5 minutes

@router.get("/internal/calibration/fit/{machine_key}/{material_key}", include_in_schema=False, dependencies=[Depends(require_internal_key)])
async def get_calibration_fit_internal(machine_key: str, material_key: str):
    return await get_calibration_fit(machine_key, material_key)

@router.get("/internal/calibration/report/{machine_key}/{material_key}", dependencies=[Depends(require_role(["admin", "internal"]))])
async def get_calibration_fit(machine_key: str, material_key: str):
    cache_key = f"{machine_key}:{material_key}"
    now = time.monotonic()
    if cache_key in _calibration_cache and now < _calibration_cache_expiry.get(cache_key, 0):
        return _calibration_cache[cache_key]

    samples = await db.calibrationsample.find_many(
        where={
            "machineKey": machine_key,
            "materialKey": material_key
        }
    )
    
    n = len(samples)
    if n == 0:
        return {
            "machineKey": machine_key,
            "materialKey": material_key,
            "samples": 0,
            "applied": False,
            "timeA": 1.0,
            "timeB": 0.0,
            "massA": 1.0,
            "residualPercent": None,
            "rawModelBiasPercent": 0.0,
            "envelope": {"maxHeightMm": None, "maxVolumeMm3": None}
        }

    sum_x = sum(s.modelTimeSeconds for s in samples)
    sum_y = sum(s.actualTimeSeconds for s in samples)
    sum_x2 = sum(s.modelTimeSeconds**2 for s in samples)
    sum_xy = sum(s.modelTimeSeconds * s.actualTimeSeconds for s in samples)
    
    min_x = min(s.modelTimeSeconds for s in samples)
    max_x = max(s.modelTimeSeconds for s in samples)
    
    if n >= 2 and (max_x - min_x) > 1e-9:
        denom = n * sum_x2 - sum_x**2
        time_a = (n * sum_xy - sum_x * sum_y) / denom if denom > 0 else 1.0
        time_b = (sum_y - time_a * sum_x) / n
    else:
        time_a = sum_y / sum_x if sum_x > 0 else 1.0
        time_b = 0.0

    mass_denom = sum(s.modelMassGrams**2 for s in samples)
    mass_a = sum(s.modelMassGrams * s.actualMassGrams for s in samples) / mass_denom if mass_denom > 0 else 1.0

    residuals = []
    biases = []
    for s in samples:
        if s.actualTimeSeconds > 0:
            fitted = time_a * s.modelTimeSeconds + time_b
            residuals.append(abs(fitted - s.actualTimeSeconds) / s.actualTimeSeconds)
            biases.append((s.modelTimeSeconds - s.actualTimeSeconds) / s.actualTimeSeconds)
    
    residual_percent = sum(residuals) / len(residuals) * 100.0 if residuals else None
    bias_percent = sum(biases) / len(biases) * 100.0 if biases else 0.0

    max_height = max((s.heightMm for s in samples), default=None)
    max_volume = max((s.volumeMm3 for s in samples), default=None)

    result = {
        "machineKey": machine_key,
        "materialKey": material_key,
        "samples": n,
        "applied": n >= 20, # MIN_SAMPLES_FOR_FIT
        "timeA": time_a,
        "timeB": time_b,
        "massA": mass_a,
        "residualPercent": residual_percent,
        "rawModelBiasPercent": bias_percent,
        "envelope": {
            "maxHeightMm": max_height,
            "maxVolumeMm3": max_volume
        }
    }
    _calibration_cache[cache_key] = result
    _calibration_cache_expiry[cache_key] = now + CACHE_TTL
    return result

@router.get("/internal/calibration/alerts", dependencies=[Depends(require_role(["admin", "internal"]))])
async def get_calibration_alerts(limit: int = 100):
    alerts = await db.disagreementalert.find_many(
        order={"createdAt": "desc"},
        take=limit
    )
    return [
        {
            "id": a.id,
            "machineKey": a.machineKey,
            "materialKey": a.materialKey,
            "geometryHash": a.geometryHash,
            "settingsHash": a.settingsHash,
            "timeDeltaPercent": a.timeDeltaPercent,
            "massDeltaPercent": a.massDeltaPercent,
            "expectedErrorBand": a.expectedErrorBand,
            "timeIsOut": a.timeIsOut,
            "massIsOut": a.massIsOut,
            "reason": a.reason,
            "createdAt": a.createdAt.isoformat() if a.createdAt else None,
        }
        for a in alerts
    ]
