"""
Unit tests for extruders.py (Extruder Definition Mapping & Auto-Selector)
"""

import os
import unittest
from extruders import (
    ExtruderType,
    ExtruderTrainConfig,
    ResolvedExtruderSetup,
    MODEL_REGISTRY,
    normalize_printer_model,
    parse_extruder_overrides,
    get_super_config_path,
    resolve_extruder_setup,
)


class TestExtruderArchitectureClassification(unittest.TestCase):
    """Tests that all 18 printer models are classified into the correct extruder architecture."""

    BASE_MODELS = [
        "volterra 300 alf",
        "snowflake",
        "julia 200",
        "julia 250",
        "julia advanced",
        "julia extended",
        "julia intermediate",
        "julia plus",
        "julia pro single abl",
        "dragon 400",
        "dragon 500",
        "dragon 700",
    ]

    IDEX_MODELS = [
        "twin dragon 300",
        "twin dragon 400",
        "twin dragon 600",
        "twin dragon 600 x 300",
    ]

    DUAL_MODELS = [
        "volterra 400 dual",
        "julia pro dual abl",
    ]

    def test_all_base_models_resolve_to_single_extruder(self):
        for model in self.BASE_MODELS:
            with self.subTest(model=model):
                setup = resolve_extruder_setup(model)
                self.assertEqual(setup.extruder_type, ExtruderType.BASE)
                self.assertEqual(len(setup.extruders), 1)
                self.assertTrue(os.path.isfile(setup.machine_definition_path), f"Machine def missing: {setup.machine_definition_path}")
                primary = setup.extruders[0]
                self.assertEqual(primary.position, 0)
                self.assertEqual(primary.extruder_nr, 0)
                self.assertTrue(primary.is_primary)
                self.assertEqual(primary.definition_filename, "base_fracktal_extruder_0.def.json")
                self.assertTrue(os.path.isfile(primary.definition_path))
                self.assertTrue(os.path.isfile(primary.variant_path))

    def test_all_idex_models_resolve_to_two_idex_extruders(self):
        for model in self.IDEX_MODELS:
            with self.subTest(model=model):
                setup = resolve_extruder_setup(model)
                self.assertEqual(setup.extruder_type, ExtruderType.IDEX)
                self.assertEqual(len(setup.extruders), 2)
                self.assertTrue(os.path.isfile(setup.machine_definition_path), f"Machine def missing: {setup.machine_definition_path}")
                
                # Primary Extruder (E0)
                e0 = setup.extruders[0]
                self.assertEqual(e0.position, 0)
                self.assertEqual(e0.extruder_nr, 0)
                self.assertTrue(e0.is_primary)
                self.assertEqual(e0.definition_filename, "base_fracktal_idex_extruder_0.def.json")
                self.assertTrue(os.path.isfile(e0.definition_path))
                self.assertTrue(os.path.isfile(e0.variant_path))

                # Secondary Extruder (E1)
                e1 = setup.extruders[1]
                self.assertEqual(e1.position, 1)
                self.assertEqual(e1.extruder_nr, 1)
                self.assertFalse(e1.is_primary)
                self.assertEqual(e1.definition_filename, "base_fracktal_idex_extruder_1.def.json")
                self.assertTrue(os.path.isfile(e1.definition_path))
                self.assertTrue(os.path.isfile(e1.variant_path))

    def test_all_dual_models_resolve_to_two_dual_extruders(self):
        for model in self.DUAL_MODELS:
            with self.subTest(model=model):
                setup = resolve_extruder_setup(model)
                self.assertEqual(setup.extruder_type, ExtruderType.DUAL)
                self.assertEqual(len(setup.extruders), 2)
                self.assertTrue(os.path.isfile(setup.machine_definition_path), f"Machine def missing: {setup.machine_definition_path}")

                # Primary Extruder (E0)
                e0 = setup.extruders[0]
                self.assertEqual(e0.position, 0)
                self.assertEqual(e0.extruder_nr, 0)
                self.assertTrue(e0.is_primary)
                self.assertEqual(e0.definition_filename, "base_fracktal_dual_extruder_0.def.json")
                self.assertTrue(os.path.isfile(e0.definition_path))
                self.assertTrue(os.path.isfile(e0.variant_path))

                # Secondary Extruder (E1)
                e1 = setup.extruders[1]
                self.assertEqual(e1.position, 1)
                self.assertEqual(e1.extruder_nr, 1)
                self.assertFalse(e1.is_primary)
                self.assertEqual(e1.definition_filename, "base_fracktal_dual_extruder_1.def.json")
                self.assertTrue(os.path.isfile(e1.definition_path))
                self.assertTrue(os.path.isfile(e1.variant_path))


class TestSuperConfigBinding(unittest.TestCase):
    """Tests that fdmextruder.def.json super config is resolved and exists on disk."""

    def test_super_config_path_exists(self):
        super_path = get_super_config_path()
        self.assertTrue(os.path.isfile(super_path))
        self.assertTrue(super_path.endswith("fdmextruder.def.json"))

    def test_resolved_setup_includes_super_config(self):
        setup = resolve_extruder_setup("Julia 200")
        self.assertEqual(setup.super_config_filename, "fdmextruder.def.json")
        self.assertTrue(os.path.isfile(setup.super_config_path))


class TestAutoSelectionIntegration(unittest.TestCase):
    """Tests integration of extruder mapping with nozzle variant auto-selection."""

    def test_ultra_quality_selects_025_nozzle_variant(self):
        setup = resolve_extruder_setup("Julia 200", quality_tier="ultra")
        self.assertEqual(setup.extruders[0].nozzle_size_mm, 0.25)
        self.assertIn("julia_200_model_0.25.inst.cfg", setup.extruders[0].variant_path)

    def test_normal_quality_selects_040_nozzle_variant(self):
        setup = resolve_extruder_setup("Dragon 400", quality_tier="normal")
        self.assertEqual(setup.extruders[0].nozzle_size_mm, 0.40)
        self.assertIn("dragon_400_model_0.4.inst.cfg", setup.extruders[0].variant_path)

    def test_explicit_layer_height_selects_matching_nozzle(self):
        # 0.15mm layer height selects 0.25mm nozzle
        setup = resolve_extruder_setup("Julia Advanced", layer_height_mm=0.15)
        self.assertEqual(setup.extruders[0].nozzle_size_mm, 0.25)
        self.assertIn("julia_advanced_model_0.25.inst.cfg", setup.extruders[0].variant_path)

    def test_idex_both_extruders_share_resolved_variant(self):
        setup = resolve_extruder_setup("Twin Dragon 300", quality_tier="normal")
        for extruder in setup.extruders:
            self.assertEqual(extruder.nozzle_size_mm, 0.40)
            self.assertIn("twin_dragon_300_model_0.4.inst.cfg", extruder.variant_path)

    def test_dual_both_extruders_share_resolved_variant(self):
        setup = resolve_extruder_setup("Julia Pro Dual ABL", quality_tier="normal")
        for extruder in setup.extruders:
            self.assertEqual(extruder.nozzle_size_mm, 0.40)
            self.assertIn("julia_pro_dual_model_0.4.inst.cfg", extruder.variant_path)

    def test_explicit_nozzle_size_override(self):
        setup = resolve_extruder_setup("Dragon 500", nozzle_size_mm=0.60)
        self.assertEqual(setup.extruders[0].nozzle_size_mm, 0.60)
        self.assertIn("dragon_500_model_0.6.inst.cfg", setup.extruders[0].variant_path)


class TestExtruderOverridesParsing(unittest.TestCase):
    """Tests parsing of extruder definition JSON overrides."""

    def test_idex_extruder_overrides_parsed(self):
        setup = resolve_extruder_setup("Twin Dragon 300")
        e0 = setup.extruders[0]
        e1 = setup.extruders[1]

        self.assertEqual(e0.material_diameter, 1.75)
        self.assertEqual(e1.material_diameter, 1.75)
        self.assertEqual(e0.nozzle_offset_x, 0.0)
        self.assertEqual(e1.nozzle_offset_x, 0.0)
        self.assertIn("WIPE", e0.start_code)
        self.assertIn("WIPE", e1.start_code)

    def test_dual_extruder_overrides_parsed(self):
        setup = resolve_extruder_setup("Volterra 400 Dual")
        e0 = setup.extruders[0]
        e1 = setup.extruders[1]

        self.assertEqual(e0.material_diameter, 1.75)
        self.assertEqual(e1.material_diameter, 1.75)
        self.assertIn("WIPE", e0.start_code)
        self.assertIn("WIPE", e1.start_code)


class TestErrorHandling(unittest.TestCase):
    """Tests validation and error handling."""

    def test_invalid_printer_id_raises_value_error(self):
        for bad in ["UnknownPrinter", "Ender3", "", None, 123]:
            with self.subTest(bad=bad):
                with self.assertRaises(ValueError):
                    resolve_extruder_setup(bad)  # type: ignore

    def test_pellet_profile_raises_value_error(self):
        with self.assertRaises(ValueError):
            resolve_extruder_setup("Julia 200", quality_tier="pellet_040")

    def test_unsupported_quality_tier_raises_value_error(self):
        with self.assertRaises(ValueError):
            resolve_extruder_setup("Julia 200", quality_tier="turbo_speed")


if __name__ == "__main__":
    unittest.main()
