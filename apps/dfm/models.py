"""
DFM Service — Pydantic Models
==============================
Data models for the 4 core DFM checks:
  1. Overhang Detection
  2. Auto-Orient
  3. Thin Wall Check
  4. Manifold Check
"""

from pydantic import BaseModel, Field
from typing import List, Optional


# ── 1. Overhang Detection ──────────────────────────────────────────────────────

class OverhangResult(BaseModel):
    """Result of overhang surface analysis."""
    overhang_percentage: float = Field(
        ..., description="Percentage of total surface area that is overhanging (0-100)"
    )
    total_surface_area_mm2: float = Field(
        ..., description="Total mesh surface area in mm²"
    )
    overhang_surface_area_mm2: float = Field(
        ..., description="Surface area of overhanging faces in mm²"
    )
    threshold_angle_deg: float = Field(
        ..., description="Overhang threshold angle in degrees from vertical"
    )
    total_face_count: int = Field(
        ..., description="Total number of faces in the mesh"
    )
    overhang_face_count: int = Field(
        ..., description="Number of faces classified as overhanging"
    )


# ── 2. Auto-Orient ─────────────────────────────────────────────────────────────

class OrientationCandidate(BaseModel):
    """A single candidate orientation evaluated during auto-orient."""
    rotation_x_deg: float = Field(..., description="Rotation around X axis in degrees")
    rotation_y_deg: float = Field(..., description="Rotation around Y axis in degrees")
    rotation_z_deg: float = Field(..., description="Rotation around Z axis in degrees")
    overhang_percentage: float = Field(
        ..., description="Overhang % at this orientation (0-100)"
    )
    estimated_print_time_sec: Optional[float] = Field(
        None, description="Estimated print time in seconds (from slicer, if available)"
    )
    support_volume_mm3: Optional[float] = Field(
        None, description="Estimated support volume in mm³ (from slicer, if available)"
    )
    z_height_mm: Optional[float] = Field(
        None, description="Bounding box Z height in mm"
    )
    footprint_area_mm2: Optional[float] = Field(
        None, description="Area of faces touching the build plate in mm²"
    )
    composite_score: float = Field(
        ..., description="Composite ranking score (lower = better)"
    )
    is_recommended: bool = Field(
        False, description="True if this is the recommended orientation"
    )


class AutoOrientResult(BaseModel):
    """Result of auto-orient analysis — finds the best print orientation."""
    original_overhang_percentage: float = Field(
        ..., description="Overhang % at the original (uploaded) orientation"
    )
    best_orientation: OrientationCandidate = Field(
        ..., description="The recommended best orientation"
    )
    candidates: List[OrientationCandidate] = Field(
        ..., description="All evaluated orientation candidates, sorted by score"
    )
    improvement_percent: float = Field(
        ..., description="Overhang reduction achieved by the best orientation (0-100)"
    )


# ── 3. Thin Wall Check ─────────────────────────────────────────────────────────

class ThinRegion(BaseModel):
    """A region where wall thickness is below the limit."""
    location: List[float] = Field(
        ..., description="Approximate [x, y, z] centroid of the thin region in mm"
    )
    measured_thickness_mm: float = Field(
        ..., description="Measured wall thickness at this location in mm"
    )


class ThinWallResult(BaseModel):
    """Result of thin wall analysis."""
    has_thin_walls: bool = Field(
        ..., description="True if any features are thinner than the limit"
    )
    min_wall_thickness_mm: float = Field(
        ..., description="Minimum wall thickness found in the mesh in mm"
    )
    thin_wall_percentage: float = Field(
        ..., description="Percentage of sampled points that are below the thickness limit (0-100)"
    )
    limit_mm: float = Field(
        ..., description="The thin wall limit used for this check in mm"
    )
    sample_count: int = Field(
        ..., description="Number of surface points sampled for the analysis"
    )
    thin_sample_count: int = Field(
        ..., description="Number of sampled points that are below the thickness limit"
    )
    thin_regions: List[ThinRegion] = Field(
        default_factory=list,
        description="List of detected thin regions (up to 20 representative locations)"
    )


# ── 4. Manifold Check ──────────────────────────────────────────────────────────

class ManifoldResult(BaseModel):
    """Result of manifold / mesh integrity check."""
    is_manifold: bool = Field(
        ..., description="True if the mesh is a valid 2-manifold (every edge shared by exactly 2 faces)"
    )
    is_watertight: bool = Field(
        ..., description="True if the mesh is watertight (no boundary edges / holes)"
    )
    has_volume: bool = Field(
        ..., description="True if the mesh encloses a valid positive volume"
    )
    has_inverted_normals: bool = Field(
        ..., description="True if face winding is inconsistent (some normals point inward)"
    )
    hole_count: int = Field(
        ..., description="Number of boundary loops (holes) in the mesh"
    )
    degenerate_face_count: int = Field(
        ..., description="Number of degenerate (zero-area) triangles"
    )
    volume_mm3: float = Field(
        ..., description="Mesh volume in mm³ (may be negative if normals are inverted)"
    )
    triangle_count: int = Field(
        ..., description="Total triangle count"
    )
    issues: List[str] = Field(
        default_factory=list,
        description="Human-readable list of detected issues"
    )


# ── Combined DFM Analysis ──────────────────────────────────────────────────────

class DFMAnalysisResponse(BaseModel):
    """Full DFM analysis response combining all 4 checks."""
    overhang: OverhangResult
    auto_orient: Optional[AutoOrientResult] = Field(
        None, description="Auto-orient result (only if requested)"
    )
    thin_wall: ThinWallResult
    manifold: ManifoldResult
    printability_score: float = Field(
        ..., description="Overall printability score (0.0 = unprintable, 1.0 = perfect)"
    )
    recommendations: List[str] = Field(
        default_factory=list,
        description="Actionable recommendations based on the analysis"
    )
