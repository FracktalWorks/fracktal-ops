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
from unittest.mock import patch

import def_json_resolver
from def_json_resolver import (
    _collect_chain_files,
    _collect_chain,
    _resolve_file,
    _resolve_flattened_definition,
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


class TestFlattenedDefinitionCaching(unittest.TestCase):
    """
    Regression coverage for the caching fix: the full inheritance-merge
    (_collect_chain + _deep_merge_settings + reconstruction) was previously
    redone from scratch on every generate_flattened_file() call, even
    though the source .def.json files are static -- material_quality.py
    already fixed the identical problem on a sibling module
    (resolve_fracktal_material_quality, lru_cache maxsize=256); this
    applies the equivalent fix here via _resolve_flattened_definition.
    """

    def setUp(self):
        _resolve_flattened_definition.cache_clear()

    def test_repeat_calls_for_same_definition_hit_the_cache(self):
        setup = resolve_extruder_setup("Julia 200", "normal")
        info = _resolve_flattened_definition.cache_info()
        self.assertEqual(info.hits, 0)

        tmp1 = generate_flattened_file(setup.machine_definition_path, label="cache_test_1")
        tmp2 = generate_flattened_file(setup.machine_definition_path, label="cache_test_2")
        try:
            info = _resolve_flattened_definition.cache_info()
            self.assertEqual(info.misses, 1, "first call should be a cache miss")
            self.assertEqual(info.hits, 1, "second call for the same definition should hit the cache")
            # Each call must still get its OWN, independently-owned temp file
            # (the caching must not extend to the file-write step -- see the
            # module docstring on _resolve_flattened_definition).
            self.assertNotEqual(tmp1, tmp2)
            self.assertTrue(os.path.isfile(tmp1))
            self.assertTrue(os.path.isfile(tmp2))
            with open(tmp1) as f1, open(tmp2) as f2:
                self.assertEqual(json.load(f1)["settings"], json.load(f2)["settings"])
        finally:
            for p in (tmp1, tmp2):
                if os.path.isfile(p):
                    os.unlink(p)

    def test_heavy_merge_step_is_not_recomputed_on_cache_hit(self):
        """Directly verifies the expensive step (_deep_merge_settings) only
        runs once for two calls against the same definition -- the whole
        point of this fix, not just an indirect timing observation."""
        setup = resolve_extruder_setup("Julia 200", "normal")

        with patch(
            "def_json_resolver._deep_merge_settings",
            wraps=def_json_resolver._deep_merge_settings,
        ) as spy_merge:
            tmp1 = generate_flattened_file(setup.machine_definition_path, label="spy_test_1")
            tmp2 = generate_flattened_file(setup.machine_definition_path, label="spy_test_2")
            try:
                self.assertEqual(
                    spy_merge.call_count, 1,
                    "_deep_merge_settings should only run once across two calls for the same definition",
                )
            finally:
                for p in (tmp1, tmp2):
                    if os.path.isfile(p):
                        os.unlink(p)

    def test_different_nozzle_size_is_a_cache_miss(self):
        """The cache key includes nozzle_size_mm -- a genuinely different
        input must not reuse another size's result."""
        setup = resolve_extruder_setup("Julia 200", "normal")
        tmp1 = generate_flattened_file(setup.machine_definition_path, label="nozzle_04", nozzle_size_mm=0.4)
        tmp2 = generate_flattened_file(setup.machine_definition_path, label="nozzle_06", nozzle_size_mm=0.6)
        try:
            info = _resolve_flattened_definition.cache_info()
            self.assertEqual(info.misses, 2)
            self.assertEqual(info.hits, 0)
        finally:
            for p in (tmp1, tmp2):
                if os.path.isfile(p):
                    os.unlink(p)


if __name__ == "__main__":
    unittest.main()
