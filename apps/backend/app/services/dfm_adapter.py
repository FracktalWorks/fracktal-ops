"""
dfm_adapter.py — reshapes apps/dfm-v2's response into apps/dfm's legacy shape
================================================================================
apps/dfm-v2 is now the one live DFM engine (see docs plan "DFM Checker" Phase 2 —
consolidation). Its response shape (mesh_integrity/wall_thickness/score 0-100)
differs from apps/dfm's legacy shape (manifold/thin_wall/printability_score
0.0-1.0) that upload.py's response contract and InlinePartCard.tsx already
depend on. Every field mapping here is a rename/passthrough, verified field-by-
field against apps/dfm/models.py and apps/dfm-v2/models.py — nothing is computed,
only relabeled, so the frontend needs zero changes.

Operates on plain dicts (the already-parsed response.json()), not Pydantic
models, so apps/backend never needs to import apps/dfm-v2's types — the two
services stay decoupled at the code level, coupled only by the JSON wire shape.
"""

from typing import Any, Optional


def _adapt_orientation_candidate(candidate: dict) -> dict:
    """apps/dfm's OrientationCandidate has two slicer-verified fields apps/dfm-v2
    never computes (that scoring pass was deliberately dropped to preserve
    apps/dfm-v2's isolation from slicer-service) — nothing live reads either
    field, so default them to None rather than omitting them, in case anything
    ever does a strict-shape check against apps/dfm's Pydantic model."""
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


def adapt_dfm_v2_to_legacy_shape(report: dict) -> dict:
    """Takes a raw apps/dfm-v2 DFMReport dict and reshapes it into apps/dfm's
    DFMAnalysisResponse shape. cavity/build_volume/checks/is_valid_format are
    dropped — they were never part of the legacy contract, and are still
    available to customers via the separate "Full DFM Report" button, which
    calls apps/dfm-v2 directly and renders them as-is."""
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
    }
