"""
Composite scoring — combines all check results into a single 0-100 score,
a Pass/Warn/Fail verdict per check, and a plain-English recommendation list.

Partitioned by priority category, not a flat point-per-check tally: each
category gets a fixed weight of the 100-point budget, and each check inside
a category contributes a 0-1 severity fraction. A category's total severity
is the SUM of its checks' fractions, capped at 1.0 (full budget) -- so a
category's contribution can never exceed its own weight no matter how many
checks inside it fire, which matters because several checks correlate on
the same underlying geometry (e.g. Overhang, Trapped Overhang, and Bridge
Span can all fire on the same overhanging feature -- see HOW_IT_WORKS.md
§5 for the concrete example that motivated this design: one physical defect
was previously counted 3 times, nearly crossing the DFM<50 auto-quote gate
in apps/backend/app/api/routes/projects.py on its own).

Category weights (sum to 100, ordered by priority):
  Structural Integrity (40) -- Mesh Integrity, Trapped Cavities. An absolute
    print blocker: nothing else matters if the geometry itself isn't sound.
  Printability / Support Risk (30) -- Overhang, Trapped Overhang, Bridge
    Span, Cavity Access. Whether this can actually be printed/finished with
    a real support strategy.
  Dimensional (20) -- Wall Thickness, Build Volume. Physical constraints
    independent of support strategy.
  Advisory / Durability (10) -- Sharp Corners, Warping Risk. Doesn't block
    printing; affects long-term part quality/strength only.

Every check's `detail` follows a "Found: ... / Limit: ... / Action: ..."
format (adopted from a parallel PR merged into main) so a user can see the
measured value, the threshold it's judged against, and what to do about it
in one line, not just a bare number.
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

WEIGHT_STRUCTURAL = 40.0
WEIGHT_SUPPORT = 30.0
WEIGHT_DIMENSIONAL = 20.0
WEIGHT_ADVISORY = 10.0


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
    checks: List[CheckSummary] = []
    recommendations: List[str] = []

    if not mesh_integrity.is_valid_format:
        return 0, [CheckSummary(
            name="Mesh Integrity", verdict="fail",
            detail="Found: File could not be parsed as STL.\nRequired: A valid binary or ASCII STL file.",
        )], [
            "⛔ CRITICAL: The uploaded file could not be read as a valid STL. Re-export and try again."
        ]

    structural_severity = 0.0
    support_severity = 0.0
    dimensional_severity = 0.0
    advisory_severity = 0.0

    # ══ STRUCTURAL (40) ══════════════════════════════════════════════════════

    # ── Mesh integrity ──
    # Proportional to real extent, not a flat maximum penalty regardless of
    # scale -- a mesh with a couple of small holes/non-manifold edges out of
    # thousands (the classic Stanford Bunny is the textbook example) is
    # routinely auto-healed by any slicer and doesn't print any worse for it;
    # a mesh that's structurally shredded (thousands of bad edges) genuinely
    # is unprintable. hole_count/non_manifold_edge_count/degenerate_face_count
    # are each weighted against the mesh's own scale (triangle_count as a
    # proxy for total edge count) so the same absolute defect count means
    # less on a dense mesh and more on a sparse one.
    if not mesh_integrity.is_manifold:
        total_edges_estimate = max(1, mesh_integrity.triangle_count * 3 // 2)
        boundary_ratio = mesh_integrity.boundary_edge_count / total_edges_estimate
        non_manifold_ratio = mesh_integrity.non_manifold_edge_count / total_edges_estimate
        degenerate_ratio = mesh_integrity.degenerate_face_count / max(1, mesh_integrity.triangle_count)

        hole_severity = min(1.0, boundary_ratio * 8.0)
        non_manifold_severity = min(0.6, non_manifold_ratio * 15.0)
        winding_severity = 0.3 if mesh_integrity.has_inverted_normals else 0.0
        degenerate_severity = min(0.3, degenerate_ratio * 10.0)
        structural_severity += min(1.0, hole_severity + non_manifold_severity + winding_severity + degenerate_severity)

        found_parts = []
        if not mesh_integrity.is_watertight:
            found_parts.append(f"{mesh_integrity.hole_count} hole(s)")
        if mesh_integrity.non_manifold_edge_count > 0:
            found_parts.append(f"{mesh_integrity.non_manifold_edge_count} non-manifold edge(s)")
        if mesh_integrity.has_inverted_normals:
            found_parts.append("inverted face normals")
        if mesh_integrity.degenerate_face_count > 0:
            found_parts.append(f"{mesh_integrity.degenerate_face_count} degenerate triangle(s)")
        found_str = ", ".join(found_parts) if found_parts else "topology issues"

        verdict = "fail" if (hole_severity + non_manifold_severity + winding_severity + degenerate_severity) > 0.5 else "warn"
        checks.append(CheckSummary(
            name="Mesh Integrity", verdict=verdict,
            detail=f"Found: {found_str} (out of {mesh_integrity.triangle_count} triangles).\n"
                   "Required: The model must be perfectly watertight (0 holes, 0 non-manifold edges).\n"
                   "Action: Repair the model using Netfabb, MeshMixer, or your slicer's repair feature.",
        ))
        if verdict == "fail":
            recommendations.append(
                f"⛔ Mesh has {found_str}. Repair the model before printing "
                "(Netfabb, MeshMixer, or your slicer's repair feature)."
            )
        else:
            recommendations.append(
                f"⚠️ Minor mesh topology issues found ({found_str}) — small enough that most slicers "
                "auto-repair this, but worth fixing if you see printing artifacts."
            )
    else:
        detail = "Found: Watertight, consistent winding, no degenerate faces."
        verdict = "pass"
        if mesh_integrity.has_inverted_normals:
            structural_severity += 0.25
            verdict = "warn"
            detail = (
                "Found: Some face normals are inverted (pointing inwards).\n"
                "Required: All surface normals must point outwards.\n"
                "Action: Recalculate normals in your CAD software."
            )
            recommendations.append("⚠️ Face normals are inconsistent. Recalculate normals in your CAD software.")
        if mesh_integrity.degenerate_face_count > 0:
            structural_severity += 0.15
            verdict = "warn"
            detail = (
                f"Found: {mesh_integrity.degenerate_face_count} degenerate (zero-area) triangle(s).\n"
                "Required: 0 degenerate triangles for a clean mesh.\n"
                "Action: Clean up the mesh in your CAD/mesh editor."
            )
            recommendations.append(
                f"⚠️ Found {mesh_integrity.degenerate_face_count} degenerate triangles. Clean up the mesh."
            )
        checks.append(CheckSummary(name="Mesh Integrity", verdict=verdict, detail=detail))

    # Info-level nudge only -- doesn't affect score or verdict.
    if mesh_integrity.unit_scale_warning:
        recommendations.append(f"ℹ️ {mesh_integrity.unit_scale_warning}")

    # ── Trapped Cavities (fully sealed void -- a geometric soundness issue,
    # not a support-strategy one) ──
    if cavity.has_trapped_cavity:
        structural_severity += min(1.0, 0.4 + 0.1 * (cavity.cavity_count - 1))
        checks.append(CheckSummary(
            name="Trapped Cavities", verdict="fail",
            detail=f"Found: {cavity.cavity_count} fully-enclosed cavity(ies) totaling {cavity.total_trapped_volume_mm3:.0f}mm³.\n"
                   "Required: 0 enclosed cavities with no escape hole.\n"
                   "Action: Add a drain/escape hole or fill the cavity.",
        ))
        recommendations.append(
            f"⛔ Found {cavity.cavity_count} fully-enclosed hollow section(s) with no escape hole "
            f"({cavity.total_trapped_volume_mm3:.0f}mm³ trapped). Add a drain/escape hole or fill the cavity."
        )
    else:
        checks.append(CheckSummary(name="Trapped Cavities", verdict="pass", detail="Found: 0 enclosed cavities."))

    # ══ PRINTABILITY / SUPPORT RISK (30) ═════════════════════════════════════

    # ── Overhang ──
    if overhang.overhang_percentage > 50:
        support_severity += 0.7
        checks.append(CheckSummary(
            name="Overhang", verdict="fail",
            detail=f"Found: {overhang.overhang_percentage:.1f}% of surface needs support (angles > {overhang.threshold_angle_deg}°).\n"
                   "Limit: Under 50.0% overhang recommended without heavy support use.\n"
                   "Action: Enable support structures or re-orient the model.",
        ))
        recommendations.append(
            f"⚠️ High overhang detected ({overhang.overhang_percentage:.1f}% of surface). "
            "Enable support structures or re-orient the model."
        )
    elif overhang.overhang_percentage > 25:
        support_severity += 0.3
        checks.append(CheckSummary(
            name="Overhang", verdict="warn",
            detail=f"Found: {overhang.overhang_percentage:.1f}% of surface needs support (angles > {overhang.threshold_angle_deg}°).\n"
                   "Limit: Under 25.0% overhang recommended.\n"
                   "Action: Consider adding supports or re-orienting.",
        ))
        recommendations.append(f"ℹ️ Moderate overhang detected ({overhang.overhang_percentage:.1f}%). Consider supports.")
    else:
        checks.append(CheckSummary(
            name="Overhang", verdict="pass",
            detail=f"Found: {overhang.overhang_percentage:.1f}% of surface needs support.",
        ))

    # ── Cavity access (a real opening exists, but it's too narrow to use).
    # Uses narrow_opening_count (the TRUE total), NOT len(narrow_openings) --
    # that list is capped at 20 for payload size, so a mesh with 200 narrow
    # openings would otherwise score identically to one with 20. Growth rate
    # softened (0.05/opening instead of 0.1) so it takes 7 openings to
    # saturate instead of 4 -- consistent with the Trapped Overhang fix below,
    # a raw per-item count shouldn't cliff-saturate a whole category budget
    # regardless of how large or complex the mesh is. ──
    if cavity.narrow_openings:
        count = cavity.narrow_opening_count
        support_severity += min(0.6, 0.2 + 0.05 * (count - 1))
        worst = cavity.narrow_openings[0]
        checks.append(CheckSummary(
            name="Cavity Access", verdict="warn",
            detail=f"Found: {count} narrow opening(s) — e.g. {worst.estimated_diameter_mm:.1f}mm wide into a "
                   f"{worst.estimated_depth_mm:.0f}mm-deep cavity.\n"
                   "Required: Openings should be wide enough to drain material and admit a support-removal tool.\n"
                   "Action: Widen the opening or add another.",
        ))
        recommendations.append(
            f"⚠️ Found {count} opening(s) too narrow for their cavity depth "
            "(can't drain resin/powder or fit a support-removal tool through). Widen the opening or add another."
        )
    else:
        checks.append(CheckSummary(name="Cavity Access", verdict="pass", detail="Found: No narrow/inaccessible openings detected."))

    # ── Trapped/unsupportable overhang (O4) -- a support column can never
    # reach this face from below in this orientation, regardless of how much
    # support material is used. The single most severe printability issue in
    # this category. Uses trapped_overhang_count (the TRUE total), NOT
    # len(trapped_overhangs) -- same capped-list pitfall as Cavity Access.
    #
    # Severity is proportional to what fraction of THIS PART'S OWN overhanging
    # surface is additionally unreachable, not a flat per-face count -- the
    # old formula (0.6 + 0.15*(count-1)) saturated the ENTIRE 30-point Support
    # Risk budget at just 4 trapped faces, regardless of whether the mesh had
    # 100 faces or 100,000. A real fixture (Stanford Bunny, 112k triangles,
    # organic/self-occluding geometry) reported 1412 trapped faces and maxed
    # out this category on the raw count alone, even though that's a much
    # more modest fraction once compared against how much of the model
    # actually overhangs in the first place. ──
    if support_risk is not None and support_risk.has_trapped_overhang:
        count = support_risk.trapped_overhang_count
        trapped_ratio = count / max(1, overhang.overhang_face_count)
        support_severity += min(1.0, 0.3 + trapped_ratio * 2.5)
        checks.append(CheckSummary(
            name="Trapped Overhang", verdict="fail",
            detail=f"Found: {count} overhang face(s) ({trapped_ratio * 100:.0f}% of this part's overhanging "
                   "surface) blocked from the build plate by other geometry.\n"
                   "Required: Every overhang must be reachable by a support column in this orientation.\n"
                   "Action: Re-orient the part or redesign this feature.",
        ))
        recommendations.append(
            f"⛔ {count} overhang region(s) ({trapped_ratio * 100:.0f}% of the overhanging surface) can't be "
            "reached by a support column in this orientation (other solid geometry is in the way). "
            "Re-orient the part or redesign this feature."
        )
    elif support_risk is not None:
        checks.append(CheckSummary(name="Trapped Overhang", verdict="pass", detail="Found: Every overhang can be reached by a support column."))

    # ── Bridge span (O3) -- many bridges print fine with good cooling, so
    # this contributes less severity than a fully trapped overhang. Uses
    # bridge_count (the TRUE total), NOT len(bridges). Growth rate softened
    # (0.05/bridge instead of 0.1) for the same reason as Trapped Overhang and
    # Cavity Access above -- a raw count shouldn't cliff-saturate regardless
    # of mesh scale. ──
    if support_risk is not None and support_risk.has_bridge_risk:
        count = support_risk.bridge_count
        worst = support_risk.bridges[0]
        support_severity += min(0.5, 0.2 + 0.05 * (count - 1))
        checks.append(CheckSummary(
            name="Bridge Span", verdict="warn",
            detail=f"Found: {count} bridge(s) — longest spans {worst.span_mm:.0f}mm unsupported.\n"
                   "Limit: Spans beyond this material's bridging distance sag without support.\n"
                   "Action: Add supports, split the model, or re-orient to shorten the span.",
        ))
        recommendations.append(
            f"⚠️ {count} unsupported horizontal span(s) found (longest {worst.span_mm:.0f}mm). "
            "Add supports, split the model, or re-orient to shorten the span."
        )
    elif support_risk is not None:
        checks.append(CheckSummary(name="Bridge Span", verdict="pass", detail="Found: No unsupported spans beyond this material's bridging limit."))

    # ══ DIMENSIONAL (20) ══════════════════════════════════════════════════════

    # ── Thin wall ──
    if thin_wall.has_thin_walls:
        if thin_wall.thin_wall_percentage > 20:
            dimensional_severity += 0.8
            checks.append(CheckSummary(
                name="Wall Thickness", verdict="fail",
                detail=f"Found: Minimum wall thickness {thin_wall.min_wall_thickness_mm:.2f}mm "
                       f"({thin_wall.thin_wall_percentage:.1f}% of sampled points too thin).\n"
                       f"Limit: Minimum {thin_wall_limit_mm}mm required.\n"
                       "Action: Thicken walls to at least the nozzle diameter.",
            ))
            recommendations.append(
                f"⛔ Significant thin walls ({thin_wall.thin_wall_percentage:.1f}% of sampled points below "
                f"{thin_wall_limit_mm}mm). Thicken walls to at least the nozzle diameter."
            )
        elif thin_wall.thin_wall_percentage > 5:
            dimensional_severity += 0.4
            checks.append(CheckSummary(
                name="Wall Thickness", verdict="warn",
                detail=f"Found: Minimum wall thickness {thin_wall.min_wall_thickness_mm:.2f}mm "
                       f"({thin_wall.thin_wall_percentage:.1f}% of sampled points too thin).\n"
                       f"Limit: Minimum {thin_wall_limit_mm}mm recommended.\n"
                       "Action: These areas may be fragile or fail to print cleanly.",
            ))
            recommendations.append(f"⚠️ Some thin wall features found (min {thin_wall.min_wall_thickness_mm:.2f}mm).")
        else:
            dimensional_severity += 0.15
            checks.append(CheckSummary(
                name="Wall Thickness", verdict="warn",
                detail=f"Found: Minimum wall thickness {thin_wall.min_wall_thickness_mm:.2f}mm "
                       f"({thin_wall.thin_wall_percentage:.1f}% of sampled points marginally thin).\n"
                       f"Limit: Minimum {thin_wall_limit_mm}mm recommended.",
            ))
            recommendations.append(f"ℹ️ Minor thin wall features (min {thin_wall.min_wall_thickness_mm:.2f}mm).")
    else:
        checks.append(CheckSummary(name="Wall Thickness", verdict="pass", detail=f"Found: Minimum wall thickness {thin_wall.min_wall_thickness_mm:.2f}mm."))

    # ── Build volume (only if bed dimensions were supplied) ──
    if build_volume is not None:
        if not build_volume.fits:
            dimensional_severity += 1.0
            checks.append(CheckSummary(
                name="Build Volume", verdict="fail",
                detail=f"Found: Part dimensions {build_volume.part_dimensions_mm}mm.\n"
                       f"Limit: Bed size {build_volume.bed_dimensions_mm}mm (no orientation fits).\n"
                       "Action: Scale the model, split it, or use a larger printer.",
            ))
            recommendations.append(
                "⛔ Part does not fit the build volume on any orientation. Split the model or choose a larger printer."
            )
        else:
            checks.append(CheckSummary(
                name="Build Volume", verdict="pass",
                detail=f"Found: Part fits within bed size {build_volume.bed_dimensions_mm}mm.",
            ))

    # ══ ADVISORY / DURABILITY (10) ═══════════════════════════════════════════

    # ── Warping risk (S3) ──
    if warping_risk is not None and warping_risk.has_warping_risk:
        advisory_severity += 0.4
        checks.append(CheckSummary(
            name="Warping Risk", verdict="warn",
            detail=f"Found: Largest flat base {warping_risk.largest_flat_base_area_mm2:.0f}mm².\n"
                   f"Limit: {warping_risk.safe_area_threshold_mm2:.0f}mm² safe threshold for this material.\n"
                   "Action: Use a brim/raft, an enclosure, or add mouse-ear anchors to reduce corner lifting.",
        ))
        recommendations.append(
            f"⚠️ Large flat base ({warping_risk.largest_flat_base_area_mm2:.0f}mm²) on a shrinkage-prone "
            "material — use a brim/raft, an enclosure, or add mouse-ear anchors to reduce corner lifting."
        )
    elif warping_risk is not None:
        checks.append(CheckSummary(name="Warping Risk", verdict="pass", detail="Found: Flat base area is within a safe range for this material."))

    # ── Sharp corners / fillets ──
    if sharp_corners is not None and sharp_corners.has_sharp_corners:
        if sharp_corners.sharp_corner_percentage > 15:
            advisory_severity += 0.6
            checks.append(CheckSummary(
                name="Sharp Corners", verdict="warn",
                detail=f"Found: {sharp_corners.corner_count} unfilleted internal corner(s).\n"
                       "Required: Internal corners should carry a fillet to avoid stress concentration.\n"
                       "Action: Add fillets to reduce crack-initiation risk.",
            ))
            recommendations.append(
                f"⚠️ {sharp_corners.corner_count} sharp internal corner(s) detected — these are stress "
                "concentration points. Add fillets to reduce crack-initiation risk."
            )
        else:
            advisory_severity += 0.25
            checks.append(CheckSummary(
                name="Sharp Corners", verdict="warn",
                detail=f"Found: {sharp_corners.corner_count} minor unfilleted internal corner(s).\n"
                       "Action: Consider a fillet if this part will see mechanical load.",
            ))
            recommendations.append(
                f"ℹ️ {sharp_corners.corner_count} minor sharp internal corner(s) found — consider a fillet "
                "if this part will see mechanical load."
            )
    elif sharp_corners is not None:
        checks.append(CheckSummary(name="Sharp Corners", verdict="pass", detail="Found: No unfilleted sharp internal corners detected."))

    # ══ Composite ═════════════════════════════════════════════════════════════
    # Each category's severity is capped at 1.0 (its full budget) BEFORE being
    # weighted -- this is what stops several correlated checks (e.g. Overhang +
    # Trapped Overhang + Bridge Span all firing on the same feature) from
    # stacking past what that category could ever fairly contribute.
    score = 100.0
    score -= min(1.0, structural_severity) * WEIGHT_STRUCTURAL
    score -= min(1.0, support_severity) * WEIGHT_SUPPORT
    score -= min(1.0, dimensional_severity) * WEIGHT_DIMENSIONAL
    score -= min(1.0, advisory_severity) * WEIGHT_ADVISORY

    score_int = max(round(score), 0)
    if not recommendations:
        recommendations.append("✅ Model looks great — ready for 3D printing!")

    return score_int, checks, recommendations
