"""
DFM Checker — Pydantic Models
==============================
Data models for the full check set:
  1. Mesh Integrity   (M1 watertight, M2 non-manifold, M4 degenerate, M8 format)
  2. Wall Thickness    (W1 thin wall)
  3. Overhang          (O1 overhang angle)
  4. Cavity            (C1/C2 trapped volume)
  5. Build Volume      (B1 build-volume fit)
  6. Auto-Orient
  7. Composite DFM report (score + Pass/Warn/Fail per check)
"""

from pydantic import BaseModel, Field
from typing import List, Optional, Literal

Verdict = Literal["pass", "warn", "fail"]


# ── 1. Mesh Integrity (M1/M2/M4/M8) ─────────────────────────────────────────────

class MeshIntegrityResult(BaseModel):
    """Result of mesh integrity checks — the structural blocker checks."""
    is_valid_format: bool = Field(..., description="M8 — file parsed as a valid STL")
    is_watertight: bool = Field(..., description="M1 — no boundary edges / holes")
    is_manifold: bool = Field(..., description="M2 — every edge shared by exactly 2 faces, consistent winding")
    has_inverted_normals: bool = Field(..., description="Some face normals point inward")
    has_volume: bool = Field(..., description="Encloses a valid positive volume")
    hole_count: int = Field(..., description="Number of boundary loops (holes)")
    boundary_edge_count: int = Field(0, description="M1 — total edges shared by only 1 face (the hole loops' actual size, unlike hole_count which only counts loops)")
    non_manifold_edge_count: int = Field(0, description="M2 — edges shared by 3+ faces (distinct from a hole/boundary edge)")
    degenerate_face_count: int = Field(..., description="M4 — zero-area triangles")
    volume_mm3: float
    triangle_count: int
    issues: List[str] = Field(default_factory=list)
    hole_locations: List[List[float]] = Field(
        default_factory=list, description="Approximate [x,y,z] mm centroid per detected hole boundary loop (capped)"
    )
    degenerate_face_locations: List[List[float]] = Field(
        default_factory=list, description="Approximate [x,y,z] mm centroids of degenerate faces (capped)"
    )
    unit_scale_warning: Optional[str] = Field(
        None, description="Set when the bounding box size suggests a units mistake (e.g. inches uploaded as mm)"
    )
    degenerate_face_indices: List[int] = Field(
        default_factory=list,
        description="Original mesh face indices of every degenerate triangle -- for solid-highlight rendering, not just point markers. Cheap (plain ints), capped much higher than the location list.",
    )
    non_manifold_face_indices: List[int] = Field(
        default_factory=list, description="Original mesh face indices touching a non-manifold edge (3+ faces)"
    )


# ── 2. Wall Thickness (W1) ──────────────────────────────────────────────────────

class ThinRegion(BaseModel):
    location: List[float] = Field(..., description="Approximate [x, y, z] centroid in mm")
    measured_thickness_mm: float


class ThinWallResult(BaseModel):
    has_thin_walls: bool
    min_wall_thickness_mm: float
    thin_wall_percentage: float = Field(..., description="0-100")
    limit_mm: float
    sample_count: int
    thin_sample_count: int
    thin_regions: List[ThinRegion] = Field(default_factory=list)
    thin_face_indices: List[int] = Field(
        default_factory=list,
        description="Original mesh face indices underlying every thin sample (not just the capped thin_regions points) -- for solid-highlight rendering",
    )


# ── 3. Overhang (O1) ────────────────────────────────────────────────────────────

class OverhangResult(BaseModel):
    overhang_percentage: float = Field(..., description="0-100")
    total_surface_area_mm2: float
    overhang_surface_area_mm2: float
    threshold_angle_deg: float
    total_face_count: int
    overhang_face_count: int
    overhang_face_centroids: List[List[float]] = Field(
        default_factory=list, description="Approximate [x,y,z] mm centroids of the largest overhanging faces (capped)"
    )
    overhang_face_indices: List[int] = Field(
        default_factory=list,
        description="Original mesh face indices of every qualifying overhanging face -- for solid-highlight rendering, not just the capped centroid points",
    )


# ── 4. Cavity / Trapped Volume (C1/C2) ──────────────────────────────────────────

class TrappedCavity(BaseModel):
    volume_mm3: float
    centroid: List[float] = Field(..., description="Approximate [x, y, z] centroid in mm")


class NarrowOpening(BaseModel):
    """A hole/boundary opening that leads into a cavity much deeper than the
    opening itself is wide — e.g. a 1mm drain hole into a large hollow
    interior. Distinct from TrappedCavity (fully sealed, no opening at all):
    this cavity technically has an opening, it's just too narrow to be
    practically useful (drain resin/powder, insert a support-removal tool)."""
    location: List[float] = Field(..., description="Approximate [x, y, z] centroid of the opening, in mm")
    estimated_diameter_mm: float
    estimated_depth_mm: float


class CavityResult(BaseModel):
    has_trapped_cavity: bool
    cavity_count: int
    total_trapped_volume_mm3: float
    cavities: List[TrappedCavity] = Field(default_factory=list)
    narrow_opening_count: int = Field(
        0, description="TRUE total count of narrow openings found -- NOT len(narrow_openings), which is capped for payload size"
    )
    narrow_openings: List[NarrowOpening] = Field(
        default_factory=list,
        description="Holes whose cavity depth is much greater than the opening's own diameter (poor accessibility), capped for payload size",
    )
    narrow_opening_face_indices: List[int] = Field(
        default_factory=list, description="Original mesh face indices incident to every narrow opening's rim -- for solid-highlight rendering"
    )


# ── 5. Bridging / Unsupportable Overhang (O3/O4) ────────────────────────────────

class Bridge(BaseModel):
    """A connected region of near-horizontal unsupported surface (O3) --
    distinct from Overhang (O1)'s per-face angle percentage: this measures
    how FAR a horizontal span reaches, which a face-by-face angle test can't
    capture on its own."""
    location: List[float] = Field(..., description="Approximate [x, y, z] centroid of the bridge region, in mm")
    span_mm: float = Field(..., description="Longest horizontal (XY) extent of the connected region")
    area_mm2: float


class TrappedOverhang(BaseModel):
    """An overhang face where a straight vertical drop from its centroid
    hits other solid geometry before reaching the build plate (O4) -- a
    support column can never reach it from below, regardless of how much
    support material is used. Strictly worse than an ordinary overhang,
    which CAN be supported.

    gap_mm is the vertical air gap between the face and the blocking
    surface -- a small gap (e.g. the top-inner surface of a small hole
    printed with its axis horizontal, where the "blocker" is just the
    opposite side of the same hole a few mm below) self-bridges exactly
    like any short overhang and isn't a real support-strategy problem;
    only a large gap represents a genuinely unreachable void."""
    location: List[float] = Field(..., description="Approximate [x, y, z] centroid of the trapped face, in mm")
    blocked_at_z_mm: float = Field(..., description="Z height of the solid geometry blocking a vertical support column")
    gap_mm: float = Field(..., description="Vertical air gap between the face and the blocking surface below it")


class SupportRiskResult(BaseModel):
    has_bridge_risk: bool
    has_trapped_overhang: bool
    # TRUE total counts, computed BEFORE the bridges/trapped_overhangs lists
    # below get capped for payload size -- severity/scoring must read these,
    # not len(bridges)/len(trapped_overhangs), which plateau at the cap.
    bridge_count: int = 0
    trapped_overhang_count: int = 0
    bridges: List[Bridge] = Field(default_factory=list)
    trapped_overhangs: List[TrappedOverhang] = Field(default_factory=list)
    bridge_face_indices: List[int] = Field(
        default_factory=list, description="Original mesh face indices of every bridge region -- for solid-highlight rendering"
    )
    trapped_overhang_face_indices: List[int] = Field(
        default_factory=list, description="Original mesh face indices of every trapped-overhang face -- for solid-highlight rendering"
    )


# ── 6. Warping Risk (S3) ─────────────────────────────────────────────────────────

class WarpingRiskResult(BaseModel):
    """Largest contiguous flat area resting on the build plate, compared
    against a material-specific safe-area threshold -- a big flat base on a
    high-shrinkage material (ABS, Nylon, ASA) is much more prone to
    corner-lifting/warping during cooling than the same area on PLA."""
    has_warping_risk: bool
    largest_flat_base_area_mm2: float
    safe_area_threshold_mm2: float
    location: Optional[List[float]] = Field(None, description="Centroid of the largest flat base region, in mm")
    face_indices: List[int] = Field(
        default_factory=list, description="Original mesh face indices of the largest contiguous flat build-plate region -- for solid-highlight rendering"
    )


# ── 7. Sharp Corners / Fillets (S1) ─────────────────────────────────────────────

class SharpCorner(BaseModel):
    """A cluster of connected concave mesh edges forming one physical
    unfilleted internal corner -- a mechanical stress-concentration point."""
    location: List[float] = Field(..., description="Approximate [x, y, z] centroid of the corner, in mm")
    angle_deg: float = Field(..., description="Sharpest concave turn angle in this cluster (0=flat, 90=right-angle corner)")
    edge_count: int = Field(..., description="Number of connected sharp mesh edges forming this corner")


class SharpCornerResult(BaseModel):
    has_sharp_corners: bool
    sharp_corner_percentage: float = Field(..., description="Severity-weighted % of mesh edges that are sharp, unfilleted concave corners")
    corner_count: int
    corners: List[SharpCorner] = Field(default_factory=list)
    corner_face_indices: List[int] = Field(
        default_factory=list, description="Original mesh face indices touching every sharp concave edge -- for solid-highlight rendering"
    )


# ── 8. Build Volume (B1) ────────────────────────────────────────────────────────

class BuildVolumeResult(BaseModel):
    fits: bool
    part_dimensions_mm: List[float] = Field(..., description="[x, y, z] bounding box of the part as uploaded")
    bed_dimensions_mm: List[float] = Field(..., description="[x, y, z] of the bed checked against")
    fitting_rotation_deg: Optional[List[float]] = Field(
        None, description="[rx, ry, rz] — an axis-permutation rotation that makes it fit, if any exists"
    )


# ── 9. Auto-Orient ──────────────────────────────────────────────────────────────

class OrientationCandidate(BaseModel):
    rotation_x_deg: float
    rotation_y_deg: float
    rotation_z_deg: float
    overhang_percentage: float
    z_height_mm: Optional[float] = None
    footprint_area_mm2: Optional[float] = None
    support_volume_mm3: Optional[float] = Field(
        None, description="Estimated support material volume (drop-height x area, summed over overhang faces)"
    )
    base_contact_ratio: Optional[float] = Field(
        None, description="Footprint area as a fraction of this pose's own bounding-box (X*Y) shadow -- "
                           "near 0 means the part rests on a precarious point/edge/corner, not a stable "
                           "flat contact, even if its overall footprint area or width:height looks fine"
    )
    composite_score: float = Field(..., description="Lower = better")
    is_recommended: bool = False


class AutoOrientResult(BaseModel):
    original_overhang_percentage: float
    best_orientation: OrientationCandidate
    candidates: List[OrientationCandidate]
    improvement_percent: float


# ── 10. Composite DFM Report ────────────────────────────────────────────────────

class CheckSummary(BaseModel):
    """One line per check for the top-of-report summary."""
    name: str
    verdict: Verdict
    detail: str


class DFMReport(BaseModel):
    """Full DFM Checker report — the /analyze response."""
    score: int = Field(..., description="Composite printability score, 0-100")
    checks: List[CheckSummary]
    mesh_integrity: MeshIntegrityResult
    wall_thickness: ThinWallResult
    overhang: OverhangResult
    cavity: CavityResult
    support_risk: SupportRiskResult
    warping_risk: WarpingRiskResult
    sharp_corners: SharpCornerResult
    build_volume: Optional[BuildVolumeResult] = Field(
        None, description="Only present if bed dimensions were supplied"
    )
    auto_orient: Optional[AutoOrientResult] = Field(None, description="Only present if requested")
    recommendations: List[str] = Field(default_factory=list)
