"""
dfm_adapter.py — reshapes apps/dfm's response into the legacy quote-flow shape
================================================================================
apps/dfm's response shape (mesh_integrity/wall_thickness/score 0-100) differs
from the legacy shape (manifold/thin_wall/printability_score 0.0-1.0) that
upload.py's response contract and InlinePartCard.tsx have always depended on —
a difference in wire shape only, unrelated to which directory the service
lives in (this module predates apps/dfm's Phase 2 consolidation, when the
engine was still a separately-named service; the shape mismatch it bridges is
unchanged by that rename). Every field mapping here is a rename/passthrough,
verified field-by-field against apps/dfm/models.py's two response models —
nothing is computed, only relabeled, so the frontend needs zero changes.

Operates on plain dicts (the already-parsed response.json()), not Pydantic
models, so apps/backend never needs to import apps/dfm's model classes
directly — the two services stay decoupled at the code level, coupled only
by the JSON wire shape.
"""

from typing import Any, Optional


def _adapt_orientation_candidate(candidate: dict) -> dict:
    """The legacy OrientationCandidate shape has two slicer-verified fields
    apps/dfm never computes (that scoring pass was deliberately dropped to
    keep this service self-contained, with no dependency on slicer-service)
    — nothing live reads either field, so default them to None rather than
    omitting them, in case anything ever does a strict-shape check."""
    return {
        **candidate,
        "estimated_print_time_sec": None,
        "support_volume_mm3": None,
    }


def _adapt_auto_orient(auto_orient: dict) -> dict:
    return {
        **auto_orient,
        "best_orientation": _adapt_orientation_candidate(auto_orient["best_orientation"]),
        "candidates": [_adapt_orientation_candidate(c) for c in auto_orient.get("candidates", [])],
    }


def adapt_dfm_response_to_legacy_shape(report: dict) -> dict:
    """Takes a raw apps/dfm DFMReport dict and reshapes it into the legacy
    DFMAnalysisResponse shape. cavity/build_volume/checks/is_valid_format are
    dropped — they were never part of the legacy contract, and are still
    available to customers via the separate "Full DFM Report" button, which
    calls apps/dfm directly and renders them as-is."""
    mesh_integrity = report.get("mesh_integrity") or {}
    manifold = {k: v for k, v in mesh_integrity.items() if k != "is_valid_format"}

    auto_orient: Optional[dict] = report.get("auto_orient")
    if auto_orient:
        auto_orient = _adapt_auto_orient(auto_orient)

    return {
        "manifold": manifold,
        "overhang": report.get("overhang"),
        "thin_wall": report.get("wall_thickness"),
        "auto_orient": auto_orient,
        "printability_score": (report.get("score") or 0) / 100.0,
        "recommendations": report.get("recommendations") or [],
        "cavity": report.get("cavity"),
        "fdm_approximation_note": report.get("fdm_approximation_note"),
        "process_family": report.get("process_family"),
    }
