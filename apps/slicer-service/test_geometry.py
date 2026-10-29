"""
Slicer Service — Unit Tests
=============================
Tests for geometry.py's analyze_geometry() and parse_print_statistics().

Both are pure/local (no CuraEngine subprocess, no network) — analyze_geometry
just reads mesh properties via trimesh, and parse_print_statistics is regex
parsing over strings/files. That makes them the highest-value, easiest place
to have real tests for this service without needing the vendored CuraEngine
binary or a live slicer-service process.
"""

import unittest
import tempfile
import os
from unittest.mock import patch

import trimesh

import struct
from geometry import (
    analyze_geometry,
    load_mesh,
    check_mesh_complexity_preload,
    parse_print_statistics,
    check_slicing_feasibility,
    inspect_mesh_diagnostics,
    attempt_bounded_repair,
    ENABLE_MESH_BOUNDED_REPAIR,
    relative_delta,
    MAX_BBOX_DELTA_RATIO,
    MAX_VOLUME_DELTA_RATIO,
    MeshTooComplexError,
    NON_WATERTIGHT_TRIANGLE_LIMIT,
    MAX_TRIANGLE_COUNT,
    SupportComplexityError,
    analyze_support_complexity,
    parse_support_complexity_mode,
    parse_support_complexity_config,
    TOO_COMPLEX_MESSAGE,
)
from materials import load_material, normalize_key
from slicer import slice_object, _rotate_stl


class TestAnalyzeGeometry(unittest.TestCase):
    def test_box_geometry(self):
        mesh = trimesh.creation.box(extents=[10.0, 20.0, 30.0])
        fd, tmp = tempfile.mkstemp(suffix=".stl")
        os.close(fd)
        mesh.export(tmp, file_type="stl")

        try:
            result = analyze_geometry(tmp)
            self.assertAlmostEqual(result["volumeMm3"], 10.0 * 20.0 * 30.0, delta=1.0)
            self.assertGreater(result["surfaceAreaMm2"], 0)
            self.assertEqual(len(result["boundingBox"]), 3)
            self.assertGreater(result["triangleCount"], 0)
            self.assertTrue(result["isManifold"])
        finally:
            if os.path.exists(tmp):
                os.remove(tmp)

    def test_open_mesh_is_not_manifold(self):
        mesh = trimesh.creation.box(extents=[10.0, 10.0, 10.0])
        # Remove a face to make it non-watertight
        mesh.faces = mesh.faces[:-1]
        fd, tmp = tempfile.mkstemp(suffix=".stl")
        os.close(fd)
        mesh.export(tmp, file_type="stl")

        try:
            result = analyze_geometry(tmp)
            self.assertFalse(result["isManifold"])
        finally:
            if os.path.exists(tmp):
                os.remove(tmp)


class TestParsePrintStatistics(unittest.TestCase):
    def _write_gcode(self, lines):
        fd, tmp = tempfile.mkstemp(suffix=".gcode")
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write("\n".join(lines))
        return tmp

    def test_parses_print_time_and_filament_from_log(self):
        log = "Print time (s): 3600\nFilament (mm^3): 1000.0\n"
        gcode_path = self._write_gcode([])  # empty file, no layer/type data needed
        try:
            result = parse_print_statistics(log, gcode_path)
            self.assertEqual(result["printTimeSeconds"], 3600)
            # massGrams = filament_volume_mm3 * PLA_DENSITY_G_PER_MM3 (0.00124)
            self.assertAlmostEqual(result["massGrams"], 1000.0 * 0.00124, places=5)
            self.assertGreater(result["filamentMeters"], 0)
        finally:
            os.remove(gcode_path)

    def test_falls_back_to_gcode_header_when_stdout_has_no_filament(self):
        log = "Print time (s): 100\n"  # no "Filament (mm^3):" line
        gcode_path = self._write_gcode([
            ";Filament used: 2.50m",
            ";LAYER:0",
        ])
        try:
            result = parse_print_statistics(log, gcode_path)
            self.assertGreater(result["massGrams"], 0)  # recovered via gcode fallback
        finally:
            os.remove(gcode_path)

    def test_sums_filament_across_extruders_for_idex_machines(self):
        """Regression test for the reported bug: a dual-extruder (IDEX)
        machine like Twin Dragon 600 that prints entirely on its second
        extruder logs "Filament (mm^3): 0" for extruder 0 and a separate
        "Filament 2: <volume>" line for extruder 1 — reading only the
        first line priced the part as zero material despite a real,
        successful slice."""
        log = "Print time (s): 238\nFilament (mm^3): 0\nFilament 2: 424\n"
        gcode_path = self._write_gcode([])
        try:
            result = parse_print_statistics(log, gcode_path)
            self.assertAlmostEqual(result["massGrams"], 424.0 * 0.00124, places=5)
        finally:
            os.remove(gcode_path)

    def test_gcode_header_fallback_sums_comma_separated_per_extruder_values(self):
        """Same bug, gcode-header fallback path: the header line is
        comma-separated per extruder (";Filament used: 0m, 0.176511m"),
        not a single value — the fallback must sum all of them too."""
        log = "Print time (s): 238\n"  # no stdout "Filament (mm^3):" line at all
        gcode_path = self._write_gcode([
            ";Filament used: 0m, 0.176511m",
            ";LAYER:0",
        ])
        try:
            result = parse_print_statistics(log, gcode_path)
            self.assertGreater(result["massGrams"], 0)
        finally:
            os.remove(gcode_path)

    def test_counts_layers_and_splits_extrusion_by_type(self):
        log = "Print time (s): 100\nFilament (mm^3): 500.0\n"
        gcode_path = self._write_gcode([
            ";LAYER:0",
            ";TYPE:WALL-OUTER",
            "G1 X10 Y10 E5.0",
            ";TYPE:FILL",
            "G1 X20 Y20 E8.0",
            ";LAYER:1",
            ";TYPE:SUPPORT",
            "G1 X30 Y30 E10.0",
        ])
        try:
            result = parse_print_statistics(log, gcode_path)
            self.assertEqual(result["layers"], 2)
            self.assertGreater(result["shellVolumeMm3"], 0)   # from WALL-OUTER
            self.assertGreater(result["infillVolumeMm3"], 0)  # from FILL
            self.assertGreater(result["supportVolumeMm3"], 0)  # from SUPPORT
        finally:
            os.remove(gcode_path)

    def test_g92_resets_extrusion_reference(self):
        """G92 E0 resets the extruder position — the next G1's E delta should
        be measured from the reset point, not accumulate the pre-reset value."""
        log = "Print time (s): 100\nFilament (mm^3): 500.0\n"
        gcode_path = self._write_gcode([
            ";TYPE:FILL",
            "G1 X10 Y10 E5.0",
            "G92 E0",
            "G1 X20 Y20 E2.0",
        ])
        try:
            result = parse_print_statistics(log, gcode_path)
            # Total infill extrusion should be 5.0 (first move) + 2.0 (post-reset), not 5.0 - 2.0 or negative
            self.assertGreater(result["infillVolumeMm3"], 0)
        finally:
            os.remove(gcode_path)

    def test_missing_gcode_file_does_not_crash(self):
        log = "Print time (s): 100\nFilament (mm^3): 200.0\n"
        result = parse_print_statistics(log, "/nonexistent/path.gcode")
        self.assertEqual(result["layers"], 0)
        self.assertGreater(result["massGrams"], 0)  # still comes from stdout log

    def test_mass_scales_with_material_density(self):
        """The same extruded volume must weigh differently per material:
        ABS (1.04) lighter than PLA (1.24), TPU-85A heavier volume-for-volume
        is the whole point of density-correct pricing."""
        log = "Print time (s): 100\nFilament (mm^3): 1000.0\n"
        gcode_path = self._write_gcode([])
        try:
            pla = parse_print_statistics(log, gcode_path, material_density_g_cm3=1.24)
            abs_ = parse_print_statistics(log, gcode_path, material_density_g_cm3=1.04)
            self.assertAlmostEqual(pla["massGrams"], 1.24, places=4)
            self.assertAlmostEqual(abs_["massGrams"], 1.04, places=4)
            # Volume is density-independent and must be identical
            self.assertEqual(pla["filamentVolumeMm3"], abs_["filamentVolumeMm3"])
            self.assertAlmostEqual(pla["filamentVolumeMm3"], 1000.0, places=2)
        finally:
            os.remove(gcode_path)

    def test_per_type_time_split_uses_modal_feedrate(self):
        """F persists across moves until changed (modal feedrate). A 10mm move
        at F600 (mm/min) takes 1 second; verify the wall bucket accumulates
        exactly that, and a subsequent FILL move without its own F keeps using
        the last-set feedrate."""
        log = "Print time (s): 100\nFilament (mm^3): 500.0\n"
        gcode_path = self._write_gcode([
            ";TYPE:WALL-OUTER",
            "G1 F600",
            "G1 X10 Y0 E5.0",   # 10mm @ 600mm/min = 1.0s -> wall
            ";TYPE:FILL",
            "G1 X20 Y0 E8.0",   # another 10mm, still F600 (modal) -> infill
        ])
        try:
            result = parse_print_statistics(log, gcode_path)
            self.assertAlmostEqual(result["wallTimeS"], 1.0, places=3)
            self.assertAlmostEqual(result["infillTimeS"], 1.0, places=3)
            self.assertEqual(result["supportTimeS"], 0.0)
            self.assertEqual(result["skirtTimeS"], 0.0)
        finally:
            os.remove(gcode_path)

    def test_per_type_time_split_covers_support(self):
        log = "Print time (s): 100\nFilament (mm^3): 500.0\n"
        gcode_path = self._write_gcode([
            ";TYPE:SUPPORT",
            "G1 F1200",
            "G1 X20 Y0 E3.0",   # 20mm @ 1200mm/min = 1.0s -> support
        ])
        try:
            result = parse_print_statistics(log, gcode_path)
            self.assertAlmostEqual(result["supportTimeS"], 1.0, places=3)
            self.assertEqual(result["wallTimeS"], 0.0)
            self.assertEqual(result["infillTimeS"], 0.0)
        finally:
            os.remove(gcode_path)

    def test_skirt_gets_its_own_time_bucket_not_misattributed_to_support(self):
        """Regression test for the reported bug: a ;TYPE:SKIRT section with no
        explicit handling previously left `current_state` unchanged, so its
        extrusion/time silently landed in whatever type preceded it. Here
        SUPPORT is active first, then SKIRT — skirt time must NOT accumulate
        into supportTimeS."""
        log = "Print time (s): 100\nFilament (mm^3): 500.0\n"
        gcode_path = self._write_gcode([
            ";TYPE:SUPPORT",
            "G1 F600",
            "G1 X10 Y0 E2.0",   # 10mm @ 600mm/min = 1.0s -> support
            ";TYPE:SKIRT",
            "G1 X20 Y0 E4.0",   # another 10mm @ F600 = 1.0s -> skirt, NOT support
        ])
        try:
            result = parse_print_statistics(log, gcode_path)
            self.assertAlmostEqual(result["supportTimeS"], 1.0, places=3)
            self.assertAlmostEqual(result["skirtTimeS"], 1.0, places=3)
        finally:
            os.remove(gcode_path)

    def test_g0_travel_moves_count_toward_active_type_time(self):
        """G0 (non-extruding travel) moves still take time and are attributed
        to whichever ;TYPE: is active, matching how CuraEngine's own
        per-feature time reporting includes the travel-to-start move."""
        log = "Print time (s): 100\nFilament (mm^3): 500.0\n"
        gcode_path = self._write_gcode([
            ";TYPE:WALL-OUTER",
            "G0 F3000 X30 Y0",   # 30mm @ 3000mm/min = 0.6s -> wall (travel, no E)
        ])
        try:
            result = parse_print_statistics(log, gcode_path)
            self.assertAlmostEqual(result["wallTimeS"], 0.6, places=3)
        finally:
            os.remove(gcode_path)

    def test_unrecognized_type_folds_into_wall_bucket(self):
        log = "Print time (s): 100\nFilament (mm^3): 500.0\n"
        gcode_path = self._write_gcode([
            ";TYPE:PRIME-TOWER",
            "G1 F600",
            "G1 X10 Y0 E2.0",   # 10mm @ 600mm/min = 1.0s -> folded into wall
        ])
        try:
            result = parse_print_statistics(log, gcode_path)
            self.assertAlmostEqual(result["wallTimeS"], 1.0, places=3)
            self.assertEqual(result["supportTimeS"], 0.0)
            self.assertEqual(result["infillTimeS"], 0.0)
            self.assertEqual(result["skirtTimeS"], 0.0)
        finally:
            os.remove(gcode_path)

    def test_filament_diameter_changes_length_not_mass(self):
        """2.85mm filament carries ~2.65x the volume per mm of length vs 1.75mm —
        meters drop, grams stay (mass = volume x density regardless of stock)."""
        log = "Print time (s): 100\nFilament (mm^3): 1000.0\n"
        gcode_path = self._write_gcode([])
        try:
            d175 = parse_print_statistics(log, gcode_path, filament_diameter_mm=1.75)
            d285 = parse_print_statistics(log, gcode_path, filament_diameter_mm=2.85)
            self.assertGreater(d175["filamentMeters"], d285["filamentMeters"])
            self.assertAlmostEqual(d175["massGrams"], d285["massGrams"], places=6)
        finally:
            os.remove(gcode_path)

    def test_m83_relative_extrusion_raises_instead_of_silently_miscomputing(self):
        """G-code extrusion parsing assumes absolute-E mode (M82, CuraEngine's
        default) -- no vendored Fracktal profile is known to emit M83
        (relative extrusion) today, but if one ever did, the E-delta math
        (max_e tracking, "current_e > max_e" deltas) would silently read
        most moves as near-zero/negative extrusion instead of raising.
        Must fail loudly instead."""
        log = "Print time (s): 100\nFilament (mm^3): 500.0\n"
        gcode_path = self._write_gcode([
            "M83",
            "G1 F600",
            "G1 X10 Y0 E2.0",
        ])
        try:
            with self.assertRaises(ValueError):
                parse_print_statistics(log, gcode_path)
        finally:
            os.remove(gcode_path)

    def test_m83_mid_file_still_raises(self):
        """M83 can appear anywhere (commonly in start gcode, not necessarily
        the first line) -- must still be caught even after some absolute-mode
        moves have already been processed, not just when it's the first line."""
        log = "Print time (s): 100\nFilament (mm^3): 500.0\n"
        gcode_path = self._write_gcode([
            "G1 F600",
            "G1 X10 Y0 E2.0",
            "M83",
            "G1 X20 Y0 E1.0",
        ])
        try:
            with self.assertRaises(ValueError):
                parse_print_statistics(log, gcode_path)
        finally:
            os.remove(gcode_path)

    def test_m82_absolute_extrusion_does_not_raise(self):
        """Sanity check: the explicit-absolute directive (M82, already the
        implicit default) must NOT trip the new M83 guard."""
        log = "Print time (s): 100\nFilament (mm^3): 500.0\n"
        gcode_path = self._write_gcode([
            "M82",
            "G1 F600",
            "G1 X10 Y0 E2.0",
        ])
        try:
            result = parse_print_statistics(log, gcode_path)
            self.assertEqual(result["printTimeSeconds"], 100)
        finally:
            os.remove(gcode_path)


class TestMaterialLoader(unittest.TestCase):
    """Loads the real vendored .xml.fdm_material files under profiles/materials."""

    def test_loads_fracktal_pla(self):
        m = load_material("pla")
        self.assertEqual(m.source, "fracktal_pla_175.xml.fdm_material")
        self.assertAlmostEqual(m.density_g_cm3, 1.24)
        self.assertAlmostEqual(m.diameter_mm, 1.75)
        self.assertEqual(m.print_temperature_c, 190.0)
        self.assertEqual(m.bed_temperature_c, 60.0)

    def test_loads_engineering_material_with_real_temps(self):
        m = load_material("cf-nylon")
        self.assertAlmostEqual(m.density_g_cm3, 1.14)
        self.assertEqual(m.print_temperature_c, 260.0)
        self.assertEqual(m.bed_temperature_c, 90.0)

    def test_cura_namespace_settings_are_parsed(self):
        """CF-Nylon caps print speed and disables cooling; PLA runs the fan
        at 100% with no speed cap — these live in <cura:setting>, a
        different XML namespace than density/temperature."""
        cf_nylon = load_material("cf-nylon")
        self.assertEqual(cf_nylon.extra_settings.get("speed_print"), "60")
        self.assertEqual(cf_nylon.extra_settings.get("cool_fan_speed"), "0")

        pla = load_material("pla")
        self.assertEqual(pla.extra_settings.get("cool_fan_speed"), "100")
        self.assertNotIn("speed_print", pla.extra_settings)

    def test_key_normalization(self):
        self.assertEqual(normalize_key("CF Nylon"), "cf-nylon")
        self.assertEqual(normalize_key("  TPU_95A "), "tpu-95a")
        # Loader should resolve the human-typed form too
        self.assertEqual(load_material("CF Nylon").density_g_cm3, 1.14)

    def test_unknown_material_raises(self):
        """Unknown materials must error, not silently substitute PLA (2026-08-17
        — silent fallback was the exact footgun flagged in the PR #136 review:
        a customer's chosen material would silently mass/price as PLA)."""
        with self.assertRaises(ValueError):
            load_material("unobtainium")

    def test_none_key_returns_default(self):
        self.assertEqual(load_material(None).source, "default")

    def test_machine_override_block_applies_for_matching_printer(self):
        """Issue #140 part 2: <machine> override blocks were previously
        parsed-out-of-scope entirely. fracktal_cf-nylon_175 has a real one
        for volterra_300_alf (ring heater lets it hold a lower bed temp
        than CF-Nylon's generic 90C baseline)."""
        baseline = load_material("cf-nylon")
        self.assertEqual(baseline.bed_temperature_c, 90.0)
        self.assertNotIn("ring_heater_enable", baseline.extra_settings)

        volterra = load_material("cf-nylon", printer_id="volterra_300_alf")
        self.assertEqual(volterra.bed_temperature_c, 70.0)
        self.assertEqual(volterra.extra_settings.get("ring_heater_enable"), "False")
        # Keys the <machine> block doesn't mention stay at the material's
        # own baseline -- overriding must not clear unrelated settings.
        self.assertEqual(volterra.extra_settings.get("speed_print"), "60")

    def test_machine_override_does_not_apply_to_other_printers(self):
        """The same material XML's <machine> block for volterra_300_alf
        must not leak onto an unrelated printer_id."""
        other = load_material("cf-nylon", printer_id="julia_250")
        self.assertEqual(other.bed_temperature_c, 90.0)
        self.assertNotIn("ring_heater_enable", other.extra_settings)

    def test_machine_override_no_printer_id_is_unchanged(self):
        """Omitting printer_id entirely (every existing caller before this
        fix) must be byte-identical to before -- no regression for
        material_quality.py's call site, which never passes one."""
        self.assertEqual(load_material("cf-nylon"), load_material("cf-nylon", printer_id=None))

    def test_real_fracktal_branded_files_win_over_generic(self):
        """Regression test: content-only matching (no filename check) sent
        petg/pc/hips/pva/bvoh to the generic file even though a real
        Fracktal-branded file exists for each — their <material> XML tag
        doesn't textually match the DB's own slicerMaterialKey (e.g.
        cf-nylon's <material> reads "Carbon Fiber"), and several have no
        <label> tag at all. Filename-stem matching must be checked before
        falling back to XML-content matching."""
        for key, expected_source in [
            ("petg", "fracktal_petg_175.xml.fdm_material"),
            ("pc", "fracktal_pc_175.xml.fdm_material"),
            ("hips", "fracktal_hips_175.xml.fdm_material"),
            ("pva", "fracktal_pva_175.xml.fdm_material"),
            ("bvoh", "fracktal_bvoh_175.xml.fdm_material"),
        ]:
            with self.subTest(key=key):
                self.assertEqual(load_material(key).source, expected_source)

    def test_nylon_does_not_resolve_to_pellet_variant(self):
        """Regression test: both fracktal_nylon_175 (standard 1.75mm
        filament) and fracktal_nylon_pellet (large-format pellet extruder
        stock) share the same <material>Nylon</material> XML tag —
        content-only matching picked whichever the filesystem happened to
        list, which was the pellet file. "nylon" must resolve to the
        standard filament file."""
        self.assertEqual(load_material("nylon").source, "fracktal_nylon_175.xml.fdm_material")

    def test_full_canonical_key_still_resolves(self):
        """slicer.py's own default materialKey is the full canonical stem
        ("fracktal_pla_175"), not the short form ("pla") — both shapes
        must resolve to the same file."""
        self.assertEqual(load_material("fracktal_pla_175").source, "fracktal_pla_175.xml.fdm_material")


class TestSliceObjectSettingScope(unittest.TestCase):
    """
    CuraEngine's CLI attaches every `-s` to "the last supplied object" (its
    own `help` text) — a setting given after `-e0` lands in that extruder's
    settings, not the general/scene settings. layer_height and
    material_bed_temperature are settable_per_extruder:false,
    settable_per_mesh:false in fdmprinter.def.json (genuinely global-only),
    so slice_object() must emit them BEFORE the first `-e0`/`-l` flag.
    Confirmed live 2026-07-16 that violating this produced byte-identical
    G-code across layerHeight 0.1/0.2/0.3 — this had zero coverage before,
    which is exactly how it shipped unnoticed.
    """

    def _captured_command(self, config: dict) -> list[str]:
        with patch("slicer.subprocess.run") as mock_run:
            mock_run.return_value.returncode = 0
            mock_run.return_value.stdout = ""
            slice_object("/tmp/fake.stl", config)
            return mock_run.call_args[0][0]

    def _index(self, cmd: list[str], flag: str) -> int:
        return next(i for i, tok in enumerate(cmd) if tok.startswith(flag))

    def test_layer_height_is_general_scope(self):
        cmd = self._captured_command({
            "printerId": "Julia 200", "infillPercent": 20, "layerHeight": 0.12,
            "qualityType": "normal", "supportEnabled": False,
        })
        layer_height_idx = cmd.index("layer_height=0.12") - 1  # the preceding "-s"
        first_e_idx = self._index(cmd, "-e")
        self.assertLess(
            layer_height_idx, first_e_idx,
            "layer_height must be set before the first -e0, or CuraEngine silently ignores it",
        )

    def test_material_bed_temperature_is_general_scope(self):
        cmd = self._captured_command({
            "printerId": "Julia 200", "infillPercent": 20, "layerHeight": 0.2,
            "qualityType": "normal", "supportEnabled": False, "bedTemperature": 77.0,
        })
        bed_temp_idx = cmd.index("material_bed_temperature=77.0") - 1
        first_e_idx = self._index(cmd, "-e")
        self.assertLess(bed_temp_idx, first_e_idx)


class TestRotateStlRegrounding(unittest.TestCase):
    """
    Regression test for a real bug (2026-08-13): _rotate_stl() applied the
    rotation but never re-grounded the mesh to the bed afterward. Rotating
    about the mesh's original origin (not its footprint) routinely leaves
    part or all of the mesh at Z<0 — invisible to CuraEngine, which slices
    only geometry above the bed plane. Confirmed live on a real customer
    file: DFM's own recommended orientation [0, 90, 0] put the whole mesh
    at Z in [-10, 0], and CuraEngine "succeeded" (exit 0) with genuinely
    empty output — 0 print time, 0 filament, 0 layers — silently, with no
    error anywhere downstream. Reproduced on both our vendored engine and
    Fracktory's own real 5.9.2 build, so this was never an engine quirk.
    """

    def test_rotation_that_would_dip_below_bed_gets_regrounded(self):
        mesh = trimesh.creation.box(extents=[10.0, 34.46, 36.0])
        mesh.apply_translation([-mesh.bounds[0][0], -mesh.bounds[0][1], -mesh.bounds[0][2]])
        fd, tmp = tempfile.mkstemp(suffix=".stl")
        os.close(fd)
        mesh.export(tmp, file_type="stl")

        try:
            rotated_path = _rotate_stl(tmp, 0.0, 90.0, 0.0)
            try:
                rotated = trimesh.load(rotated_path)
                min_z = rotated.bounds[0][2]
                self.assertAlmostEqual(
                    min_z, 0.0, places=6,
                    msg="rotated mesh must be re-grounded to Z=0, not left below the bed",
                )
            finally:
                os.remove(rotated_path)
        finally:
            os.remove(tmp)

    def test_rotation_preserves_volume(self):
        mesh = trimesh.creation.box(extents=[10.0, 34.46, 36.0])
        mesh.apply_translation([-mesh.bounds[0][0], -mesh.bounds[0][1], -mesh.bounds[0][2]])
        fd, tmp = tempfile.mkstemp(suffix=".stl")
        os.close(fd)
        mesh.export(tmp, file_type="stl")
        original_volume = mesh.volume

        try:
            rotated_path = _rotate_stl(tmp, 0.0, 90.0, 0.0)
            try:
                rotated = trimesh.load(rotated_path)
                self.assertAlmostEqual(rotated.volume, original_volume, places=3)
            finally:
                os.remove(rotated_path)
        finally:
            os.remove(tmp)

    def test_rotation_that_would_go_negative_on_x_or_y_gets_regrounded(self):
        """Regression test for a real bug found 2026-08-17: the original
        fix above only re-grounded Z. fdmprinter.def.json's own
        machine_center_is_zero defaults to false (the bed origin is a
        corner, not its center), so the printable region requires X,Y >= 0
        too -- the identical constraint the Z fix was written for. A pure
        rx=90 rotation (no Y or Z component at all) reproduces the same
        "exit 0, empty G-code" failure on the Y axis instead of Z, which
        the Z-only fix left completely unguarded."""
        mesh = trimesh.creation.box(extents=[10.0, 34.46, 36.0])
        mesh.apply_translation([-mesh.bounds[0][0], -mesh.bounds[0][1], -mesh.bounds[0][2]])
        fd, tmp = tempfile.mkstemp(suffix=".stl")
        os.close(fd)
        mesh.export(tmp, file_type="stl")

        try:
            rotated_path = _rotate_stl(tmp, 90.0, 0.0, 0.0)
            try:
                rotated = trimesh.load(rotated_path)
                for axis, name in enumerate("XYZ"):
                    self.assertGreaterEqual(
                        rotated.bounds[0][axis], -1e-6,
                        msg=f"rotated mesh must be re-grounded on {name}, not left negative",
                    )
            finally:
                os.remove(rotated_path)
        finally:
            os.remove(tmp)


class TestRotateStlMeshReuse(unittest.TestCase):
    """
    Regression coverage for _rotate_stl() reusing an already-loaded mesh
    instead of re-parsing the STL from disk a second time in the same
    request (main.py now loads the mesh once via geometry.load_mesh() and
    threads it through slice_object() -> _rotate_stl()).
    """

    def _make_test_stl(self):
        mesh = trimesh.creation.box(extents=[10.0, 20.0, 30.0])
        mesh.apply_translation([-mesh.bounds[0][0], -mesh.bounds[0][1], -mesh.bounds[0][2]])
        fd, tmp = tempfile.mkstemp(suffix=".stl")
        os.close(fd)
        mesh.export(tmp, file_type="stl")
        return mesh, tmp

    def test_passing_a_preloaded_mesh_skips_trimesh_load(self):
        mesh, tmp = self._make_test_stl()
        try:
            with patch("trimesh.load") as mock_load:
                rotated_path = _rotate_stl(tmp, 0.0, 90.0, 0.0, mesh=mesh)
                mock_load.assert_not_called()
            try:
                self.assertTrue(os.path.exists(rotated_path))
            finally:
                os.remove(rotated_path)
        finally:
            os.remove(tmp)

    def test_without_a_preloaded_mesh_falls_back_to_loading_the_path(self):
        """Backward compatibility: existing callers/tests that only pass a
        path (no mesh kwarg) must keep working exactly as before."""
        mesh, tmp = self._make_test_stl()
        try:
            rotated_path = _rotate_stl(tmp, 0.0, 90.0, 0.0)
            try:
                self.assertTrue(os.path.exists(rotated_path))
                rotated = trimesh.load(rotated_path)
                self.assertAlmostEqual(rotated.volume, mesh.volume, places=3)
            finally:
                os.remove(rotated_path)
        finally:
            os.remove(tmp)

    def test_reused_mesh_produces_identical_result_to_reloading(self):
        """The mesh-reuse path and the reload-from-disk path must produce
        the same rotated geometry -- reuse is a performance fix, not a
        behavior change."""
        mesh, tmp = self._make_test_stl()
        try:
            path_from_reload = _rotate_stl(tmp, 30.0, 45.0, 10.0)
            path_from_reuse = _rotate_stl(tmp, 30.0, 45.0, 10.0, mesh=mesh)
            try:
                reloaded = trimesh.load(path_from_reload)
                reused = trimesh.load(path_from_reuse)
                self.assertAlmostEqual(reloaded.volume, reused.volume, places=6)
                for a, b in zip(reloaded.bounds.flatten(), reused.bounds.flatten()):
                    self.assertAlmostEqual(a, b, places=6)
            finally:
                os.remove(path_from_reload)
                os.remove(path_from_reuse)
        finally:
            os.remove(tmp)

    def test_reusing_mesh_does_not_mutate_callers_original_mesh(self):
        """_rotate_stl() must copy() the passed-in mesh before transforming
        it -- otherwise a second use of the same mesh object later in the
        same request (e.g. re-reading its bounds/volume) would silently see
        rotated/translated data."""
        mesh, tmp = self._make_test_stl()
        original_bounds = mesh.bounds.copy()
        try:
            rotated_path = _rotate_stl(tmp, 30.0, 45.0, 10.0, mesh=mesh)
            try:
                for a, b in zip(mesh.bounds.flatten(), original_bounds.flatten()):
                    self.assertAlmostEqual(a, b, places=9)
            finally:
                os.remove(rotated_path)
        finally:
            os.remove(tmp)


class TestCheckSlicingFeasibility(unittest.TestCase):
    """
    FC-2 / issue #219 (and the mesh-complexity half of issue #203):
    check_slicing_feasibility() is the pre-gate that must reject a
    pathological mesh BEFORE main.py ever invokes the CuraEngine
    subprocess. Pure function over the same dict analyze_geometry_from_mesh()
    returns -- no mesh loading, no subprocess, needed here.
    """

    def test_normal_watertight_mesh_passes(self):
        """A small, ordinary, watertight mesh -- the overwhelming common
        case -- must not be rejected."""
        geometry = {"triangleCount": 5_000, "isManifold": True}
        check_slicing_feasibility(geometry)  # must not raise

    def test_large_watertight_mesh_under_hard_ceiling_passes(self):
        """Watertight meshes never hit CuraEngine's O(n^3) stitch phase
        (per docs/FDM-COSTING-RESEARCH.md §3.1 -- a watertight 327k-triangle
        sphere sliced in 5.9s), so a large-but-watertight mesh should only
        be rejected by the hard ceiling, not the non-watertight threshold."""
        geometry = {"triangleCount": 500_000, "isManifold": True}
        check_slicing_feasibility(geometry)  # must not raise

    def test_small_non_watertight_mesh_passes(self):
        """A small non-watertight mesh stitches just as fast as anything
        else in the research corpus -- only large + non-watertight is the
        pathological combination."""
        geometry = {"triangleCount": 1_000, "isManifold": False}
        check_slicing_feasibility(geometry)  # must not raise

    def test_non_watertight_mesh_exactly_at_threshold_passes(self):
        """The check is a strict '>' -- a non-watertight mesh at exactly
        the limit must still pass. Only NON_WATERTIGHT_TRIANGLE_LIMIT + 1
        was previously covered, leaving the boundary itself unverified."""
        geometry = {"triangleCount": NON_WATERTIGHT_TRIANGLE_LIMIT, "isManifold": False}
        check_slicing_feasibility(geometry)  # must not raise

    def test_watertight_mesh_exactly_at_hard_ceiling_passes(self):
        """Same boundary check for the hard ceiling -- exactly at the
        limit must pass; only MAX_TRIANGLE_COUNT + 1 was previously
        covered."""
        geometry = {"triangleCount": MAX_TRIANGLE_COUNT, "isManifold": True}
        check_slicing_feasibility(geometry)  # must not raise

    def test_non_watertight_mesh_over_threshold_is_rejected(self):
        """Regression coverage for the exact pathological shape measured in
        the research corpus: a large, non-watertight mesh must be rejected
        with a clear, actionable message before CuraEngine ever runs."""
        geometry = {
            "triangleCount": NON_WATERTIGHT_TRIANGLE_LIMIT + 1,
            "isManifold": False,
        }
        with self.assertRaises(MeshTooComplexError) as ctx:
            check_slicing_feasibility(geometry)
        detail = str(ctx.exception)
        self.assertIn("not watertight", detail)
        self.assertIn(f"{NON_WATERTIGHT_TRIANGLE_LIMIT:,}", detail)

    def test_mesh_over_hard_triangle_ceiling_is_rejected_even_if_watertight(self):
        """The hard ceiling applies regardless of watertightness -- a
        legitimate but enormous mesh is still rejected."""
        geometry = {
            "triangleCount": MAX_TRIANGLE_COUNT + 1,
            "isManifold": True,
        }
        with self.assertRaises(MeshTooComplexError) as ctx:
            check_slicing_feasibility(geometry)
        detail = str(ctx.exception)
        self.assertIn(f"{MAX_TRIANGLE_COUNT:,}", detail)

    def test_mesh_too_complex_error_is_a_value_error(self):
        """Subclassing ValueError lets any existing 'except ValueError ->
        400' caller handle this correctly even without importing the
        specific exception type."""
        self.assertTrue(issubclass(MeshTooComplexError, ValueError))


def _make_binary_stl_bytes(triangle_count: int, header_text: bytes = b"test header") -> bytes:
    """Helper creating a binary STL byte sequence with specified triangle count in offset 80:84."""
    header = header_text[:80].ljust(80, b"\x00")
    count_bytes = struct.pack("<I", triangle_count)
    return header + count_bytes


def _make_ascii_stl_bytes(facet_count: int) -> bytes:
    """Helper creating an ASCII STL byte sequence with specified facet count."""
    lines = [b"solid ascii_test"]
    for i in range(facet_count):
        lines.append(b"  facet normal 0.0 0.0 1.0")
        lines.append(b"    outer loop")
        lines.append(b"      vertex 0.0 0.0 0.0")
        lines.append(b"      vertex 1.0 0.0 0.0")
        lines.append(b"      vertex 0.0 1.0 0.0")
        lines.append(b"    endloop")
        lines.append(b"  endfacet")
    lines.append(b"endsolid ascii_test")
    return b"\n".join(lines)


class TestPreloadComplexityCheck(unittest.TestCase):
    def test_preload_binary_under_limit(self):
        content = _make_binary_stl_bytes(100)
        result = check_mesh_complexity_preload(content)
        self.assertEqual(result, 100)

    def test_preload_binary_exact_limit(self):
        content = _make_binary_stl_bytes(MAX_TRIANGLE_COUNT)
        result = check_mesh_complexity_preload(content)
        self.assertEqual(result, MAX_TRIANGLE_COUNT)

    def test_preload_binary_one_over_limit_raises_without_trimesh(self):
        content = _make_binary_stl_bytes(MAX_TRIANGLE_COUNT + 1)
        with self.assertRaises(MeshTooComplexError) as ctx:
            check_mesh_complexity_preload(content)
        self.assertIn(f"{MAX_TRIANGLE_COUNT:,}", str(ctx.exception))

    def test_preload_binary_with_solid_header_under_limit(self):
        content = _make_binary_stl_bytes(500, header_text=b"solid generated by CAD exporter")
        result = check_mesh_complexity_preload(content)
        self.assertEqual(result, 500)

    def test_preload_binary_with_solid_header_over_limit(self):
        content = _make_binary_stl_bytes(MAX_TRIANGLE_COUNT + 10, header_text=b"solid CAD")
        with self.assertRaises(MeshTooComplexError) as ctx:
            check_mesh_complexity_preload(content)
        self.assertIn(f"{MAX_TRIANGLE_COUNT:,}", str(ctx.exception))

    def test_preload_ascii_under_limit(self):
        content = _make_ascii_stl_bytes(5)
        result = check_mesh_complexity_preload(content)
        self.assertEqual(result, 5)

    def test_preload_ascii_over_limit_aborts_streaming(self):
        content = _make_ascii_stl_bytes(25)
        with self.assertRaises(MeshTooComplexError) as ctx:
            check_mesh_complexity_preload(content, max_triangles=20)
        self.assertIn("20", str(ctx.exception))

    def test_preload_empty_file_raises_value_error(self):
        with self.assertRaises(ValueError):
            check_mesh_complexity_preload(b"")

    def test_load_mesh_bypasses_trimesh_load_for_oversized_mesh(self):
        # Create a synthetic multi-million-triangle STL (84 bytes, well under 50MB)
        content = _make_binary_stl_bytes(3_500_000)
        fd, tmp = tempfile.mkstemp(suffix=".stl")
        try:
            with os.fdopen(fd, "wb") as f:
                f.write(content)

            with patch("trimesh.load") as mock_load:
                with self.assertRaises(MeshTooComplexError) as ctx:
                    load_mesh(tmp)
                # CRITICAL: Verify trimesh.load was never called!
                mock_load.assert_not_called()
            self.assertIn("3,500,000", str(ctx.exception))
        finally:
            if os.path.exists(tmp):
                os.remove(tmp)

    def test_load_mesh_loads_and_validates_normal_mesh(self):
        box = trimesh.creation.box(extents=[10, 10, 10])
        fd, tmp = tempfile.mkstemp(suffix=".stl")
        os.close(fd)
        box.export(tmp)
        try:
            loaded = load_mesh(tmp)
            self.assertIsNotNone(loaded)
            self.assertEqual(len(loaded.faces), 12)
        finally:
            if os.path.exists(tmp):
                os.remove(tmp)


class TestSlicerApiPreloadGate(unittest.TestCase):
    def test_api_rejects_oversized_mesh_cleanly_and_stays_alive(self):
        from fastapi.testclient import TestClient
        from main import app

        client = TestClient(app)

        # 1. Post synthetic 3.5M-triangle binary STL under 50MB byte cap
        oversized_content = _make_binary_stl_bytes(3_500_000)
        resp = client.post(
            "/analyze",
            files={"file": ("huge_model.stl", oversized_content, "application/octet-stream")},
        )
        # Slicer API returns clean 422
        self.assertEqual(resp.status_code, 422)
        self.assertIn("3,500,000", resp.json()["detail"])

        # 2. Subsequent normal request succeeds without service crash or hang
        box = trimesh.creation.box(extents=[10, 10, 10])
        fd, tmp = tempfile.mkstemp(suffix=".stl")
        os.close(fd)
        box.export(tmp)
        try:
            with open(tmp, "rb") as f:
                box_bytes = f.read()

            with patch("main.slice_object") as mock_slice:
                mock_slice.return_value = {
                    "gcodePath": "dummy.gcode",
                    "logOutput": "Print time: 100\nFilament used: 50\n",
                }
                with patch("main.parse_print_statistics") as mock_stats:
                    mock_stats.return_value = {
                        "printTimeSeconds": 100.0,
                        "filamentGrams": 1.2,
                        "filamentMeters": 0.5,
                        "filamentVolumeMm3": 50.0,
                        "massGrams": 1.2,
                        "layers": 50,
                        "supportVolumeMm3": 0.0,
                        "infillVolumeMm3": 25.0,
                        "shellVolumeMm3": 25.0,
                    }
                    resp2 = client.post(
                        "/analyze",
                        files={"file": ("box.stl", box_bytes, "application/octet-stream")},
                    )
                    self.assertEqual(resp2.status_code, 200)
                    self.assertEqual(resp2.json()["geometry"]["triangleCount"], 12)
        finally:
            if os.path.exists(tmp):
                os.remove(tmp)

class TestSupportComplexityShadowMetric(unittest.TestCase):
    def test_small_watertight_mesh_passes(self):
        mesh = trimesh.creation.box(extents=[10, 10, 10])
        geometry = {"triangleCount": len(mesh.faces), "isManifold": True}
        check_slicing_feasibility(geometry, support_enabled=True, mesh=mesh)
        
    def test_watertight_support_heavy_mesh_is_shadow_logged_not_rejected(self):
        # Issue #232 regression test. Logged through "uvicorn", the logger the
        # service configures: a logger of its own was never configured, so the
        # line never reached Cloud Run (patching getLogger hid that).
        import numpy as np

        mesh = trimesh.creation.icosphere(subdivisions=5, radius=40)
        # Add noise to make it highly organic/fragmented boundary
        np.random.seed(42)
        mesh.vertices += np.random.normal(0, 1.0, mesh.vertices.shape)
        geometry = {"triangleCount": len(mesh.faces), "isManifold": True}

        with self.assertLogs("uvicorn", level="INFO") as logs:
            # Must not raise MeshTooComplexError
            check_slicing_feasibility(geometry, support_enabled=True, mesh=mesh)

        (line,) = [m for m in logs.output if "support_complexity_shadow_metric" in m]
        # Values are formatted into the message (the log format drops `extra`).
        boundary_edges = int(line.split("boundary_edges=")[1].split()[0])
        self.assertGreater(boundary_edges, 10000)

    def test_a_part_with_little_overhang_skips_the_adjacency_map(self):
        # face_adjacency is costly on large meshes and ran for every
        # support-enabled slice; a part this far below min_overhang_faces
        # can't be flagged, so it is skipped (PR #460 review, 2026-10-27).
        mesh = trimesh.creation.box(extents=[10, 10, 10])
        with patch.object(type(mesh), "face_adjacency", new_callable=lambda: property(
                lambda self: (_ for _ in ()).throw(AssertionError("face_adjacency computed")))):
            analysis = analyze_support_complexity(mesh, support_enabled=True)
        self.assertEqual(analysis["decision"], "allow")
        self.assertEqual(analysis["overhang_boundary_edge_count"], 0)

    def test_geometry_logs_reach_the_configured_logger(self):
        import geometry
        self.assertEqual(geometry.logger.name, "uvicorn")

    def test_smooth_watertight_mesh_passes(self):
        # A 20k triangle smooth sphere should pass even with supports enabled
        mesh = trimesh.creation.icosphere(subdivisions=5, radius=40)
        geometry = {"triangleCount": len(mesh.faces), "isManifold": True}
        
        check_slicing_feasibility(geometry, support_enabled=True, mesh=mesh)

    def test_large_non_watertight_mesh_rejects(self):
        geometry = {"triangleCount": NON_WATERTIGHT_TRIANGLE_LIMIT + 1, "isManifold": False}
        with self.assertRaises(MeshTooComplexError):
            check_slicing_feasibility(geometry)
            
    def test_max_triangle_count_rejects(self):
        geometry = {"triangleCount": MAX_TRIANGLE_COUNT + 1, "isManifold": True}
        with self.assertRaises(MeshTooComplexError):
            check_slicing_feasibility(geometry)

    def test_support_disabled_allows_complex_mesh(self):
        import numpy as np
        mesh = trimesh.creation.icosphere(subdivisions=4, radius=40)
        np.random.seed(42)
        mesh.vertices += np.random.normal(0, 1.0, mesh.vertices.shape)
        geometry = {"triangleCount": len(mesh.faces), "isManifold": True}
        
        # With support_enabled=False, the support complexity check is skipped
        check_slicing_feasibility(geometry, support_enabled=False, mesh=mesh)


class TestMeshDiagnostics(unittest.TestCase):
    def test_watertight_box(self):
        m = trimesh.creation.box(extents=[10, 10, 10])
        diag = inspect_mesh_diagnostics(m)
        self.assertEqual(diag["triangleCount"], 12)
        self.assertEqual(diag["uniqueEdgeCount"], 18)
        self.assertEqual(diag["openEdgeCount"], 0)
        self.assertEqual(diag["openEdgeRatio"], 0.0)
        self.assertEqual(diag["nonManifoldEdgeCount"], 0)
        self.assertEqual(diag["bodyCount"], 1)
        self.assertTrue(diag["isWatertight"])

    def test_open_mesh_boundary_edges(self):
        m = trimesh.creation.box(extents=[10, 10, 10])
        m.faces = m.faces[:-1]  # remove 1 triangle
        diag = inspect_mesh_diagnostics(m)
        self.assertEqual(diag["triangleCount"], 11)
        self.assertEqual(diag["openEdgeCount"], 3)
        self.assertGreater(diag["openEdgeRatio"], 0.0)
        self.assertEqual(diag["nonManifoldEdgeCount"], 0)
        self.assertFalse(diag["isWatertight"])

    def test_non_manifold_edges(self):
        import numpy as np
        verts = np.array([[0, 0, 0], [1, 0, 0], [0, 1, 0], [0, -1, 0], [0, 0, 1]], dtype=float)
        faces = np.array([[0, 1, 2], [0, 1, 3], [0, 1, 4]])
        m = trimesh.Trimesh(vertices=verts, faces=faces)
        diag = inspect_mesh_diagnostics(m)
        self.assertEqual(diag["triangleCount"], 3)
        self.assertEqual(diag["nonManifoldEdgeCount"], 1)
        self.assertEqual(diag["openEdgeCount"], 6)
        self.assertFalse(diag["isWatertight"])

    def test_empty_mesh(self):
        m = trimesh.Trimesh()
        diag = inspect_mesh_diagnostics(m)
        self.assertEqual(diag["triangleCount"], 0)
        self.assertEqual(diag["uniqueEdgeCount"], 0)
        self.assertEqual(diag["openEdgeCount"], 0)
        self.assertEqual(diag["openEdgeRatio"], 0.0)
        self.assertEqual(diag["nonManifoldEdgeCount"], 0)
        self.assertFalse(diag["isWatertight"])

    def test_feasibility_gate_with_mesh_diagnostics(self):
        m = trimesh.creation.box(extents=[10, 10, 10])
        m.faces = m.faces[:-1]
        # Should not raise for small open mesh, and logs diagnostics safely
        check_slicing_feasibility({"triangleCount": 11, "isManifold": False}, mesh=m)


class TestBoundedRepair(unittest.TestCase):
    def test_flag_enabled_by_default(self):
        self.assertTrue(ENABLE_MESH_BOUNDED_REPAIR)

    def test_watertight_mesh_returns_itself(self):
        m = trimesh.creation.box(extents=[10, 10, 10])
        repaired = attempt_bounded_repair(m)
        self.assertIs(repaired, m)

    def test_eligible_mesh_repairs_to_watertight(self):
        # 20k-triangle sphere with 1 face removed has ratio < 0.001
        m = trimesh.creation.icosphere(subdivisions=5)
        orig_vol = float(m.volume)
        orig_ext = list(m.extents)
        m.faces = m.faces[:-1]
        self.assertFalse(m.is_watertight)

        repaired = attempt_bounded_repair(m, force=True)
        self.assertIsNotNone(repaired)
        self.assertTrue(repaired.is_watertight)
        # Verify delta invariants
        self.assertLessEqual(
            max(relative_delta(repaired.extents[i], orig_ext[i]) for i in range(3)),
            MAX_BBOX_DELTA_RATIO,
        )
        self.assertLessEqual(
            relative_delta(float(repaired.volume), orig_vol),
            MAX_VOLUME_DELTA_RATIO,
        )

    def test_non_manifold_mesh_rejected(self):
        import numpy as np
        verts = np.array([[0, 0, 0], [1, 0, 0], [0, 1, 0], [0, -1, 0], [0, 0, 1]], dtype=float)
        faces = np.array([[0, 1, 2], [0, 1, 3], [0, 1, 4]])
        m = trimesh.Trimesh(vertices=verts, faces=faces)
        self.assertIsNone(attempt_bounded_repair(m, force=True))

    def test_excessive_open_edges_rejected(self):
        # Box has 12 faces, removing 1 leaves 3 open edges out of 18 (ratio = 0.166 > 0.001)
        m = trimesh.creation.box(extents=[10, 10, 10])
        m.faces = m.faces[:-1]
        self.assertIsNone(attempt_bounded_repair(m, force=True))

    def test_multi_component_mesh_rejected(self):
        b1 = trimesh.creation.box(extents=[10, 10, 10])
        b2 = trimesh.creation.box(extents=[10, 10, 10])
        b2.apply_translation([30, 0, 0])
        two = trimesh.util.concatenate([b1, b2])
        two.faces = two.faces[:-1]  # make open
        self.assertIsNone(attempt_bounded_repair(two, force=True))


class TestSupportComplexityPreGate(unittest.TestCase):
    """
    Issue #232 unit tests: support-complexity guard and feasibility checks.
    Covers all 11 required geometry signals, decision policies, and configuration paths.
    """

    def test_supports_disabled_allows_complex_mesh(self):
        """1. Supports disabled: no support complexity rejection, no misleading decision."""
        import numpy as np
        mesh = trimesh.creation.icosphere(subdivisions=6, radius=40)
        np.random.seed(42)
        mesh.vertices += np.random.normal(0, 1.0, mesh.vertices.shape)
        geometry = {"triangleCount": len(mesh.faces), "isManifold": True}

        # analyze_support_complexity returns decision='allow' and score 0.0 when support_enabled=False
        analysis = analyze_support_complexity(mesh, support_enabled=False, mode="enforce")
        self.assertEqual(analysis["decision"], "allow")
        self.assertEqual(analysis["complexity_score"], 0.0)
        self.assertIn("bypassed", analysis["reason"])

        # Feasibility check passes even in enforce mode
        check_slicing_feasibility(geometry, support_enabled=False, mesh=mesh, mode="enforce")

    def test_smooth_low_complexity_mesh_allowed(self):
        """2. Smooth low-complexity mesh: allowed."""
        mesh = trimesh.creation.icosphere(subdivisions=3, radius=40)
        geometry = {"triangleCount": len(mesh.faces), "isManifold": True}
        analysis = analyze_support_complexity(mesh, support_enabled=True, mode="enforce")
        self.assertEqual(analysis["decision"], "allow")
        self.assertLess(analysis["complexity_score"], 10.0)
        check_slicing_feasibility(geometry, support_enabled=True, mesh=mesh, mode="enforce")

    def test_watertight_ordinary_mesh_with_supports_allowed(self):
        """3. Watertight ordinary mesh with supports: allowed."""
        mesh = trimesh.creation.icosphere(subdivisions=5, radius=40)
        geometry = {"triangleCount": len(mesh.faces), "isManifold": True}
        analysis = analyze_support_complexity(mesh, support_enabled=True, mode="enforce")
        self.assertEqual(analysis["decision"], "allow")
        self.assertLess(analysis["complexity_score"], 100.0)
        check_slicing_feasibility(geometry, support_enabled=True, mesh=mesh, mode="enforce")

    def test_non_watertight_mesh_above_limit_still_rejects(self):
        """4. Non-watertight mesh above limit: existing rejection behavior preserved."""
        geometry = {"triangleCount": NON_WATERTIGHT_TRIANGLE_LIMIT + 1, "isManifold": False}
        with self.assertRaises(MeshTooComplexError) as ctx:
            check_slicing_feasibility(geometry)
        self.assertIn("not watertight", str(ctx.exception))

    def test_hard_triangle_ceiling_still_rejects(self):
        """5. Hard triangle ceiling: existing rejection behavior preserved."""
        geometry = {"triangleCount": MAX_TRIANGLE_COUNT + 1, "isManifold": True}
        with self.assertRaises(MeshTooComplexError) as ctx:
            check_slicing_feasibility(geometry)
        self.assertIn("3,000,000", str(ctx.exception))

    def test_noisy_organic_support_heavy_mesh_produces_high_confidence_risky_decision(self):
        """6. Noisy/organic support-heavy mesh (the incident mesh): metrics and high-confidence decision."""
        import numpy as np
        mesh = trimesh.creation.icosphere(subdivisions=6, radius=40)
        np.random.seed(42)
        mesh.vertices += np.random.normal(0, 1.0, mesh.vertices.shape)
        geometry = {"triangleCount": len(mesh.faces), "isManifold": True}

        # In shadow mode, analysis flags risky decision but check_slicing_feasibility does not raise
        analysis_shadow = analyze_support_complexity(mesh, support_enabled=True, mode="shadow")
        self.assertEqual(analysis_shadow["decision"], "provisional")
        self.assertGreaterEqual(analysis_shadow["complexity_score"], 5000.0)
        self.assertGreaterEqual(analysis_shadow["overhang_face_count"], 10000)
        self.assertGreaterEqual(analysis_shadow["overhang_boundary_edge_count"], 15000)
        self.assertGreaterEqual(analysis_shadow["roughness_or_boundary_density"], 0.8)
        self.assertGreater(analysis_shadow["overhang_area_mm2"], 0.0)
        self.assertGreater(analysis_shadow["overhang_area_ratio"], 0.0)

        # Shadow mode does not raise
        result = check_slicing_feasibility(geometry, support_enabled=True, mesh=mesh, mode="shadow")
        self.assertIsNotNone(result)

        # Provisional mode raises SupportComplexityError with TOO_COMPLEX_MESSAGE
        with self.assertRaises(SupportComplexityError) as ctx:
            check_slicing_feasibility(geometry, support_enabled=True, mesh=mesh, mode="provisional")
        self.assertIn("needs a manual review", str(ctx.exception))
        self.assertEqual(ctx.exception.analysis["decision"], "provisional")

        # Enforce mode also raises SupportComplexityError
        with self.assertRaises(SupportComplexityError) as ctx_enforce:
            check_slicing_feasibility(geometry, support_enabled=True, mesh=mesh, mode="enforce")
        self.assertEqual(ctx_enforce.exception.analysis["decision"], "provisional")

    def test_rotation_changes_overhang_metrics(self):
        """7. Rotation: effective rotation changes overhang metrics using slicer convention."""
        import numpy as np
        # Half-sphere or cylinder oriented along Z: bottom has overhang, top does not
        cylinder = trimesh.creation.cylinder(radius=20, height=40, sections=64)
        # Unrotated cylinder has flat bottom facing -Z
        analysis_base = analyze_support_complexity(cylinder, support_enabled=True, rotation_x_deg=0.0)
        # Rotated 90 degrees puts curved side down
        analysis_rot = analyze_support_complexity(cylinder, support_enabled=True, rotation_x_deg=90.0)

        self.assertNotEqual(analysis_base["overhang_face_count"], analysis_rot["overhang_face_count"])
        self.assertEqual(analysis_rot["rotation"], [90.0, 0.0, 0.0])

    def test_tessellation_normalization_does_not_falsely_reject_dense_smooth_mesh(self):
        """8. Tessellation normalization: increasing triangle density on a smooth shape does not reject."""
        # 81,920-triangle smooth sphere
        mesh = trimesh.creation.icosphere(subdivisions=6, radius=40)
        geometry = {"triangleCount": len(mesh.faces), "isManifold": True}
        analysis = analyze_support_complexity(mesh, support_enabled=True, mode="enforce")

        # Smooth sphere has very low boundary roughness (< 0.05) and low score (< 100), far below 5000
        self.assertEqual(analysis["decision"], "allow")
        self.assertLess(analysis["roughness_or_boundary_density"], 0.1)
        self.assertLess(analysis["complexity_score"], 100.0)
        check_slicing_feasibility(geometry, support_enabled=True, mesh=mesh, mode="enforce")

    def test_legitimate_complex_geometry_allowed(self):
        """9. Legitimate complex geometry: large multi-face planar overhangs are allowed."""
        # A 20k-triangle smooth mesh with planar features has contiguous overhang patches with low roughness
        mesh = trimesh.creation.icosphere(subdivisions=5, radius=40)
        geometry = {"triangleCount": len(mesh.faces), "isManifold": True}
        analysis = analyze_support_complexity(mesh, support_enabled=True, mode="enforce")
        self.assertEqual(analysis["decision"], "allow")
        self.assertLess(analysis["roughness_or_boundary_density"], 0.2)

    def test_degenerate_or_empty_mesh_handling(self):
        """10. Degenerate/empty mesh: handled safely without crashing."""
        # None mesh
        analysis_none = analyze_support_complexity(None, support_enabled=True)
        self.assertEqual(analysis_none["decision"], "allow")
        self.assertEqual(analysis_none["triangle_count"], 0)

        # Empty Trimesh
        empty_mesh = trimesh.Trimesh()
        analysis_empty = analyze_support_complexity(empty_mesh, support_enabled=True)
        self.assertEqual(analysis_empty["decision"], "allow")
        self.assertEqual(analysis_empty["triangle_count"], 0)

        # load_mesh rejects empty file
        fd, empty_stl = tempfile.mkstemp(suffix=".stl")
        os.close(fd)
        try:
            with self.assertRaises(ValueError):
                load_mesh(empty_stl)
        finally:
            if os.path.exists(empty_stl):
                os.remove(empty_stl)

    def test_environment_configuration_parsing(self):
        """11. Environment configuration: safely parses overrides and handles invalid inputs."""
        # Mode parsing
        self.assertEqual(parse_support_complexity_mode("shadow"), "shadow")
        self.assertEqual(parse_support_complexity_mode("PROVISIONAL"), "provisional")
        self.assertEqual(parse_support_complexity_mode("enforce"), "enforce")
        self.assertEqual(parse_support_complexity_mode("invalid_mode"), "shadow")
        self.assertEqual(parse_support_complexity_mode(""), "shadow")

        # Threshold parsing with defaults and fallbacks
        with patch.dict(os.environ, {
            "SUPPORT_COMPLEXITY_MODE": "provisional",
            "SUPPORT_COMPLEXITY_SCORE_THRESHOLD": "6000.5",
            "SUPPORT_COMPLEXITY_MIN_TRIANGLES": "50000",
            "SUPPORT_COMPLEXITY_MIN_OVERHANG_FACES": "12000",
            "SUPPORT_COMPLEXITY_MIN_BOUNDARY_EDGES": "18000",
            "SUPPORT_COMPLEXITY_MIN_ROUGHNESS": "0.95",
            "SUPPORT_COMPLEXITY_HARD_REJECT_THRESHOLD": "15000.0",
        }):
            cfg = parse_support_complexity_config()
            self.assertEqual(cfg["mode"], "provisional")
            self.assertEqual(cfg["score_threshold"], 6000.5)
            self.assertEqual(cfg["min_triangles"], 50000)
            self.assertEqual(cfg["min_overhang_faces"], 12000)
            self.assertEqual(cfg["min_boundary_edges"], 18000)
            self.assertEqual(cfg["min_roughness"], 0.95)
            self.assertEqual(cfg["hard_reject_threshold"], 15000.0)

        # Invalid/negative environment values safely fall back to defaults
        with patch.dict(os.environ, {
            "SUPPORT_COMPLEXITY_MODE": "bad_mode",
            "SUPPORT_COMPLEXITY_SCORE_THRESHOLD": "not_a_number",
            "SUPPORT_COMPLEXITY_MIN_TRIANGLES": "-100",
            "SUPPORT_COMPLEXITY_MIN_ROUGHNESS": "invalid",
        }):
            cfg_fallback = parse_support_complexity_config()
            self.assertEqual(cfg_fallback["mode"], "shadow")
            self.assertEqual(cfg_fallback["score_threshold"], 5000.0)
            self.assertEqual(cfg_fallback["min_triangles"], 40000)
            self.assertEqual(cfg_fallback["min_roughness"], 0.8)


if __name__ == "__main__":
    unittest.main()


