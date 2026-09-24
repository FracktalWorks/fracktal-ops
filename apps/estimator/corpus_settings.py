"""
The exact settings CuraEngine ran with when `results.csv` was measured.

These are NOT the FC-1 machine-class seed values. The research corpus was
sliced *before* FC-1 existed, on CuraEngine's stock `fdmprinter` defaults —
outer wall 30 mm/s not 34, skin 30 not 48, 8 top + 6 bottom skin layers not
4 + 4, `support_structure=normal` not tree (research §4 and Appendix B, which
is the evidence for that finding). Scoring the estimator against
`results.csv` with the FC-1 numbers would be comparing two different jobs and
would silently invent accuracy.

So this module exists to keep that distinction explicit and in one place.
When FC-1's acceptance criterion (f) — "re-baseline
`docs/research/fdm-costing/results.csv`" — is done, this record is what gets
replaced, and the corpus test will start measuring against the settings the
platform actually quotes on.

Shaped as the contract's three request blocks so the corpus test drives the
same code path a real caller does.
"""

from __future__ import annotations

# ---------------------------------------------------------------------------
# Appendix B, "Effective engine values" + "CLI overrides sent".
# ---------------------------------------------------------------------------
BENCHMARK_PARAMETERS = {
    "layerHeightMm": 0.2,
    "initialLayerHeightMm": 0.3,
    "lineWidthMm": 0.4,
    "wallCount": 2,
    "topLayers": 8,
    "bottomLayers": 6,
    "infillPercent": 20,
    "infillPattern": "grid",
    "supportEnabled": False,
    "supportAngleDeg": 50,
    "supportDensityPercent": 15,
    "supportPattern": "zigzag",
    "supportType": "normal",
    "adhesionType": "brim",
}

BENCHMARK_MACHINE = {
    "nozzleDiameterMm": 0.4,
    "speeds": {
        "wall": 30,          # speed_wall_0
        "innerWall": 60,     # speed_wall_x
        "skin": 30,          # speed_topbottom
        "infill": 60,        # speed_infill
        "support": 60,       # speed_support
        "travel": 120,       # speed_travel
        "firstLayerPrint": 30,   # speed_layer_0
        "firstLayerTravel": 60,  # speed_travel_layer_0
    },
    "accelerationMmS2": 1000,
    "jerkMmS": 20,
    "minLayerTimeS": 6,       # cool_min_layer_time
    "minSpeedMmS": 10,        # cool_min_speed
    "startupTimeS": 0,        # CuraEngine's number excludes heat-up
    "brimLineCount": 6,
    "retractionMm": 6.5,
    "retractionSpeedMmS": 60,
    "primeSpeedMmS": 45,
    "initialLayerLineWidthFactor": 1.05,
    "skinOverlapPercent": 12,
    "skinRemovalWidthMm": 1.0,
    "skinExpandDistanceMm": 1.0,
    "supportXyDistanceMm": 0.7,
    "supportJoinDistanceMm": 2.0,
    "supportInterfaceLayers": 4,
    "supportInterfaceEnabled": True,
    "minimumSupportAreaMm2": 10,
}

BENCHMARK_MATERIAL = {
    "slicerMaterialKey": "pla",
    "densityGCm3": 1.24,
    "wasteFactor": 0.0,
    "speedMultiplier": 1.0,
}


def benchmark_request(part_name: str, supports: bool) -> dict:
    """A full contract-shaped request body for one corpus slice."""
    params = dict(BENCHMARK_PARAMETERS)
    params["supportEnabled"] = supports
    return {
        "fileRef": f"corpus://{part_name}",
        "fileFormat": "stl",
        "scale": {"unit": "mm", "factor": 1.0},
        "orientation": {"rotationXDeg": 0, "rotationYDeg": 0, "rotationZDeg": 0},
        "process": "fdm",
        "quantity": 1,
        "parameters": params,
        "machine": dict(BENCHMARK_MACHINE),
        "material": dict(BENCHMARK_MATERIAL),
        "mode": "exact",
        "backend": "estimator",
    }
