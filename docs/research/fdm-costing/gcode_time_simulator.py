"""FC-8 prototype: firmware-level G-code print-time simulator.

Per FDM-COSTING-RESEARCH.md SS8 item 6 (optional, 2-3d): CuraEngine's own
"Print time (s):" line already comes from a Marlin-planner port
(src/timeEstimate.cpp) and is the most accurate of the three slicers
measured against a stopwatch (Manford 2022). This simulator exists to close
the LAST gap: that internal estimate uses CuraEngine's own generic
trapezoidal-planner assumptions, not the exact acceleration/junction-
deviation behaviour of the specific firmware actually running on the
machine. Re-simulating the real G-code with the machine's own real planner
constants is, per the literature review (SS6 table, "G-code post-simulators"
row), the only route below ~5% error, independent of which slicer produced
the G-code.

Algorithm: the standard look-ahead trapezoidal motion planner used by
Marlin/grbl/Smoothieware -- junction-deviation cornering (not classic XYZ
jerk; JULIA_250I's CLASSIC_JERK is off, confirmed against the real firmware
source, see JULIA_250I_CONSTANTS below), a reverse pass to cap each move's
entry velocity by how much the move can decelerate into the next junction,
a forward pass to cap each move's exit velocity by how much it can
accelerate from its entry, then a closed-form trapezoid (or triangle, if the
move is too short to reach cruise speed) time per move.

Real firmware constants below are read directly from
FracktalWorks/Julia-250i-Marlin-2's Marlin-2.1.2.1/Marlin/Configuration.h
(2026-09-25) -- not estimated, not pulled via M503 from physical hardware.
That removes FC-8's original "needs physical machine access" blocker for
the constants themselves. DEFAULT_ACCELERATION (1000 mm/s^2) independently
matches apps/slicer-service's FC-1 machine-class seed's accelerationMmS2,
which was derived from the Fracktory app's Cura-side machine_acceleration
setting -- two unrelated sources (slicer profile vs. firmware source)
agreeing is a real cross-check, not a coincidence to rely on blindly.

What's still open, and can't be closed from a repo: validating this
simulator's OUTPUT against a real stopwatch on 3 real prints (FC-8's actual
acceptance criterion) -- that needs the physical shop, not more code.

Measurement Protocol:
To properly evaluate if this simulator is required or if FC-8 should be closed:
1. Run three actual physical prints on the Julia 250i:
   - A small/simple print.
   - An approximately four-hour print.
   - A support-heavy print.
2. For each print, capture the following via the CLI tool:
   - G-code SHA-256 (computed by CLI)
   - Machine identifier, Firmware version, Material, Layer height, Nozzle diameter
   - CuraEngine quoted time (pass via `--cura-seconds`)
   - Measured duration (pass via `--measured-seconds`)
   - Start timestamp, End timestamp
   - Whether heater warm-up, homing, probing, purge lines are included
   - Pauses, filament changes, operator interventions

Measured print time definition: From the first motion command after startup/purge 
to the final completed motion command, excluding unrelated operator delays and heater warm-ups.

Acceptance / Decision Logic:
- If CuraEngine is already within 5% for all three prints -> Close FC-8.
- If simulator has consistent bias -> Use FC-7 linear calibration.
- If simulator varies by part and remains outside 5% -> Continue FC-8.
- If physical data is missing -> Insufficient measurement data (leave issue open).

Run: `python gcode_time_simulator.py <path/to/file.gcode> --json` -- pure stdlib,
no deps.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import math
import re
import sys
from dataclasses import dataclass, field
from typing import Optional, Any

# ---------------------------------------------------------------------------
# Real Julia 250i firmware constants (Marlin-2.1.2.1/Marlin/Configuration.h,
# FracktalWorks/Julia-250i-Marlin-2, read 2026-09-25). Axis order: X, Y, Z, E.
# ---------------------------------------------------------------------------
JULIA_250I_CONSTANTS = {
    "max_feedrate_mm_s": {"x": 300.0, "y": 300.0, "z": 20.0, "e": 45.0},
    "max_accel_mm_s2": {"x": 3000.0, "y": 3000.0, "z": 200.0, "e": 10000.0},
    # DEFAULT_ACCELERATION/TRAVEL/RETRACT -- the per-move-type accel actually
    # commanded (subject to the per-axis caps above via limit-by-axis below).
    "print_accel_mm_s2": 1000.0,
    "travel_accel_mm_s2": 1000.0,
    "retract_accel_mm_s2": 2000.0,
    # CLASSIC_JERK is commented out in Configuration.h -> Junction Deviation
    # mode governs XYZ cornering, not per-axis jerk. DEFAULT_EJERK stays live
    # (E is jerk-limited independent of the XYZ mode in Marlin 2.x) but this
    # v1 does not yet model E-axis jerk on its own -- see LIMITATIONS below.
    "junction_deviation_mm": 0.013,
    "e_jerk_mm_s": 5.0,
    "min_planner_speed_mm_s": 0.05,  # Marlin's own MINIMUM_PLANNER_SPEED floor
}

_MOVE_RE = re.compile(r"([A-Z])(-?[0-9]*\.?[0-9]+)")


@dataclass
class Move:
    x: float
    y: float
    z: float
    e: float
    f_mm_s: float  # feedrate for this move, mm/s (already /60 from G-code F)
    is_travel: bool  # no positive extrusion delta
    is_retract_only: bool  # E-only move (no XY/Z delta)


def parse_gcode_moves(path: str) -> list[Move]:
    """Extract the G0/G1 move sequence with absolute XYZE positions and each
    move's own commanded feedrate (F carries over from the last G-code line
    that set it, exactly as the firmware interprets it). Ignores everything
    else (comments, M-codes, arcs -- G2/G3 are rare in a Cura-sliced FDM file
    and not modelled in this v1, see LIMITATIONS)."""
    x = y = z = e = 0.0
    last_e = 0.0
    feed_mm_s = 0.0
    moves: list[Move] = []
    relative_e = False
    warnings_emitted = set()
    
    def warn_once(msg: str):
        if msg not in warnings_emitted:
            print(f"WARNING: {msg}", file=sys.stderr)
            warnings_emitted.add(msg)

    with open(path, "r", encoding="utf-8", errors="replace") as f:
        for line_num, line in enumerate(f, 1):
            line = line.split(";", 1)[0].strip()
            if not line:
                continue
            if line.startswith("M83"):
                relative_e = True
                continue
            if line.startswith("M82"):
                relative_e = False
                continue
            if line.startswith("G4"):
                warn_once(f"Dwell command (G4) found but not modelled (e.g. line {line_num})")
                continue
            if line.startswith("G2") or line.startswith("G3"):
                warn_once(f"Arc command (G2/G3) found but not modelled (e.g. line {line_num})")
                continue
            if any(line.startswith(m) for m in ["M0", "M1", "M25", "M226", "M600"]):
                warn_once(f"Firmware pause command found but not modelled (e.g. line {line_num}: {line})")
                continue
            
            if not (line.startswith("G0") or line.startswith("G1")):
                continue
            
            params = dict(_MOVE_RE.findall(line))
            nx = float(params["X"]) if "X" in params else x
            ny = float(params["Y"]) if "Y" in params else y
            nz = float(params["Z"]) if "Z" in params else z
            
            if "F" in params:
                feed_mm_s = float(params["F"]) / 60.0
            
            if feed_mm_s <= 0.0 and (nx != x or ny != y or nz != z or "E" in params):
                warn_once(f"Motion commanded before feedrate was set (line {line_num})")
            if "E" in params:
                e_val = float(params["E"])
                ne = (last_e + e_val) if relative_e else e_val
            else:
                ne = e
            dx, dy, dz, de = nx - x, ny - y, nz - z, ne - e
            has_xyz = abs(dx) > 1e-9 or abs(dy) > 1e-9 or abs(dz) > 1e-9
            if has_xyz or abs(de) > 1e-9:
                moves.append(Move(
                    x=nx, y=ny, z=nz, e=ne, f_mm_s=max(feed_mm_s, 1e-6),
                    is_travel=has_xyz and de <= 1e-9,
                    is_retract_only=(not has_xyz) and abs(de) > 1e-9,
                ))
            x, y, z, e, last_e = nx, ny, nz, ne, ne
    return moves


@dataclass
class _PlannedMove:
    distance_mm: float
    unit: tuple[float, float, float, float]  # x, y, z, e unit vector
    cruise_v: float
    accel: float


def _axis_limited_time(delta: dict[str, float], distance_mm: float, requested_v: float,
                        max_feedrate: dict[str, float]) -> float:
    """Marlin's own approach: the move's actual max velocity is capped so no
    single axis exceeds ITS max feedrate -- i.e. time = max(per-axis time,
    distance/requested_v)."""
    if distance_mm <= 1e-9:
        return 0.0
    t = distance_mm / requested_v
    for axis, d in delta.items():
        if abs(d) > 1e-9:
            axis_time = abs(d) / max_feedrate[axis]
            t = max(t, axis_time)
    return t


def _limit_accel_by_axis(unit: tuple[float, float, float, float], base_accel: float,
                          max_accel: dict[str, float]) -> float:
    """Same limit-by-axis-maximum logic Marlin applies to acceleration: an
    almost-pure-Z move (tiny XY component) can't actually hit the XY print
    acceleration if Z's own accel cap is lower, scaled by that axis's share
    of the move."""
    accel = base_accel
    for axis, u in zip(("x", "y", "z", "e"), unit):
        if abs(u) > 1e-6:
            accel = min(accel, max_accel[axis] / abs(u))
    return accel


def _junction_velocity(u1: tuple[float, float, float, float], u2: tuple[float, float, float, float],
                        accel: float, junction_deviation_mm: float,
                        cruise_v1: float, cruise_v2: float) -> float:
    """Marlin's real junction-deviation formula (planner.cpp), not classic
    jerk -- confirmed this is what JULIA_250I actually runs (CLASSIC_JERK
    off). cos_theta is the NEGATIVE dot of the two direction unit vectors so
    that continuing straight (u1==u2) maps to cos_theta=-1 (no speed loss),
    and a full reversal maps to cos_theta=+1 (stop)."""
    dot = sum(a * b for a, b in zip(u1, u2))
    cos_theta = -dot
    cos_theta = max(-1.0, min(1.0, cos_theta))
    sin_half = math.sqrt(max(0.0, (1.0 - cos_theta) / 2.0))
    cap = min(cruise_v1, cruise_v2)
    if sin_half > 1.0 - 1e-6:
        return cap  # straight-line continuation: no cornering penalty
    if sin_half < 1e-6:
        return 0.0  # sharp reversal: full stop
    r = junction_deviation_mm * sin_half / (1.0 - sin_half)
    return min(math.sqrt(accel * r), cap)


def _trapezoid_time(entry_v: float, exit_v: float, cruise_v: float, distance_mm: float, accel: float) -> float:
    if distance_mm <= 1e-9:
        return 0.0
    if accel <= 1e-9:
        return distance_mm / max(cruise_v, 1e-6)
    d_accel = max(0.0, (cruise_v ** 2 - entry_v ** 2) / (2 * accel))
    d_decel = max(0.0, (cruise_v ** 2 - exit_v ** 2) / (2 * accel))
    if d_accel + d_decel <= distance_mm:
        d_cruise = distance_mm - d_accel - d_decel
        t_accel = (cruise_v - entry_v) / accel
        t_decel = (cruise_v - exit_v) / accel
        t_cruise = d_cruise / cruise_v if cruise_v > 1e-9 else 0.0
        return t_accel + t_decel + t_cruise
    # Triangle profile: never reaches cruise_v.
    v_peak_sq = (2 * accel * distance_mm + entry_v ** 2 + exit_v ** 2) / 2.0
    v_peak = math.sqrt(max(v_peak_sq, entry_v ** 2, exit_v ** 2))
    return (v_peak - entry_v) / accel + (v_peak - exit_v) / accel


def simulate_print_time_s(moves: list[Move], constants: dict = JULIA_250I_CONSTANTS) -> float:
    """The core FC-8 estimate: total time to execute `moves` on the real
    firmware's planner (junction-deviation look-ahead, per-axis-limited
    trapezoidal accel), in seconds."""
    if not moves:
        return 0.0
    max_fr = constants["max_feedrate_mm_s"]
    max_ac = constants["max_accel_mm_s2"]
    min_v = constants["min_planner_speed_mm_s"]

    planned: list[_PlannedMove] = []
    px = py = pz = pe = 0.0
    for m in moves:
        dx, dy, dz, de = m.x - px, m.y - py, m.z - pz, m.e - pe
        distance = math.sqrt(dx * dx + dy * dy + dz * dz) or abs(de)
        if distance <= 1e-9:
            px, py, pz, pe = m.x, m.y, m.z, m.e
            continue
        unit = (dx / distance, dy / distance, dz / distance, de / distance) if not m.is_retract_only \
            else (0.0, 0.0, 0.0, 1.0 if de >= 0 else -1.0)
        delta = {"x": dx, "y": dy, "z": dz, "e": de}
        t_axis_limited = _axis_limited_time(delta, distance if not m.is_retract_only else abs(de),
                                             m.f_mm_s, max_fr)
        cruise_v = (distance if not m.is_retract_only else abs(de)) / t_axis_limited
        base_accel = (constants["retract_accel_mm_s2"] if m.is_retract_only
                       else constants["travel_accel_mm_s2"] if m.is_travel
                       else constants["print_accel_mm_s2"])
        accel = _limit_accel_by_axis(unit, base_accel, max_ac)
        planned.append(_PlannedMove(
            distance_mm=distance if not m.is_retract_only else abs(de),
            unit=unit, cruise_v=max(cruise_v, min_v), accel=max(accel, 1.0),
        ))
        px, py, pz, pe = m.x, m.y, m.z, m.e

    n = len(planned)
    if n == 0:
        return 0.0

    # Junction velocities v[0..n]: v[0] and v[n] are 0 (start/end at rest).
    v = [0.0] * (n + 1)
    for i in range(1, n):
        v[i] = _junction_velocity(
            planned[i - 1].unit, planned[i].unit, min(planned[i - 1].accel, planned[i].accel),
            constants["junction_deviation_mm"], planned[i - 1].cruise_v, planned[i].cruise_v,
        )

    # Reverse pass: cap entry velocity by feasible deceleration to the next junction.
    for i in range(n - 1, -1, -1):
        max_entry = math.sqrt(v[i + 1] ** 2 + 2 * planned[i].accel * planned[i].distance_mm)
        v[i] = min(v[i], max_entry)
    # Forward pass: cap exit velocity by feasible acceleration from entry.
    for i in range(n):
        max_exit = math.sqrt(v[i] ** 2 + 2 * planned[i].accel * planned[i].distance_mm)
        v[i + 1] = min(v[i + 1], max_exit, planned[i].cruise_v)

    total = 0.0
    for i in range(n):
        total += _trapezoid_time(v[i], v[i + 1], planned[i].cruise_v, planned[i].distance_mm, planned[i].accel)
    return total


# ---------------------------------------------------------------------------
# LIMITATIONS (v1, honest about scope -- not fixed here):
#  - E-axis jerk (DEFAULT_EJERK=5.0) is not separately enforced; retract/
#    prime moves are timed by print/retract acceleration only. Real impact
#    is small (E moves are usually short) but not zero on retract-heavy
#    parts.
#  - No G4 dwell / M-code pause time.
#  - No arc (G2/G3) support -- Cura's FDM output doesn't emit arcs by
#    default, so this is not expected to matter for our own G-code.
#  - Bed-mesh/Z-hop moves are timed the same as any other travel move; if
#    the firmware's real bed-mesh compensation changes effective Z speed
#    that's not modelled.
#  - Cooling-fan spin-up, heater wait (M109/M190) time is not counted --
#    intentional: CuraEngine's own print-time estimate excludes these too,
#    so this stays comparable to that baseline plus the planner correction.
# ---------------------------------------------------------------------------

def get_sha256(path: str) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()

def evaluate_decision_logic(reports: list[dict[str, Any]]) -> str:
    """Evaluate reports to recommend FC-8 resolution strategy."""
    valid_measurements = [r for r in reports if r.get("measured_duration_s") is not None]
    
    if len(valid_measurements) < 3:
        return "insufficient_measurement_data"
        
    all_cura_within_5_percent = True
    all_sim_within_5_percent = True
    sim_consistent_bias_high = True
    sim_consistent_bias_low = True
    cura_consistent_bias_high = True
    cura_consistent_bias_low = True
    
    for r in valid_measurements:
        measured = r["measured_duration_s"]
        
        sim_val = r["simulator_duration_s"]
        sim_err = (sim_val - measured) / measured
        if abs(sim_err) > 0.05:
            all_sim_within_5_percent = False
        if sim_err < 0:
            sim_consistent_bias_high = False
        if sim_err > 0:
            sim_consistent_bias_low = False
            
        if r.get("curaengine_duration_s") is not None:
            cura_val = r["curaengine_duration_s"]
            cura_err = (cura_val - measured) / measured
            if abs(cura_err) > 0.05:
                all_cura_within_5_percent = False
            if cura_err < 0:
                cura_consistent_bias_high = False
            if cura_err > 0:
                cura_consistent_bias_low = False
        else:
            all_cura_within_5_percent = False
            cura_consistent_bias_high = False
            cura_consistent_bias_low = False

    if all_cura_within_5_percent:
        return "close_fc8_curaengine_sufficient"
        
    if sim_consistent_bias_high or sim_consistent_bias_low or cura_consistent_bias_high or cura_consistent_bias_low:
        return "use_fc7_calibration"
        
    return "continue_fc8"

def main():
    parser = argparse.ArgumentParser(description="Firmware-level G-code print-time simulator.")
    parser.add_argument("gcode_path", nargs="*", help="Path to G-code file(s)")
    parser.add_argument("--measured-seconds", type=float, help="Actual stopwatch measurement (seconds)")
    parser.add_argument("--cura-seconds", type=float, help="CuraEngine estimated time (seconds)")
    parser.add_argument("--machine", type=str, help="Machine identifier (e.g. julia-250i)")
    parser.add_argument("--material", type=str, help="Material printed")
    parser.add_argument("--firmware", type=str, help="Firmware version/source")
    parser.add_argument("--json", action="store_true", help="Output machine-readable JSON")
    parser.add_argument("--jsonl", action="store_true", help="Output machine-readable JSON Lines (for aggregate reports)")
    args = parser.parse_args()

    if not args.gcode_path:
        parser.print_help()
        sys.exit(1)

    reports = []
    
    for path in args.gcode_path:
        sha256 = get_sha256(path)
        moves = parse_gcode_moves(path)
        sim_duration = simulate_print_time_s(moves)
        
        report = {
            "gcode_sha256": sha256,
            "parsed_moves": len(moves),
            "simulator_duration_s": sim_duration,
            "simulator_duration_human": f"{sim_duration/60:.1f} min",
        }
        
        if args.cura_seconds is not None:
            report["curaengine_duration_s"] = args.cura_seconds
            
        if args.measured_seconds is not None:
            measured = args.measured_seconds
            report["measured_duration_s"] = measured
            
            sim_err_abs = sim_duration - measured
            sim_err_pct = sim_err_abs / measured
            report["sim_error_abs_s"] = sim_err_abs
            report["sim_error_pct"] = sim_err_pct * 100.0
            report["sim_passes_5_pct"] = abs(sim_err_pct) <= 0.05
            
            if args.cura_seconds is not None:
                cura_err_abs = args.cura_seconds - measured
                cura_err_pct = cura_err_abs / measured
                report["cura_error_abs_s"] = cura_err_abs
                report["cura_error_pct"] = cura_err_pct * 100.0
                report["cura_passes_5_pct"] = abs(cura_err_pct) <= 0.05
                report["sim_vs_cura_error_abs_s"] = sim_duration - args.cura_seconds
                
        if args.machine: report["machine"] = args.machine
        if args.material: report["material"] = args.material
        if args.firmware: report["firmware"] = args.firmware
        
        reports.append(report)
        
        if args.jsonl:
            print(json.dumps(report))

    if not args.jsonl:
        if args.json:
            out = {"reports": reports}
            if len(reports) >= 3:
                out["recommendation"] = evaluate_decision_logic(reports)
            print(json.dumps(out, indent=2))
        else:
            for i, r in enumerate(reports):
                if i > 0: print("-" * 40)
                print(f"G-code SHA256: {r['gcode_sha256']}")
                print(f"Moves parsed:  {r['parsed_moves']}")
                print(f"Simulated:     {r['simulator_duration_s']:.1f}s ({r['simulator_duration_human']})")
                if "curaengine_duration_s" in r:
                    print(f"CuraEngine:    {r['curaengine_duration_s']:.1f}s")
                if "measured_duration_s" in r:
                    print(f"Measured:      {r['measured_duration_s']:.1f}s")
                    print(f"Sim Error:     {r['sim_error_abs_s']:+.1f}s ({r['sim_error_pct']:+.1f}%)")
                    print(f"Sim <= 5%:     {'PASS' if r['sim_passes_5_pct'] else 'FAIL'}")
                    if "cura_error_pct" in r:
                        print(f"Cura Error:    {r['cura_error_abs_s']:+.1f}s ({r['cura_error_pct']:+.1f}%)")
                        print(f"Sim vs Cura:   {r['sim_vs_cura_error_abs_s']:+.1f}s")
            
            if len(reports) >= 3:
                print("=" * 40)
                print(f"RECOMMENDATION: {evaluate_decision_logic(reports)}")

if __name__ == "__main__":
    main()
