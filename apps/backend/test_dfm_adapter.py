"""
dfm_adapter.py — Unit Tests
=============================
Verifies adapt_dfm_response_to_legacy_shape() produces exactly the legacy
response shape from a realistic apps/dfm DFMReport dict. Pure-function,
no service/DB needed.
"""

import unittest
from typing import Any

from app.services.dfm_adapter import adapt_dfm_response_to_legacy_shape


def make_dfm_report(with_auto_orient: bool = True) -> dict[str, Any]:
    report: dict[str, Any] = {
        "score": 55,
        "checks": [
            {"name": "Mesh Integrity", "verdict": "fail", "detail": "Mesh is not manifold."},
        ],
        "mesh_integrity": {
            "is_valid_format": True,
            "is_watertight": False,
            "is_manifold": False,
            "has_inverted_normals": False,
            "has_volume": True,
            "hole_count": 3513,
            "degenerate_face_count": 0,
            "volume_mm3": 1234.5,
            "triangle_count": 9000,
            "issues": ["Mesh is not watertight — it has open boundaries (holes)."],
        },
        "overhang": {
            "overhang_percentage": 3.0,
            "total_surface_area_mm2": 500.0,
            "overhang_surface_area_mm2": 15.0,
            "threshold_angle_deg": 45.0,
            "total_face_count": 9000,
            "overhang_face_count": 12,
        },
        "wall_thickness": {
            "has_thin_walls": True,
            "min_wall_thickness_mm": 0.06,
            "thin_wall_percentage": 32.0,
            "limit_mm": 2.0,
            "sample_count": 1000,
            "thin_sample_count": 320,
            "thin_regions": [],
        },
        "cavity": {
            "has_trapped_cavity": False,
            "cavity_count": 0,
            "total_trapped_volume_mm3": 0.0,
            "cavities": [],
        },
        "build_volume": None,
        "auto_orient": None,
        "recommendations": [
            "⛔ CRITICAL: Mesh is not manifold. Repair the model before printing "
            "(Netfabb, MeshMixer, or your slicer's repair feature)."
        ],
    }
    if with_auto_orient:
        candidate = {
            "rotation_x_deg": 90.0,
            "rotation_y_deg": 0.0,
            "rotation_z_deg": 0.0,
            "overhang_percentage": 0.0,
            "z_height_mm": 10.0,
            "footprint_area_mm2": 25.0,
            "composite_score": 0.05,
            "is_recommended": True,
        }
        report["auto_orient"] = {
            "original_overhang_percentage": 3.0,
            "best_orientation": candidate,
            "candidates": [candidate],
            "improvement_percent": 100.0,
        }
    return report


class TestAdaptDfmResponseToLegacyShape(unittest.TestCase):
    def test_top_level_keys_match_legacy_shape_exactly(self):
        result = adapt_dfm_response_to_legacy_shape(make_dfm_report())
        self.assertEqual(
            set(result.keys()),
            {"manifold", "overhang", "thin_wall", "auto_orient", "printability_score", "recommendations", "cavity"},
        )

    def test_manifold_drops_is_valid_format_keeps_everything_else(self):
        result = adapt_dfm_response_to_legacy_shape(make_dfm_report())
        manifold = result["manifold"]
        self.assertNotIn("is_valid_format", manifold)
        self.assertEqual(manifold["is_manifold"], False)
        self.assertEqual(manifold["hole_count"], 3513)
        self.assertEqual(manifold["volume_mm3"], 1234.5)
        self.assertEqual(manifold["triangle_count"], 9000)

    def test_overhang_passed_through_unchanged(self):
        report = make_dfm_report()
        result = adapt_dfm_response_to_legacy_shape(report)
        self.assertEqual(result["overhang"], report["overhang"])

    def test_thin_wall_is_wall_thickness_renamed(self):
        report = make_dfm_report()
        result = adapt_dfm_response_to_legacy_shape(report)
        self.assertEqual(result["thin_wall"], report["wall_thickness"])

    def test_score_rescaled_to_printability_score_0_to_1(self):
        result = adapt_dfm_response_to_legacy_shape(make_dfm_report())
        self.assertAlmostEqual(result["printability_score"], 0.55)

    def test_recommendations_passed_through_unchanged(self):
        report = make_dfm_report()
        result = adapt_dfm_response_to_legacy_shape(report)
        self.assertEqual(result["recommendations"], report["recommendations"])

    def test_auto_orient_none_stays_none(self):
        result = adapt_dfm_response_to_legacy_shape(make_dfm_report(with_auto_orient=False))
        self.assertIsNone(result["auto_orient"])

    def test_auto_orient_candidates_get_slicer_fields_defaulted_to_none(self):
        result = adapt_dfm_response_to_legacy_shape(make_dfm_report(with_auto_orient=True))
        best = result["auto_orient"]["best_orientation"]
        self.assertIn("estimated_print_time_sec", best)
        self.assertIsNone(best["estimated_print_time_sec"])
        self.assertIn("support_volume_mm3", best)
        self.assertIsNone(best["support_volume_mm3"])
        # Original fields preserved
        self.assertEqual(best["rotation_x_deg"], 90.0)
        self.assertEqual(best["is_recommended"], True)
        for candidate in result["auto_orient"]["candidates"]:
            self.assertIsNone(candidate["estimated_print_time_sec"])
            self.assertIsNone(candidate["support_volume_mm3"])

    def test_cavity_build_volume_checks_are_dropped(self):
        result = adapt_dfm_response_to_legacy_shape(make_dfm_report())
        self.assertNotIn("build_volume", result)
        self.assertNotIn("checks", result)

    def test_missing_recommendations_defaults_to_empty_list(self):
        report = make_dfm_report()
        del report["recommendations"]
        result = adapt_dfm_response_to_legacy_shape(report)
        self.assertEqual(result["recommendations"], [])


if __name__ == "__main__":
    unittest.main()
