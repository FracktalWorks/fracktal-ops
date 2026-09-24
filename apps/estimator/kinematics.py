"""
Marlin-style trapezoidal motion timing.

Verbatim in behaviour from `docs/research/fdm-costing/estimator.py` — this is
the part of the prototype the research measured wall path timing to the
millimetre with, so it is ported rather than rewritten. Research §5.1: on a
1 mm segment at v=60, a=3000, v_junction=10 the *average* speed is 33 mm/s,
not 60. Skipping this de-rating is the single largest source of error on
small parts (naive length/speed estimates come in 40-60 % low).
"""

from __future__ import annotations

import math

import numpy as np


def poly_time(segs, v: float, vj_in, vj_out, a: float) -> float:
    """
    Total time for a run of segments at cruise speed `v`, entering each
    segment at `vj_in` and leaving at `vj_out`, with acceleration `a`.

    Each segment is a trapezoid when it is long enough to reach `v`, and a
    triangle (peak below `v`) when it is not.
    """
    segs = np.asarray(segs, dtype=float)
    if segs.size == 0 or v <= 0 or a <= 0:
        return 0.0
    vin = np.minimum(np.asarray(vj_in, dtype=float), v)
    vout = np.minimum(np.asarray(vj_out, dtype=float), v)
    d_acc = (v * v - vin * vin) / (2 * a)
    d_dec = (v * v - vout * vout) / (2 * a)
    full = d_acc + d_dec <= segs
    t_full = (v - vin) / a + (v - vout) / a + np.maximum(segs - d_acc - d_dec, 0) / v
    vp = np.sqrt(np.maximum((2 * a * segs + vin * vin + vout * vout) / 2, 0))
    vp = np.maximum(vp, np.maximum(vin, vout))
    t_tri = (vp - vin) / a + (vp - vout) / a
    return float(np.where(full, t_full, t_tri).sum())


def loop_time(coords, v: float, a: float, jerk: float) -> float:
    """
    Time to trace a closed polyline at cruise `v`, slowing at every corner to
    the junction speed the firmware's jerk limit allows:
    `v_j = jerk / (2 sin(theta/2))` for a turn of angle `theta`.
    """
    c = np.asarray(coords, dtype=float)
    if len(c) < 3 or v <= 0:
        return 0.0
    if np.allclose(c[0], c[-1]):
        c = c[:-1]
    if len(c) < 3:
        return 0.0
    d = np.roll(c, -1, axis=0) - c
    L = np.linalg.norm(d, axis=1)
    ok = L > 1e-9
    d, L, c = d[ok], L[ok], c[ok]
    if len(L) < 2:
        return 0.0
    u = d / L[:, None]
    cosang = np.clip((u * np.roll(u, 1, axis=0)).sum(1), -1, 1)
    theta = np.arccos(cosang)
    s = 2 * np.sin(theta / 2)
    vj = np.where(s < 1e-6, v, jerk / np.maximum(s, 1e-6))
    vj = np.maximum(np.minimum(vj, v), 0.0)
    # The exit junction of segment i is the vertex at i+1.
    return poly_time(L, v, vj, np.roll(vj, -1), a)


def lines_time(total_len: float, n_lines: float, v: float, a: float, jerk: float,
               reversal: bool = True) -> float:
    """
    Hatch lines: `n_lines` segments of mean length `total_len / n_lines`, each
    starting and ending at a direction reversal (junction speed jerk/2).
    """
    if total_len <= 0 or n_lines < 1 or v <= 0:
        return 0.0
    n = max(int(round(n_lines)), 1)
    ell = total_len / n
    vj = jerk / 2 if reversal else v
    return poly_time(np.full(n, ell), v, np.full(n, vj), np.full(n, vj), a)


def char_line_len(area: float, perim: float, line_width: float) -> float:
    """
    Mean 45-degree hatch-line length inside a region: `0.7*sqrt(A)` for a
    compact region, `1.41 * strip width` for a thin strip. Used to turn a
    region's total hatch length into a plausible *number of segments*, which
    is what the acceleration de-rating actually keys off.
    """
    if area <= 0:
        return 0.0
    w = 2 * area / max(perim, 1e-9)
    return max(min(0.7 * math.sqrt(area), 1.41 * w), line_width)
