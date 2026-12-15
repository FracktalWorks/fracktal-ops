"""Record how a stored DFM result was produced.

QuoteLineItem.dfmAnalysisJson keeps the DFM engine's report for the part that
was priced, and the order gate reads the score snapshotted next to it. The
report alone could not say *why* a part scored 42 once the DFM engine, an
admin DfmRule or the material's thresholds changed later: it carried no
inputs and no version. This builds the `_provenance` block stored with every
report (and with a failed run), so a score can be explained and re-run.

Only what the backend actually sent is recorded. A threshold of None means
the backend sent none and DFM-Engine used its own default for that material
and process (resolve_thresholds: explicit > material > process > global);
the effective limits it applied are inside the report itself where it
returns them (e.g. thin_wall.limit_mm).

Pure: no I/O. The release comes from the environment the caller passes in.
"""

import typing
from datetime import datetime, timezone

PROVENANCE_KEY = "_provenance"


def build_dfm_provenance(
    *,
    material_key: typing.Optional[str],
    process_family: typing.Optional[str],
    rotation_deg: typing.Sequence[typing.Optional[float]],
    overhang_threshold: typing.Optional[float],
    thin_wall_limit: typing.Optional[float],
    trapped_volume_limit: typing.Optional[float],
    powder_escape_limit: typing.Optional[float],
    dfm_min_score: typing.Optional[float],
    release: typing.Optional[str],
    dfm_result: typing.Optional[dict] = None,
    now: typing.Optional[datetime] = None,
) -> dict:
    engine_version = None
    if isinstance(dfm_result, dict):
        engine_version = dfm_result.get("engine_version")
    return {
        "analyzedAt": (now or datetime.now(timezone.utc)).isoformat(),
        # The backend build that called the engine (Cloud Run revision or
        # Sentry release). DFM-Engine does not report its own build yet; when
        # it adds `engine_version` to its result, it is picked up here.
        "backendRelease": release,
        "dfmEngineVersion": engine_version,
        "inputs": {
            "materialKey": material_key,
            "processFamily": process_family,
            "rotationDeg": [None if r is None else float(r) for r in rotation_deg],
            "overhangThresholdDeg": overhang_threshold,
            "thinWallLimitMm": thin_wall_limit,
            "trappedVolumeLimitMm3": trapped_volume_limit,
            "powderEscapeLimitMm": powder_escape_limit,
        },
        # The order gate's threshold when this part was priced.
        "dfmMinScore": dfm_min_score,
    }


def with_provenance(analysis: dict, provenance: dict) -> dict:
    """The report to store: the engine's result (or the failure record) plus
    its provenance. Never mutates the engine's dict."""
    return {**analysis, PROVENANCE_KEY: provenance}
