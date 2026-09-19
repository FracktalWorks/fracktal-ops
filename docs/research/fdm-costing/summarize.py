"""Turn results/cmp/*.json into markdown tables + summary error stats (raw and leave-one-out calibrated)."""
import glob, json, sys, os
import numpy as np
rows = []
for f in sorted(glob.glob(sys.argv[1] + "/*.json")) + ([sys.argv[2]] if len(sys.argv) > 2 and os.path.exists(sys.argv[2]) else []):
    rows += json.load(open(f))
rows.sort(key=lambda r: (r["supports"], r["part"]))
def pe(a, b): return (a - b) / b * 100.0
print("| Part | tris | sup | Cura time (s) | Cura material (mm³) | Cura wall (s) | Cura RSS (MB) | Layer est. time | err | Layer est. material | err | est wall (s) | Bulk-shell time err | Bulk-shell material err | Volume-only time err |")
print("|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|")
E = {"t_est": [], "v_est": [], "t_b1": [], "v_b1": [], "t_b0": [], "v_b0": [], "cura_t": [], "est_t": [], "cura_v": [], "est_v": [], "sup": []}
for r in rows:
    e, b1, b0 = r["est"], r["b1"], r["b0"]
    te, ve = pe(e["time_s"], r["cura_time"]), pe(e["vol_extruded"], r["cura_vol"])
    tb1, vb1, tb0 = pe(b1["time_s"], r["cura_time"]), pe(b1["vol_extruded"], r["cura_vol"]), pe(b0["time_s"], r["cura_time"])
    for k, v in [("t_est", te), ("v_est", ve), ("t_b1", tb1), ("v_b1", vb1), ("t_b0", tb0), ("v_b0", pe(b0["vol_extruded"], r["cura_vol"]))]: E[k].append(v)
    E["cura_t"].append(r["cura_time"]); E["est_t"].append(e["time_s"]); E["cura_v"].append(r["cura_vol"]); E["est_v"].append(e["vol_extruded"]); E["sup"].append(r["supports"])
    print(f"| {r['part'].replace('.stl','')} | {r['tris']:,} | {'yes' if r['supports'] else 'no'} | {r['cura_time']:,} | {r['cura_vol']:,.0f} | {r['cura_ms']/1000:.2f} | {r['cura_rss']:.0f} | {e['time_s']:,.0f} | {te:+.0f}% | {e['vol_extruded']:,.0f} | {ve:+.0f}% | {e['compute_ms']/1000:.2f} | {tb1:+.0f}% | {vb1:+.0f}% | {tb0:+.0f}% |")
def mape(x): x = np.abs(np.array(x)); return x.mean(), np.median(x), x.max()
print()
print("| Model | time MAPE | time median abs err | time max abs err | material MAPE | material median | material max |")
print("|---|---|---|---|---|---|---|")
for name, tk, vk in [("Layer-based estimator (raw, uncalibrated)", "t_est", "v_est"), ("Bulk shell+infill heuristic", "t_b1", "v_b1"), ("Volume-only (Phasio-style)", "t_b0", "v_b0")]:
    tm, tmed, tmax = mape(E[tk]); vm, vmed, vmax = mape(E[vk])
    print(f"| {name} | {tm:.1f}% | {tmed:.1f}% | {tmax:.1f}% | {vm:.1f}% | {vmed:.1f}% | {vmax:.1f}% |")
# leave-one-out linear calibration T_cura ~ a*T_est (through origin) and a*T_est+b
ct, et = np.array(E["cura_t"]), np.array(E["est_t"]); n = len(ct)
loo = []
for i in range(n):
    m = np.ones(n, bool); m[i] = False
    a = (ct[m] * et[m]).sum() / (et[m] ** 2).sum()
    loo.append(abs(a * et[i] - ct[i]) / ct[i] * 100)
a_all = (ct * et).sum() / (et ** 2).sum()
print(f"\nLeave-one-out calibrated (single global factor a = {a_all:.3f}): time MAPE {np.mean(loo):.1f}%, median {np.median(loo):.1f}%, max {np.max(loo):.1f}%")
# same for bulk b1 to be fair
bt = np.array([r["b1"]["time_s"] for r in rows]); loo_b = []
for i in range(n):
    m = np.ones(n, bool); m[i] = False; a = (ct[m] * bt[m]).sum() / (bt[m] ** 2).sum(); loo_b.append(abs(a * bt[i] - ct[i]) / ct[i] * 100)
print(f"Leave-one-out calibrated bulk-shell heuristic: time MAPE {np.mean(loo_b):.1f}%, median {np.median(loo_b):.1f}%, max {np.max(loo_b):.1f}%")
print(f"\nRuntime: Cura mean {np.mean([r['cura_ms'] for r in rows])/1000:.2f}s (max {max(r['cura_ms'] for r in rows)/1000:.1f}s), estimator mean {np.mean([r['est']['compute_ms'] for r in rows])/1000:.2f}s (max {max(r['est']['compute_ms'] for r in rows)/1000:.1f}s)")
sup_rows = [r for r in rows if r["supports"]]
if sup_rows:
    print("\n| Part (supports on) | Cura support material (mm³) | est support material | Cura Δtime vs no-support | est Δtime |")
    print("|---|---|---|---|---|")
    nos = {r["part"]: r for r in rows if not r["supports"]}
    for r in sup_rows:
        b = nos.get(r["part"])
        print(f"| {r['part'].replace('.stl','')} | {r['cura_support_vol']:,.0f} | {r['est']['vol_support']:,.0f} | {r['cura_time'] - b['cura_time'] if b else 0:+,} s | {r['est']['time_s'] - b['est']['time_s'] if b else 0:+,.0f} s |")
