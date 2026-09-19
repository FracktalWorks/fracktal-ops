"""Prototype Tier-1 (slicer-free) FDM estimator: layer cross-sections -> wall/skin/infill lengths ->
extruded volume + kinematics-aware time. Plus two bulk baselines. Pure numpy/trimesh/shapely, no toolpaths."""
import math, sys, time, json
import numpy as np
import trimesh
from shapely.geometry import Polygon, MultiPolygon, GeometryCollection
from shapely.ops import unary_union
import shapely
from robust_sections import robust_layer_polygons

# ---- settings mirroring what CuraEngine ACTUALLY ran with in the benchmark (see run_one.py effSettings) ----
P = dict(layer_h=0.2, layer_h0=0.3, lw=0.4, lw0_factor=1.05, walls=2, top_layers=8, bottom_layers=6,
         infill_density=0.20, infill_line_distance=4.0, infill_dirs=2,        # grid @20% -> 2 line directions, 4.0 mm apart
         skin_overlap=0.12, skin_outline_count=1,
         v_wall0=30.0, v_wallx=60.0, v_skin=30.0, v_infill=60.0, v_travel=120.0, v_layer0=30.0, v_travel0=60.0,
         v_support=60.0, v_support_iface=60.0*0.7,
         accel=1000.0, jerk=20.0, min_layer_time=6.0, min_speed=10.0,
         brim_lines=6, retract_mm=6.5, retract_speed=60.0, prime_speed=45.0,
         support_angle=50.0, support_density=0.15, support_line_distance=2.66, support_iface_layers=4,
         support_z_gap=0.2, support_xy=0.7, min_support_area=10.0, skin_preshrink=1.0, skin_expand=1.0, zigzag_connect=True)

# ---------------------------------------------------------------- kinematics
def poly_time(segs, v, vj_in, vj_out, a):
    """Trapezoidal-profile time for segments of lengths segs, cruise v, junction speeds vj_in/vj_out arrays."""
    segs = np.asarray(segs, float); vin = np.minimum(np.asarray(vj_in, float), v); vout = np.minimum(np.asarray(vj_out, float), v)
    d_acc = (v*v - vin*vin) / (2*a); d_dec = (v*v - vout*vout) / (2*a)
    full = d_acc + d_dec <= segs
    t_full = (v - vin)/a + (v - vout)/a + np.maximum(segs - d_acc - d_dec, 0)/v
    vp = np.sqrt(np.maximum((2*a*segs + vin*vin + vout*vout)/2, 0)); vp = np.maximum(vp, np.maximum(vin, vout))
    t_tri = (vp - vin)/a + (vp - vout)/a
    return float(np.where(full, t_full, t_tri).sum())

def loop_time(coords, v, a, jerk):
    """Time to trace a closed polyline at cruise v with junction-jerk slowdowns at corners (Marlin/Cura-style)."""
    c = np.asarray(coords, float)
    if len(c) < 3: return 0.0
    if np.allclose(c[0], c[-1]): c = c[:-1]
    n = len(c)
    if n < 3: return 0.0
    d = np.roll(c, -1, axis=0) - c; L = np.linalg.norm(d, axis=1); ok = L > 1e-9
    d, L, c = d[ok], L[ok], c[ok]; n = len(L)
    if n < 2: return 0.0
    u = d / L[:, None]
    cosang = np.clip((u * np.roll(u, 1, axis=0)).sum(1), -1, 1)      # angle between incoming and outgoing at vertex i
    theta = np.arccos(cosang)                                          # turning angle
    s = 2*np.sin(theta/2); vj = np.where(s < 1e-6, v, jerk/np.maximum(s, 1e-6)); vj = np.minimum(vj, v)
    vj = np.maximum(vj, 0.0)
    return poly_time(L, v, vj, np.roll(vj, -1), a) + L.sum()/v*0  # exit junction of seg i is vertex i+1

def lines_time(total_len, n_lines, v, a, jerk, reversal=True):
    """Hatch lines: n_lines segments of mean length total_len/n_lines, each starting/ending at a reversal (v_j = jerk/2)."""
    if total_len <= 0 or n_lines < 1: return 0.0
    ell = total_len / n_lines; vj = jerk/2 if reversal else v
    return poly_time(np.full(int(round(n_lines)), ell), v, np.full(int(round(n_lines)), vj), np.full(int(round(n_lines)), vj), a)

def char_line_len(area, perim):
    """Mean 45deg hatch-line length inside a region: 0.7*sqrt(A) for compact regions, 1.41*strip width for thin strips."""
    if area <= 0: return 0.0
    w = 2*area/max(perim, 1e-9)
    return max(min(0.7*math.sqrt(area), 1.41*w), P['lw'])

# ---------------------------------------------------------------- geometry helpers
def to_multi(g):
    if g is None or g.is_empty: return MultiPolygon()
    if isinstance(g, Polygon): return MultiPolygon([g])
    if isinstance(g, MultiPolygon): return g
    if isinstance(g, GeometryCollection):
        polys = [x for x in g.geoms if isinstance(x, Polygon)] + [y for x in g.geoms if isinstance(x, MultiPolygon) for y in x.geoms]
        return MultiPolygon(polys)
    return MultiPolygon()

def rings(mp):
    for p in mp.geoms:
        yield p.exterior.coords
        for i in p.interiors: yield i.coords

def layer_polygons(mesh, zs):
    """Cross-sections at heights zs -> list of MultiPolygon (unioned, so overlapping shells behave like Cura's union)."""
    out = []
    secs = mesh.section_multiplane(plane_origin=[0, 0, 0], plane_normal=[0, 0, 1], heights=zs)
    for s in secs:
        if s is None: out.append(MultiPolygon()); continue
        try:
            polys = [Polygon(p.exterior.coords, [i.coords for i in p.interiors]) for p in s.polygons_full]
            g = unary_union([p.buffer(0) for p in polys])
        except Exception:
            g = MultiPolygon()
        out.append(to_multi(g))
    return out

# ---------------------------------------------------------------- support (ray-cast overhang projection)
def support_estimate(mesh):
    """Support volume + rough per-layer footprint from down-facing faces projected to the first hit below / bed."""
    n = mesh.face_normals; cos_thr = math.cos(math.radians(90 - P['support_angle']))   # overhang if normal points down more than angle from vertical
    down = n[:, 2] < -math.sin(math.radians(90 - P['support_angle']))              # face-normal angle from -Z < (90-support_angle)
    idx = np.where(down)[0]
    if len(idx) == 0: return dict(volume=0.0, iface_area=0.0, columns=0, drops=[])
    cent = mesh.triangles_center[idx]; areas = mesh.area_faces[idx]; proj = areas * (-n[idx, 2])
    origins = cent - np.array([0, 0, 1e-3]); dirs = np.tile([0, 0, -1.0], (len(idx), 1))
    loc, ray_i, _ = mesh.ray.intersects_location(origins, dirs, multiple_hits=False)
    drop = cent[:, 2].copy()                     # default: to the bed
    if len(ray_i): drop[ray_i] = cent[ray_i, 2] - loc[:, 2]
    keep = drop > 3*P['layer_h']                 # self-bridging gaps don't get support
    proj, drop = proj[keep], drop[keep]
    if proj.sum() < P['min_support_area']: return dict(volume=0.0, iface_area=0.0, columns=0, drops=[])
    vol = float((proj * drop).sum())
    return dict(volume=vol, iface_area=float(proj.sum()), columns=int(keep.sum()), drops=drop.tolist(),
                proj=proj.tolist(), z_top=cent[keep, 2].tolist())

# ---------------------------------------------------------------- the estimator
def estimate(mesh, supports=False, mode="exact"):
    t0 = time.time()
    h, h0, lw = P['layer_h'], P['layer_h0'], P['lw']
    height = mesh.extents[2]
    n_layers = 1 + int(round((height - h0) / h + 1e-9)) if height > h0 else 1   # Cura: mid-layer planes, last partial layer dropped
    zs = [h0/2] + [h0 + (i - 0.5)*h for i in range(1, n_layers)]
    polys, sec_stats = robust_layer_polygons(mesh, zs)
    polys = [to_multi(shapely.set_precision(p, 1e-3)) for p in polys]   # fixed-precision overlays: 10-50x faster on coincident layer polygons
    A = np.array([p.area for p in polys])
    # inner (post-wall) regions for skin computation
    inner = [to_multi(p.buffer(-P['walls']*lw, join_style=2)) if not p.is_empty else MultiPolygon() for p in polys]
    tot = dict(wall0_len=0.0, wallx_len=0.0, skin_len=0.0, infill_len=0.0, brim_len=0.0, travel_len=0.0, retracts=0,
               t_wall=0.0, t_skin=0.0, t_infill=0.0, t_travel=0.0, t_retract=0.0, t_brim=0.0, t_floor_added=0.0, t_support=0.0,
               vol_wall=0.0, vol_skin=0.0, vol_infill=0.0, vol_brim=0.0, vol_support=0.0, layers=n_layers)
    layer_times = []
    for i, p in enumerate(polys):
        if p.is_empty: layer_times.append(0.0); continue
        first = (i == 0); hi = h0 if first else h; lwi = lw*P['lw0_factor'] if first else lw
        vw0, vwx, vsk, vin, vtr = (P['v_layer0'],)*4 + (P['v_travel0'],) if first else (P['v_wall0'], P['v_wallx'], P['v_skin'], P['v_infill'], P['v_travel'])
        # walls. Material = the exact band within walls*lw of the boundary (what Arachne fills, however it
        # distributes bead widths); time = one loop per wall line, each at the deepest inset that still exists.
        t_w = 0.0; loops = 0; w0 = wx = 0.0; wall_loops = []; brim_rings = []
        wall_band = to_multi(p.difference(p.buffer(-P['walls']*lwi, join_style=2)))
        for k in range(P['walls']):
            off = MultiPolygon()
            for frac in ([0.5] if k == 0 else [0.5, 0.35, 0.2, 0.1]):
                cand = to_multi(p.buffer(-(k + frac)*lwi, join_style=2))
                cand = MultiPolygon([g for g in cand.geoms if g.area > lwi*lwi])
                if not cand.is_empty: off = cand; break
            if off.is_empty: break
            if frac != 0.5:
                # remaining band is thinner than one line: Arachne prints ONE centre line per region, not a loop on each edge
                for g in off.geoms:
                    Lr = g.length / 2.0
                    if Lr < 2*lwi: continue
                    r = g.exterior.coords
                    wx += Lr; t_w += loop_time(r, vwx, P['accel'], P['jerk']) * (Lr / max(g.exterior.length, 1e-9)); wall_loops.append((r, vwx)); loops += 1
                continue
            for r in rings(off):
                Lr = Polygon(r).length if len(r) > 3 else 0.0
                if Lr < 2*lwi: continue
                if k == 0: w0 += Lr; t_w += loop_time(r, vw0, P['accel'], P['jerk']); wall_loops.append((r, vw0))
                else: wx += Lr; t_w += loop_time(r, vwx, P['accel'], P['jerk']); wall_loops.append((r, vwx))
                loops += 1
        R = inner[i]
        # skin: parts of R not covered by ALL of the next top_layers layers (top) / previous bottom_layers (bottom)
        skin = MultiPolygon()
        if not R.is_empty:
            cover_up = R
            for k in range(1, P['top_layers'] + 1):
                j = i + k
                cover_up = cover_up.intersection(inner[j]) if j < n_layers else MultiPolygon()
                if cover_up.is_empty: break
            cover_dn = R
            for k in range(1, P['bottom_layers'] + 1):
                j = i - k
                cover_dn = cover_dn.intersection(inner[j]) if j >= 0 else MultiPolygon()
                if cover_dn.is_empty: break
            skin = to_multi(R.difference(to_multi(cover_up).intersection(to_multi(cover_dn))))
            # Cura: 'skin removal width' (skin_preshrink=1mm) drops skin slivers narrower than 2mm (morphological opening),
            # then 'skin expand distance' (1mm) grows the survivors back into the infill region.
            skin = to_multi(skin.buffer(-P['skin_preshrink'], join_style=2).buffer(P['skin_preshrink'] + P['skin_expand'], join_style=2).intersection(R))
            skin = MultiPolygon([g for g in skin.geoms if g.area > lw*lw])
        skin_area = skin.area; infill_region = to_multi(R.difference(skin)) if not R.is_empty else MultiPolygon()
        infill_area = infill_region.area
        # skin lines (+ overlap into walls) + one skin outline per region
        skin_len = skin.buffer(P['skin_overlap']*lwi, join_style=2).area/lwi + P['skin_outline_count']*skin.length if skin_area > 0 else 0.0
        n_skin_lines = skin_len / max(char_line_len(skin_area, skin.length), lwi) if skin_area > 0 else 0
        t_sk = lines_time(skin_len, max(n_skin_lines, 1), vsk, P['accel'], P['jerk']) if skin_len > 0 else 0.0
        # infill lines: grid = 2 directions at line_distance
        infill_len = infill_area * P['infill_dirs'] / P['infill_line_distance'] if infill_area > 0 else 0.0
        n_inf_lines = infill_len / max(char_line_len(infill_area, infill_region.length), lwi) if infill_len > 0 else 0
        if P['zigzag_connect'] and infill_len > 0:   # zig_zaggify joins neighbouring lines along the boundary: ~line_distance per line, half the lines
            infill_len += 0.5 * n_inf_lines * P['infill_line_distance']
        t_in = lines_time(infill_len, max(n_inf_lines, 1), vin, P['accel'], P['jerk']) if infill_len > 0 else 0.0
        if infill_len > 0 and P['zigzag_connect']:   # each connected line adds two 45-degree junctions (line -> boundary connector -> line)
            vj45 = min(vin, P['jerk'] / (2*math.sin(math.radians(22.5))))
            t_in += n_inf_lines * 2 * (vin - vj45)**2 / (P['accel'] * vin)
        # brim on the first layer
        t_b = 0.0; brim_len = 0.0
        if first and P['brim_lines'] > 0:
            for k in range(1, P['brim_lines'] + 1):
                ob = to_multi(p.buffer(k*lwi, join_style=1))
                for r in rings(ob): brim_len += Polygon(r).length; t_b += loop_time(r, vw0, P['accel'], P['jerk']); brim_rings.append(r)
        # travel: one hop per loop/region start (~half the island diagonal) + one per island between islands
        islands = len(p.geoms); regions = len(skin.geoms) + len(infill_region.geoms)
        hops = loops + regions + islands
        diag = math.sqrt(max(p.bounds[2]-p.bounds[0], 1e-6)**2 + max(p.bounds[3]-p.bounds[1], 1e-6)**2)
        trav = hops * 0.35*diag/ max(islands,1)**0.5 + (islands - 1)*0.5*diag
        t_tr = poly_time(np.full(max(hops,1), trav/max(hops,1)), vtr, np.zeros(max(hops,1)), np.zeros(max(hops,1)), P['accel']) if trav > 0 else 0.0
        retr = islands + max(regions - 1, 0)  # combing keeps most in-part travel unretracted
        t_re = retr * (P['retract_mm']/P['retract_speed'] + P['retract_mm']/P['prime_speed'])
        t_layer = t_w + t_sk + t_in + t_tr + t_re + t_b
        naive_ext = w0/vw0 + wx/vwx + skin_len/vsk + infill_len/vin + brim_len/vw0
        if naive_ext > 0 and naive_ext + t_tr + t_re < P['min_layer_time']:
            target = P['min_layer_time'] - (t_tr + t_re)
            f = naive_ext / target                                  # uniform speed factor < 1
            f = max(f, P['min_speed'] / min(vw0, vsk))              # Cura never goes below cool_min_speed
            t_ext_slow = 0.0
            for r, v_ in wall_loops: t_ext_slow += loop_time(r, v_*f, P['accel'], P['jerk'])
            if skin_len > 0: t_ext_slow += lines_time(skin_len, max(n_skin_lines, 1), vsk*f, P['accel'], P['jerk'])
            if infill_len > 0: t_ext_slow += lines_time(infill_len, max(n_inf_lines, 1), vin*f, P['accel'], P['jerk'])
            for r in brim_rings: t_ext_slow += loop_time(r, vw0*f, P['accel'], P['jerk'])
            t_new = t_ext_slow + t_tr + t_re
            if t_new > t_layer:
                tot['t_floor_added'] += t_new - t_layer; t_layer = t_new
        layer_times.append(t_layer)
        tot['wall0_len'] += w0; tot['wallx_len'] += wx; tot['skin_len'] += skin_len; tot['infill_len'] += infill_len; tot['brim_len'] += brim_len
        tot['travel_len'] += trav; tot['retracts'] += retr
        tot['t_wall'] += t_w; tot['t_skin'] += t_sk; tot['t_infill'] += t_in; tot['t_travel'] += t_tr; tot['t_retract'] += t_re; tot['t_brim'] += t_b
        tot['vol_wall'] += wall_band.area*hi; tot['vol_skin'] += skin_len*lwi*hi; tot['vol_infill'] += infill_len*lwi*hi; tot['vol_brim'] += brim_len*lwi*hi
    # support
    sup = dict(volume=0.0)
    if supports:
        sup = support_estimate(mesh)
        # normal supports: zigzag at support_line_distance (density ~15%) + dense interface (4 layers, ~1.0 lines/lw).
        v_lines = sup['volume'] * P['support_density']                          # sparse body
        v_iface = sup['iface_area'] * P['support_iface_layers'] * h * 1.0        # roof+floor interface, solid-ish
        tot['vol_support'] = v_lines + v_iface
        sup_len = tot['vol_support'] / (lw*h)
        # support zigzag lines are long-ish (span the column); model as lines of char length across the footprint
        n_sup_lines = sup_len / max(char_line_len(sup['iface_area'], 4*math.sqrt(max(sup['iface_area'],1e-9))), lw)
        tot['t_support'] = lines_time(sup_len, max(n_sup_lines,1), P['v_support'], P['accel'], P['jerk'])
        tot['support_iface_area'] = sup['iface_area']; tot['support_columns'] = sup['columns']
    tot['time_s'] = float(sum(layer_times) + tot['t_support'])
    tot['vol_extruded'] = tot['vol_wall'] + tot['vol_skin'] + tot['vol_infill'] + tot['vol_brim'] + tot['vol_support']
    tot['section_area_sum_x_h'] = float((A * h).sum())      # 100%-infill self check ~ mesh volume
    tot['compute_ms'] = (time.time() - t0)*1000
    tot['section_stats'] = sec_stats
    return tot

# ---------------------------------------------------------------- bulk baselines (what "no slicing, just volume" looks like)
def bulk_v0(mesh):
    """Phasio-style: volume x density x infill%, time = volume / mean volumetric flow."""
    V = abs(mesh.volume); ext = V * (P['infill_density'] + 0.25)          # a fixed 'shell fraction' fudge
    flow = P['lw']*P['layer_h']*45.0                                       # 3.6 mm^3/s
    return dict(vol_extruded=ext, time_s=ext/flow)

def bulk_v1(mesh):
    """Shell + interior: surface_area x shell thickness + (V - shell) x infill%, time by feature flow + per-layer overhead."""
    V = abs(mesh.volume); S = mesh.area; height = mesh.extents[2]
    shell_t = P['walls']*P['lw']; topbot_t = 0.5*(P['top_layers']+P['bottom_layers'])*P['layer_h']
    # split surface into vertical (walls) vs horizontal (skin) by face normals
    nz = np.abs(mesh.face_normals[:, 2]); af = mesh.area_faces
    S_vert = float(af[nz < 0.5].sum()); S_horz = float(af[nz >= 0.5].sum())
    shell_vol = min(S_vert*shell_t + S_horz*topbot_t, V)
    infill_vol = max(V - shell_vol, 0) * P['infill_density']
    ext = shell_vol + infill_vol
    layers = height / P['layer_h']
    t = (S_vert*shell_t)/(P['lw']*P['layer_h']*45.0) + (S_horz*topbot_t)/(P['lw']*P['layer_h']*30.0) + infill_vol/(P['lw']*P['layer_h']*60.0) + layers*1.5
    t = max(t, layers*P['min_layer_time'])
    return dict(vol_extruded=ext, time_s=t)

if __name__ == "__main__":
    import glob, os
    res_dir, models_dir, out = sys.argv[1], sys.argv[2], sys.argv[3]
    only = sys.argv[4] if len(sys.argv) > 4 else None
    rows = []
    for jf in sorted(glob.glob(os.path.join(res_dir, only + ".json" if only else "*.json"))):
        r = json.load(open(jf))
        if not r.get("ok"): continue
        m = trimesh.load(os.path.join(models_dir, r["part"]), force="mesh")
        est = estimate(m, supports=r["supports"])
        b0 = bulk_v0(m); b1 = bulk_v1(m)
        rows.append(dict(part=r["part"], supports=r["supports"], tris=len(m.faces),
                         cura_time=r["stats"]["printTimeSeconds"], cura_vol=r["stats"]["filamentVolumeMm3"], cura_ms=r["wallSeconds"]*1000, cura_rss=r["peakRssMB"],
                         cura_path=r["pathByType"], cura_travel=r["travelLenMm"], cura_retr=r["retractions"], cura_layers=r["stats"]["layers"],
                         cura_support_vol=r["stats"].get("supportVolumeMm3", 0.0),
                         est=est, b0=b0, b1=b1))
        print(f"{r['part']:28s} sup={int(r['supports'])} cura {r['stats']['printTimeSeconds']:6d}s {r['stats']['filamentVolumeMm3']:9.0f}mm3 | est {est['time_s']:7.0f}s {est['vol_extruded']:9.0f}mm3 ({est['compute_ms']:.0f}ms) | b1 {b1['time_s']:7.0f}s {b1['vol_extruded']:9.0f} | b0 {b0['time_s']:7.0f}s {b0['vol_extruded']:9.0f}")
    json.dump(rows, open(out, "w"), indent=1)
