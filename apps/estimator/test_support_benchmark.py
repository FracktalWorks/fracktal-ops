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
        cls.support_cases = [
            "bunny_60mm",
            "cycloidal_50mm",
            "featuretype_80mm",
            "l_bracket_overhang",
            "perforated_block",
            "plate_25_pegs",
            "sphere_d40"
        ]
        cls.ground_truth = {}
        if os.path.exists(RESULTS_CSV):
            with open(RESULTS_CSV, newline="", encoding="utf-8") as fh:
                for row in csv.DictReader(fh):
                    if row["supports"] == "1":
                        part = row["part"][:-4]
                        if part in cls.support_cases:
                            cls.ground_truth[part] = float(row["cura_support_mm3"])

    def test_support_benchmark(self):
        if not os.path.exists(RESULTS_CSV):
            self.skipTest("results.csv not found")
        
        missing_models = []
        for case in self.support_cases:
            if case not in corpus.BUILDERS and case in corpus.MISSING_PARTS:
                missing_models.append(case)
                
        if missing_models:
            print(f"Skipping missing model assets: {missing_models}")
            
        print("\n--- Support Benchmark ---")
        failures = []
        for part in self.support_cases:
            if part not in self.ground_truth:
                continue
            if part in missing_models:
                continue
            
            cura_s = self.ground_truth[part]
            is_known_miss = (part, True, "support") in test_estimator_corpus.KNOWN_ACCEPTANCE_MISSES
            
            params = dict(BENCHMARK_PARAMETERS)
            params["supportEnabled"] = True
            s = build_fdm_settings(params, dict(BENCHMARK_MACHINE), dict(BENCHMARK_MATERIAL))
            mesh = corpus.build(part)
            zs = layer_heights(float(mesh.extents[2]), s.layer_h, s.initial_layer_h)
            profile = compute_layer_profile(mesh, zs)
            res = estimate_fdm(profile, s, mesh_volume_mm3=abs(float(mesh.volume)))
            
            est_s = res.volume_support_mm3
            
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
                    
        self.assertFalse(failures, "Acceptance threshold violated:\n" + "\n".join(failures))

if __name__ == '__main__':
    unittest.main()
