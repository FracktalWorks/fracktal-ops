from pydantic import BaseModel, Field
from typing import List, Dict, Any, Optional

class GeometryOutput(BaseModel):
    volumeMm3: float
    surfaceAreaMm2: float
    boundingBox: List[float]
    triangleCount: int
    isManifold: bool

class SlicerOutput(BaseModel):
    printTimeSeconds: float
    filamentGrams: float
    filamentMeters: float
    massGrams: float
    layers: int
    supportVolumeMm3: float
    infillVolumeMm3: float
    shellVolumeMm3: float

class DFMCheck(BaseModel):
    checkId: str
    category: str
    severity: str
    message: str
    recommendation: str
    affectedMachines: List[str]
    metadata: Dict[str, Any] = Field(default_factory=dict)

class DFMReport(BaseModel):
    overallStatus: str
    checks: List[DFMCheck]
    machineCompatibility: Dict[str, bool]
    complexityScore: float
    supportRatio: float
    printabilityScore: float
    suggestedMachines: List[str]

class DFMAnalyzeResponse(BaseModel):
    geometry: GeometryOutput
    slicer: Optional[SlicerOutput] = None
    dfm: DFMReport
