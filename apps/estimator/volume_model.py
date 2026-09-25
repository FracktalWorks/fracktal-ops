"""
The volume path — SLA, DLP, SLS, MJF, DMLS (`ESTIMATION-ENGINE.md` §4.2).

These processes do **not** use the layer profile. Their cost genuinely is
dominated by volume and chamber occupancy, which is why bureaus price them
that way, and §4.2 is explicit that this is "a handful of trimesh calls, no
sectioning, no ray casting, no slicer". The whole non-FDM engine is four
numbers — part volume, bounding-box volume, height, surface area — which
`geometry.py` already produced; this module only adds layer count, build
packing, and the *convenience* machine-time figure.

> The pricing engine owns the rates and its number is authoritative (§4.2.3
> and contract §3.0). `estimatedMachineTimeSeconds` is returned only when the
> caller passes rates in, and never when it does not.

E8-E10 (per-process depth: SLA touch-point pillars, powder refresh factors,
DMLS post-processing chains) are explicitly out of scope for this pass.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field

VOLUME_PROCESSES = frozenset({"sla", "dlp", "sls", "mjf", "dmls"})

# §4.2.4: the bed supports the part on a powder bed, so these processes have
# no support structures at all and bill occupancy on the bounding box.
POWDER_BED_PROCESSES = frozenset({"sls", "mjf"})
BBOX_BILLED_PROCESSES = frozenset({"sls", "mjf", "dmls"})


@dataclass
class VolumeResult:
    layers: int = 0
    part_volume_mm3: float = 0.0
    parts_per_build: int | None = None
    build_share_percent: float | None = None
    estimated_machine_time_s: float | None = None
    warnings: list[str] = field(default_factory=list)


def estimate_volume_path(
    process: str,
    geometry: dict,
    parameters: dict,
    machine: dict,
    quantity: int = 1,
) -> VolumeResult:
    """
    §4.2.3 / §4.2.5. `layerHeightMm` is the only parameter this path needs;
    the rate fields are optional and, when absent, `estimatedMachineTimeSeconds`
    stays null rather than being invented.
    """
    res = VolumeResult()
    layer_h = float(parameters.get("layerHeightMm") or 0.0)
    height = float(geometry.get("heightMm") or 0.0)
    if layer_h > 0 and height > 0:
        res.layers = int(math.ceil(height / layer_h))

    res.part_volume_mm3 = float(geometry.get("volumeMm3") or 0.0)
    bbox_cc = float(geometry.get("boundingBoxVolumeMm3") or 0.0) / 1000.0

    build_volume = machine.get("buildVolumeMm")
    if build_volume and bbox_cc > 0:
        bx, by, bz = (float(v) for v in build_volume)
        build_cc = bx * by * bz / 1000.0
        packing = float(machine.get("packingEfficiency") or 0.0)
        if packing <= 0:
            # No admin-set packing efficiency: report occupancy but refuse to
            # invent a nesting yield. `partsPerBuild` stays null, which the
            # pricing engine reads as "allocate a full build share" (G-13).
            res.warnings.append(
                "machine.packingEfficiency not supplied — partsPerBuild cannot "
                "be computed, so per-build cost allocation is unavailable"
            )
        else:
            per_build = int(math.floor(build_cc * packing / bbox_cc))
            res.parts_per_build = max(per_build, 0)
            if res.parts_per_build > 0:
                res.build_share_percent = 100.0 / res.parts_per_build
            else:
                res.warnings.append(
                    "part does not fit the machine's build volume at the "
                    "configured packing efficiency"
                )

    # §4.2.3's derived time, only when the caller passes the two rates.
    per_layer = machine.get("timePerLayerSeconds")
    per_cc = machine.get("timePerCcSeconds")
    setup = machine.get("setupTimeSeconds")
    if per_layer is not None or per_cc is not None:
        t = 0.0
        if per_layer is not None:
            t += res.layers * float(per_layer)
        if per_cc is not None:
            t += (res.part_volume_mm3 / 1000.0) * float(per_cc)
        if setup is not None:
            t += float(setup)
        res.estimated_machine_time_s = t

    if process in POWDER_BED_PROCESSES:
        res.warnings.append(
            f"{process} is a powder-bed process — no support structures are "
            "estimated (the bed supports the part)"
        )
    if process == "dmls":
        res.warnings.append(
            "DMLS ships quote-on-request until it has calibration samples "
            "(ESTIMATION-ENGINE.md §4.2.6)"
        )
    return res
