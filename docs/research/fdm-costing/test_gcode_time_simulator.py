"""Unit tests for gcode_time_simulator.py -- hand-computed physics checks,
not just 'does it run'. Run with `python -m unittest test_gcode_time_simulator.py`."""
import math
import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))


from gcode_time_simulator import (
    JULIA_250I_CONSTANTS, Move, parse_gcode_moves, simulate_print_time_s, _trapezoid_time, _junction_velocity,
    get_sha256, evaluate_decision_logic
)


class TestTrapezoidTime(unittest.TestCase):
    def test_move_long_enough_to_reach_cruise_is_a_true_trapezoid(self):
        # accel=1000mm/s^2, entry=exit=0, cruise=100mm/s -> accel distance =
        # 100^2/(2*1000) = 5mm each way, 10mm total. A 100mm move has 90mm of
        # cruise. time = 100/1000 (accel) + 100/1000 (decel) + 90/100 (cruise)
        # = 0.1+0.1+0.9 = 1.1s.
        t = _trapezoid_time(entry_v=0.0, exit_v=0.0, cruise_v=100.0, distance_mm=100.0, accel=1000.0)
        self.assertAlmostEqual(t, 1.1, places=6)

    def test_short_move_never_reaches_cruise_is_a_triangle(self):
        # 1mm move, cruise=100mm/s, accel=1000: accel-only distance to 100mm/s
        # is 5mm > 1mm, so this must be a symmetric triangle profile -- half
        # the distance (0.5mm) spent accelerating, half decelerating, entry=
        # exit=0: v_peak^2 = 2*accel*(d/2) = accel*d = 1000*1 = 1000, so
        # v_peak = sqrt(1000) ~= 31.62mm/s (< 100 cruise, confirming it never
        # gets there); time = 2*v_peak/accel.
        t = _trapezoid_time(entry_v=0.0, exit_v=0.0, cruise_v=100.0, distance_mm=1.0, accel=1000.0)
        v_peak = math.sqrt(1000.0 * 1.0)
        expected = 2 * v_peak / 1000.0
        self.assertAlmostEqual(t, expected, places=6)
        # And it must take LESS time than naively assuming full cruise speed
        # the whole way (1/100 = 0.01s) is impossible here -- the triangle
        # time must be strictly greater than distance/cruise_v, since cruise
        # speed is never reached.
        self.assertGreater(t, 1.0 / 100.0)

    def test_zero_distance_is_zero_time(self):
        self.assertEqual(_trapezoid_time(0, 0, 100, 0.0, 1000.0), 0.0)


class TestJunctionVelocity(unittest.TestCase):
    def test_straight_continuation_has_no_cornering_penalty(self):
        u = (1.0, 0.0, 0.0, 0.0)
        v = _junction_velocity(u, u, accel=1000.0, junction_deviation_mm=0.013, cruise_v1=150.0, cruise_v2=150.0)
        self.assertAlmostEqual(v, 150.0, places=6)

    def test_full_reversal_forces_a_stop(self):
        u1 = (1.0, 0.0, 0.0, 0.0)
        u2 = (-1.0, 0.0, 0.0, 0.0)
        v = _junction_velocity(u1, u2, accel=1000.0, junction_deviation_mm=0.013, cruise_v1=150.0, cruise_v2=150.0)
        self.assertAlmostEqual(v, 0.0, places=6)

    def test_90_degree_corner_is_between_the_two_extremes(self):
        u1 = (1.0, 0.0, 0.0, 0.0)
        u2 = (0.0, 1.0, 0.0, 0.0)
        v = _junction_velocity(u1, u2, accel=1000.0, junction_deviation_mm=0.013, cruise_v1=150.0, cruise_v2=150.0)
        self.assertGreater(v, 0.0)
        self.assertLess(v, 150.0)

    def test_sharper_corner_slows_more_than_a_gentle_one(self):
        # 90 degrees should force a lower junction velocity than a 30-degree
        # deviation from straight -- monotonicity is the real invariant to
        # check, not one specific number.
        straight_ish = _junction_velocity(
            (1.0, 0.0, 0.0, 0.0), (math.cos(math.radians(30)), math.sin(math.radians(30)), 0.0, 0.0),
            accel=1000.0, junction_deviation_mm=0.013, cruise_v1=150.0, cruise_v2=150.0,
        )
        ninety = _junction_velocity(
            (1.0, 0.0, 0.0, 0.0), (0.0, 1.0, 0.0, 0.0),
            accel=1000.0, junction_deviation_mm=0.013, cruise_v1=150.0, cruise_v2=150.0,
        )
        self.assertGreater(straight_ish, ninety)

    def test_larger_junction_deviation_allows_faster_cornering(self):
        u1 = (1.0, 0.0, 0.0, 0.0)
        u2 = (0.0, 1.0, 0.0, 0.0)
        tight = _junction_velocity(u1, u2, accel=1000.0, junction_deviation_mm=0.005, cruise_v1=150.0, cruise_v2=150.0)
        loose = _junction_velocity(u1, u2, accel=1000.0, junction_deviation_mm=0.05, cruise_v1=150.0, cruise_v2=150.0)
        self.assertGreater(loose, tight)


class TestFullSimulation(unittest.TestCase):
    def _write(self, lines: list[str]) -> str:
        fd, path = tempfile.mkstemp(suffix=".gcode")
        with os.fdopen(fd, "w") as f:
            f.write("\n".join(lines))
        return path

    def test_single_straight_extrusion_move_matches_naive_trapezoid(self):
        # One 200mm move at F6000 (=100mm/s), starting/ending at rest (no
        # neighbouring moves) -- the simulator's answer must equal the
        # standalone trapezoid formula for the same move.
        path = self._write(["G1 X200 Y0 E10 F6000"])
        moves = parse_gcode_moves(path)
        os.remove(path)
        self.assertEqual(len(moves), 1)
        t = simulate_print_time_s(moves)
        # accel = min(print_accel=1000, x_max_accel/1=3000) = 1000
        d_accel = 100.0 ** 2 / (2 * 1000.0)
        expected = 2 * (100.0 / 1000.0) + (200.0 - 2 * d_accel) / 100.0
        self.assertAlmostEqual(t, expected, places=3)

    def test_corner_makes_two_moves_slower_than_summing_them_independently(self):
        # A 90-degree corner forces a real slowdown at the joint; the
        # corner-aware total must be LESS than or equal to the (physically
        # impossible) sum of two moves each independently starting/stopping
        # from rest, because look-ahead lets the printer carry SOME speed
        # through the corner instead of stopping completely at every vertex.
        path = self._write([
            "G1 X100 Y0 E5 F6000",
            "G1 X100 Y100 E10 F6000",
        ])
        moves = parse_gcode_moves(path)
        os.remove(path)
        combined = simulate_print_time_s(moves)

        independent = simulate_print_time_s(moves[:1]) + simulate_print_time_s(
            [Move(x=100, y=100, z=0, e=10, f_mm_s=100.0, is_travel=False, is_retract_only=False)]
        )
        self.assertLessEqual(combined, independent)

    def test_travel_move_uses_travel_not_print_acceleration(self):
        # Pure XY travel (no E delta) must use travel_accel_mm_s2, not
        # print_accel_mm_s2 -- both are 1000 for Julia 250i today so this
        # checks classification via a constants override, not the shared value.
        custom = dict(JULIA_250I_CONSTANTS)
        custom["print_accel_mm_s2"] = 1000.0
        custom["travel_accel_mm_s2"] = 4000.0  # much faster travel accel
        path = self._write(["G0 X50 Y0 F6000"])
        moves = parse_gcode_moves(path)
        os.remove(path)
        self.assertTrue(moves[0].is_travel)
        t_fast_travel = simulate_print_time_s(moves, custom)
        custom_slow = dict(custom)
        custom_slow["travel_accel_mm_s2"] = 1000.0
        t_slow_travel = simulate_print_time_s(moves, custom_slow)
        self.assertLess(t_fast_travel, t_slow_travel)

    def test_z_only_move_is_limited_by_the_low_z_max_feedrate(self):
        # Z max feedrate is 20mm/s (far below X/Y's 300) -- a pure Z move
        # requesting F6000 (100mm/s) must still be capped near 20mm/s.
        path = self._write(["G1 Z10 F6000"])
        moves = parse_gcode_moves(path)
        os.remove(path)
        t = simulate_print_time_s(moves)
        # Even ignoring accel entirely, 10mm at 20mm/s can't finish faster than 0.5s.
        self.assertGreaterEqual(t, 10.0 / 20.0 - 1e-6)

    def test_relative_e_mode_m83_is_respected(self):
        path = self._write(["M83", "G1 X10 E1 F1200", "G1 X20 E1 F1200"])
        moves = parse_gcode_moves(path)
        os.remove(path)
        self.assertAlmostEqual(moves[0].e, 1.0)
        self.assertAlmostEqual(moves[1].e, 2.0)

    def test_empty_gcode_is_zero(self):
        self.assertEqual(simulate_print_time_s([]), 0.0)


class TestDecisionLogic(unittest.TestCase):
    def test_insufficient_data(self):
        reports = [
            {"measured_duration_s": 100, "simulator_duration_s": 102, "curaengine_duration_s": 103},
            {"measured_duration_s": 200, "simulator_duration_s": 205, "curaengine_duration_s": 202}
        ]
        self.assertEqual(evaluate_decision_logic(reports), "insufficient_measurement_data")

    def test_close_fc8_curaengine_sufficient(self):
        reports = [
            {"measured_duration_s": 100, "simulator_duration_s": 102, "curaengine_duration_s": 103}, # +3%
            {"measured_duration_s": 200, "simulator_duration_s": 205, "curaengine_duration_s": 208}, # +4%
            {"measured_duration_s": 300, "simulator_duration_s": 305, "curaengine_duration_s": 290}  # -3.3%
        ]
        self.assertEqual(evaluate_decision_logic(reports), "close_fc8_curaengine_sufficient")

    def test_use_fc7_calibration(self):
        reports = [
            {"measured_duration_s": 100, "simulator_duration_s": 110, "curaengine_duration_s": 120}, # Sim +10%, Cura +20%
            {"measured_duration_s": 200, "simulator_duration_s": 220, "curaengine_duration_s": 240}, # Sim +10%, Cura +20%
            {"measured_duration_s": 300, "simulator_duration_s": 330, "curaengine_duration_s": 360}  # Sim +10%, Cura +20%
        ]
        # Sim is consistently +10% (bias high)
        self.assertEqual(evaluate_decision_logic(reports), "use_fc7_calibration")

    def test_continue_fc8(self):
        reports = [
            {"measured_duration_s": 100, "simulator_duration_s": 110, "curaengine_duration_s": 120}, # Sim +10%, Cura +20%
            {"measured_duration_s": 200, "simulator_duration_s": 180, "curaengine_duration_s": 160}, # Sim -10%, Cura -20%
            {"measured_duration_s": 300, "simulator_duration_s": 340, "curaengine_duration_s": 360}  # Sim +13%, Cura +20%
        ]
        # Mixed biases, errors > 5% -> continue FC-8
        self.assertEqual(evaluate_decision_logic(reports), "continue_fc8")

class TestSha256(unittest.TestCase):
    def test_sha256(self):
        fd, path = tempfile.mkstemp(suffix=".gcode")
        with os.fdopen(fd, "wb") as f:
            f.write(b"G1 X100")
        import hashlib
        expected = hashlib.sha256(b"G1 X100").hexdigest()
        self.assertEqual(get_sha256(path), expected)
        os.remove(path)


if __name__ == "__main__":
    unittest.main()
