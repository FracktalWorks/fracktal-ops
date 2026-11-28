from typing import Optional, List, Dict, Any
from pydantic import BaseModel

class SlicerOutput(BaseModel):
    printTimeSeconds: float
    filamentGrams: float
    filamentMeters: float
    # Extruded filament volume — density-independent, so downstream pricing can
    # recompute mass for whichever material is actually selected.
    filamentVolumeMm3: float = 0.0
    massGrams: float
    layers: int
    supportVolumeMm3: float
    infillVolumeMm3: float
    shellVolumeMm3: float
    # Per-TYPE time breakdown derived from G-code distance/modal-feedrate —
    # see the mapping comment in geometry.py::parse_print_statistics.
    # Additive plumbing for future pricing refinement; not yet consumed by
    # pricing_engine.py's cost formula.
    wallTimeS: float = 0.0
    infillTimeS: float = 0.0
    supportTimeS: float = 0.0
    skirtTimeS: float = 0.0

class GeometryOutput(BaseModel):
    volumeMm3: float
    surfaceAreaMm2: float
    boundingBox: list[float]
    triangleCount: int
    isManifold: bool
    vertexCount: Optional[int] = None
    fileSizeBytes: Optional[int] = None

class AnalyzeResponse(BaseModel):
    geometry: GeometryOutput
    slicer: SlicerOutput

class MeshComplexityErrorPayload(BaseModel):
    error_code: str
    message: str
    detail: Optional[str] = None
    measured_values: Dict[str, Any]
    configured_limits: Dict[str, Any]
    complexity_classification: str
    remediation: str

