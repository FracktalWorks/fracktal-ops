"""Turn a stored DFM analysis into the few findings a person acts on.

QuoteLineItem.dfmAnalysisJson holds the full DFM-engine result (legacy shape,
see dfm_adapter.py): every check with its measurements, plus per-face index
lists for 3D highlighting that run to thousands of numbers. Staff reviewing a
submitted order need the measurements -- "overhang 32% of the surface",
"thinnest wall 0.6 mm, limit 0.8 mm" -- not the face lists. This picks the
measurements out, worst first. Pure: no I/O.
"""

import typing

FAIL, WARN, INFO = "fail", "warn", "info"
_ORDER = {FAIL: 0, WARN: 1, INFO: 2}

# Above this share of the surface, support material and removal effort
# dominate the part; below it, overhangs are routine supported printing.
HEAVY_OVERHANG_PCT = 30.0


def _num(value: typing.Any) -> typing.Optional[float]:
    return float(value) if isinstance(value, (int, float)) and not isinstance(value, bool) else None


def _finding(check: str, severity: str, text: str) -> dict:
    return {"check": check, "severity": severity, "text": text}


def summarize(analysis: typing.Any) -> typing.List[dict]:
    if not isinstance(analysis, dict):
        return []
    if analysis.get("status") == "failed" or "error" in analysis:
        return [_finding("dfm", WARN, "Automatic manufacturing check didn't run; check this part by hand")]

    findings: typing.List[dict] = []

    manifold = analysis.get("manifold") or {}
    if manifold.get("is_watertight") is False:
        edges = _num(manifold.get("boundary_edge_count"))
        holes = _num(manifold.get("hole_count"))
        detail = f"{int(edges):,} open edges" if edges else (f"{int(holes)} holes" if holes else "has holes")
        findings.append(_finding("mesh", FAIL, f"Mesh is not watertight ({detail})"))
    non_manifold = _num(manifold.get("non_manifold_edge_count"))
    if non_manifold:
        findings.append(_finding("mesh", WARN, f"{int(non_manifold):,} non-manifold edges"))
    if manifold.get("has_inverted_normals"):
        findings.append(_finding("mesh", WARN, "Some faces point inward (inverted normals)"))

    thin = analysis.get("thin_wall") or {}
    if thin.get("has_thin_walls"):
        pct = _num(thin.get("thin_wall_percentage")) or 0.0
        min_mm = _num(thin.get("min_wall_thickness_mm"))
        limit = _num(thin.get("limit_mm"))
        parts = [f"thinnest {min_mm:.2f} mm" if min_mm is not None else None,
                 f"limit {limit:.2f} mm" if limit is not None else None]
        findings.append(_finding(
            "thin_wall", FAIL if pct >= 5 else WARN,
            f"Thin walls on {pct:.1f}% of the part (" + ", ".join(p for p in parts if p) + ")",
        ))

    overhang = analysis.get("overhang") or {}
    pct = _num(overhang.get("overhang_percentage"))
    if pct:
        angle = _num(overhang.get("threshold_angle_deg"))
        findings.append(_finding(
            "overhang", WARN if pct >= HEAVY_OVERHANG_PCT else INFO,
            f"Overhang on {pct:.0f}% of the surface" + (f" beyond {angle:.0f}°" if angle is not None else "")
            + (" — heavy supports" if pct >= HEAVY_OVERHANG_PCT else " — needs supports"),
        ))

    cavity = analysis.get("cavity") or {}
    if cavity.get("has_trapped_cavity"):
        count = int(_num(cavity.get("cavity_count")) or 1)
        volume = _num(cavity.get("total_trapped_volume_mm3"))
        findings.append(_finding(
            "cavity", FAIL,
            f"{count} trapped cavit{'ies' if count != 1 else 'y'}"
            + (f" ({volume:,.0f} mm³)" if volume else ""),
        ))

    findings.sort(key=lambda f: _ORDER[f["severity"]])
    return findings
