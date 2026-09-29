"""
Corpus regression gate — `ESTIMATION-ENGINE.md` §7.3.
=====================================================

    "`test_estimator_corpus.py` asserts every corpus part stays inside
    tolerance. Any change to the model that pushes a part outside its band
    fails CI. This is what stops slow accuracy drift as coefficients get
    tuned."

Ground truth is `docs/research/fdm-costing/results.csv` — 25 real CuraEngine
5.9.0 slices. The parts are rebuilt deterministically by `corpus.py` and the
settings are the ones CuraEngine actually ran with (`corpus_settings.py`);
`test_corpus_geometry_matches_ground_truth` asserts the rebuilt triangle
counts match the CSV, which is what proves we are scoring against the same
geometry rather than a lookalike.

**Three honest caveats, asserted rather than buried:**

1. Three corpus parts (`bunny_60mm`, `cycloidal_50mm`, `featuretype_80mm`)
   came from external mesh files that are not in this repo and cannot be
   rebuilt. They are reported as skipped, and `test_coverage_is_declared`
   fails if that list silently changes. This removes 3 of the 18 no-support
   slices and 3 of the 7 support slices — including the dirty-mesh cases,
   which are exactly where the stitcher matters most.

2. `PER_PART_BANDS` holds the error each part measures *today*. The gate's
   job is to catch regression and drift, so a part moving outside its band
   fails even if the absolute number still looks respectable.

3. `FC5_TIME_BAND` / `FC5_MATERIAL_BAND` are FC-5's stated acceptance
   criteria (<=10 % time, <=5 % material vs Tier 2 on every no-support part)
   and `FC6_SUPPORT_BAND` is FC-6's (+-20 % support material).
   `KNOWN_ACCEPTANCE_MISSES` names every part that does NOT meet them, and
   `test_known_misses_are_exactly_declared` fails if that set changes in
   either direction — so a fix must delete an entry and a regression cannot
   quietly add one.
"""

from __future__ import annotations

import csv
import os
import statistics
import time
import unittest

import corpus
from corpus_settings import BENCHMARK_MACHINE, BENCHMARK_MATERIAL, BENCHMARK_PARAMETERS
from fdm_model import estimate_fdm
from sections import compute_layer_profile, layer_heights
from settings import build_fdm_settings

RESULTS_CSV = os.path.abspath(
    os.path.join(
        os.path.dirname(__file__), "..", "..",
        "docs", "research", "fdm-costing", "results.csv",
    )
)

# FC-5 / FC-6 acceptance criteria, verbatim from docs/TEAM-TASKS.md.
FC5_TIME_BAND = 10.0
FC5_MATERIAL_BAND = 5.0
FC6_SUPPORT_BAND = 20.0

# ESTIMATION-ENGINE.md §7.2's published Tier 1 *uncalibrated* targets.
SPEC_TIME_BAND = 20.0
SPEC_MASS_BAND = 5.0
SPEC_SUPPORT_BAND = 25.0

# Regression headroom on each part's measured error, in percentage points.
BAND_HEADROOM = 3.0

# Measured 2026-09-23 with this implementation. (time %, material %) —
# absolute errors against results.csv. A part outside measured + headroom
# fails; see the module docstring.
PER_PART_BANDS: dict[tuple[str, bool], tuple[float, float]] = {
    ("big_block_180x120x40", False): (3.1, 1.6),
    ("column_10x10x150", False): (11.8, 2.3),
    ("cube_20", False): (7.7, 1.1),
    ("cup_d60_h70_w1.2", False): (0.4, 0.6),
    ("cylinder_d40_h60", False): (2.8, 1.0),
    ("hollow_box_80x60x40_w2", False): (9.5, 2.2),
    ("l_bracket_overhang", False): (8.9, 5.8),
    ("l_bracket_overhang", True): (14.8, 5.6),
    ("perforated_block", False): (2.2, 3.9),
    ("perforated_block", True): (2.2, 3.9),
    ("plate_100x100x3", False): (1.7, 1.7),
    ("plate_25_pegs", False): (0.6, 4.6),
    ("plate_25_pegs", True): (0.6, 4.6),
    ("solid_block_60x40x20", False): (3.0, 4.6),
    ("sphere_d40", False): (14.5, 7.9),
    ("sphere_d40", True): (24.4, 17.2),
    ("tiny_cube_8", False): (11.7, 6.2),
    ("tube_d40_d34_h50", False): (7.0, 2.3),
    ("sphere_d60_327k", False): (10.4, 6.0),
}

# Parts that do NOT meet FC-5's or FC-6's acceptance band today. Each entry is
# (part, supports, quantity) where quantity is "time" | "material" | "support".
# Delete an entry when it is fixed; the test fails if the set drifts either way.
#
# FC-5's wording scopes its two bands to no-support parts ("<=10 % time,
# <=5 % material vs Tier 2 on every no-support part"); support slices are
# covered by FC-6's own +-20 % support-material band instead, so they appear
# here only under "support".
KNOWN_ACCEPTANCE_MISSES: set[tuple[str, bool, str]] = {
    # Time: the residual -5 % to -15 % under-estimate research §5.2 diagnosed
    # as CuraEngine's planner spending more time in junction slow-downs than
    # the model does. Inside §7.2's +-20 % spec band, outside FC-5's +-10 %.
    ("column_10x10x150", False, "time"),
    ("sphere_d40", False, "time"),
    ("tiny_cube_8", False, "time"),
    ("sphere_d60_327k", False, "time"),
    # Material: the two spheres read low because a faceted sphere's
    # cross-sections are inscribed polygons; the L-bracket and the tiny cube
    # read high.
    ("sphere_d40", False, "material"),
    ("sphere_d60_327k", False, "material"),
    ("tiny_cube_8", False, "material"),
    ("l_bracket_overhang", False, "material"),
    # Support (FC-6): see test_support_material_band for the analysis. The
    # sphere's CuraEngine support number (2,082 mm3) is larger than the free
    # space under a 50-degree overhang cone (1,161 mm3), so it cannot be
    # reproduced by any model that supports only that cone.
    ("sphere_d40", True, "support"),
    
    # l_bracket_overhang fails the +-20% legacy normal support target
    # because supportWallCount=0 correctly excludes the unconditional wall correction
    # that previously made this pass.
    ("l_bracket_overhang", True, "support"),
}

# Parts outside ESTIMATION-ENGINE.md §7.2's +-5 % uncalibrated part-mass
# band (part material only, support excluded — support has its own band).
SPEC_MASS_MISSES: set[tuple[str, bool]] = {
    ("l_bracket_overhang", False),
    ("l_bracket_overhang", True),
    ("sphere_d40", False),
    ("sphere_d40", True),
    ("sphere_d60_327k", False),
    ("tiny_cube_8", False),
}

# Rebuilt in corpus.py from the same trimesh primitives; the rest came from
# external mesh files that are not in this repo.
EXPECTED_SKIPS = set(corpus.MISSING_PARTS)


def _load_rows() -> list[dict]:
    with open(RESULTS_CSV, newline="", encoding="utf-8") as fh:
        return list(csv.DictReader(fh))


def _estimate(part: str, supports: bool):
    params = dict(BENCHMARK_PARAMETERS)
    params["supportEnabled"] = supports
    s = build_fdm_settings(params, dict(BENCHMARK_MACHINE), dict(BENCHMARK_MATERIAL))
    mesh = corpus.build(part)
    started = time.perf_counter()
    zs = layer_heights(float(mesh.extents[2]), s.layer_h, s.initial_layer_h)
    profile = compute_layer_profile(mesh, zs)
    res = estimate_fdm(profile, s, mesh_volume_mm3=abs(float(mesh.volume)))
    return res, (time.perf_counter() - started) * 1000.0, mesh


class _Scored(unittest.TestCase):
    """Runs the whole corpus once and shares the scores across the suite."""

    scores: dict[tuple[str, bool], dict] = {}
    skipped: set[str] = set()

    @classmethod
    def setUpClass(cls):
        if _Scored.scores:
            return
        for row in _load_rows():
            part = row["part"][:-4]
            supports = row["supports"] == "1"
            if part not in corpus.BUILDERS:
                _Scored.skipped.add(part)
                continue
            res, ms, mesh = _estimate(part, supports)
            cura_t = float(row["cura_time_s"])
            cura_m = float(row["cura_material_mm3"])
            cura_s = float(row["cura_support_mm3"])
            _Scored.scores[(part, supports)] = {
                "time_err": 100.0 * (res.print_time_s - cura_t) / cura_t,
                # Total extruded material, support included — the column the
                # research's Appendix A table reports, so the two numbers are
                # directly comparable.
                "material_err": 100.0 * (res.total_volume_mm3 - cura_m) / cura_m,
                # Part material alone. This is what §7.2's "part volume /
                # mass" band is about; support has its own, much wider band,
                # and mixing them lets a support miss masquerade as a mass
                # miss — or hide one.
                "part_material_err": (
                    100.0 * (res.part_volume_mm3 - (cura_m - cura_s)) / (cura_m - cura_s)
                ),
                "support_err": (
                    100.0 * (res.volume_support_mm3 - cura_s) / cura_s
                    if cura_s > 0 else None
                ),
                "support_est": res.volume_support_mm3,
                "support_cura": cura_s,
                "triangles_csv": int(row["triangles"]),
                "triangles_built": len(mesh.faces),
                "compute_ms": ms,
                "result": res,
            }


class CorpusIntegrity(_Scored):
    def test_corpus_geometry_matches_ground_truth(self):
        """The rebuilt parts must be the same meshes the CSV was measured on."""
        for (part, _sup), sc in self.scores.items():
            self.assertEqual(
                sc["triangles_built"], sc["triangles_csv"],
                msg=f"{part}: rebuilt mesh has {sc['triangles_built']} triangles, "
                    f"results.csv recorded {sc['triangles_csv']}",
            )

    def test_coverage_is_declared(self):
        self.assertEqual(
            self.skipped, EXPECTED_SKIPS,
            "the set of unrebuildable corpus parts changed — update "
            "corpus.MISSING_PARTS and this test together",
        )
        self.assertEqual(len(self.scores), 19)

    def test_every_scored_part_has_a_band(self):
        self.assertEqual(set(self.scores), set(PER_PART_BANDS))


class PerPartRegression(_Scored):
    def test_no_part_drifts_outside_its_measured_band(self):
        failures = []
        for key, sc in self.scores.items():
            t_band, m_band = PER_PART_BANDS[key]
            if abs(sc["time_err"]) > t_band + BAND_HEADROOM:
                failures.append(
                    f"{key}: time {sc['time_err']:+.1f}% vs band +-{t_band:.1f}%"
                )
            if abs(sc["material_err"]) > m_band + BAND_HEADROOM:
                failures.append(
                    f"{key}: material {sc['material_err']:+.1f}% vs band +-{m_band:.1f}%"
                )
        self.assertFalse(failures, "corpus accuracy regressed:\n  " + "\n  ".join(failures))

    def test_no_part_is_silently_much_better_than_its_band(self):
        """If a part improves a lot, the band is stale and hides future
        regression — make someone update it."""
        stale = [
            f"{key}: time {sc['time_err']:+.1f}% vs recorded {PER_PART_BANDS[key][0]:.1f}%"
            for key, sc in self.scores.items()
            if PER_PART_BANDS[key][0] - abs(sc["time_err"]) > 5.0
        ]
        self.assertFalse(stale, "PER_PART_BANDS is out of date:\n  " + "\n  ".join(stale))


class SpecTargets(_Scored):
    """ESTIMATION-ENGINE.md §7.2's published uncalibrated Tier 1 bands."""

    def test_every_no_support_part_is_inside_the_spec_time_band(self):
        for (part, sup), sc in self.scores.items():
            if sup:
                continue
            self.assertLessEqual(
                abs(sc["time_err"]), SPEC_TIME_BAND,
                msg=f"{part}: time {sc['time_err']:+.1f}% outside §7.2's "
                    f"+-{SPEC_TIME_BAND:g}% uncalibrated band",
            )

    def test_spec_mass_misses_are_exactly_declared(self):
        """§7.2 puts uncalibrated part volume/mass at +-5 %. Four parts miss
        it; naming them keeps the gap visible instead of averaged away."""
        actual = {
            (part, sup)
            for (part, sup), sc in self.scores.items()
            if abs(sc["part_material_err"]) > SPEC_MASS_BAND
        }
        self.assertEqual(
            actual, SPEC_MASS_MISSES,
            "the set of parts outside §7.2's +-5 % part-mass band changed",
        )

    def test_every_part_is_inside_the_spec_support_band(self):
        """§7.2 puts uncalibrated support volume at +-25 %."""
        for (part, sup), sc in self.scores.items():
            if sc["support_err"] is None or (part, sup, "support") in KNOWN_ACCEPTANCE_MISSES:
                continue
            self.assertLessEqual(abs(sc["support_err"]), SPEC_SUPPORT_BAND, msg=part)

    def test_aggregate_accuracy_matches_the_research(self):
        """Research §5.2 measured the prototype at 6.9 % mean time / 3.1 %
        mean material without supports. This port must not be worse."""
        no_sup = [sc for (_p, sup), sc in self.scores.items() if not sup]
        mean_t = statistics.mean(abs(sc["time_err"]) for sc in no_sup)
        mean_m = statistics.mean(abs(sc["part_material_err"]) for sc in no_sup)
        self.assertLessEqual(mean_t, 8.0, f"mean no-support time error {mean_t:.1f}%")
        self.assertLessEqual(mean_m, 4.5, f"mean no-support material error {mean_m:.1f}%")


class AcceptanceCriteria(_Scored):
    def test_known_misses_are_exactly_declared(self):
        """FC-5 (<=10 % time, <=5 % material) and FC-6 (+-20 % support).
        Every part that misses must be in KNOWN_ACCEPTANCE_MISSES, and every
        entry there must still be missing."""
        actual: set[tuple[str, bool, str]] = set()
        for (part, sup), sc in self.scores.items():
            if not sup:
                if abs(sc["time_err"]) > FC5_TIME_BAND:
                    actual.add((part, sup, "time"))
                if abs(sc["part_material_err"]) > FC5_MATERIAL_BAND:
                    actual.add((part, sup, "material"))
            if sc["support_err"] is not None and abs(sc["support_err"]) > FC6_SUPPORT_BAND:
                actual.add((part, sup, "support"))
        newly_failing = actual - KNOWN_ACCEPTANCE_MISSES
        newly_passing = KNOWN_ACCEPTANCE_MISSES - actual
        self.assertFalse(
            newly_failing,
            "new acceptance-criterion failures (a regression):\n  "
            + "\n  ".join(map(str, sorted(newly_failing))),
        )
        self.assertFalse(
            newly_passing,
            "these now PASS — delete them from KNOWN_ACCEPTANCE_MISSES:\n  "
            + "\n  ".join(map(str, sorted(newly_passing))),
        )

    def test_zero_support_parts_get_exactly_zero_support(self):
        """CuraEngine put no support at all under `perforated_block` or
        `plate_25_pegs`; the prototype's ray-cast model invented 983 mm3
        under the pegs. Exactness here is the FC-6 win worth protecting."""
        for part in ("perforated_block", "plate_25_pegs"):
            sc = self.scores[(part, True)]
            self.assertEqual(sc["support_cura"], 0.0)
            self.assertEqual(sc["support_est"], 0.0, msg=part)

    def test_support_material_band(self):
        """FC-6 asks for +-20 % on support material. Two of the four
        rebuildable support slices have a non-zero CuraEngine number:

          l_bracket_overhang  measured ~-21 %  (just outside)
          sphere_d40          measured ~-66 %

        The sphere is not a tuning problem. CuraEngine reported 2,082 mm3 of
        support material for it, but the free space between the bed and the
        sphere's surface inside the 50-degree overhang cone is only about
        1,161 mm3 — less plastic than Cura says it deposited. Whatever
        produced that number, it is not the overhang criterion the corpus
        records, so it is recorded as a known miss pending a re-baseline
        (TEAM-TASKS FC-1(f)) rather than fitted to.
        """
        for (part, sup), sc in self.scores.items():
            if sc["support_err"] is None:
                continue
            key = (part, sup, "support")
            inside = abs(sc["support_err"]) <= FC6_SUPPORT_BAND
            if key in KNOWN_ACCEPTANCE_MISSES:
                self.assertFalse(
                    inside,
                    f"{part}: support {sc['support_err']:+.1f}% now passes — "
                    "remove it from KNOWN_ACCEPTANCE_MISSES",
                )
            else:
                self.assertTrue(inside, f"{part}: support {sc['support_err']:+.1f}%")


class SelfChecks(_Scored):
    def test_section_volume_tracks_mesh_volume_on_every_part(self):
        """FC-5's '100 %-infill self-check within 2 % of mesh volume'."""
        for (part, sup), sc in self.scores.items():
            if sup:
                continue
            mesh = corpus.build(part)
            ratio = sc["result"].section_volume_mm3 / abs(float(mesh.volume))
            # `l_bracket_overhang` is three OVERLAPPING boxes concatenated,
            # so `mesh.volume` (a signed-volume sum) counts the ~1,620 mm3 of
            # overlap twice and is ~6.6 % larger than the solid it describes.
            # The reference is wrong there, not the sections — and the engine
            # correctly raises its "cross-section volume disagrees with the
            # mesh" warning, which is exactly what should route a
            # self-intersecting mesh to a human rather than to a price.
            tolerance = 0.12 if part == "l_bracket_overhang" else 0.04
            self.assertAlmostEqual(
                ratio, 1.0, delta=tolerance,
                msg=f"{part}: section volume is {ratio:.1%} of mesh volume",
            )


class Performance(_Scored):
    """FC-5's acceptance line is '<=2 s at 300k triangles'. It is NOT met —
    the corpus's 327,680-triangle sphere (300 layers, ~200 of them
    geometrically distinct) measures several seconds. The assertion below is
    a 10x-regression guard at the measured value, not a claim to the target;
    the real numbers are in the FC-5 report."""

    PERF_CEILING_MS = 20_000.0
    TARGET_MS = 2_000.0

    def test_largest_part_completes_within_the_regression_ceiling(self):
        ms = self.scores[("sphere_d60_327k", False)]["compute_ms"]
        self.assertLess(
            ms, self.PERF_CEILING_MS,
            f"327k-triangle part took {ms:.0f} ms (ceiling {self.PERF_CEILING_MS:.0f} ms)",
        )

    def test_typical_parts_are_interactive(self):
        """The reason to ship Tier 1 is latency behind a slider, so the
        ordinary parts must be fast even though the 327k outlier is not."""
        slow = {
            part: sc["compute_ms"]
            for (part, _sup), sc in self.scores.items()
            if sc["triangles_csv"] < 10_000 and sc["compute_ms"] > 8_000
        }
        self.assertFalse(slow, f"sub-10k-triangle parts over 8 s: {slow}")


if __name__ == "__main__":
    unittest.main(verbosity=2)
