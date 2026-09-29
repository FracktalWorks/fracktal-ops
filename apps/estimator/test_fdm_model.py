"""
FDM cost-model unit tests — the individual mechanisms, on shapes whose
answer can be worked out by hand. The corpus suite checks the whole thing
against CuraEngine; this one checks that each amendment in research §7.2 is
actually implemented rather than merely intended.
"""

from __future__ import annotations

import math
import unittest

import corpus
from corpus_settings import BENCHMARK_MACHINE, BENCHMARK_MATERIAL, BENCHMARK_PARAMETERS
from fdm_model import estimate_fdm
from kinematics import char_line_len, lines_time, loop_time, poly_time
from sections import compute_layer_profile, layer_heights
from settings import INFILL_PATTERN_MULTIPLIER, build_fdm_settings
from support_model import compute_support


def make_settings(**param_overrides):
    params = dict(BENCHMARK_PARAMETERS)
    params.update(param_overrides)
    machine = dict(BENCHMARK_MACHINE)
    return build_fdm_settings(params, machine, dict(BENCHMARK_MATERIAL))


def run(name: str, **param_overrides):
    s = make_settings(**param_overrides)
    m = corpus.build(name)
    zs = layer_heights(float(m.extents[2]), s.layer_h, s.initial_layer_h)
    profile = compute_layer_profile(m, zs)
    return estimate_fdm(profile, s, mesh_volume_mm3=abs(float(m.volume))), s, m


class Kinematics(unittest.TestCase):
    def test_a_long_segment_approaches_nominal_speed(self):
        t = poly_time([10_000.0], 60.0, [60.0], [60.0], 1000.0)
        self.assertAlmostEqual(t, 10_000.0 / 60.0, places=3)

    def test_a_short_segment_never_reaches_nominal_speed(self):
        """Research §5.1: a 1 mm segment at v=60 averages far below 60."""
        t = poly_time([1.0], 60.0, [10.0], [10.0], 3000.0)
        self.assertGreater(1.0 / t, 20.0)
        self.assertLess(1.0 / t, 45.0)

    def test_acceleration_de_rating_is_monotonic_in_length(self):
        speeds = [
            L / poly_time([L], 60.0, [10.0], [10.0], 3000.0) for L in (1, 5, 20, 100)
        ]
        self.assertEqual(speeds, sorted(speeds))

    def test_loop_time_slows_at_sharp_corners(self):
        square = [(0, 0), (20, 0), (20, 20), (0, 20), (0, 0)]
        # Same perimeter, no corners to speak of: a 256-gon of equal perimeter.
        n, per = 256, 80.0
        r = per / (2 * n * math.sin(math.pi / n))
        circle = [
            (r * math.cos(2 * math.pi * i / n), r * math.sin(2 * math.pi * i / n))
            for i in range(n + 1)
        ]
        self.assertGreater(
            loop_time(square, 60.0, 1000.0, 20.0),
            loop_time(circle, 60.0, 1000.0, 20.0),
        )

    def test_lines_time_handles_degenerate_input(self):
        self.assertEqual(lines_time(0.0, 5, 60.0, 1000.0, 20.0), 0.0)
        self.assertEqual(lines_time(10.0, 0, 60.0, 1000.0, 20.0), 0.0)

    def test_char_line_len_thin_strip_vs_compact(self):
        # A 2 x 100 strip: mean hatch line should be about the strip width.
        strip = char_line_len(200.0, 2 * (2 + 100), 0.4)
        self.assertLess(strip, 5.0)
        # A 100 x 100 square: about 0.7*sqrt(A).
        square = char_line_len(10_000.0, 400.0, 0.4)
        self.assertAlmostEqual(square, 0.7 * 100.0, delta=1.0)


class InfillArithmetic(unittest.TestCase):
    def test_line_distance_follows_curas_formula(self):
        s = make_settings(infillPercent=20, infillPattern="grid", lineWidthMm=0.4)
        self.assertAlmostEqual(s.infill_line_distance, 4.0)
        self.assertAlmostEqual(s.infill_dirs, 2.0)

    def test_every_pattern_extrudes_the_requested_density(self):
        """Amendment 3: Cura's multipliers make material pattern-exact — the
        hatch of ANY pattern must deposit `density x area`."""
        for pattern in INFILL_PATTERN_MULTIPLIER:
            s = make_settings(infillPercent=25, infillPattern=pattern, lineWidthMm=0.4)
            if s.infill_line_distance == 0:
                continue
            area = 1000.0
            deposited = area * s.infill_dirs / s.infill_line_distance * s.line_width
            self.assertAlmostEqual(deposited / area, 0.25, places=6, msg=pattern)

    def test_zero_infill_does_not_divide_by_zero(self):
        s = make_settings(infillPercent=0)
        self.assertEqual(s.infill_line_distance, 0.0)
        res, _, _ = run("cube_20", infillPercent=0)
        self.assertEqual(res.volume_infill_mm3, 0.0)
        self.assertGreater(res.print_time_s, 0.0)

    def test_more_infill_costs_more_material_and_time(self):
        low, _, _ = run("solid_block_60x40x20", infillPercent=10)
        high, _, _ = run("solid_block_60x40x20", infillPercent=60)
        self.assertGreater(high.volume_infill_mm3, low.volume_infill_mm3 * 2)
        self.assertGreater(high.print_time_s, low.print_time_s)


class WallBand(unittest.TestCase):
    def test_wall_material_is_the_band_area_not_loop_length(self):
        """Amendment 7: on a wall thinner than `walls x lineWidth`, loop
        length x line width under-counts. The band must account for the whole
        wall."""
        res, s, m = run("cup_d60_h70_w1.2")
        # The cup is 1.2 mm walled with 2 x 0.4 mm walls configured, so almost
        # all of its material is wall band.
        self.assertGreater(res.volume_wall_mm3 / res.part_volume_mm3, 0.75)
        naive = (res.length_wall_outer_mm + res.length_wall_inner_mm) * s.line_width * s.layer_h
        self.assertGreater(res.volume_wall_mm3, naive)

    def test_more_walls_costs_more_wall_material(self):
        two, _, _ = run("hollow_box_80x60x40_w2", wallCount=2)
        three, _, _ = run("hollow_box_80x60x40_w2", wallCount=3)
        self.assertGreater(three.volume_wall_mm3, two.volume_wall_mm3)


class CoolingFloor(unittest.TestCase):
    def test_min_layer_time_slows_a_tiny_part(self):
        """Amendment 6: the cooling floor is the top cause of error on small
        parts. An 8 mm cube's layers are far below the 6 s floor."""
        res, _, _ = run("tiny_cube_8")
        self.assertGreater(res.time_cooling_floor_s, 0.0)
        # Without the floor the 8 mm cube would print in well under 100 s.
        self.assertGreater(res.print_time_s, 200.0)

    def test_a_large_part_is_not_floored(self):
        res, _, _ = run("big_block_180x120x40")
        self.assertEqual(res.time_cooling_floor_s, 0.0)

    def test_floor_respects_cool_min_speed(self):
        """Cura never slows below `cool_min_speed`, so the floor cannot make
        a layer arbitrarily long."""
        fast, _, _ = run("tiny_cube_8")
        machine = dict(BENCHMARK_MACHINE)
        machine["minLayerTimeS"] = 600  # absurd
        params = dict(BENCHMARK_PARAMETERS)
        s = build_fdm_settings(params, machine, dict(BENCHMARK_MATERIAL))
        m = corpus.build("tiny_cube_8")
        zs = layer_heights(8.0, s.layer_h, s.initial_layer_h)
        res = estimate_fdm(compute_layer_profile(m, zs), s)
        # 40 layers x 600 s would be 24,000 s; the min-speed clamp stops that.
        self.assertLess(res.print_time_s, 24_000.0)
        self.assertGreater(res.print_time_s, fast.print_time_s)


class SelfCheck(unittest.TestCase):
    def test_hundred_percent_infill_converges_to_mesh_volume(self):
        """ESTIMATION-ENGINE §3.3 / amendment 4. FC-5's acceptance line is
        'within 2 % of mesh volume'."""
        for name in ("cube_20", "solid_block_60x40x20", "cylinder_d40_h60"):
            res, _, m = run(name, infillPercent=100)
            ratio = res.section_volume_mm3 / abs(float(m.volume))
            self.assertAlmostEqual(ratio, 1.0, delta=0.02, msg=f"{name}: {ratio:.4f}")

    def test_extruded_volume_approaches_mesh_volume_at_full_infill(self):
        res, _, m = run("solid_block_60x40x20", infillPercent=100, adhesionType="none")
        ratio = res.part_volume_mm3 / abs(float(m.volume))
        self.assertAlmostEqual(ratio, 1.0, delta=0.05, msg=f"{ratio:.4f}")

    def test_warning_when_the_profile_disagrees_with_the_mesh(self):
        s = make_settings()
        m = corpus.build("cube_20")
        zs = layer_heights(20.0, s.layer_h, s.initial_layer_h)
        res = estimate_fdm(compute_layer_profile(m, zs), s, mesh_volume_mm3=99_999.0)
        self.assertTrue(any("cross-section volume" in w for w in res.warnings))


class Parameterisation(unittest.TestCase):
    """Every field must be a real input — the prototype's hardcoded `P` dict
    is the anti-pattern this replaces."""

    def test_layer_height_changes_the_layer_count(self):
        coarse, _, _ = run("cube_20", layerHeightMm=0.3, initialLayerHeightMm=0.3)
        fine, _, _ = run("cube_20", layerHeightMm=0.1, initialLayerHeightMm=0.3)
        self.assertGreater(fine.layers, coarse.layers * 2)
        self.assertGreater(fine.print_time_s, coarse.print_time_s)

    def test_material_speed_multiplier_changes_the_time_not_the_mass(self):
        s_fast = build_fdm_settings(dict(BENCHMARK_PARAMETERS), dict(BENCHMARK_MACHINE),
                                    {**BENCHMARK_MATERIAL, "speedMultiplier": 1.0})
        s_slow = build_fdm_settings(dict(BENCHMARK_PARAMETERS), dict(BENCHMARK_MACHINE),
                                    {**BENCHMARK_MATERIAL, "speedMultiplier": 0.5})
        m = corpus.build("cube_20")
        zs = layer_heights(20.0, 0.2, 0.3)
        profile = compute_layer_profile(m, zs)
        fast = estimate_fdm(profile, s_fast)
        slow = estimate_fdm(profile, s_slow)
        self.assertGreater(slow.print_time_s, fast.print_time_s * 1.3)
        self.assertAlmostEqual(slow.part_volume_mm3, fast.part_volume_mm3, places=6)

    def test_machine_speeds_are_read(self):
        machine = dict(BENCHMARK_MACHINE)
        machine["speeds"] = {**machine["speeds"], "wall": 15, "innerWall": 15,
                             "skin": 15, "infill": 15}
        s = build_fdm_settings(dict(BENCHMARK_PARAMETERS), machine, dict(BENCHMARK_MATERIAL))
        m = corpus.build("cube_20")
        profile = compute_layer_profile(m, layer_heights(20.0, 0.2, 0.3))
        slow = estimate_fdm(profile, s)
        fast = estimate_fdm(profile, make_settings())
        self.assertGreater(slow.print_time_s, fast.print_time_s)

    def test_startup_time_is_added(self):
        machine = {**BENCHMARK_MACHINE, "startupTimeS": 240}
        s = build_fdm_settings(dict(BENCHMARK_PARAMETERS), machine, dict(BENCHMARK_MATERIAL))
        profile = compute_layer_profile(corpus.build("cube_20"), layer_heights(20.0, 0.2, 0.3))
        with_startup = estimate_fdm(profile, s)
        without = estimate_fdm(profile, make_settings())
        self.assertAlmostEqual(with_startup.print_time_s - without.print_time_s, 240.0, places=3)

    def test_waste_factor_does_not_change_extruded_volume(self):
        """Waste is a material-cost multiplier applied when massing, not a
        change to what the machine extrudes."""
        s = build_fdm_settings(dict(BENCHMARK_PARAMETERS), dict(BENCHMARK_MACHINE),
                               {**BENCHMARK_MATERIAL, "wasteFactor": 0.08})
        self.assertEqual(s.waste_factor, 0.08)
        profile = compute_layer_profile(corpus.build("cube_20"), layer_heights(20.0, 0.2, 0.3))
        self.assertAlmostEqual(
            estimate_fdm(profile, s).part_volume_mm3,
            estimate_fdm(profile, make_settings()).part_volume_mm3,
            places=6,
        )

    def test_brim_costs_material_and_skirt_costs_less(self):
        brim, _, _ = run("cube_20", adhesionType="brim")
        skirt, _, _ = run("cube_20", adhesionType="skirt")
        none, _, _ = run("cube_20", adhesionType="none")
        self.assertGreater(brim.volume_adhesion_mm3, skirt.volume_adhesion_mm3)
        self.assertEqual(none.volume_adhesion_mm3, 0.0)


class Support(unittest.TestCase):
    def test_no_support_when_disabled(self):
        res, _, _ = run("l_bracket_overhang", supportEnabled=False)
        self.assertEqual(res.volume_support_mm3, 0.0)

    def test_overhang_gets_support(self):
        res, _, _ = run("l_bracket_overhang", supportEnabled=True)
        self.assertGreater(res.volume_support_mm3, 1000.0)
        self.assertGreater(res.time_support_s, 0.0)

    def test_a_part_with_no_overhang_gets_no_support(self):
        """Two real measurements: CuraEngine put ZERO support under both
        `perforated_block` and `plate_25_pegs`. The prototype's ray-cast
        model invented 983 mm3 under the pegs."""
        for name in ("perforated_block", "plate_25_pegs", "cube_20", "column_10x10x150"):
            res, _, _ = run(name, supportEnabled=True)
            self.assertEqual(res.volume_support_mm3, 0.0, msg=name)

    def test_support_never_exceeds_its_own_envelope(self):
        """Extruded support must fit in the space the structure occupies."""
        s = make_settings(supportEnabled=True)
        m = corpus.build("l_bracket_overhang")
        zs = layer_heights(50.0, s.layer_h, s.initial_layer_h)
        profile = compute_layer_profile(m, zs)
        sup = compute_support(profile.polygons, s)
        res = estimate_fdm(profile, s)
        self.assertLessEqual(res.volume_support_mm3, sup.envelope_volume_mm3 * 1.02)

    def test_support_does_not_overlap_the_model(self):
        s = make_settings(supportEnabled=True)
        m = corpus.build("l_bracket_overhang")
        zs = layer_heights(50.0, s.layer_h, s.initial_layer_h)
        profile = compute_layer_profile(m, zs)
        sup = compute_support(profile.polygons, s)
        for i, region in enumerate(sup.regions):
            if region.is_empty:
                continue
            overlap = region.intersection(profile.polygons[i]).area
            self.assertLess(overlap, 1e-6, msg=f"layer {i}")

    def test_steeper_support_angle_means_less_support(self):
        shallow, _, _ = run("sphere_d40", supportEnabled=True, supportAngleDeg=30)
        steep, _, _ = run("sphere_d40", supportEnabled=True, supportAngleDeg=70)
        self.assertGreater(shallow.volume_support_mm3, steep.volume_support_mm3)

    def test_support_density_scales_the_material(self):
        sparse, _, _ = run("l_bracket_overhang", supportEnabled=True,
                           supportDensityPercent=10)
        dense, _, _ = run("l_bracket_overhang", supportEnabled=True,
                          supportDensityPercent=40)
        self.assertGreater(dense.volume_support_mm3, sparse.volume_support_mm3 * 1.5)

    def test_tree_support_warns_that_it_is_not_modelled(self):
        res, _, _ = run("l_bracket_overhang", supportEnabled=True, supportType="tree")
        self.assertGreater(res.volume_support_mm3, 0)
        self.assertGreater(res.time_support_s, 0)
        warning_found = any("tree" in w.lower() and "exact" in w.lower() for w in res.warnings)
        self.assertTrue(warning_found, "Missing 'tree' and 'exact' warning string for exact tree modeling")


if __name__ == "__main__":
    unittest.main()
