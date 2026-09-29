import unittest
import os
import csv
import time
import statistics
import sys
from unittest import TestCase
from pathlib import Path

# Add estimator to path so we can import its modules
sys.path.insert(0, os.path.dirname(__file__))

import corpus
from corpus_settings import BENCHMARK_MACHINE, BENCHMARK_MATERIAL, BENCHMARK_PARAMETERS
from fdm_model import estimate_fdm
from sections import compute_layer_profile, layer_heights
from settings import build_fdm_settings
import test_estimator_corpus

RESULTS_CSV = os.path.abspath(
    os.path.join(
        os.path.dirname(__file__), "..", "..",
        "docs", "research", "fdm-costing", "results.csv",
    )
)

class TestSupportBenchmark(TestCase):
    @classmethod
    def setUpClass(cls):
        # The 7 parts from results.csv that have supports=1
        cls.expected_cases = [
            "bunny_60mm",
            "cycloidal_50mm",
            "featuretype_80mm",
            "l_bracket_overhang",
            "perforated_block",
            "plate_25_pegs",
            "sphere_d40"
        ]
        
        # Explicit exclusions with reasons
        cls.missing_models = {
            "bunny_60mm": "External mesh not committed to the repository",
            "cycloidal_50mm": "External mesh not committed to the repository",
            "featuretype_80mm": "External mesh not committed to the repository"
        }
        
        cls.ground_truth = {}
        if os.path.exists(RESULTS_CSV):
            with open(RESULTS_CSV, newline="", encoding="utf-8") as fh:
                for row in csv.DictReader(fh):
                    if row["supports"] == "1":
                        part = row["part"][:-4]
                        cls.ground_truth[part] = float(row["cura_support_mm3"])

    def test_legacy_normal_support_benchmark(self):
        """
        Evaluates the legacy normal-support ground truth (results.csv).
        This does NOT represent production FC-6 tree supports, which are
        intentionally rejected as unsupported.
        """
        if not os.path.exists(RESULTS_CSV):
            self.fail("results.csv not found")
            
        print("\n--- Legacy Normal-Support Benchmark ---")
        failures = []
        executed_cases = 0
        zero_cases = 0
        
        for part in self.expected_cases:
            if part not in self.ground_truth:
                self.fail(f"Missing ground truth for expected case {part}")
                
            if part in self.missing_models:
                print(f"{part:<20} Skipped: {self.missing_models[part]}")
                continue
                
            if part not in corpus.BUILDERS:
                self.fail(f"Missing mesh for expected case {part} without an explicit exclusion")
            
            cura_s = self.ground_truth[part]
            is_known_miss = (part, True, "support") in test_estimator_corpus.KNOWN_ACCEPTANCE_MISSES
            
            params = dict(BENCHMARK_PARAMETERS)
            params["supportEnabled"] = True
            params["supportType"] = "normal" # Explicitly normal
            s = build_fdm_settings(params, dict(BENCHMARK_MACHINE), dict(BENCHMARK_MATERIAL))
            
            mesh = corpus.build(part)
            zs = layer_heights(float(mesh.extents[2]), s.layer_h, s.initial_layer_h)
            profile = compute_layer_profile(mesh, zs)
            res = estimate_fdm(profile, s, mesh_volume_mm3=abs(float(mesh.volume)))
            
            est_s = res.volume_support_mm3
            executed_cases += 1
            
            if est_s == 0.0:
                zero_cases += 1
                
            if cura_s == 0.0:
                if est_s > 0.0:
                    failures.append(f"{part}: Expected 0.0 support, got {est_s:.1f}")
                print(f"{part:<20} Cura: 0.0, Est: {est_s:.1f}, OK")
            else:
                err = abs(est_s - cura_s) / cura_s * 100.0
                if err > 20.0:
                    if is_known_miss:
                        print(f"{part:<20} Cura: {cura_s:.1f}, Est: {est_s:.1f}, Err: {err:.1f}% [KNOWN MISS]")
                    else:
                        failures.append(f"{part}: Error {err:.1f}% > 20% (Cura: {cura_s:.1f}, Est: {est_s:.1f})")
                        print(f"{part:<20} Cura: {cura_s:.1f}, Est: {est_s:.1f}, Err: {err:.1f}% [FAIL]")
                else:
                    if is_known_miss:
                        failures.append(f"{part}: Expected to fail (known miss), but passed with err {err:.1f}%")
                        print(f"{part:<20} Cura: {cura_s:.1f}, Est: {est_s:.1f}, Err: {err:.1f}% [PASS - REMOVE FROM MISSES!]")
                    else:
                        print(f"{part:<20} Cura: {cura_s:.1f}, Est: {est_s:.1f}, Err: {err:.1f}% [OK]")
                        
        print("\n--- Summary ---")
        print(f"Expected cases: {len(self.expected_cases)}")
        print(f"Executed cases: {executed_cases}")
        print(f"Skipped cases:  {len(self.missing_models)}")
        print(f"Zero support cases: {zero_cases}")
                    
        self.assertFalse(failures, "Acceptance threshold violated:\n" + "\n".join(failures))

    def test_production_tree_support_safe_fallback(self):
        """
        Verifies that requesting tree supports (the FC-1 production default)
        completes successfully as a safe fallback approximation, emits a warning, 
        and returns a numeric estimate suitable for the provisional-review flow.
        """
        params = dict(BENCHMARK_PARAMETERS)
        params["supportEnabled"] = True
        params["supportType"] = "tree"
        params["supportDensityPercent"] = 0
        s = build_fdm_settings(params, dict(BENCHMARK_MACHINE), dict(BENCHMARK_MATERIAL))
        
        mesh = corpus.build("l_bracket_overhang")
        zs = layer_heights(float(mesh.extents[2]), s.layer_h, s.initial_layer_h)
        profile = compute_layer_profile(mesh, zs)
        
        res = estimate_fdm(profile, s, mesh_volume_mm3=abs(float(mesh.volume)))
        
        self.assertGreater(res.volume_support_mm3, 0)
        self.assertGreater(res.time_support_s, 0)
        warning_found = any("tree" in w.lower() and "approx" in w.lower() for w in res.warnings)
        self.assertTrue(warning_found, "Missing 'tree' and 'approx' warning string for safe fallback")

if __name__ == '__main__':
    unittest.main()
