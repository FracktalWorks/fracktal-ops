import os
import unittest
import configparser
from profiles import (
    validate_printer_id,
    resolve_printer_profile,
    get_profiles_base_dir,
    FAMILY_DEFAULTS,
    MODEL_PROFILES,
    ResolvedPrinterProfile,
)


class TestPrinterIdValidation(unittest.TestCase):
    """Tests whitelist validation for printer families and specific model variants."""

    def test_valid_family_printer_ids(self):
        valid_families = [
            ("Julia", "Julia"),
            ("julia", "Julia"),
            ("JULIA", "Julia"),
            ("Dragon", "Dragon"),
            ("dragon", "Dragon"),
            ("Snowflake", "Snowflake"),
            ("snowflake", "Snowflake"),
            ("Twin Dragon", "Twin Dragon"),
            ("twin dragon", "Twin Dragon"),
            ("twin-dragon", "Twin Dragon"),
            ("twin_dragon", "Twin Dragon"),
            ("Volterra", "Volterra"),
            ("volterra", "Volterra"),
        ]
        for input_id, expected_canonical in valid_families:
            with self.subTest(input_id=input_id):
                result = validate_printer_id(input_id)
                self.assertEqual(result, expected_canonical)

    def test_valid_model_variant_printer_ids(self):
        valid_models = [
            # Julia variants
            ("julia_200", "julia_200"),
            ("julia 200", "julia_200"),
            ("julia_250", "julia_250"),
            ("julia advanced", "julia_advanced"),
            ("julia_advanced", "julia_advanced"),
            ("julia extended", "julia_extended"),
            ("julia_extended", "julia_extended"),
            ("julia intermediate", "julia_intermediate"),
            ("julia_intermediate", "julia_intermediate"),
            ("julia plus", "julia_plus"),
            ("julia_plus", "julia_plus"),
            ("julia pro", "julia_pro_single"),
            ("julia_pro", "julia_pro_single"),
            ("julia pro single", "julia_pro_single"),
            ("julia_pro_single", "julia_pro_single"),
            ("julia pro dual", "julia_pro_dual"),
            ("julia_pro_dual", "julia_pro_dual"),

            # Dragon variants
            ("dragon_400", "dragon_400"),
            ("dragon 400", "dragon_400"),
            ("dragon_500", "dragon_500"),
            ("dragon 500", "dragon_500"),
            ("dragon_700", "dragon_700"),
            ("dragon 700", "dragon_700"),

            # Twin Dragon variants
            ("twin_dragon_300", "twin_dragon_300"),
            ("twin dragon 300", "twin_dragon_300"),
            ("twin-dragon-300", "twin_dragon_300"),
            ("twin_dragon_400", "twin_dragon_400"),
            ("twin dragon 400", "twin_dragon_400"),
            ("twin_dragon_600", "twin_dragon_600"),
            ("twin dragon 600", "twin_dragon_600"),
            ("twin_dragon_600x300", "twin_dragon_600x300"),
            ("twin dragon 600x300", "twin_dragon_600x300"),
            ("twin dragon 600 x 300", "twin_dragon_600x300"),

            # Volterra variants
            ("volterra_300_alf", "volterra_300_alf"),
            ("volterra 300 alf", "volterra_300_alf"),
            ("volterra_dual", "volterra_dual"),
            ("volterra dual", "volterra_dual"),
            ("volterra 400 dual", "volterra_dual"),

            # Snowflake
            ("snowflake", "Snowflake"),
            ("Snowflake", "Snowflake"),
        ]
        for input_id, expected_canonical in valid_models:
            with self.subTest(input_id=input_id):
                result = validate_printer_id(input_id)
                self.assertEqual(result, expected_canonical)

    def test_invalid_printer_ids_raise_value_error(self):
        invalid_cases = [
            "Ender",
            "Prusa",
            "Bambu",
            "Ultimaker",
            "Creality",
            "random_string",
            "",
            "   ",
            None,
            123,
            "../../etc/passwd",
        ]
        for invalid_id in invalid_cases:
            with self.subTest(invalid_id=invalid_id):
                with self.assertRaises(ValueError) as ctx:
                    validate_printer_id(invalid_id)
                self.assertEqual(str(ctx.exception), "Invalid Printer_id")


class TestPrinterProfileResolution(unittest.TestCase):
    """Tests default definition and variant path resolution for families and specific models."""

    def test_resolve_family_defaults(self):
        families = ["Julia", "Dragon", "Snowflake", "Twin Dragon", "Volterra"]
        for fam in families:
            with self.subTest(family=fam):
                profile = resolve_printer_profile(fam)
                self.assertIsInstance(profile, ResolvedPrinterProfile)
                self.assertEqual(profile.family, fam)
                self.assertTrue(os.path.isfile(profile.definition_path), f"File not found: {profile.definition_path}")
                self.assertTrue(os.path.isfile(profile.variant_path), f"File not found: {profile.variant_path}")

    def test_resolve_all_18_specific_models(self):
        for model_key, meta in MODEL_PROFILES.items():
            with self.subTest(model=model_key):
                profile = resolve_printer_profile(model_key)
                self.assertIsInstance(profile, ResolvedPrinterProfile)
                self.assertEqual(profile.family, meta["family"])
                self.assertEqual(profile.definition_filename, meta["def_filename"])
                self.assertTrue(os.path.isfile(profile.definition_path), f"Def file not found: {profile.definition_path}")
                self.assertTrue(os.path.isfile(profile.variant_path), f"Variant file not found: {profile.variant_path}")

    def test_resolve_case_insensitive_variants(self):
        test_inputs = [
            ("julia advanced", "Julia", "julia_advanced.def.json"),
            ("dragon 500", "Dragon", "dragon_500.def.json"),
            ("twin dragon 400", "Twin Dragon", "twin_dragon_400.def.json"),
            ("volterra dual", "Volterra", "volterra_dual.def.json"),
            ("julia pro", "Julia", "julia_pro_single.def.json"),
        ]
        for raw_id, exp_family, exp_def in test_inputs:
            with self.subTest(raw_id=raw_id):
                profile = resolve_printer_profile(raw_id)
                self.assertEqual(profile.family, exp_family)
                self.assertEqual(profile.definition_filename, exp_def)
                self.assertTrue(os.path.isfile(profile.definition_path))
                self.assertTrue(os.path.isfile(profile.variant_path))

    def test_resolve_invalid_printer_id_raises_value_error(self):
        with self.assertRaises(ValueError) as ctx:
            resolve_printer_profile("invalid_printer")
        self.assertEqual(str(ctx.exception), "Invalid Printer_id")

import tempfile
from material_quality import _parse_inst_cfg_values

class TestStrictErrorHandling(unittest.TestCase):
    def test_corrupted_quality_profile_fails_loudly(self):
        """Regression test for strict error handling: a malformed INI file must
        now crash with configparser.Error rather than silently returning {}."""
        with tempfile.NamedTemporaryFile("w", suffix=".inst.cfg", delete=False) as f:
            f.write("[general\ncorrupt=true\n")
            temp_path = f.name
        
        try:
            with self.assertRaises(configparser.Error):
                _parse_inst_cfg_values(temp_path)
        finally:
            os.remove(temp_path)


if __name__ == "__main__":
    unittest.main()
