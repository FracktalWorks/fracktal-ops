"""Slice ONE part through the repo's real CuraEngine pipeline; print a JSON record.
Run from apps/slicer-service with `uv run python run_one.py <stl> <supports:0|1> <out.json>`."""
import json, os, re, resource, subprocess, sys, tempfile, time
sys.path.insert(0, os.getcwd())
from cura_command import SlicerJobConfig, build_cura_command
from geometry import load_mesh, analyze_geometry_from_mesh, parse_print_statistics

stl, supports, out = sys.argv[1], sys.argv[2] == "1", sys.argv[3]
mesh = load_mesh(stl)
geo = analyze_geometry_from_mesh(mesh)
fd, gcode = tempfile.mkstemp(suffix=".gcode"); os.close(fd)
cfg = SlicerJobConfig(stl_path=stl, gcode_path=gcode, printer_id="julia_250", material_key="fracktal_pla_175",
                      quality_tier="normal", layer_height_mm=0.2, infill_percent=20.0, support_enabled=supports)
gen = build_cura_command(cfg)
# Pull the settings CuraEngine will ACTUALLY use out of the flattened printer def (default_value only —
# CuraEngine never evaluates python 'value' formulas headless).
flat = json.load(open(gen.machine_definition_path if False else gen.temp_files[0]))
eff = {}
def walk(n):
    for k, v in n.items():
        if isinstance(v, dict):
            if "default_value" in v: eff[k] = v["default_value"]
            if "children" in v: walk(v["children"])
for c in flat.get("settings", {}).values(): walk(c.get("children", {}))
# CLI -s overrides win over the def
cli = {}
for a in gen.args:
    m = re.match(r"^([a-z_0-9]+)=(.*)$", a)
    if m: cli[m.group(1)] = m.group(2)
t0 = time.time()
r = subprocess.run(gen.args, capture_output=True, text=True, timeout=600)
wall = time.time() - t0
ru = resource.getrusage(resource.RUSAGE_CHILDREN)
stats = parse_print_statistics(r.stdout, gcode) if r.returncode == 0 else {}
# Extra G-code pass: per-TYPE extrusion path length, travel length, move counts, retractions, layer count
per = {}; cur = "NONE"; x = y = None; e_prev = 0.0; travel_len = 0.0; retracts = 0; moves = 0; extr_moves = 0
type_re = re.compile(r"^;TYPE:(.*)$")
if r.returncode == 0:
    with open(gcode) as f:
        for line in f:
            if line.startswith(";TYPE:"):
                cur = line[6:].strip(); continue
            if line.startswith("G92"):
                mm = re.search(r"E(-?[\d.]+)", line)
                if mm: e_prev = float(mm.group(1))
                continue
            if not (line.startswith("G1") or line.startswith("G0")): continue
            nx = re.search(r"X(-?[\d.]+)", line); ny = re.search(r"Y(-?[\d.]+)", line); ne = re.search(r"E(-?[\d.]+)", line)
            nx = float(nx.group(1)) if nx else x; ny = float(ny.group(1)) if ny else y
            d = 0.0
            if x is not None and nx is not None and ny is not None:
                d = ((nx - x) ** 2 + (ny - y) ** 2) ** 0.5
            de = (float(ne.group(1)) - e_prev) if ne else 0.0
            if ne: e_prev = float(ne.group(1))
            moves += 1
            if de > 0 and d > 0:
                b = per.setdefault(cur, {"len": 0.0, "moves": 0, "e": 0.0}); b["len"] += d; b["moves"] += 1; b["e"] += de; extr_moves += 1
            elif d > 0:
                travel_len += d
            if de < 0: retracts += 1
            x, y = nx, ny
rec = {"part": os.path.basename(stl), "supports": supports, "geometry": geo, "ok": r.returncode == 0,
       "wallSeconds": wall, "peakRssMB": ru.ru_maxrss / 1024.0, "stats": stats,
       "pathByType": per, "travelLenMm": travel_len, "retractions": retracts, "moves": moves, "extrMoves": extr_moves,
       "effSettings": {k: eff.get(k) for k in ["speed_print","speed_wall","speed_wall_0","speed_wall_x","speed_infill","speed_topbottom","speed_travel","speed_layer_0","speed_support","cool_min_layer_time","cool_min_speed","wall_line_count","wall_thickness","top_layers","bottom_layers","top_bottom_thickness","line_width","wall_line_width_0","wall_line_width_x","skin_line_width","infill_line_width","infill_pattern","infill_sparse_density","infill_line_distance","machine_acceleration","machine_max_acceleration_x","machine_max_jerk_xy","acceleration_enabled","jerk_enabled","retraction_amount","retraction_speed","retraction_min_travel","adhesion_type","brim_line_count","support_angle","support_infill_rate","support_structure","support_pattern","initial_layer_line_width_factor","layer_height_0","layer_height","skin_overlap","infill_overlap","zig_zaggify_infill","retraction_combing","travel_avoid_distance","cool_lift_head","support_z_distance","support_xy_distance","support_line_distance","support_interface_enable","material_flow","speed_print_layer_0","travel_speed","machine_max_feedrate_x"]},
       "cliOverrides": cli, "cmd": gen.command_line if len(gen.command_line) < 6000 else gen.command_line[:6000],
       "stderr_tail": (r.stderr or "")[-1500:] if r.returncode != 0 else ""}
json.dump(rec, open(out, "w"), indent=1)
for t in gen.temp_files:
    try: os.unlink(t)
    except OSError: pass
# keep the gcode for inspection
os.replace(gcode, out.replace(".json", ".gcode"))
print(json.dumps({k: rec[k] for k in ["part","ok","wallSeconds","peakRssMB"]}), stats.get("printTimeSeconds"), stats.get("filamentVolumeMm3"))
