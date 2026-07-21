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
    ThinWallResult,
)


def build_report_summary(
    mesh_integrity: MeshIntegrityResult,
    overhang: OverhangResult,
    thin_wall: ThinWallResult,
    cavity: CavityResult,
    build_volume: Optional[BuildVolumeResult],
    thin_wall_limit_mm: float,
) -> tuple[int, List[CheckSummary], List[str]]:
    score = 100.0
    checks: List[CheckSummary] = []
    recommendations: List[str] = []

    # ── Mesh integrity ──────────────────────────────────────────────────────
    if not mesh_integrity.is_valid_format:
        return 0, [CheckSummary(name="Mesh Integrity", verdict="fail", detail="Found: File could not be parsed as STL.\nRequired: A valid binary or ASCII STL file.")], [
            "⛔ CRITICAL: The uploaded file could not be read as a valid STL. Re-export and try again."
        ]

    if not mesh_integrity.is_manifold:
        score -= 40
        checks.append(CheckSummary(name="Mesh Integrity", verdict="fail", detail="Found: Mesh is not manifold (has holes or open edges).\nRequired: The model must be perfectly watertight (0 holes).\nAction: Repair the model using Netfabb, MeshMixer, or your slicer's repair feature."))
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
            detail = "Found: Some face normals are inverted (pointing inwards).\nRequired: All surface normals must point outwards.\nAction: Recalculate normals in your CAD software."
            recommendations.append("⚠️ Face normals are inconsistent. Recalculate normals in your CAD software.")
        if mesh_integrity.degenerate_face_count > 0:
            score -= 5
            verdict = "warn"
            detail = f"Found: {mesh_integrity.degenerate_face_count} degenerate triangles (zero area).\nRequired: 0 degenerate triangles for a clean mesh.\nAction: Clean up the mesh."
            recommendations.append(
                f"⚠️ Found {mesh_integrity.degenerate_face_count} degenerate triangles. Clean up the mesh."
            )
        checks.append(CheckSummary(name="Mesh Integrity", verdict=verdict, detail=detail))

    # ── Overhang ─────────────────────────────────────────────────────────────
    if overhang.overhang_percentage > 50:
        score -= 25
        checks.append(CheckSummary(
            name="Overhang", verdict="fail",
            detail=f"Found: {overhang.overhang_percentage:.1f}% overhang area (angles > {overhang.threshold_angle_deg}°).\nLimit: Maximum 50.0% overhang allowed without supports.\nAction: Enable support structures or re-orient the model.",
        ))
        recommendations.append(
            f"⚠️ High overhang detected ({overhang.overhang_percentage:.1f}% of surface). "
            "Enable support structures or re-orient the model."
        )
    elif overhang.overhang_percentage > 25:
        score -= 10
        checks.append(CheckSummary(
            name="Overhang", verdict="warn",
            detail=f"Found: {overhang.overhang_percentage:.1f}% overhang area (angles > {overhang.threshold_angle_deg}°).\nLimit: Less than 25.0% overhang is recommended.\nAction: Consider adding supports or re-orienting.",
        ))
        recommendations.append(f"ℹ️ Moderate overhang detected ({overhang.overhang_percentage:.1f}%). Consider supports.")
    else:
        checks.append(CheckSummary(
            name="Overhang", verdict="pass",
            detail=f"Found: {overhang.overhang_percentage:.1f}% overhang area (angles > {overhang.threshold_angle_deg}°).",
        ))

    # ── Thin wall ────────────────────────────────────────────────────────────
    if thin_wall.has_thin_walls:
        if thin_wall.thin_wall_percentage > 20:
            score -= 20
            checks.append(CheckSummary(
                name="Wall Thickness", verdict="fail",
                detail=f"Found: Minimum wall thickness of {thin_wall.min_wall_thickness_mm:.2f}mm ({thin_wall.thin_wall_percentage:.1f}% of model is too thin).\nLimit: Minimum {thin_wall_limit_mm}mm required.\nAction: Thicken walls to avoid fragile parts or printing failures.",
            ))
            recommendations.append(
                f"⛔ Significant thin walls ({thin_wall.thin_wall_percentage:.1f}% of sampled points below "
                f"{thin_wall_limit_mm}mm). Thicken walls to at least the nozzle diameter."
            )
        elif thin_wall.thin_wall_percentage > 5:
            score -= 10
            checks.append(CheckSummary(
                name="Wall Thickness", verdict="warn",
                detail=f"Found: Minimum wall thickness of {thin_wall.min_wall_thickness_mm:.2f}mm ({thin_wall.thin_wall_percentage:.1f}% of model is too thin).\nLimit: Minimum {thin_wall_limit_mm}mm recommended.\nAction: These areas may be fragile or fail to print properly.",
            ))
            recommendations.append(f"⚠️ Some thin wall features found (min {thin_wall.min_wall_thickness_mm:.2f}mm).")
        else:
            score -= 5
            checks.append(CheckSummary(
                name="Wall Thickness", verdict="warn",
                detail=f"Found: Minimum wall thickness of {thin_wall.min_wall_thickness_mm:.2f}mm ({thin_wall.thin_wall_percentage:.1f}% of model is too thin).\nLimit: Minimum {thin_wall_limit_mm}mm recommended.",
            ))
            recommendations.append(f"ℹ️ Minor thin wall features (min {thin_wall.min_wall_thickness_mm:.2f}mm).")
    else:
        checks.append(CheckSummary(name="Wall Thickness", verdict="pass", detail=f"Found: Minimum wall thickness of {thin_wall.min_wall_thickness_mm:.2f}mm."))

    # ── Cavity ───────────────────────────────────────────────────────────────
    if cavity.has_trapped_cavity:
        deduction = min(15 + 5 * (cavity.cavity_count - 1), 35)
        score -= deduction
        checks.append(CheckSummary(
            name="Trapped Cavities", verdict="fail",
            detail=f"Found: {cavity.cavity_count} fully-enclosed cavity(ies) totaling {cavity.total_trapped_volume_mm3:.0f}mm³.\nLimit: 0 enclosed cavities required.\nAction: Add a drain/escape hole or fill the cavity to prevent trapping material.",
        ))
        recommendations.append(
            f"⛔ Found {cavity.cavity_count} fully-enclosed hollow section(s) with no escape hole "
            f"({cavity.total_trapped_volume_mm3:.0f}mm³ trapped). Add a drain/escape hole or fill the cavity."
        )
    else:
        checks.append(CheckSummary(name="Trapped Cavities", verdict="pass", detail="Found: 0 enclosed cavities."))

    # ── Build volume (only if bed dimensions were supplied) ────────────────
    if build_volume is not None:
        if not build_volume.fits:
            score -= 30
            checks.append(CheckSummary(
                name="Build Volume", verdict="fail",
                detail=f"Found: Part dimensions {build_volume.part_dimensions_mm}mm.\nLimit: Maximum bed size {build_volume.bed_dimensions_mm}mm.\nAction: Scale the model, split it, or use a larger printer.",
            ))
            recommendations.append(
                "⛔ Part does not fit the build volume on any orientation. Split the model or choose a larger printer."
            )
        else:
            checks.append(CheckSummary(name="Build Volume", verdict="pass", detail=f"Found: Part fits within bed size {build_volume.bed_dimensions_mm}mm."))

    score_int = max(round(score), 0)
    if not recommendations:
        recommendations.append("✅ Model looks great — ready for 3D printing!")

    return score_int, checks, recommendations
