"""
Unit Tests for DefJsonResolver (.def.json inheritance flattener)
================================================================
Validates:
1. Inheritance chain resolution for Base, Dual, and IDEX printers.
2. Extruder inheritance chain resolution.
3. Child override precedence over parent settings.
4. Specific settings resolution (e.g. roofing_layer_count).
5. Output format correctness (version 2, valid JSON, no 'inherits' key).
"""

import json
import os
import tempfile
import unittest

from def_json_resolver import (
    _collect_chain_files,
    _collect_chain,
    _resolve_file,
    generate_flattened_file,
)
from extruders import resolve_extruder_setup


class TestDefJsonResolver(unittest.TestCase):
    """Test suite for .def.json inheritance resolution and flattening."""

    def test_resolve_base_printer_chain(self):
        """Julia 200 resolves 3 levels: julia_200 -> base_fracktal_printer -> fdmprinter."""
        setup = resolve_extruder_setup("Julia 200", "normal")
        chain_files = _collect_chain_files(setup.machine_definition_path)

        self.assertEqual(len(chain_files), 3)
        self.assertIn("julia_200.def.json", chain_files[0])
        self.assertIn("base_fracktal_printer.def.json", chain_files[1])
        self.assertIn("fdmprinter.def.json", chain_files[2])

    def test_resolve_idex_printer_chain(self):
        """Twin Dragon 300 resolves 5 levels."""
        setup = resolve_extruder_setup("Twin Dragon 300", "normal")
        chain_files = _collect_chain_files(setup.machine_definition_path)

        self.assertEqual(len(chain_files), 5)
        self.assertIn("twin_dragon_300.def.json", chain_files[0])
        self.assertIn("base_fracktal_idex_printer.def.json", chain_files[1])
        self.assertIn("base_fracktal_dual_printer.def.json", chain_files[2])
        self.assertIn("base_fracktal_printer.def.json", chain_files[3])
        self.assertIn("fdmprinter.def.json", chain_files[4])

    def test_resolve_extruder_chain(self):
        """Extruder definition resolves: base_fracktal_extruder_0 -> fdmextruder."""
        setup = resolve_extruder_setup("Julia 200", "normal")
        ext_path = setup.extruders[0].definition_path
        chain_files = _collect_chain_files(ext_path)

        self.assertEqual(len(chain_files), 2)
        self.assertIn("base_fracktal_extruder_0.def.json", chain_files[0])
        self.assertIn("fdmextruder.def.json", chain_files[1])

    def test_generate_flattened_printer_file(self):
        """Generated flattened file has no inherits key, version 2, and contains critical settings."""
        setup = resolve_extruder_setup("Julia 200", "normal")
        tmp_path = generate_flattened_file(setup.machine_definition_path, label="test_julia_200")

        try:
            self.assertTrue(os.path.isfile(tmp_path))
            self.assertTrue(tmp_path.startswith(tempfile.gettempdir()))

            with open(tmp_path, "r", encoding="utf-8") as f:
                data = json.load(f)

            # Verification: No 'inherits' key
            self.assertNotIn("inherits", data)
            self.assertEqual(data.get("version"), 2)
            self.assertIn("settings", data)

            # Verify settings category hierarchy exists
            settings = data["settings"]
            self.assertIn("machine_settings", settings)
            self.assertIn("resolution", settings)

            # Check that roofing_layer_count is present in the output
            # (either in top_bottom category or command_line_settings)
            found_roofing = False
            for cat_name, cat_val in settings.items():
                if isinstance(cat_val, dict):
                    children = cat_val.get("children", {})
                    if "roofing_layer_count" in children or "roofing_layer_count" in cat_val:
                        found_roofing = True
                        break
            self.assertTrue(found_roofing, "roofing_layer_count should be present in flattened settings")
        finally:
            if os.path.isfile(tmp_path):
                os.unlink(tmp_path)

    def test_generate_flattened_extruder_file(self):
        """Extruder flattened file is valid JSON without inherits key."""
        setup = resolve_extruder_setup("Julia 200", "normal")
        ext_path = setup.extruders[0].definition_path
        tmp_path = generate_flattened_file(ext_path, label="test_extruder_0")

        try:
            self.assertTrue(os.path.isfile(tmp_path))
            with open(tmp_path, "r", encoding="utf-8") as f:
                data = json.load(f)

            self.assertNotIn("inherits", data)
            self.assertEqual(data.get("version"), 2)
            self.assertIn("settings", data)
        finally:
            if os.path.isfile(tmp_path):
                os.unlink(tmp_path)

    def test_child_override_precedence(self):
        """Child overrides should override base settings."""
        setup = resolve_extruder_setup("Julia 200", "normal")
        tmp_path = generate_flattened_file(setup.machine_definition_path, label="test_prec")

        try:
            with open(tmp_path, "r", encoding="utf-8") as f:
                data = json.load(f)

            # Julia 200 machine_width is 200, fdmprinter default is 100
            # Let's verify machine_width in machine_settings
            mach_children = data["settings"]["machine_settings"]["children"]
            self.assertIn("machine_width", mach_children)
            width_val = mach_children["machine_width"].get("default_value")
            self.assertEqual(width_val, 200)
        finally:
            if os.path.isfile(tmp_path):
                os.unlink(tmp_path)


if __name__ == "__main__":
    unittest.main()
