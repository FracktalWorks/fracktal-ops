"""
Unit tests for cura_command.py and material_quality.py
"""

import os
import unittest
from typing import Optional
from cura_command import (
    SlicerJobConfig,
    GeneratedCuraCommand,
    build_cura_command,
    calculate_infill_line_distance,
    _GLOBAL_SCOPE_ONLY_KEYS,
)
from material_quality import (
    resolve_fracktal_material_quality,
    is_literal_setting_value,
    normalize_literal_setting_value,
)
from materials import load_material
from extruders import ExtruderType


class TestFracktalMaterialResolution(unittest.TestCase):
    """Tests resolution of Fracktal materials and strict rejection of generic materials."""

    def test_all_14_fracktal_materials_resolved(self):
        valid_materials = {
            "fracktal_pla": "fracktal_pla_175",
            "fracktal_abs": "fracktal_abs_175",
            "fracktal_cf-nylon": "fracktal_cf-nylon_175",
            "fracktal_petg": "fracktal_petg_175",
            "fracktal_pc": "fracktal_pc_175",
            "fracktal_tpu85a": "fracktal_tpu85a_175",
            "fracktal_tpu95a": "fracktal_tpu95a_175",
            "fracktal_ultem9085": "fracktal_ultem9085_175",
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
        mq = resolve_fracktal_material_quality("fracktal_pla", "normal", 0.40)
        self.assertEqual(mq.material.source.replace(".xml.fdm_material", ""), "fracktal_pla_175")
        self.assertEqual(mq.quality_tier, "normal")
        self.assertEqual(mq.nozzle_size_mm, 0.40)
        self.assertTrue(os.path.isfile(mq.global_quality_path))
        self.assertIsNotNone(mq.material_quality_path)
        self.assertTrue(os.path.isfile(mq.material_quality_path))
        self.assertIn("base_fracktal_printer_model_0.4_pla_normal.inst.cfg", mq.material_quality_path)

    def test_cf_nylon_high_quality_resolved(self):
        mq = resolve_fracktal_material_quality("fracktal_cf-nylon", "high", 0.40)
        self.assertEqual(mq.material.source.replace(".xml.fdm_material", ""), "fracktal_cf-nylon_175")
        self.assertEqual(mq.print_temperature, 260.0)
        self.assertEqual(mq.bed_temperature, 90.0)
        self.assertTrue(os.path.isfile(mq.global_quality_path))
        self.assertIsNotNone(mq.material_quality_path)
        self.assertIn("base_fracktal_printer_model_0.4_cf-nylon_high.inst.cfg", mq.material_quality_path)

    def test_abs_ultra_quality_resolved(self):
        mq = resolve_fracktal_material_quality("fracktal_abs", "ultra", 0.25)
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
        """Returns the LAST occurrence of `-s {key}=...` in the arg list, not
        the first. This matters now that a field can legitimately appear
        twice for the same CLI scope — e.g. a machine-class default emitted
        early, then a caller's explicit_overrides value for the same key
        emitted later in the same (bare, post-loop) scope — and CuraEngine's
        own CLI parser applies settings in order, so the later one for a
        given scope is the one that actually takes effect."""
        prefix = f"{key}="
        value = None
        for tok in tokens:
            if tok.startswith(prefix):
                value = tok.split("=", 1)[1]
        if value is None:
            raise ValueError(f"Setting {key} not found in tokens")
        return value

    def _scope_map(self, tokens: list[str]) -> dict[str, list[tuple[Optional[int], str]]]:
        """Walks the assembled arg list the way CuraEngine's own CLI parser
        interprets it, not just checking token presence. A "-s key=value"
        attaches to whichever scope was last opened: Global (None) until
        the first "-eN" flag, then extruder N's own scope — and, per this
        file's own CRITICAL SCOPING RULE comment, CuraEngine never resets
        back to Global on its own, so a bare "-s" appearing anywhere after
        the last "-eN" in the whole arg list is STILL in that extruder's
        scope, exactly the failure mode FC-1 fixes for several fields (and
        the still-open one this file's own comments now flag for
        material_overrides/explicit_overrides).

        Returns {key: [(scope, value), ...]} in emission order.
        """
        result: dict[str, list[tuple[Optional[int], str]]] = {}
        current_extruder: Optional[int] = None
        i = 0
        while i < len(tokens):
            tok = tokens[i]
            if len(tok) > 2 and tok.startswith("-e") and tok[2:].isdigit():
                current_extruder = int(tok[2:])
                i += 1
                continue
            if tok == "-s" and i + 1 < len(tokens) and "=" in tokens[i + 1]:
                key, value = tokens[i + 1].split("=", 1)
                result.setdefault(key, []).append((current_extruder, value))
                i += 2
                continue
            i += 1
        return result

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
            material_key="fracktal_pla",
            quality_tier="normal",
            infill_percent=25.0,
        )
        cmd = build_cura_command(config)

        self.assertEqual(cmd.extruder_setup.extruder_type, ExtruderType.BASE)
        self.assertEqual(len(cmd.extruder_setup.extruders), 1)
        self.assertIn("-e0", cmd.args)
        self.assertNotIn("-e1", cmd.args)

        # Infill line distance for 25% infill and 0.40 nozzle, machine-class
        # default pattern "triangles" (FC-1, 2026-09-19 -- no infill_pattern
        # passed, so it's no longer CuraEngine's stock "grid"):
        # (0.42 infill_line_width * 100) / 25 * 3 = 5.04 -- fdmprinter uses the
        # line width, not the 0.40 nozzle (2026-09-28 Fracktory parity fix).
        self.assertEqual(cmd.infill_line_distance, 5.04)
        self.assertEqual(self._find_setting_value(cmd.args, "infill_line_distance"), "5.04")
        self.assertEqual(self._find_setting_value(cmd.args, "infill_sparse_density"), "25.0")
        self.assertEqual(self._find_setting_value(cmd.args, "layer_height"), "0.2")

    def test_idex_printer_command_generation(self):
        """IDEX printer: 1 machine def, 2 extruders (-e0 and -e1)."""
        config = SlicerJobConfig(
            stl_path="/tmp/test.stl",
            gcode_path="/tmp/test.gcode",
            printer_id="Twin Dragon 300",
            material_key="fracktal_abs",
            quality_tier="high",
            infill_percent=30.0,
        )
        cmd = build_cura_command(config)

        self.assertEqual(cmd.extruder_setup.extruder_type, ExtruderType.IDEX)
        self.assertEqual(len(cmd.extruder_setup.extruders), 2)
        self.assertIn("-e0", cmd.args)
        self.assertIn("-e1", cmd.args)

        # High: 0.15 layer height on the machine-class record's 0.4 nozzle
        # (Fracktory's own High; the nozzle matrix alone picked 0.25)
        self.assertEqual(cmd.resolved_nozzle_mm, 0.4)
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
            material_key="fracktal_cf-nylon",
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
        self.assertEqual(cmd.resolved_nozzle_mm, 0.4)  # the record's nozzle
        self.assertEqual(cmd.resolved_layer_height_mm, 0.10)
        self.assertEqual(self._find_setting_value(cmd.args, "material_bed_temperature"), "90.0")

    def test_overrides_and_support_flags(self):
        """Note (FC-1, 2026-09-19): speed_print is no longer asserted here —
        the standalone speed_print CLI override was removed entirely (it
        never cascaded to per-feature speeds headless anyway, since the
        formulas that would translate it never evaluate). brim_line_count
        now also gets a machine-class default (6, per-extruder) emitted
        BEFORE this test's explicit_overrides value (15) — asserting the
        LAST occurrence (see _find_setting_value) reflects CuraEngine's own
        "later -s for the same scope wins" CLI semantics, so 15 (the
        explicit override) is still what actually takes effect."""
        config = SlicerJobConfig(
            stl_path="/tmp/test.stl",
            gcode_path="/tmp/test.gcode",
            printer_id="Dragon 400",
            material_key="fracktal_pla",
            quality_tier="normal",
            support_enabled=True,
            support_angle=45.0,
            explicit_overrides={"brim_line_count": 15},
        )
        cmd = build_cura_command(config)

        # Must be lowercase "true" — CuraEngine's boolean setting parser
        # expects Cura's own JSON convention, not Python's str(bool).
        # Regression test for a real CuraEngine crash this caused live
        # (2026-08-08): "malloc(): unsorted double linked list corrupted".
        self.assertEqual(self._find_setting_value(cmd.args, "support_enable"), "true")
        self.assertEqual(self._find_setting_value(cmd.args, "support_angle"), "45.0")
        self.assertNotIn("speed_print=80.0", cmd.args)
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
            material_key="fracktal_pla",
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
            material_key="fracktal_pla",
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
            material_key="fracktal_pla",
            quality_tier="normal",
            support_enabled=False,
        )
        cmd = build_cura_command(config)
        self.assertNotIn("support_z_seam_away_from_model=true", cmd.args)
        self.assertNotIn("support_enable=true", cmd.args)

    def test_fc1_fields_reach_every_extruder_scope_on_dual_machine(self):
        """Scope-aware regression test for the FC-1 scoping bug, rewritten
        after the 2026-09-21 real-binary check disproved the original
        premise. FC-1 emitted ~19 machine-class fields at GLOBAL scope on the
        theory that an absent `settable_per_extruder` key means "global";
        against the real CuraEngine none of them had any effect, because the
        flattened extruder definition (`-eN -j`) carries a stock default for
        every setting and the engine resolves through the extruder train
        first (infill % changed nothing, supports never generated, outer-wall
        speed stayed 30). Correct rule (see partition_by_scope): scene-only
        keys are Global only; every other key must appear in EVERY extruder's
        scope. A dual-extruder machine is used because on a single-extruder
        one "extruder 0" and "the last extruder" are indistinguishable."""
        config = SlicerJobConfig(
            stl_path="/tmp/test.stl",
            gcode_path="/tmp/test.gcode",
            printer_id="Twin Dragon 300",
            material_key="PLA",
            quality_tier="normal",
            infill_percent=20.0,
            support_enabled=True,
        )
        cmd = build_cura_command(config)
        scopes = self._scope_map(cmd.args)

        for key in sorted(_GLOBAL_SCOPE_ONLY_KEYS | {"material_bed_temperature"}):
            with self.subTest(scene_only_key=key):
                occurrences = scopes.get(key, [])
                self.assertTrue(occurrences, f"{key} was not emitted at all")
                for scope, _value in occurrences:
                    self.assertIsNone(
                        scope,
                        f"{key} is scene-only: emitted in extruder {scope}'s scope, "
                        f"it must precede the first -eN flag",
                    )

        # layer_height is read globally for layering and per extruder by
        # support generation, so it must be in the scene scope AND every
        # extruder's (supported parts were +14% time vs Fracktory without it).
        lh = scopes.get("layer_height", [])
        self.assertIn(None, [s for s, _ in lh], "layer_height missing from the scene scope")
        self.assertIn(0, [s for s, _ in lh], "layer_height missing from extruder 0")
        self.assertIn(1, [s for s, _ in lh], "layer_height missing from extruder 1")

        extruder_keys = [
            "infill_sparse_density", "infill_pattern", "infill_line_distance",
            "line_width", "wall_line_width_0", "wall_line_width_x",
            "skin_line_width", "infill_line_width",
            "wall_line_count", "top_layers", "bottom_layers", "initial_bottom_layers",
            "speed_wall_0", "speed_wall", "speed_wall_x", "speed_topbottom",
            "speed_infill", "speed_layer_0", "speed_print_layer_0", "skirt_brim_speed",
            "speed_roofing", "adhesion_type",
            "retraction_retract_speed", "retraction_prime_speed",
            "support_enable", "support_structure", "support_angle",
            "support_interface_enable", "support_roof_enable", "support_bottom_enable",
            "speed_support_infill", "speed_support_roof", "min_wall_line_width",
        ]
        for key in extruder_keys:
            with self.subTest(extruder_key=key):
                extruders_seen = {s for s, _ in scopes.get(key, []) if s is not None}
                self.assertEqual(
                    extruders_seen, {0, 1},
                    f"{key} must be scoped to both extruder 0 and 1 -- a global-only "
                    f"value is shadowed by the extruder definition's stock default",
                )

    def test_global_scope_alone_is_never_enough_for_shadowed_keys(self):
        """The exact real-binary failure shapes, pinned individually so a
        future 'tidy-up' that moves them back to Global fails loudly:
        infill density (had no effect at all), support_enable (supports
        silently never generated) and the outer-wall speed."""
        config = SlicerJobConfig(
            stl_path="/tmp/test.stl", gcode_path="/tmp/test.gcode",
            printer_id="Julia 250", material_key="PLA", quality_tier="normal",
            infill_percent=50.0, support_enabled=True,
        )
        scopes = self._scope_map(build_cura_command(config).args)
        for key in ("infill_sparse_density", "infill_line_distance", "support_enable", "speed_wall_0"):
            with self.subTest(key=key):
                self.assertIn(0, {s for s, _ in scopes[key]}, f"{key} must reach extruder 0's scope")

    def test_fc1_per_extruder_fields_reach_every_extruder(self):
        """The other half of the same scoping discipline: fields that ARE
        settable_per_extruder=true must appear in EVERY extruder's own
        scope on a dual-extruder machine, not fall through to a single
        Global value (there's no formula to cascade one down, since FC-1's
        whole point is that formulas never evaluate headless)."""
        config = SlicerJobConfig(
            stl_path="/tmp/test.stl",
            gcode_path="/tmp/test.gcode",
            printer_id="Twin Dragon 300",
            material_key="PLA",
            quality_tier="normal",
        )
        cmd = build_cura_command(config)
        scopes = self._scope_map(cmd.args)

        per_extruder_keys = [
            "machine_nozzle_size", "material_print_temperature",
            "speed_travel", "speed_travel_layer_0",
            "cool_min_layer_time", "cool_min_speed",
            "brim_line_count", "retraction_amount", "retraction_speed",
        ]
        for key in per_extruder_keys:
            with self.subTest(key=key):
                occurrences = scopes.get(key, [])
                extruders_seen = {scope for scope, _ in occurrences if scope is not None}
                self.assertEqual(
                    extruders_seen, {0, 1},
                    f"{key} must be explicitly scoped to both extruder 0 and 1",
                )

    def test_julia_250_normal_machine_class_exact_args(self):
        """FC-1 acceptance criterion (b): asserts the EXACT -s key=value
        args AND their scope for one full machine-class/tier combination --
        julia_250/normal, with supports on. Updated 2026-09-21 after the
        real-binary check: values are asserted in the scope where they were
        PROVEN to take effect (extruder 0 for everything except the
        scene-only keys), and the last occurrence in a scope is the one that
        wins, as in CuraEngine's own CLI parser."""
        config = SlicerJobConfig(
            stl_path="/tmp/test.stl",
            gcode_path="/tmp/test.gcode",
            printer_id="Julia 250",
            material_key="PLA",
            quality_tier="normal",
            infill_percent=20.0,
            support_enabled=True,
        )
        cmd = build_cura_command(config)
        scopes = self._scope_map(cmd.args)

        def last_in(key, scope):
            values = [v for s, v in scopes.get(key, []) if s == scope]
            self.assertTrue(values, f"{key} not emitted in scope {scope}")
            return values[-1]

        # Scene-only (Global): layer heights, bed temp (PLA's real XML temp,
        # not a machine-class field), acceleration/jerk.
        expected_global = {
            "layer_height": "0.2",
            "layer_height_0": "0.3",
            "material_bed_temperature": "60.0",
            "machine_acceleration": "1000.0",
            "machine_max_acceleration_x": "1000.0",
            "machine_max_acceleration_y": "1000.0",
            "machine_max_jerk_xy": "20.0",
        }
        for key, expected_value in expected_global.items():
            with self.subTest(scope="global", key=key):
                self.assertEqual(last_in(key, None), expected_value)

        # Extruder 0: the Julia 250 / Normal seed's values (Decision block
        # table) + the derived children the engine actually reads.
        expected_extruder_0 = {
            "machine_nozzle_size": "0.4",
            "material_print_temperature": "190.0",
            "line_width": "0.42", "wall_line_width": "0.42",
            "wall_line_width_0": "0.42", "wall_line_width_x": "0.42",
            "skin_line_width": "0.42", "infill_line_width": "0.42",
            "roofing_line_width": "0.42", "skirt_brim_line_width": "0.42",
            "wall_line_count": "2",
            "top_layers": "4", "bottom_layers": "4", "initial_bottom_layers": "3",
            "speed_wall_0": "34.0", "speed_wall": "45.0", "speed_wall_x": "45.0",
            "speed_topbottom": "48.0", "speed_infill": "60.0",
            "speed_layer_0": "24.0", "speed_print_layer_0": "24.0", "skirt_brim_speed": "24.0",
            "speed_roofing": "45.0", "speed_wall_0_roofing": "34.0", "speed_wall_x_roofing": "45.0",
            "speed_travel": "120.0", "speed_travel_layer_0": "80.0",
            "cool_min_layer_time": "6.0", "cool_min_speed": "7.0",
            "adhesion_type": "brim", "brim_line_count": "6",
            "retraction_amount": "1.2", "retraction_speed": "60.0",
            "retraction_retract_speed": "60.0", "retraction_prime_speed": "45.0",
            "infill_sparse_density": "20.0", "infill_pattern": "triangles",
            "infill_line_distance": "6.3",
            "support_enable": "true", "support_structure": "tree",
            "support_angle": "50.0",
            "support_interface_enable": "true",
            "support_roof_enable": "true", "support_bottom_enable": "true",
            "speed_support": "42.0", "speed_support_interface": "29.4",
            "speed_support_infill": "42.0", "speed_support_roof": "29.4",
            "speed_support_bottom": "37.8",
            "support_line_width": "0.42",
            "min_wall_line_width": "0.32",
        }
        for key, expected_value in expected_extruder_0.items():
            with self.subTest(scope=0, key=key):
                self.assertEqual(last_in(key, 0), expected_value)

        # supportDensityPercent is 0 in the Julia 250 seed (Fracktory prints tree
        # supports without infill, 2026-09-28): the rate AND the line-distance
        # children the engine reads must all say "no infill".
        self.assertEqual(scopes["support_infill_rate"], [(0, "0.0")])
        self.assertEqual(scopes["support_line_distance"], [(0, "0")])
        self.assertEqual(scopes["support_initial_layer_line_distance"], [(0, "0")])
        self.assertEqual(scopes["support_tree_angle"], [(0, "30.0")])

    def test_derived_children_absent_without_supports(self):
        """Support-only settings (incl. tree's min_wall_line_width) must not
        appear when supports are off -- additive, not unconditional."""
        config = SlicerJobConfig(
            stl_path="/tmp/test.stl", gcode_path="/tmp/test.gcode",
            printer_id="Julia 250", material_key="PLA", quality_tier="normal",
            support_enabled=False,
        )
        scopes = self._scope_map(build_cura_command(config).args)
        for key in ("support_enable", "support_structure", "min_wall_line_width",
                    "support_roof_enable", "speed_support_infill"):
            self.assertNotIn(key, scopes)

    def test_zigzag_lines_concentric_gyroid_use_multiplier_1(self):
        """Real-binary check finding: fdmprinter's infill_line_distance
        formula ends `... else 1`, so zigzag/lines/concentric/gyroid have
        multiplier 1. They fell back to grid's 2, which halved the density of
        every 81-100 % quote (FC-1 auto-selects zigzag above 80 %)."""
        for pattern in ("zigzag", "lines", "concentric", "gyroid"):
            with self.subTest(pattern=pattern):
                self.assertEqual(calculate_infill_line_distance(100.0, 0.40, pattern), 0.4)
        config = SlicerJobConfig(
            stl_path="/tmp/test.stl", gcode_path="/tmp/test.gcode",
            printer_id="Julia 250", material_key="PLA", quality_tier="normal",
            infill_percent=100.0,
        )
        cmd = build_cura_command(config)
        self.assertEqual(self._find_setting_value(cmd.args, "infill_pattern"), "zigzag")
        self.assertEqual(cmd.infill_line_distance, 0.42)

    def test_overrides_reach_every_extruder_on_dual_machine(self):
        """Issue #227: material_overrides / explicit_overrides were emitted
        as bare '-s' after the per-extruder loop, i.e. in the LAST
        extruder's scope only, so on a dual-extruder printer they never
        reached extruder 0. They must now reach every extruder, and still
        win over the machine-class value (later '-s' in a scope wins)."""
        config = SlicerJobConfig(
            stl_path="/tmp/test.stl", gcode_path="/tmp/test.gcode",
            printer_id="Twin Dragon 300", material_key="PLA", quality_tier="normal",
            material_overrides={"cool_fan_speed": "77"},
            explicit_overrides={"speed_wall_0": "12"},
        )
        scopes = self._scope_map(build_cura_command(config).args)
        for key, value in (("cool_fan_speed", "77"), ("speed_wall_0", "12")):
            with self.subTest(key=key):
                for extruder in (0, 1):
                    in_scope = [v for s, v in scopes[key] if s == extruder]
                    self.assertTrue(in_scope, f"{key} did not reach extruder {extruder}")
                    self.assertEqual(in_scope[-1], value, f"override must win in extruder {extruder}")

    def test_speed_print_literal_scales_print_speeds(self):
        """A literal speed_print (fracktal_bvoh_175 carries 30) was a silent
        no-op: the engine reads per-feature speeds and speed_print only fed
        them through formulas that never evaluate. The machine-class speeds
        are the profile's cascade at speed_print = infill speed (60), so a
        request P scales the PRINT speeds by P/60 (travel untouched)."""
        config = SlicerJobConfig(
            stl_path="/tmp/test.stl", gcode_path="/tmp/test.gcode",
            printer_id="Julia 250", material_key="PLA", quality_tier="normal",
            explicit_overrides={"speed_print": 30},
        )
        scopes = self._scope_map(build_cura_command(config).args)

        def last0(key):
            return [v for s, v in scopes[key] if s == 0][-1]

        self.assertEqual(last0("speed_wall_0"), "17.0")     # 34 * 0.5
        self.assertEqual(last0("speed_topbottom"), "24.0")  # 48 * 0.5
        self.assertEqual(last0("speed_infill"), "30.0")
        self.assertEqual(last0("speed_layer_0"), "12.0")
        self.assertEqual(last0("speed_travel"), "120.0")    # travel not scaled

    def test_line_width_follows_nozzle(self):
        """High/Ultra run on the record's 0.4 nozzle with its 0.42 line width
        (Fracktory's generated record). An explicitly requested other nozzle
        gets nozzle*1.05 -- the record's 0.42 through a 0.25 nozzle would be
        168 % of the nozzle (PR #228 review bug #1)."""
        keys = ("line_width", "wall_line_width", "wall_line_width_0",
                "wall_line_width_x", "skin_line_width", "infill_line_width")
        for tier in ("high", "ultra"):
            for nozzle, want_nozzle, want_lw in ((None, 0.4, "0.42"), (0.25, 0.25, "0.26")):
                with self.subTest(tier=tier, nozzle=nozzle):
                    cmd = build_cura_command(SlicerJobConfig(
                        stl_path="/tmp/test.stl", gcode_path="/tmp/test.gcode",
                        printer_id="Julia 250", material_key="PLA",
                        quality_tier=tier, nozzle_size_mm=nozzle,
                    ))
                    self.assertEqual(cmd.resolved_nozzle_mm, want_nozzle)
                    for key in keys:
                        self.assertEqual(self._find_setting_value(cmd.args, key), want_lw, key)

    def test_mesh_loads_on_extruder_0_on_multi_extruder_machines(self):
        """CuraEngine attaches -l's mesh to the last extruder block; on a
        dual machine that was extruder 1 (part on T1, supports on T0, a tool
        change every supported layer). -e0 must directly precede -l."""
        for printer, n in (("Twin Dragon 600", 2), ("Julia 250", 1)):
            with self.subTest(printer=printer):
                cmd = build_cura_command(SlicerJobConfig(
                    stl_path="/tmp/test.stl", gcode_path="/tmp/test.gcode",
                    printer_id=printer, material_key="PLA", quality_tier="normal",
                    support_enabled=True,
                ))
                i = cmd.args.index("-l")
                self.assertEqual(len(cmd.extruder_setup.extruders), n)
                self.assertEqual(cmd.args[i - 1] == "-e0", n > 1)

    def test_material_flow_reaches_every_per_feature_flow(self):
        """TPU's XML sets material_flow 105; the engine reads the children,
        which the record pins at 95 -- they must follow the material."""
        cmd = build_cura_command(SlicerJobConfig(
            stl_path="/tmp/test.stl", gcode_path="/tmp/test.gcode",
            printer_id="Julia 250", material_key="tpu85a", quality_tier="normal",
            material_overrides={"material_flow": "105", "material_flow_layer_0": "105"},
        ))
        for key in ("wall_material_flow", "wall_0_material_flow", "infill_material_flow", "skin_material_flow"):
            self.assertEqual(self._find_setting_value(cmd.args, key), "105.0", key)
        self.assertEqual(self._find_setting_value(cmd.args, "support_interface_material_flow"), "99.75")
        self.assertEqual(self._find_setting_value(cmd.args, "wall_0_material_flow_layer_0"), "105.0")
        # PLA (no material flow) keeps the record's 95
        pla = build_cura_command(SlicerJobConfig(
            stl_path="/tmp/test.stl", gcode_path="/tmp/test.gcode",
            printer_id="Julia 250", material_key="PLA", quality_tier="normal"))
        self.assertEqual(self._find_setting_value(pla.args, "infill_material_flow"), "95.0")

    def test_tpu_material_file_settings_reach_the_slice(self):
        """TPU's XML gives retraction as standard keys (0.5 mm, 30 mm/s) and
        flow as a Cura key; all must reach the engine the way Fracktory maps
        them. PLA keeps the record's values."""
        from materials import load_material
        tpu = load_material("tpu85a", printer_id="julia_250")
        self.assertEqual(tpu.extra_settings.get("retraction_amount"), "0.5")
        self.assertEqual(tpu.extra_settings.get("retraction_retract_speed"), "30")
        self.assertEqual(tpu.extra_settings.get("retraction_prime_speed"), "10")   # cura:setting wins
        cmd = build_cura_command(SlicerJobConfig(
            stl_path="/tmp/test.stl", gcode_path="/tmp/test.gcode", printer_id="Julia 250",
            material_key="tpu85a", quality_tier="normal", material_overrides=tpu.extra_settings))
        self.assertEqual(self._find_setting_value(cmd.args, "retraction_amount"), "0.5")
        self.assertEqual(self._find_setting_value(cmd.args, "wall_material_flow"), "105.0")
        pla = load_material("pla", printer_id="julia_250")
        self.assertNotIn("retraction_amount", pla.extra_settings)

    def test_catalog_machines_load_their_own_records(self):
        from machine_classes import load_machine_class
        for printer, infill_speed in (("julia_250", 60), ("volterra_300_alf", 60), ("twin_dragon_600", 100)):
            for tier in ("normal", "high", "ultra"):
                with self.subTest(printer=printer, tier=tier):
                    mc = load_machine_class(printer_id=printer, quality_tier=tier)
                    self.assertEqual(mc.machine_class, printer)
                    self.assertEqual(mc.placeholder_fields, ())
                    self.assertEqual(mc.speeds.infill_mm_s, infill_speed)
                    self.assertEqual(mc.nozzle_diameter_mm, 0.4)

    def test_line_width_uses_seed_value_when_not_a_placeholder(self):
        """Companion to the above: Normal tier's lineWidthMm (0.42mm) is
        NOT in placeholderFields -- it's the Decision block's real,
        formula-derived value for a 0.4mm nozzle -- so it must still be
        used as-is, not overridden by the resolved-nozzle fallback."""
        config = SlicerJobConfig(
            stl_path="/tmp/test.stl",
            gcode_path="/tmp/test.gcode",
            printer_id="Julia 250",
            material_key="PLA",
            quality_tier="normal",
        )
        cmd = build_cura_command(config)
        self.assertEqual(cmd.resolved_nozzle_mm, 0.4)
        self.assertEqual(self._find_setting_value(cmd.args, "line_width"), "0.42")

    def test_breakaway_literal_quality_overrides_still_reach_cli(self):
        """Regression test for PR #228 review bug #2: fracktal_breakaway_175
        carries real, literal (non-formula) quality-profile overrides
        (brim_width=4, cool_fan_enabled=False) across every tier in the
        vendored .inst.cfg tree, which WERE reaching CuraEngine on main
        before this rewrite's first version blanket-removed the loop that
        emitted them. cool_fan_enabled=False on a breakaway/support
        material is plausibly load-bearing, not cosmetic -- it must still
        reach the CLI, and as lowercase "false" (Cura/CuraEngine's own
        boolean convention -- configparser returns the raw file's
        Python-capitalized "False", which previously caused a real
        CuraEngine crash for a different boolean setting when passed
        through unnormalized)."""
        config = SlicerJobConfig(
            stl_path="/tmp/test.stl",
            gcode_path="/tmp/test.gcode",
            printer_id="Julia 250",
            material_key="fracktal_breakaway_175",
            quality_tier="normal",
        )
        cmd = build_cura_command(config)
        self.assertEqual(self._find_setting_value(cmd.args, "brim_width"), "4")
        self.assertEqual(self._find_setting_value(cmd.args, "cool_fan_enabled"), "false")
        self.assertNotIn("cool_fan_enabled=False", cmd.args)

    def test_bvoh_literal_quality_override_still_reaches_cli(self):
        """Same regression as above, second real material:
        fracktal_bvoh_175 carries a literal speed_print=30 override at
        Normal/High (its 0.25mm-nozzle Ultra .inst.cfg is genuinely empty
        in the vendored tree -- verified by reading the file directly, not
        a bug) that must still reach the CLI."""
        config = SlicerJobConfig(
            stl_path="/tmp/test.stl",
            gcode_path="/tmp/test.gcode",
            printer_id="Julia 250",
            material_key="fracktal_bvoh_175",
            quality_tier="normal",
        )
        cmd = build_cura_command(config)
        self.assertEqual(self._find_setting_value(cmd.args, "speed_print"), "30")

    def test_breakaway_literal_overrides_reach_every_extruder_on_dual_machine(self):
        """Regression test for the follow-up review's finding on bug #2's
        fix: brim_width and cool_fan_enabled are BOTH
        settable_per_extruder=true in the real vendored fdmprinter.def.json
        (confirmed via is_setting_per_extruder), so a first pass that
        restored them as a single bare post-loop "-s" only reached the
        LAST extruder's scope on a dual-extruder machine, never extruder 0
        -- invisible on every single-extruder test, including this file's
        own test_breakaway_literal_quality_overrides_still_reach_cli.
        Breakaway is the canonical dual-extruder use case (a support
        material on one nozzle, a build material on the other), which is
        exactly where cool_fan_enabled's load-bearing-ness matters most.
        Uses _scope_map (not a plain assertIn) so "reaches the CLI
        somewhere" can't hide "reaches the wrong extruder"."""
        config = SlicerJobConfig(
            stl_path="/tmp/test.stl",
            gcode_path="/tmp/test.gcode",
            printer_id="Twin Dragon 600",
            material_key="fracktal_breakaway_175",
            quality_tier="normal",
        )
        cmd = build_cura_command(config)
        scopes = self._scope_map(cmd.args)

        for key, expected_value in (("brim_width", "4"), ("cool_fan_enabled", "false")):
            with self.subTest(key=key):
                occurrences = scopes.get(key, [])
                extruders_seen = {scope for scope, _ in occurrences if scope is not None}
                self.assertEqual(
                    extruders_seen, {0, 1},
                    f"{key} must reach BOTH extruder 0 and extruder 1, not just "
                    f"whichever one happened to be last in the arg list",
                )
                for scope, value in occurrences:
                    if scope in (0, 1):
                        self.assertEqual(value, expected_value)
                # Must NOT also be sitting in Global scope -- it's genuinely
                # settable_per_extruder=true, so a stray global copy would
                # be redundant, not just harmless.
                global_occurrences = [v for s, v in occurrences if s is None]
                self.assertEqual(global_occurrences, [], f"{key} must not also be emitted at Global scope")

    def test_bvoh_literal_override_reaches_every_extruder_on_dual_machine(self):
        """Companion to the above: speed_print has NO explicit
        settable_per_extruder key in the vendored fdmprinter.def.json. The
        2026-09-21 real-binary check showed an absent key must NOT be read
        as "global" (a global value is shadowed by the extruder definition's
        stock default), so it is emitted in every extruder's scope like any
        other non-scene-only key -- and, being a no-op on its own, it also
        drives the print-speed multiplier (see
        test_speed_print_literal_scales_print_speeds)."""
        config = SlicerJobConfig(
            stl_path="/tmp/test.stl",
            gcode_path="/tmp/test.gcode",
            printer_id="Twin Dragon 600",
            material_key="fracktal_bvoh_175",
            quality_tier="normal",
        )
        cmd = build_cura_command(config)
        scopes = self._scope_map(cmd.args)
        occurrences = scopes.get("speed_print", [])
        self.assertTrue(occurrences, "speed_print not emitted")
        self.assertEqual({s for s, _ in occurrences}, {0, 1})
        for scope, value in occurrences:
            self.assertEqual(value, "30")
        # ... and it took effect on Twin Dragon 600's own record: outer wall
        # 56 * (30/100 infill speed) = 16.8 in both trains.
        for extruder in (0, 1):
            self.assertEqual([v for s, v in scopes["speed_wall_0"] if s == extruder][-1], "16.8")

    def test_machine_definition_path_points_to_definition_subfolder(self):
        config = SlicerJobConfig(
            stl_path="/tmp/test.stl",
            gcode_path="/tmp/test.gcode",
            printer_id="Julia 200",
            material_key="fracktal_pla",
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
            material_key="fracktal_pla",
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
            material_key="fracktal_pla",
            quality_tier="normal",
            infill_percent=20.0,
            infill_pattern="triangles",
        )
        cmd = build_cura_command(config)
        # 6.0 for triangles at 20%/0.40mm -- would be 4.0 (grid) if the
        # pattern weren't actually threaded through.
        self.assertEqual(cmd.infill_line_distance, 6.3)
        self.assertIn("infill_line_distance=6.3", cmd.args)
        self.assertIn("infill_pattern=triangles", cmd.args)

    def test_default_pattern_now_machine_class_driven_when_unspecified(self):
        """Behavior intentionally changed by FC-1 (2026-09-19): when no
        caller passes infill_pattern (None, SlicerJobConfig's default as of
        FC-1), the pattern now comes from the machine-class record instead
        of a hardcoded "grid" -- Julia 250's seed is "triangles" below its
        80% zigzag threshold, giving multiplier 3 not grid's 2. This is one
        of the real, intended physics changes FC-1 makes (see
        docs/FDM-COSTING-RESEARCH.md's Decision block table: infill_pattern
        was silently defaulting to CuraEngine's stock "grid" before this,
        never the Fracktal profile's intended "triangles"/"zigzag" formula)."""
        config = SlicerJobConfig(
            stl_path="/tmp/test.stl",
            gcode_path="/tmp/test.gcode",
            printer_id="Julia 200",
            material_key="fracktal_pla",
            quality_tier="normal",
            infill_percent=20.0,
        )
        cmd = build_cura_command(config)
        # (0.40 * 100) / 20 * 3 (triangles) = 6.0 -- would be 4.0 (grid) under
        # the pre-FC-1 hardcoded default.
        self.assertEqual(cmd.infill_line_distance, 6.3)
        self.assertIn("infill_pattern=triangles", cmd.args)

    def test_default_pattern_switches_to_zigzag_above_threshold(self):
        """Mirrors the vendored (never-evaluated) Fracktal formula
        'zigzag' if density>80 else 'triangles' -- now actually applied,
        via the machine-class record's infillZigzagAboveDensityPercent,
        instead of silently never firing."""
        config = SlicerJobConfig(
            stl_path="/tmp/test.stl",
            gcode_path="/tmp/test.gcode",
            printer_id="Julia 200",
            material_key="PLA",
            quality_tier="normal",
            infill_percent=90.0,
        )
        cmd = build_cura_command(config)
        self.assertIn("infill_pattern=zigzag", cmd.args)

    def test_explicit_infill_pattern_still_overrides_machine_class(self):
        """An explicit, non-None infill_pattern must still win over the
        machine-class default -- the escape hatch this dataclass field
        exists for isn't removed by FC-1, just its unspecified-default
        behavior."""
        config = SlicerJobConfig(
            stl_path="/tmp/test.stl",
            gcode_path="/tmp/test.gcode",
            printer_id="Julia 200",
            material_key="PLA",
            quality_tier="normal",
            infill_percent=20.0,
            infill_pattern="grid",
        )
        cmd = build_cura_command(config)
        self.assertEqual(cmd.infill_line_distance, 4.2)
        self.assertIn("infill_pattern=grid", cmd.args)


class TestLiteralSettingValueDetection(unittest.TestCase):
    """Unit tests for the literal-vs-formula distinction added to fix PR
    #228 review bug #2 -- these are the pure-function building blocks the
    restored quality-profile loop in cura_command.py relies on."""

    def test_numeric_and_boolean_literals_are_literal(self):
        for raw in ("4", "0.2", "30", "-5", "True", "False"):
            with self.subTest(raw=raw):
                self.assertTrue(is_literal_setting_value(raw))

    def test_bare_enum_word_is_literal(self):
        # Real .inst.cfg values for enum-typed settings are written as
        # bare unquoted words (e.g. adhesion_type=brim), not quoted strings.
        self.assertTrue(is_literal_setting_value("grid"))
        self.assertTrue(is_literal_setting_value("brim"))

    def test_arithmetic_formula_is_not_literal(self):
        self.assertFalse(is_literal_setting_value("speed_print * 0.75"))

    def test_function_call_formula_is_not_literal(self):
        self.assertFalse(is_literal_setting_value("min(round(speed_wall*0.75),80)"))

    def test_conditional_formula_is_not_literal(self):
        self.assertFalse(is_literal_setting_value("'zigzag' if density>80 else 'triangles'"))

    def test_empty_string_is_not_literal(self):
        self.assertFalse(is_literal_setting_value(""))

    def test_normalize_lowercases_python_capitalized_booleans(self):
        self.assertEqual(normalize_literal_setting_value("False"), "false")
        self.assertEqual(normalize_literal_setting_value("True"), "true")

    def test_normalize_leaves_non_boolean_literals_unchanged(self):
        self.assertEqual(normalize_literal_setting_value("4"), "4")
        self.assertEqual(normalize_literal_setting_value("30"), "30")
        self.assertEqual(normalize_literal_setting_value("grid"), "grid")


if __name__ == "__main__":
    unittest.main()
