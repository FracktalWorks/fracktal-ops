"""
Unit tests for nozzle_selector.py (Slicer Configuration Agent)
NOTE: micro, coarse, extra_coarse tiers are intentionally omitted —
      they will be handled by a separate module later.
"""

import unittest
from nozzle_selector import (
    select_nozzle,
    layer_height_for_quality,
    list_valid_quality_tiers,
    NozzleSelection,
    QUALITY_TO_LAYER_HEIGHT,
    NOZZLE_MATRIX,
    _PELLET_PROFILE_PATTERNS,
)


class TestQualityTierDerivation(unittest.TestCase):
    """Tests quality_tier → layer_height derivation and canonical aliases."""

    def test_canonical_tiers_derive_correct_layer_heights(self):
        expected = {
            "ultra":  (0.25, 0.10),
            "high":   (0.25, 0.15),
            "normal": (0.40, 0.20),
            "low":    (0.40, 0.30),
        }
        for tier, (expected_nozzle, expected_lh) in expected.items():
            with self.subTest(tier=tier):
                result = select_nozzle(quality_tier=tier)
                self.assertEqual(result.quality_tier, tier)
                self.assertAlmostEqual(result.layer_height_mm, expected_lh, places=4)
                self.assertAlmostEqual(result.nozzle_size_mm, expected_nozzle, places=2)

    def test_alias_standard_resolves_to_normal(self):
        result = select_nozzle(quality_tier="standard")
        self.assertEqual(result.quality_tier, "normal")
        self.assertAlmostEqual(result.layer_height_mm, 0.20)

    def test_alias_fine_resolves_to_high(self):
        result = select_nozzle(quality_tier="fine")
        self.assertEqual(result.quality_tier, "high")

    def test_alias_draft_resolves_to_low(self):
        result = select_nozzle(quality_tier="draft")
        self.assertEqual(result.quality_tier, "low")

    def test_case_insensitive_quality_tier(self):
        result = select_nozzle(quality_tier="HIGH")
        self.assertEqual(result.quality_tier, "high")

    def test_removed_tiers_raise_value_error(self):
        """micro, coarse, extra_coarse are removed — must raise ValueError."""
        for removed in ["micro", "coarse", "extra_coarse", "extra coarse"]:
            with self.subTest(tier=removed):
                with self.assertRaises(ValueError):
                    select_nozzle(quality_tier=removed)

    def test_unknown_quality_tier_raises_value_error(self):
        for bad in ["perfect", "maximum", "turbo", "", "4K"]:
            with self.subTest(bad=bad):
                with self.assertRaises(ValueError):
                    select_nozzle(quality_tier=bad)


class TestLayerHeightInput(unittest.TestCase):
    """Tests explicit layer_height_mm input."""

    def test_layer_height_0_10_selects_025_nozzle(self):
        result = select_nozzle(layer_height_mm=0.10)
        self.assertAlmostEqual(result.nozzle_size_mm, 0.25)
        self.assertAlmostEqual(result.layer_height_mm, 0.10)

    def test_layer_height_0_20_selects_04_nozzle(self):
        result = select_nozzle(layer_height_mm=0.20)
        self.assertAlmostEqual(result.nozzle_size_mm, 0.40)

    def test_layer_height_0_30_selects_04_nozzle(self):
        # 0.30 mm is valid for 0.40 mm (max=0.30) and 0.60 mm (min=0.15)
        # Smallest nozzle wins → 0.40 mm
        result = select_nozzle(layer_height_mm=0.30)
        self.assertAlmostEqual(result.nozzle_size_mm, 0.40)

    def test_layer_height_0_40_selects_06_nozzle(self):
        result = select_nozzle(layer_height_mm=0.40)
        self.assertAlmostEqual(result.nozzle_size_mm, 0.60)

    def test_layer_height_0_50_selects_08_nozzle(self):
        result = select_nozzle(layer_height_mm=0.50)
        self.assertAlmostEqual(result.nozzle_size_mm, 0.80)

    def test_layer_height_0_70_selects_10_nozzle(self):
        result = select_nozzle(layer_height_mm=0.70)
        self.assertAlmostEqual(result.nozzle_size_mm, 1.00)

    def test_layer_height_out_of_all_ranges_raises(self):
        with self.assertRaises(ValueError):
            select_nozzle(layer_height_mm=0.80)   # exceeds 1.00 mm nozzle max (0.75)

    def test_layer_height_too_small_raises(self):
        with self.assertRaises(ValueError):
            select_nozzle(layer_height_mm=0.01)   # below 0.25 mm nozzle min (0.05)

    def test_none_inputs_raises(self):
        with self.assertRaises(ValueError):
            select_nozzle(quality_tier=None, layer_height_mm=None)


class TestCombinedInput(unittest.TestCase):
    """Tests quality_tier + layer_height_mm combined input."""

    def test_high_quality_015_layer_selects_025_nozzle(self):
        result = select_nozzle(quality_tier="high", layer_height_mm=0.15)
        # 0.15 mm valid for 0.25 (max=0.18), 0.40 (max=0.30), 0.60 (max=0.45)
        # 'high' valid for 0.25, 0.40, 0.60 → smallest wins → 0.25 mm
        self.assertAlmostEqual(result.nozzle_size_mm, 0.25)
        self.assertEqual(result.quality_tier, "high")

    def test_normal_quality_025_layer_selects_04_nozzle(self):
        # 0.25 is within 0.40 (0.08–0.30) and 0.60 (0.15–0.45)
        # 'normal' valid for 0.40 and 0.60 → smallest → 0.40
        result = select_nozzle(quality_tier="normal", layer_height_mm=0.25)
        self.assertAlmostEqual(result.nozzle_size_mm, 0.40)


class TestFDMPhysicsValidation(unittest.TestCase):
    """Tests that FDM mechanics h_min / h_max constraints are enforced."""

    def test_fdm_min_constraint_for_025_nozzle(self):
        # h_min for 0.25 mm nozzle = 0.20 × 0.25 = 0.05 mm
        # 0.04 mm is below that — should raise
        with self.assertRaises(ValueError):
            select_nozzle(quality_tier="ultra", layer_height_mm=0.04)

    def test_fdm_max_constraint_for_040_nozzle(self):
        # h_max for 0.40 mm nozzle = 0.75 × 0.40 = 0.30 mm
        # 0.31 mm exceeds it — falls to 0.60 mm nozzle which is fine
        result = select_nozzle(layer_height_mm=0.31)
        self.assertAlmostEqual(result.nozzle_size_mm, 0.60)


class TestInitialLayerHeight(unittest.TestCase):
    """Tests that initial layer height is set correctly per nozzle."""

    def test_025_nozzle_initial_layer_020(self):
        result = select_nozzle(quality_tier="ultra")
        self.assertAlmostEqual(result.initial_layer_height_mm, 0.20)

    def test_040_nozzle_initial_layer_030(self):
        result = select_nozzle(quality_tier="normal")
        self.assertAlmostEqual(result.initial_layer_height_mm, 0.30)

    def test_100_nozzle_initial_layer_050(self):
        # Force 1.00 mm nozzle via layer_height above 0.60 (0.80 mm nozzle max)
        result = select_nozzle(layer_height_mm=0.65)
        self.assertAlmostEqual(result.nozzle_size_mm, 1.00)
        self.assertAlmostEqual(result.initial_layer_height_mm, 0.50)


class TestHelpers(unittest.TestCase):
    """Tests helper utility functions."""

    def test_layer_height_for_quality_returns_correct_values(self):
        self.assertAlmostEqual(layer_height_for_quality("high"), 0.15)
        self.assertAlmostEqual(layer_height_for_quality("normal"), 0.20)
        self.assertAlmostEqual(layer_height_for_quality("ultra"), 0.10)

    def test_layer_height_for_quality_raises_on_unknown(self):
        with self.assertRaises(ValueError):
            layer_height_for_quality("turbo")

    def test_layer_height_for_removed_tiers_raises(self):
        """micro, coarse, extra_coarse are removed — must raise ValueError."""
        for removed in ["micro", "coarse", "extra_coarse"]:
            with self.subTest(tier=removed):
                with self.assertRaises(ValueError):
                    layer_height_for_quality(removed)

    def test_list_valid_quality_tiers_ordered_by_layer_height(self):
        tiers = list_valid_quality_tiers()
        # Should go from finest to coarsest (ascending layer height)
        self.assertEqual(tiers[0], "ultra")
        self.assertEqual(tiers[-1], "low")
        # Verify monotonically ascending
        heights = [QUALITY_TO_LAYER_HEIGHT[t] for t in tiers]
        self.assertEqual(heights, sorted(heights))

    def test_list_valid_quality_tiers_does_not_contain_removed(self):
        tiers = list_valid_quality_tiers()
        for removed in ["micro", "coarse", "extra_coarse"]:
            self.assertNotIn(removed, tiers)

    def test_result_is_frozen_dataclass(self):
        result = select_nozzle(quality_tier="normal")
        self.assertIsInstance(result, NozzleSelection)
        with self.assertRaises(Exception):
            result.nozzle_size_mm = 0.99    # frozen=True must prevent mutation


class TestPelletRejection(unittest.TestCase):
    """
    Strict constraint: pellet / Penrose large-format profile identifiers
    must be rejected at the entry point with a clear ValueError (HTTP 400).
    These are NOT standard FDM filament profiles.
    """

    # Every quality_type identifier from penrose_pellet_quality/*.inst.cfg
    _PELLET_QUALITY_TYPES = [
        "pellet_020", "pellet_030", "pellet_040", "pellet_050",
        "pellet_060", "pellet_080", "pellet_100", "pellet_120",
        "pellet_160", "pellet_200", "pellet_240",
    ]

    def test_all_pellet_quality_types_are_rejected(self):
        """Every pellet_* quality_type identifier must raise ValueError."""
        for q in self._PELLET_QUALITY_TYPES:
            with self.subTest(quality_tier=q):
                with self.assertRaises(ValueError) as ctx:
                    select_nozzle(quality_tier=q)
                self.assertIn("pellet", str(ctx.exception).lower())

    def test_penrose_keyword_is_rejected(self):
        """Any string containing 'penrose' (case-insensitive) must be rejected."""
        for variant in ["penrose", "PENROSE", "penrose_pellet_quality", "Penrose_040"]:
            with self.subTest(quality_tier=variant):
                with self.assertRaises(ValueError):
                    select_nozzle(quality_tier=variant)

    def test_pellet_keyword_case_insensitive(self):
        """'pellet' substring match is case-insensitive."""
        for variant in ["Pellet_040", "PELLET_080", "pellet_100"]:
            with self.subTest(quality_tier=variant):
                with self.assertRaises(ValueError):
                    select_nozzle(quality_tier=variant)

    def test_error_message_indicates_fdm_only(self):
        """Error must explain that only standard FDM is supported."""
        with self.assertRaises(ValueError) as ctx:
            select_nozzle(quality_tier="pellet_040")
        self.assertIn("FDM", str(ctx.exception))

    def test_pellet_patterns_set_is_complete(self):
        """All pellet_* quality_types from penrose_pellet_quality must be in the guard set."""
        for q in self._PELLET_QUALITY_TYPES:
            self.assertIn("pellet", _PELLET_PROFILE_PATTERNS,
                          msg="Guard set must contain the substring 'pellet'")

    def test_standard_fdm_tiers_are_not_rejected(self):
        """Active standard FDM quality tiers must pass the guard unharmed."""
        for tier in ["ultra", "high", "normal", "low"]:
            with self.subTest(tier=tier):
                result = select_nozzle(quality_tier=tier)
                self.assertIsNotNone(result)


if __name__ == "__main__":
    unittest.main()
