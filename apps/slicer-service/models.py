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

class GeometryOutput(BaseModel):
    volumeMm3: float
    surfaceAreaMm2: float
    boundingBox: list[float]
    triangleCount: int
    isManifold: bool

class AnalyzeResponse(BaseModel):
    geometry: GeometryOutput
    slicer: SlicerOutput

