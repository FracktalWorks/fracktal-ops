import os
import unittest
from profiles import (
    validate_printer_id,
    resolve_printer_profile,
    get_profiles_base_dir,
    FAMILY_DEFAULTS,
    ResolvedPrinterProfile,
)


class TestPrinterIdValidation(unittest.TestCase):
    """Tests whitelist validation for printer_id."""

    def test_valid_printer_ids(self):
        valid_cases = [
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
        for input_id, expected_canonical in valid_cases:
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
            "Julia_200",
        ]
        for invalid_id in invalid_cases:
            with self.subTest(invalid_id=invalid_id):
                with self.assertRaises(ValueError) as ctx:
                    validate_printer_id(invalid_id)
                self.assertEqual(str(ctx.exception), "Invalid Printer_id")


class TestPrinterProfileResolution(unittest.TestCase):
    """Tests default definition and variant path resolution for all 5 printers."""

    def test_resolve_julia_defaults(self):
        profile = resolve_printer_profile("Julia")
        self.assertIsInstance(profile, ResolvedPrinterProfile)
        self.assertEqual(profile.family, "Julia")
        self.assertEqual(profile.definition_filename, "julia_200.def.json")
        self.assertEqual(profile.variant_relative_path, "Julia 200/julia_200_model_0.4.inst.cfg")
        self.assertTrue(os.path.isfile(profile.definition_path), f"File not found: {profile.definition_path}")
        self.assertTrue(os.path.isfile(profile.variant_path), f"File not found: {profile.variant_path}")

    def test_resolve_dragon_defaults(self):
        profile = resolve_printer_profile("Dragon")
        self.assertEqual(profile.family, "Dragon")
        self.assertEqual(profile.definition_filename, "dragon_400.def.json")
        self.assertEqual(profile.variant_relative_path, "Dragon 400/dragon_400_model_0.4.inst.cfg")
        self.assertTrue(os.path.isfile(profile.definition_path), f"File not found: {profile.definition_path}")
        self.assertTrue(os.path.isfile(profile.variant_path), f"File not found: {profile.variant_path}")

    def test_resolve_snowflake_defaults(self):
        profile = resolve_printer_profile("Snowflake")
        self.assertEqual(profile.family, "Snowflake")
        self.assertEqual(profile.definition_filename, "snowflake.def.json")
        self.assertEqual(profile.variant_relative_path, "Snowflake/snowflake_model_0.4.inst.cfg")
        self.assertTrue(os.path.isfile(profile.definition_path), f"File not found: {profile.definition_path}")
        self.assertTrue(os.path.isfile(profile.variant_path), f"File not found: {profile.variant_path}")

    def test_resolve_twin_dragon_defaults(self):
        profile = resolve_printer_profile("Twin Dragon")
        self.assertEqual(profile.family, "Twin Dragon")
        self.assertEqual(profile.directory_name, "Twin-Dragon")
        self.assertEqual(profile.definition_filename, "twin_dragon_300.def.json")
        self.assertEqual(profile.variant_relative_path, "Twin Dragon 300/twin_dragon_300_model_0.4.inst.cfg")
        self.assertTrue(os.path.isfile(profile.definition_path), f"File not found: {profile.definition_path}")
        self.assertTrue(os.path.isfile(profile.variant_path), f"File not found: {profile.variant_path}")

    def test_resolve_volterra_defaults(self):
        profile = resolve_printer_profile("Volterra")
        self.assertEqual(profile.family, "Volterra")
        self.assertEqual(profile.definition_filename, "volterra_300_alf.def.json")
        self.assertEqual(profile.variant_relative_path, "Volterra 300 Alf/volterra_300_alf_model_0.4.inst.cfg")
        self.assertTrue(os.path.isfile(profile.definition_path), f"File not found: {profile.definition_path}")
        self.assertTrue(os.path.isfile(profile.variant_path), f"File not found: {profile.variant_path}")

    def test_resolve_invalid_printer_id_raises_value_error(self):
        with self.assertRaises(ValueError) as ctx:
            resolve_printer_profile("invalid_printer")
        self.assertEqual(str(ctx.exception), "Invalid Printer_id")


if __name__ == "__main__":
    unittest.main()
