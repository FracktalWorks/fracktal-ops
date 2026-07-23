"""
Composite scoring — combines all check results into a single 0-100 score,
a Pass/Warn/Fail verdict per check, and a plain-English recommendation list.
Same spirit as apps/dfm/dfm_logic.py::run_full_analysis, extended for the
larger check set and rescaled from 0.0-1.0 to 0-100.
"""

from typing import List, Optional

from models import (
    BuildVolumeResult,
    CavityResult,
    CheckSummary,
    MeshIntegrityResult,
    OverhangResult,
    SharpCornerResult,
    SupportRiskResult,
    ThinWallResult,
    WarpingRiskResult,
)


def build_report_summary(
    mesh_integrity: MeshIntegrityResult,
    overhang: OverhangResult,
    thin_wall: ThinWallResult,
    cavity: CavityResult,
    support_risk: Optional[SupportRiskResult],
    warping_risk: Optional[WarpingRiskResult],
    sharp_corners: Optional[SharpCornerResult],
    build_volume: Optional[BuildVolumeResult],
    thin_wall_limit_mm: float,
) -> tuple[int, List[CheckSummary], List[str]]:
    score = 100.0
    checks: List[CheckSummary] = []
    recommendations: List[str] = []

    # ── Mesh integrity ──────────────────────────────────────────────────────
    if not mesh_integrity.is_valid_format:
        return 0, [CheckSummary(name="Mesh Integrity", verdict="fail", detail="File could not be parsed.")], [
            "⛔ CRITICAL: The uploaded file could not be read as a valid STL. Re-export and try again."
        ]

    if not mesh_integrity.is_manifold:
        score -= 40
        checks.append(CheckSummary(name="Mesh Integrity", verdict="fail", detail="Mesh is not manifold."))
        recommendations.append(
            "⛔ CRITICAL: Mesh is not manifold. Repair the model before printing "
            "(Netfabb, MeshMixer, or your slicer's repair feature)."
        )
    else:
        detail = "Watertight, consistent winding, no degenerate faces."
        verdict = "pass"
        if mesh_integrity.has_inverted_normals:
            score -= 10
            verdict = "warn"
            detail = "Some face normals are inverted."
            recommendations.append("⚠️ Face normals are inconsistent. Recalculate normals in your CAD software.")
        if mesh_integrity.degenerate_face_count > 0:
            score -= 5
            verdict = "warn"
            recommendations.append(
                f"⚠️ Found {mesh_integrity.degenerate_face_count} degenerate triangles. Clean up the mesh."
            )
        checks.append(CheckSummary(name="Mesh Integrity", verdict=verdict, detail=detail))

    # Info-level nudge only -- doesn't affect score or verdict, just flagged
    # in recommendations since it's easy to miss and common to get wrong.
    if mesh_integrity.unit_scale_warning:
        recommendations.append(f"ℹ️ {mesh_integrity.unit_scale_warning}")

    # ── Overhang ─────────────────────────────────────────────────────────────
    if overhang.overhang_percentage > 50:
        score -= 25
        checks.append(CheckSummary(
            name="Overhang", verdict="fail",
            detail=f"{overhang.overhang_percentage:.1f}% of surface needs support.",
        ))
        recommendations.append(
            f"⚠️ High overhang detected ({overhang.overhang_percentage:.1f}% of surface). "
            "Enable support structures or re-orient the model."
        )
    elif overhang.overhang_percentage > 25:
        score -= 10
        checks.append(CheckSummary(
            name="Overhang", verdict="warn",
            detail=f"{overhang.overhang_percentage:.1f}% of surface needs support.",
        ))
        recommendations.append(f"ℹ️ Moderate overhang detected ({overhang.overhang_percentage:.1f}%). Consider supports.")
    else:
        checks.append(CheckSummary(
            name="Overhang", verdict="pass",
            detail=f"{overhang.overhang_percentage:.1f}% of surface needs support.",
        ))

    # ── Thin wall ────────────────────────────────────────────────────────────
    if thin_wall.has_thin_walls:
        if thin_wall.thin_wall_percentage > 20:
            score -= 20
            checks.append(CheckSummary(
                name="Wall Thickness", verdict="fail",
                detail=f"Min {thin_wall.min_wall_thickness_mm:.2f}mm, limit {thin_wall_limit_mm}mm.",
            ))
            recommendations.append(
                f"⛔ Significant thin walls ({thin_wall.thin_wall_percentage:.1f}% of sampled points below "
                f"{thin_wall_limit_mm}mm). Thicken walls to at least the nozzle diameter."
            )
        elif thin_wall.thin_wall_percentage > 5:
            score -= 10
            checks.append(CheckSummary(
                name="Wall Thickness", verdict="warn",
                detail=f"Min {thin_wall.min_wall_thickness_mm:.2f}mm, limit {thin_wall_limit_mm}mm.",
            ))
            recommendations.append(f"⚠️ Some thin wall features found (min {thin_wall.min_wall_thickness_mm:.2f}mm).")
        else:
            score -= 5
            checks.append(CheckSummary(
                name="Wall Thickness", verdict="warn",
                detail=f"Min {thin_wall.min_wall_thickness_mm:.2f}mm, limit {thin_wall_limit_mm}mm.",
            ))
            recommendations.append(f"ℹ️ Minor thin wall features (min {thin_wall.min_wall_thickness_mm:.2f}mm).")
    else:
        checks.append(CheckSummary(name="Wall Thickness", verdict="pass", detail=f"Min {thin_wall.min_wall_thickness_mm:.2f}mm."))

    # ── Cavity ───────────────────────────────────────────────────────────────
    if cavity.has_trapped_cavity:
        deduction = min(15 + 5 * (cavity.cavity_count - 1), 35)
        score -= deduction
        checks.append(CheckSummary(
            name="Trapped Cavities", verdict="fail",
            detail=f"{cavity.cavity_count} fully-enclosed cavity(ies), {cavity.total_trapped_volume_mm3:.0f}mm³ total.",
        ))
        recommendations.append(
            f"⛔ Found {cavity.cavity_count} fully-enclosed hollow section(s) with no escape hole "
            f"({cavity.total_trapped_volume_mm3:.0f}mm³ trapped). Add a drain/escape hole or fill the cavity."
        )
    else:
        checks.append(CheckSummary(name="Trapped Cavities", verdict="pass", detail="No enclosed cavities detected."))

    # ── Cavity access (a real opening exists, but it's too narrow to use) ──
    if cavity.narrow_openings:
        deduction = min(10 + 5 * (len(cavity.narrow_openings) - 1), 25)
        score -= deduction
        worst = cavity.narrow_openings[0]
        checks.append(CheckSummary(
            name="Cavity Access", verdict="warn",
            detail=f"{len(cavity.narrow_openings)} narrow opening(s) — "
                   f"e.g. {worst.estimated_diameter_mm:.1f}mm wide into a {worst.estimated_depth_mm:.0f}mm-deep cavity.",
        ))
        recommendations.append(
            f"⚠️ Found {len(cavity.narrow_openings)} opening(s) too narrow for their cavity depth "
            "(can't drain resin/powder or fit a support-removal tool through). Widen the opening or add another."
        )
    else:
        checks.append(CheckSummary(name="Cavity Access", verdict="pass", detail="No narrow/inaccessible openings detected."))

    # ── Trapped/unsupportable overhang (O4) — a support column can never
    # reach this face from below in this orientation, regardless of how much
    # support material is used. Strictly worse than an ordinary overhang
    # (which O1 already catches and which CAN be supported), so this is
    # treated as a hard failure, not a warning. ──────────────────────────────
    if support_risk is not None and support_risk.has_trapped_overhang:
        count = len(support_risk.trapped_overhangs)
        deduction = min(20 + 5 * (count - 1), 40)
        score -= deduction
        checks.append(CheckSummary(
            name="Trapped Overhang", verdict="fail",
            detail=f"{count} overhang face(s) blocked from the build plate by other geometry.",
        ))
        recommendations.append(
            f"⛔ {count} overhang region(s) can't be reached by a support column in this orientation "
            "(other solid geometry is in the way). Re-orient the part or redesign this feature."
        )
    elif support_risk is not None:
        checks.append(CheckSummary(name="Trapped Overhang", verdict="pass", detail="Every overhang can be reached by a support column."))

    # ── Bridge span (O3) — a connected near-horizontal unsupported region
    # spanning further than this material can reliably bridge. A warning,
    # not a failure: many bridges print fine with good cooling, this just
    # flags ones long enough to be a real sag risk. ─────────────────────────
    if support_risk is not None and support_risk.has_bridge_risk:
        count = len(support_risk.bridges)
        worst = support_risk.bridges[0]
        deduction = min(8 + 4 * (count - 1), 20)
        score -= deduction
        checks.append(CheckSummary(
            name="Bridge Span", verdict="warn",
            detail=f"{count} bridge(s) found — longest spans {worst.span_mm:.0f}mm unsupported.",
        ))
        recommendations.append(
            f"⚠️ {count} unsupported horizontal span(s) found (longest {worst.span_mm:.0f}mm). "
            "Add supports, split the model, or re-orient to shorten the span."
        )
    elif support_risk is not None:
        checks.append(CheckSummary(name="Bridge Span", verdict="pass", detail="No unsupported spans beyond this material's bridging limit."))

    # ── Warping risk (S3) — large flat build-plate contact area on a
    # shrinkage-prone material. Advisory: doesn't block printing, but flags a
    # real corner-lifting risk during cooling. ──────────────────────────────
    if warping_risk is not None and warping_risk.has_warping_risk:
        score -= 5
        checks.append(CheckSummary(
            name="Warping Risk", verdict="warn",
            detail=f"Largest flat base {warping_risk.largest_flat_base_area_mm2:.0f}mm² "
                   f"exceeds this material's {warping_risk.safe_area_threshold_mm2:.0f}mm² safe threshold.",
        ))
        recommendations.append(
            f"⚠️ Large flat base ({warping_risk.largest_flat_base_area_mm2:.0f}mm²) on a shrinkage-prone "
            "material — use a brim/raft, an enclosure, or add mouse-ear anchors to reduce corner lifting."
        )
    elif warping_risk is not None:
        checks.append(CheckSummary(name="Warping Risk", verdict="pass", detail="Flat base area is within a safe range for this material."))

    # ── Sharp corners / fillets (unfilleted internal corners — stress risers,
    # not a print-blocker, so deductions stay small relative to structural
    # checks like manifold/cavity) ──────────────────────────────────────────
    if sharp_corners is not None and sharp_corners.has_sharp_corners:
        if sharp_corners.sharp_corner_percentage > 15:
            score -= 10
            checks.append(CheckSummary(
                name="Sharp Corners", verdict="warn",
                detail=f"{sharp_corners.corner_count} unfilleted internal corner(s) found.",
            ))
            recommendations.append(
                f"⚠️ {sharp_corners.corner_count} sharp internal corner(s) detected — these are stress "
                "concentration points. Add fillets to reduce crack-initiation risk."
            )
        else:
            score -= 3
            checks.append(CheckSummary(
                name="Sharp Corners", verdict="warn",
                detail=f"{sharp_corners.corner_count} unfilleted internal corner(s) found.",
            ))
            recommendations.append(
                f"ℹ️ {sharp_corners.corner_count} minor sharp internal corner(s) found — consider a fillet "
                "if this part will see mechanical load."
            )
    elif sharp_corners is not None:
        checks.append(CheckSummary(name="Sharp Corners", verdict="pass", detail="No unfilleted sharp internal corners detected."))

    # ── Build volume (only if bed dimensions were supplied) ────────────────
    if build_volume is not None:
        if not build_volume.fits:
            score -= 30
            checks.append(CheckSummary(
                name="Build Volume", verdict="fail",
                detail=f"{build_volume.part_dimensions_mm} exceeds bed {build_volume.bed_dimensions_mm}.",
            ))
            recommendations.append(
                "⛔ Part does not fit the build volume on any orientation. Split the model or choose a larger printer."
            )
        else:
            checks.append(CheckSummary(name="Build Volume", verdict="pass", detail="Fits the specified bed."))

    score_int = max(round(score), 0)
    if not recommendations:
        recommendations.append("✅ Model looks great — ready for 3D printing!")

    return score_int, checks, recommendations
