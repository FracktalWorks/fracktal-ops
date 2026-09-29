"""
Contract §5 settings resolution/verification — `tier2_settings.py`.

Two kinds of test:

  - **Drift guard against the real slicer-service code.** `resolve()`
    mirrors rules that live in `apps/slicer-service`. `SlicerServiceAgreement`
    runs slicer-service's own `build_cura_command` in a subprocess (its own
    import path, so its `geometry`/`profiles`/`models` modules cannot collide
    with this service's) for a grid of printers x tiers x materials x infill x
    support, parses the actual CuraEngine `-s` arguments it emits, and asserts
    `resolve().applied` equals them key by key. If slicer-service changes a
    rule, this fails instead of the verification silently checking the wrong
    thing.
  - **Divergence detection.** A request that differs from what the slicer
    will run is caught, with the right source; one that matches is clean.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import unittest

import tier2_settings as t2
from models import EstimateRequest

HERE = os.path.dirname(os.path.abspath(__file__))
SLICER_DIR = os.path.abspath(os.path.join(HERE, "..", "slicer-service"))

GLOBAL_ONLY = {"layer_height", "layer_height_0", "machine_acceleration", "machine_max_jerk_xy"}

_ORACLE = r'''
import json, os, sys
sys.path.insert(0, os.getcwd())
from profiles import resolve_printer_profile
from materials import load_material
from cura_command import SlicerJobConfig, build_cura_command

out = []
for c in json.load(sys.stdin):
    rp = resolve_printer_profile(c["printerId"])
    pid = rp.definition_filename.replace(".def.json", "")
    mp = load_material(c["materialKey"], printer_id=pid)
    cfg = SlicerJobConfig(
        stl_path="x.stl", gcode_path="x.gcode", printer_id=pid,
        material_key=c["materialKey"], quality_tier=c["qualityType"],
        layer_height_mm=float(c["layerHeight"]),
        nozzle_size_mm=float(c["nozzleSizeMm"]) if c.get("nozzleSizeMm") else None,
        infill_percent=float(int(c["infillPercent"])),
        support_enabled=c["supportEnabled"] == "true",
        bed_temperature=mp.bed_temperature_c or 60.0,
        print_temperature=mp.print_temperature_c or 205.0,
        material_overrides=mp.extra_settings,
    )
    g = build_cura_command(cfg)
    for t in g.temp_files:
        try: os.unlink(t)
        except OSError: pass
    glob, ext = {}, {}
    a = g.args; i = 0
    while i < len(a):
        tok = a[i]
        if tok == "-s" and i + 1 < len(a):
            k, _, v = a[i + 1].partition("="); glob[k] = v; i += 2; continue
        if tok == "-e0" and i + 2 < len(a) and a[i + 1] == "-s":
            k, _, v = a[i + 2].partition("="); ext[k] = v; i += 3; continue
        i += 1
    out.append({"global": glob, "e0": ext, "materialSource": mp.source})
json.dump(out, sys.stdout)
'''


def _body(printer="julia_advanced", material="pla", lh=0.2, quality=None,
          infill=20, support=False, **extra) -> dict:
    b = {
        "scale": {"unit": "mm", "factor": 1.0},
        "orientation": {"rotationXDeg": 0, "rotationYDeg": 0, "rotationZDeg": 0},
        "process": "fdm",
        "parameters": {"layerHeightMm": lh, "infillPercent": infill, "supportEnabled": support},
        "machine": {"slicerPrinterId": printer},
        "material": {"slicerMaterialKey": material, "densityGCm3": 1.24},
        "backend": "slicer",
    }
    if quality:
        b["machine"]["qualityProfileKey"] = quality
    for k, v in extra.items():
        section, _, field = k.partition("__")
        if section == "speeds":
            b["machine"].setdefault("speeds", {})[field] = v
        else:
            b[section][field] = v
    return b


def _req(**kw) -> EstimateRequest:
    return EstimateRequest.model_validate(_body(**kw))


@unittest.skipUnless(os.path.isdir(SLICER_DIR), "apps/slicer-service not checked out")
class SlicerServiceAgreement(unittest.TestCase):
    """resolve().applied must equal what slicer-service's build_cura_command emits."""

    def _oracle(self, plans: list[t2.Tier2Plan]) -> list[dict]:
        configs = [p.form for p in plans]
        r = subprocess.run(
            [sys.executable, "-c", _ORACLE], input=json.dumps(configs),
            capture_output=True, text=True, cwd=SLICER_DIR, timeout=600,
        )
        self.assertEqual(r.returncode, 0, r.stderr[-3000:])
        return json.loads(r.stdout)

    def _check(self, cases: list[dict]) -> int:
        plans = [t2.resolve(_req(**c)) for c in cases]
        truths = self._oracle(plans)
        checked = 0
        for case, plan, truth in zip(cases, plans, truths, strict=True):
            self.assertEqual(truth["materialSource"], plan.material.filename, case)
            for key, mine in plan.applied.items():
                if mine is None:
                    continue  # declared unverifiable (printer-definition chain)
                scope = truth["global"] if key in GLOBAL_ONLY else {**truth["global"], **truth["e0"]}
                if key == "support_enable" and key not in scope:
                    theirs = False
                else:
                    self.assertIn(key, scope, f"{case}: slicer does not emit {key}")
                    theirs = t2._literal(scope[key])
                self.assertTrue(
                    t2._same(mine, theirs),
                    f"{case}: {key} resolve()={mine!r} but slicer-service emits {theirs!r}",
                )
                checked += 1
        return checked

    def test_every_material_on_one_printer(self):
        mats = t2.material_keys()
        self.assertGreater(len(mats), 15)
        cases = [
            dict(material=m, infill=inf, support=sup)
            for m in mats for inf in (20, 90) for sup in (False, True)
        ]
        self.assertGreater(self._check(cases), 1000)

    def test_printers_tiers_and_layer_heights(self):
        cases = []
        for p in ("julia_advanced", "julia_pro_dual", "twin_dragon_600", "volterra_300_alf", "snowflake"):
            for lh, q in ((0.2, None), (0.15, "high"), (0.1, "ultra"), (0.3, None), (0.15, "normal")):
                for m in ("pla", "peek", "tpu95a"):
                    cases.append(dict(printer=p, lh=lh, quality=q, material=m, support=True))
        self.assertGreater(self._check(cases), 1000)

    def test_explicit_nozzle(self):
        cases = [dict(nozzleDiameterMm=0.6, lh=0.3, material="pla", support=True)]
        cases[0] = dict(material="pla", lh=0.3, support=True, machine__nozzleDiameterMm=0.6)
        self._check(cases)


class MaterialKeyShape(unittest.TestCase):
    """Issue #248: the key must reach slicer-service in a shape it resolves."""

    def test_bare_key_sent_bare(self):
        m = t2.resolve_material("cf-nylon")
        self.assertEqual(m.transmit_key, "cf-nylon")
        self.assertEqual(m.filename, "fracktal_cf-nylon_175.xml.fdm_material")

    def test_full_stem_reduced_to_bare_key(self):
        # Bare, because slicer-service keys its support-angle fallback on the
        # normalised key and 'fracktal-cf-nylon-175' would miss it.
        self.assertEqual(t2.resolve_material("fracktal_cf-nylon_175").transmit_key, "cf-nylon")

    def test_half_prefixed_shape_from_pricing_py_is_repaired(self):
        # pricing.py's `fracktal_` + key, which slicer-service 400s.
        self.assertEqual(t2.resolve_material("fracktal_cf-nylon").transmit_key, "cf-nylon")
        self.assertEqual(t2.resolve_material("fracktal_pla").transmit_key, "pla")

    def test_display_name_normalised(self):
        self.assertEqual(t2.resolve_material("CF Nylon").transmit_key, "cf-nylon")

    def test_alias_resolves_to_aliased_file(self):
        self.assertEqual(t2.resolve_material("pa6").filename, "fracktal_cf-nylon_175.xml.fdm_material")

    def test_unknown_key_is_a_request_error_not_pla(self):
        with self.assertRaises(t2.Tier2RequestError):
            t2.resolve_material("unobtainium")


class DivergenceDetection(unittest.TestCase):
    def test_request_matching_the_seed_is_clean(self):
        plan = t2.resolve(_req(
            parameters__wallCount=2, parameters__topLayers=4, parameters__bottomLayers=4,
            parameters__initialLayerHeightMm=0.3, parameters__lineWidthMm=0.42,
            parameters__infillPattern="triangles", parameters__adhesionType="brim",
            speeds__wall=34, speeds__innerWall=45, speeds__skin=48, speeds__infill=60,
            speeds__travel=120, machine__accelerationMmS2=1000, machine__jerkMmS=20,
            machine__minLayerTimeS=6,
        ))
        self.assertEqual(plan.divergences, [])

    def test_wall_count_the_slicer_cannot_take_is_blocking(self):
        plan = t2.resolve(_req(parameters__wallCount=3))
        self.assertEqual(len(plan.blocking), 1)
        d = plan.blocking[0]
        self.assertEqual((d["key"], d["requested"], d["applied"]), ("wall_line_count", 3, 2))
        self.assertIn("machine-class seed", d["source"])

    def test_material_speed_override_is_caught(self):
        """PEEK's XML sets speed_print=10 and speed_wall_0=10: a request
        carrying the machine's own speeds diverges on every print speed."""
        plan = t2.resolve(_req(material="peek", speeds__wall=34, speeds__infill=60,
                               speeds__travel=120))
        keys = {d["key"]: d for d in plan.blocking}
        self.assertEqual(keys["speed_wall_0"]["applied"], 10)
        self.assertIn("material override", keys["speed_wall_0"]["source"])
        self.assertAlmostEqual(keys["speed_infill"]["applied"], 10.0)
        self.assertIn("speed_print", keys["speed_infill"]["source"])
        self.assertNotIn("speed_travel", keys)  # travel is never scaled

    def test_speed_multiplier_the_slicer_cannot_honour(self):
        plan = t2.resolve(_req(speeds__infill=60, material__speedMultiplier=0.8))
        self.assertEqual([d["key"] for d in plan.blocking], ["speed_infill"])
        self.assertEqual(plan.blocking[0]["requested"], 48.0)

    def test_fractional_infill_cannot_be_sent(self):
        plan = t2.resolve(_req(infill=12.5))
        self.assertEqual(plan.form["infillPercent"], "12")
        self.assertEqual([d["key"] for d in plan.blocking], ["infill_sparse_density"])

    def test_initial_layer_height_comes_from_the_nozzle_matrix(self):
        plan = t2.resolve(_req(parameters__initialLayerHeightMm=0.2))
        self.assertEqual(plan.blocking[0]["key"], "layer_height_0")
        self.assertEqual(plan.blocking[0]["applied"], 0.3)

    def test_support_keys_ignored_when_support_off(self):
        plan = t2.resolve(_req(parameters__supportType="normal", support=False))
        self.assertEqual(plan.divergences, [])

    def test_support_type_diverges_when_support_on(self):
        plan = t2.resolve(_req(parameters__supportType="normal", support=True))
        self.assertEqual([(d["key"], d["applied"]) for d in plan.blocking],
                         [("support_structure", "tree")])

    def test_support_density_mismatch_blocks(self):
        # The record sets support_infill_rate (Fracktory's tree supports: 0 %),
        # so a request for 15 % is a real, pricing-relevant divergence.
        plan = t2.resolve(_req(parameters__supportDensityPercent=15, support=True))
        self.assertEqual([(d["key"], d["applied"]) for d in plan.blocking],
                         [("support_infill_rate", 0.0)])

    def test_catalog_machines_use_their_own_record(self):
        self.assertEqual(t2.machine_class_for("volterra_300_alf"), "volterra_300_alf")
        self.assertEqual(t2.machine_class_for("twin_dragon_600"), "twin_dragon_600")
        self.assertEqual(t2.machine_class_for("julia_plus"), "julia_250")
        plan = t2.resolve(_req(printer="twin_dragon_600"))
        self.assertEqual(plan.machine_class, "twin_dragon_600")
        self.assertEqual(plan.applied["speed_infill"], 100.0)

    def test_unknown_printer_and_quality_are_request_errors(self):
        with self.assertRaises(t2.Tier2RequestError):
            t2.resolve(_req(printer="prusa_mk4"))
        with self.assertRaises(t2.Tier2RequestError):
            t2.resolve(_req(quality="julia_advanced_std"))
        with self.assertRaises(t2.Tier2RequestError):
            t2.resolve(EstimateRequest.model_validate(
                {**_body(), "machine": {}}))

    def test_form_never_rotates_and_sends_quality_explicitly(self):
        plan = t2.resolve(_req(lh=0.15))
        self.assertEqual(plan.form["qualityType"], "high")  # inferred, as the slicer would
        self.assertEqual({plan.form[k] for k in ("rotationXDeg", "rotationYDeg", "rotationZDeg")}, {"0"})


class Observation(unittest.TestCase):
    def setUp(self):
        self.plan = t2.resolve(_req())  # 0.2 / 0.3 mm layers, support off, 20 %

    def _slicer(self, **kw):
        s = {"layers": 49, "supportVolumeMm3": 0.0, "infillVolumeMm3": 1000.0}
        s.update(kw)
        return s

    def test_matching_output_is_clean(self):
        self.assertEqual(t2.observe(self.plan, self._slicer(), 10.0, 1000.0), [])

    def test_half_sliced_mesh_is_caught(self):
        """The real case: slicer-service slices only the part of an un-grounded
        mesh above z = 0 (a centred 10 mm cube -> 24 layers)."""
        d = t2.observe(self.plan, self._slicer(layers=24), 10.0, 1000.0)
        self.assertEqual([x["key"] for x in d], ["layer_count"])
        self.assertTrue(d[0]["pricingRelevant"])

    def test_ignored_layer_height_is_caught(self):
        """The 2026-07-16 bug: every layer height sliced the same (0.3 mm)."""
        d = t2.observe(self.plan, self._slicer(layers=33), 10.0, 1000.0)
        self.assertEqual(d[0]["key"], "layer_count")

    def test_support_when_requested_off_is_caught(self):
        d = t2.observe(self.plan, self._slicer(supportVolumeMm3=250.0), 10.0, 1000.0)
        self.assertEqual([x["key"] for x in d], ["support_enable"])

    def test_ignored_infill_density_is_reported_advisory(self):
        """B0: 5 % and 80 % sliced identically — infill volume 4x off.
        Reported (unverified), not blocking: Tier 1 is not a reliable enough
        reference on thin-walled parts to veto a slice (INFILL_RATIO_BAND)."""
        d = t2.observe(self.plan, self._slicer(infillVolumeMm3=4000.0), 10.0, 1000.0)
        self.assertEqual([x["key"] for x in d], ["infill_sparse_density"])
        self.assertEqual(d[0]["applied"], 80.0)
        self.assertFalse(d[0]["pricingRelevant"])

    def test_infill_at_zero_percent_request_is_blocking(self):
        plan = t2.resolve(_req(infill=0))
        d = t2.observe(plan, self._slicer(infillVolumeMm3=900.0), 10.0, 0.0)
        self.assertEqual([(x["key"], x["pricingRelevant"]) for x in d],
                         [("infill_sparse_density", True)])

    def test_infill_check_skipped_without_enough_expected_infill(self):
        self.assertEqual(t2.observe(self.plan, self._slicer(infillVolumeMm3=40.0), 10.0, 20.0), [])


if __name__ == "__main__":
    unittest.main()
