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
    narrow_openings: List[NarrowOpening] = Field(
        default_factory=list,
        description="Holes whose cavity depth is much greater than the opening's own diameter (poor accessibility)",
    )


# ── 5. Build Volume (B1) ────────────────────────────────────────────────────────

class BuildVolumeResult(BaseModel):
    fits: bool
    part_dimensions_mm: List[float] = Field(..., description="[x, y, z] bounding box of the part as uploaded")
    bed_dimensions_mm: List[float] = Field(..., description="[x, y, z] of the bed checked against")
    fitting_rotation_deg: Optional[List[float]] = Field(
        None, description="[rx, ry, rz] — an axis-permutation rotation that makes it fit, if any exists"
    )


# ── 6. Auto-Orient ──────────────────────────────────────────────────────────────

class OrientationCandidate(BaseModel):
    rotation_x_deg: float
    rotation_y_deg: float
    rotation_z_deg: float
    overhang_percentage: float
    z_height_mm: Optional[float] = None
    footprint_area_mm2: Optional[float] = None
    composite_score: float = Field(..., description="Lower = better")
    is_recommended: bool = False


class AutoOrientResult(BaseModel):
    original_overhang_percentage: float
    best_orientation: OrientationCandidate
    candidates: List[OrientationCandidate]
    improvement_percent: float


# ── 7. Composite DFM Report ─────────────────────────────────────────────────────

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
    build_volume: Optional[BuildVolumeResult] = Field(
        None, description="Only present if bed dimensions were supplied"
    )
    auto_orient: Optional[AutoOrientResult] = Field(None, description="Only present if requested")
    recommendations: List[str] = Field(default_factory=list)
