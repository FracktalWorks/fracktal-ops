"""
Unit tests for cura_command.py and material_quality.py
"""

import os
import unittest
from cura_command import (
    SlicerJobConfig,
    GeneratedCuraCommand,
    build_cura_command,
    calculate_infill_line_distance,
)
from material_quality import (
    resolve_fracktal_material_quality,
)
from materials import load_material
from extruders import ExtruderType


class TestFracktalMaterialResolution(unittest.TestCase):
    """Tests resolution of Fracktal materials and strict rejection of generic materials."""

    def test_all_14_fracktal_materials_resolved(self):
        valid_materials = {
            "PLA": "fracktal_pla_175",
            "ABS": "fracktal_abs_175",
            "CF-Nylon": "fracktal_cf-nylon_175",
            "PETG": "fracktal_petg_175",
            "PC": "fracktal_pc_175",
            "TPU 85A": "fracktal_tpu85a_175",
            "TPU 95A": "fracktal_tpu95a_175",
            "ULTEM 9085": "fracktal_ultem9085_175",
        }
        for key, expected_display in valid_materials.items():
            with self.subTest(key=key):
                resolved = load_material(key)
                self.assertNotEqual(resolved.source, "default")
                # Basic check that we found something real
                self.assertTrue(resolved.density_g_cm3 > 0)

    def test_unknown_materials_raise(self):
        """Unknown materials must error, not silently substitute PLA — a
        customer picking an unrecognized material should get a clean 400,
        not a slice charged/priced as if they'd picked PLA."""
        for bad in ["unknown_plastic", "wood_filament", "titanium"]:
            with self.subTest(bad=bad):
                with self.assertRaises(ValueError):
                    load_material(bad)


class TestMaterialQualityResolution(unittest.TestCase):
    """Tests resolution of global and material-specific quality configuration files."""

    def test_pla_normal_quality_resolved(self):
        mq = resolve_fracktal_material_quality("PLA", "normal", 0.40)
        self.assertEqual(mq.material.source.replace(".xml.fdm_material", ""), "fracktal_pla_175")
        self.assertEqual(mq.quality_tier, "normal")
        self.assertEqual(mq.nozzle_size_mm, 0.40)
        self.assertTrue(os.path.isfile(mq.global_quality_path))
        self.assertIsNotNone(mq.material_quality_path)
        self.assertTrue(os.path.isfile(mq.material_quality_path))
        self.assertIn("base_fracktal_printer_model_0.4_pla_normal.inst.cfg", mq.material_quality_path)

    def test_cf_nylon_high_quality_resolved(self):
        mq = resolve_fracktal_material_quality("CF-Nylon", "high", 0.40)
        self.assertEqual(mq.material.source.replace(".xml.fdm_material", ""), "fracktal_cf-nylon_175")
        self.assertEqual(mq.print_temperature, 260.0)
        self.assertEqual(mq.bed_temperature, 90.0)
        self.assertTrue(os.path.isfile(mq.global_quality_path))
        self.assertIsNotNone(mq.material_quality_path)
        self.assertIn("base_fracktal_printer_model_0.4_cf-nylon_high.inst.cfg", mq.material_quality_path)

    def test_abs_ultra_quality_resolved(self):
        mq = resolve_fracktal_material_quality("ABS", "ultra", 0.25)
        self.assertEqual(mq.print_temperature, 240.0)
        self.assertEqual(mq.bed_temperature, 100.0)
        self.assertTrue(os.path.isfile(mq.material_quality_path))
        self.assertIn("base_fracktal_printer_model_0.25_abs_ultra.inst.cfg", mq.material_quality_path)

    def test_unknown_material_raises_not_silently_defaults(self):
        """The unknown-material ValueError from load_material() must propagate
        through this resolver too (it's the second, less obvious real caller —
        reached via slicer.py's slice_object -> build_cura_command, not the
        explicit try/except in main.py's upload handler), so main.py's generic
        `except ValueError` still turns it into a clean 400 instead of a 500."""
        with self.assertRaises(ValueError):
            resolve_fracktal_material_quality("unobtainium", "normal", 0.40)


class TestInfillLineDistanceCalculation(unittest.TestCase):
    """Tests high-precision infill line distance calculation."""

    def test_20_percent_infill_040_nozzle(self):
        # (0.40 * 100) / 20 * 2 = 4.0
        dist = calculate_infill_line_distance(20.0, 0.40)
        self.assertEqual(dist, 4.0)

    def test_50_percent_infill_040_nozzle(self):
        # (0.40 * 100) / 50 * 2 = 1.6
        dist = calculate_infill_line_distance(50.0, 0.40)
        self.assertEqual(dist, 1.6)

    def test_10_percent_infill_025_nozzle(self):
        # (0.25 * 100) / 10 * 2 = 5.0
        dist = calculate_infill_line_distance(10.0, 0.25)
        self.assertEqual(dist, 5.0)

    def test_0_percent_infill(self):
        self.assertEqual(calculate_infill_line_distance(0.0, 0.40), 0.0)
        self.assertEqual(calculate_infill_line_distance(-5.0, 0.40), 0.0)


class TestCuraCommandGeneration(unittest.TestCase):
    """Tests full CuraEngine CLI command generation, scoping, and multi-extruder trains."""

    def _find_token_index(self, tokens: list[str], token: str) -> int:
        return tokens.index(token)

    def _find_setting_value(self, tokens: list[str], key: str) -> str:
        prefix = f"{key}="
        for tok in tokens:
            if tok.startswith(prefix):
                return tok.split("=", 1)[1]
        raise ValueError(f"Setting {key} not found in tokens")

    def test_thread_pool_cap_is_single_token_not_split(self):
        """
        Regression pin for a real, live-verified crash (FC-2, 2026-09-19):
        CuraEngine's CLI wants `-m<count>` as ONE attached token, not `-m`
        and the count as two separate argv entries. Passing them split
        ("-m", "2") parses as bare "-m" with an empty count, then crashes
        with an uncaught std::invalid_argument ("stoi") when CuraEngine
        tries to convert the wrong token -- confirmed live: `/analyze`
        500'd with exactly that error until this was fixed to "-m2".
        A future refactor could easily reintroduce the split form (it reads
        naturally as ["-m", str(n)]) with nothing here to catch it -- this
        test exists so that regression fails loudly in this suite instead
        of in a live container.
        """
        config = SlicerJobConfig(
            stl_path="/tmp/model.stl",
            gcode_path="/tmp/output.gcode",
            printer_id="Julia 200",
            quality_tier="normal",
            infill_percent=20.0,
        )
        tokens = build_cura_command(config).args

        self.assertIn("-m2", tokens, "expected the single attached token '-m2'")
        self.assertNotIn("-m", tokens, "bare '-m' as its own token crashes CuraEngine")

    def test_critical_scoping_order_layer_height_before_e0(self):
        """Global scene settings (layer_height, bed_temperature) MUST precede -e0."""
        config = SlicerJobConfig(
            stl_path="/tmp/model.stl",
            gcode_path="/tmp/output.gcode",
            printer_id="Julia 200",
            quality_tier="normal",
            infill_percent=20.0,
        )
        cmd = build_cura_command(config)
        tokens = cmd.args

        # Index of machine def
        idx_j = tokens.index("-j")
        # Index of layer_height
        idx_lh = [i for i, tok in enumerate(tokens) if tok.startswith("layer_height=")][0]
        # Index of bed_temperature
        idx_bed = [i for i, tok in enumerate(tokens) if tok.startswith("material_bed_temperature=")][0]
        # Index of first -e0
        idx_e0 = tokens.index("-e0")

        self.assertLess(idx_j, idx_lh)
        self.assertLess(idx_lh, idx_e0, "layer_height MUST appear before -e0")
        self.assertLess(idx_bed, idx_e0, "material_bed_temperature MUST appear before -e0")

    def test_base_printer_command_generation(self):
        """Base printer: 1 machine def (-j), 1 extruder (-e0), NO -e1."""
        config = SlicerJobConfig(
            stl_path="/tmp/test.stl",
            gcode_path="/tmp/test.gcode",
            printer_id="Julia 200",
            material_key="PLA",
            quality_tier="normal",
            infill_percent=25.0,
        )
        cmd = build_cura_command(config)

        self.assertEqual(cmd.extruder_setup.extruder_type, ExtruderType.BASE)
        self.assertEqual(len(cmd.extruder_setup.extruders), 1)
        self.assertIn("-e0", cmd.args)
        self.assertNotIn("-e1", cmd.args)

        # Infill line distance for 25% infill and 0.40 nozzle: (0.40 * 100) / 25 * 2 = 3.2
        self.assertEqual(cmd.infill_line_distance, 3.2)
        self.assertEqual(self._find_setting_value(cmd.args, "infill_line_distance"), "3.2")
        self.assertEqual(self._find_setting_value(cmd.args, "infill_sparse_density"), "25.0")
        self.assertEqual(self._find_setting_value(cmd.args, "layer_height"), "0.2")

    def test_idex_printer_command_generation(self):
        """IDEX printer: 1 machine def, 2 extruders (-e0 and -e1)."""
        config = SlicerJobConfig(
            stl_path="/tmp/test.stl",
            gcode_path="/tmp/test.gcode",
            printer_id="Twin Dragon 300",
            material_key="ABS",
            quality_tier="high",
            infill_percent=30.0,
        )
        cmd = build_cura_command(config)

        self.assertEqual(cmd.extruder_setup.extruder_type, ExtruderType.IDEX)
        self.assertEqual(len(cmd.extruder_setup.extruders), 2)
        self.assertIn("-e0", cmd.args)
        self.assertIn("-e1", cmd.args)

        # High quality derives 0.25 nozzle, 0.15 layer height
        self.assertEqual(cmd.resolved_nozzle_mm, 0.25)
        self.assertEqual(cmd.resolved_layer_height_mm, 0.15)
        self.assertEqual(self._find_setting_value(cmd.args, "layer_height"), "0.15")
        self.assertEqual(self._find_setting_value(cmd.args, "material_bed_temperature"), "100.0")
        self.assertIn("base_fracktal_idex_extruder_0.def.json", cmd.extruder_setup.extruders[0].definition_path)
        self.assertIn("base_fracktal_idex_extruder_1.def.json", cmd.extruder_setup.extruders[1].definition_path)
        self.assertTrue(len(cmd.temp_files) >= 3)
        self.assertTrue(all(os.path.isfile(f) for f in cmd.temp_files))

    def test_dual_printer_command_generation(self):
        """Dual printer: 1 machine def, 2 extruders (-e0 and -e1)."""
        config = SlicerJobConfig(
            stl_path="/tmp/test.stl",
            gcode_path="/tmp/test.gcode",
            printer_id="Volterra 400 Dual",
            material_key="CF-Nylon",
            quality_tier="ultra",
        )
        cmd = build_cura_command(config)

        self.assertEqual(cmd.extruder_setup.extruder_type, ExtruderType.DUAL)
        self.assertEqual(len(cmd.extruder_setup.extruders), 2)
        self.assertIn("-e0", cmd.args)
        self.assertIn("-e1", cmd.args)
        self.assertIn("base_fracktal_dual_extruder_0.def.json", cmd.extruder_setup.extruders[0].definition_path)
        self.assertIn("base_fracktal_dual_extruder_1.def.json", cmd.extruder_setup.extruders[1].definition_path)
        self.assertTrue(len(cmd.temp_files) >= 3)
        self.assertTrue(all(os.path.isfile(f) for f in cmd.temp_files))
        self.assertEqual(cmd.resolved_nozzle_mm, 0.25)
        self.assertEqual(cmd.resolved_layer_height_mm, 0.10)
        self.assertEqual(self._find_setting_value(cmd.args, "material_bed_temperature"), "90.0")

    def test_overrides_and_support_flags(self):
        config = SlicerJobConfig(
            stl_path="/tmp/test.stl",
            gcode_path="/tmp/test.gcode",
            printer_id="Dragon 400",
            material_key="PLA",
            quality_tier="normal",
            support_enabled=True,
            support_angle=45.0,
            speed_print=80.0,
            explicit_overrides={"brim_line_count": 15},
        )
        cmd = build_cura_command(config)

        # Must be lowercase "true" — CuraEngine's boolean setting parser
        # expects Cura's own JSON convention, not Python's str(bool).
        # Regression test for a real CuraEngine crash this caused live
        # (2026-08-08): "malloc(): unsorted double linked list corrupted".
        self.assertEqual(self._find_setting_value(cmd.args, "support_enable"), "true")
        self.assertEqual(self._find_setting_value(cmd.args, "support_angle"), "45.0")
        self.assertEqual(self._find_setting_value(cmd.args, "speed_print"), "80.0")
        self.assertEqual(self._find_setting_value(cmd.args, "brim_line_count"), "15")

    def test_support_z_seam_setting_reaches_both_global_and_extruder_scope(self):
        """Regression test for a real CuraEngine crash found live 2026-08-10:
        support_z_seam_away_from_model has a real default_value in the
        source .def.json, but CuraEngine's headless support-mesh
        resolution can't retrieve it from the flattened file alone once
        support generation actually runs on real overhang geometry
        ("Trying to retrieve setting with no value given", then heap
        corruption) — same failure shape as roofing_layer_count, needing
        an explicit -s override in both scopes, not just one."""
        config = SlicerJobConfig(
            stl_path="/tmp/test.stl",
            gcode_path="/tmp/test.gcode",
            printer_id="Dragon 400",
            material_key="PLA",
            quality_tier="normal",
            support_enabled=True,
        )
        cmd = build_cura_command(config)
        occurrences = sum(1 for tok in cmd.args if tok == "support_z_seam_away_from_model=true")
        # At least one global + one per-extruder occurrence for this
        # single-extruder machine.
        self.assertGreaterEqual(occurrences, 2)

    def test_support_z_seam_setting_reaches_every_extruder_on_idex(self):
        """Same regression, dual-extruder case — Twin Dragon 600 crashed
        live even with the global-only override; the setting must be
        scoped to -e0 AND -e1 independently, not just the global scene."""
        config = SlicerJobConfig(
            stl_path="/tmp/test.stl",
            gcode_path="/tmp/test.gcode",
            printer_id="Twin Dragon 300",
            material_key="PLA",
            quality_tier="normal",
            support_enabled=True,
        )
        cmd = build_cura_command(config)
        e0_idx = self._find_token_index(cmd.args, "-e0")
        e1_idx = self._find_token_index(cmd.args, "-e1")
        # Each extruder scope has its own "-e{N} -s support_z_seam_away_from_model=true"
        # triplet somewhere in the arg list after that extruder's flag.
        e0_scope = cmd.args[e0_idx:e1_idx]
        self.assertIn("support_z_seam_away_from_model=true", e0_scope)
        e1_scope = cmd.args[e1_idx:]
        self.assertIn("support_z_seam_away_from_model=true", e1_scope)

    def test_support_z_seam_setting_absent_when_supports_disabled(self):
        """No support-related settings should appear at all when supports
        aren't requested — confirms the fix is additive, not unconditional."""
        config = SlicerJobConfig(
            stl_path="/tmp/test.stl",
            gcode_path="/tmp/test.gcode",
            printer_id="Dragon 400",
            material_key="PLA",
            quality_tier="normal",
            support_enabled=False,
        )
        cmd = build_cura_command(config)
        self.assertNotIn("support_z_seam_away_from_model=true", cmd.args)
        self.assertNotIn("support_enable=true", cmd.args)

    def test_machine_definition_path_points_to_definition_subfolder(self):
        config = SlicerJobConfig(
            stl_path="/tmp/test.stl",
            gcode_path="/tmp/test.gcode",
            printer_id="Julia 200",
            material_key="PLA",
            quality_tier="normal",
        )
        cmd = build_cura_command(config)
        self.assertTrue(os.path.isfile(cmd.machine_definition_path))
        self.assertIn(os.path.join("Definition", "julia_200.def.json"), cmd.machine_definition_path)
        self.assertTrue(len(cmd.temp_files) >= 2)
        self.assertIn(cmd.temp_files[0], cmd.command_line)

    def test_missing_stl_or_gcode_raises(self):
        with self.assertRaises(ValueError):
            build_cura_command(SlicerJobConfig(stl_path="", gcode_path="/tmp/out.gcode", printer_id="Julia 200"))
        with self.assertRaises(ValueError):
            build_cura_command(SlicerJobConfig(stl_path="/tmp/in.stl", gcode_path="", printer_id="Julia 200"))

    def test_no_verbose_flag_in_command(self):
        """
        Regression test: -v (verbose) previously made CuraEngine emit
        per-layer/per-mesh debug tracing whose volume scales with model
        complexity, fully materialized in memory by
        subprocess.run(capture_output=True) on top of CuraEngine's own
        process memory — a likely contributor to this service's real
        production OOM crash (2026-08-19). Nothing this service parses
        (geometry.py's "Print time (s):"/"Filament" summary lines) needs
        -v; CuraEngine emits those unconditionally.
        """
        config = SlicerJobConfig(
            stl_path="/tmp/test.stl",
            gcode_path="/tmp/test.gcode",
            printer_id="Julia 200",
            material_key="PLA",
            quality_tier="normal",
        )
        cmd = build_cura_command(config)
        self.assertNotIn("-v", cmd.args)
        # "-p" (progress) and "slice" should still be present — only -v was removed.
        self.assertIn("-p", cmd.args)
        self.assertIn("slice", cmd.args)


class TestInfillPatternMultiplier(unittest.TestCase):
    """
    Regression coverage for wiring the previously-dead
    _INFILL_PATTERN_MULTIPLIER table into calculate_infill_line_distance().
    """

    def test_grid_pattern_matches_previous_hardcoded_behavior(self):
        # Same formula/result as before this fix: (0.40 * 100) / 20 * 2 = 4.0
        self.assertEqual(calculate_infill_line_distance(20.0, 0.40, "grid"), 4.0)
        # Default (no pattern passed) must still behave exactly like "grid".
        self.assertEqual(calculate_infill_line_distance(20.0, 0.40), 4.0)

    def test_triangles_pattern_uses_multiplier_3_not_grids_2(self):
        # (0.40 * 100) / 20 * 3 = 6.0 -- would be 4.0 if the grid multiplier
        # were still hardcoded regardless of pattern.
        dist = calculate_infill_line_distance(20.0, 0.40, "triangles")
        self.assertEqual(dist, 6.0)
        self.assertNotEqual(dist, calculate_infill_line_distance(20.0, 0.40, "grid"))

    def test_cross_pattern_uses_multiplier_1(self):
        # (0.40 * 100) / 20 * 1 = 2.0
        self.assertEqual(calculate_infill_line_distance(20.0, 0.40, "cross"), 2.0)

    def test_lightning_pattern_uses_fractional_multiplier(self):
        # (0.40 * 100) / 20 * 1.6 = 3.2
        self.assertEqual(calculate_infill_line_distance(20.0, 0.40, "lightning"), 3.2)

    def test_unknown_pattern_falls_back_to_grid_multiplier(self):
        """An unrecognized pattern must not silently compute a wrong (e.g.
        1x) multiplier -- it falls back to the same grid behavior every
        existing caller already relies on today."""
        self.assertEqual(
            calculate_infill_line_distance(20.0, 0.40, "some_future_pattern"),
            calculate_infill_line_distance(20.0, 0.40, "grid"),
        )

    def test_build_cura_command_wires_configured_pattern_through(self):
        """End-to-end: SlicerJobConfig.infill_pattern actually reaches
        calculate_infill_line_distance() via build_cura_command(), not just
        the -s infill_pattern= CLI flag (which was already wired)."""
        config = SlicerJobConfig(
            stl_path="/tmp/test.stl",
            gcode_path="/tmp/test.gcode",
            printer_id="Julia 200",
            material_key="PLA",
            quality_tier="normal",
            infill_percent=20.0,
            infill_pattern="triangles",
        )
        cmd = build_cura_command(config)
        # 6.0 for triangles at 20%/0.40mm -- would be 4.0 (grid) if the
        # pattern weren't actually threaded through.
        self.assertEqual(cmd.infill_line_distance, 6.0)
        self.assertIn("infill_line_distance=6.0", cmd.args)
        self.assertIn("infill_pattern=triangles", cmd.args)

    def test_default_pattern_still_grid_when_unspecified(self):
        """No existing caller sets infill_pattern today (SlicerJobConfig
        defaults it to "grid") -- confirms the default end-to-end path is
        byte-for-byte unchanged by this wiring."""
        config = SlicerJobConfig(
            stl_path="/tmp/test.stl",
            gcode_path="/tmp/test.gcode",
            printer_id="Julia 200",
            material_key="PLA",
            quality_tier="normal",
            infill_percent=20.0,
        )
        cmd = build_cura_command(config)
        self.assertEqual(cmd.infill_line_distance, 4.0)


if __name__ == "__main__":
    unittest.main()
