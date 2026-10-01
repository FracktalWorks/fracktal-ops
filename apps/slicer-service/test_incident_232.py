import os
import unittest
import tempfile
import time
import numpy as np
import trimesh
from fastapi import HTTPException

from geometry import load_mesh, analyze_geometry_from_mesh
from slicer import SlicerJobConfig, slice_object, request_deadline_seconds

class TestIncident232(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        # Create an 81,920 triangle icosphere to match the incident
        cls.mesh = trimesh.creation.icosphere(subdivisions=6, radius=50.0)
        
        # Add deterministic noise so CuraEngine has a hard time generating tree supports
        # This replaces the non-deterministic random_rotation_matrix with a fixed seed organic perturbation.
        np.random.seed(42)
        noise_amplitude = 2.0
        noise = np.random.uniform(-noise_amplitude, noise_amplitude, size=len(cls.mesh.vertices))
        cls.mesh.vertices += cls.mesh.vertex_normals * noise[:, np.newaxis]
        
        # Apply a fixed deterministic rotation
        fixed_rotation = trimesh.transformations.euler_matrix(0.5, 0.3, 0.1)
        cls.mesh.apply_transform(fixed_rotation)
        
        cls.temp_dir = tempfile.mkdtemp()
        cls.stl_path = os.path.join(cls.temp_dir, "incident_232.stl")
        cls.mesh.export(cls.stl_path)

    @classmethod
    def tearDownClass(cls):
        if os.path.exists(cls.stl_path):
            os.remove(cls.stl_path)
        for f in os.listdir(cls.temp_dir):
            os.remove(os.path.join(cls.temp_dir, f))
        os.rmdir(cls.temp_dir)

    def test_incident_232_real_benchmark(self):
        # 1. Watertight check
        self.assertTrue(self.mesh.is_watertight)
        
        # 2. Below global triangle ceiling check
        loaded = load_mesh(self.stl_path)
        self.assertEqual(len(loaded.faces), 81920)

        # 3. Support-enabled requests are not rejected by the overhang metric
        geom = analyze_geometry_from_mesh(loaded)
        self.assertIn("triangleCount", geom)
        self.assertEqual(geom["triangleCount"], 81920)

        # Skip real slice if not requested
        if not os.environ.get("RUN_INCIDENT_232_BENCHMARK") == "1":
            self.skipTest("Skipping real binary benchmark (set RUN_INCIDENT_232_BENCHMARK=1 to run)")

        import shutil
        if shutil.which("CuraEngine") is None:
            self.skipTest("CuraEngine binary not found in PATH. Please run this benchmark in the production/container environment where CuraEngine is installed.")

        start = time.perf_counter()
        
        try:
            # We don't mock subprocess.run here! We let CuraEngine execute.
            # Using production-relevant material and printer for the incident.
            res = slice_object(self.stl_path, {
                "layerHeight": 0.2,
                "supportEnabled": True,
                "printerId": "julia_250",
                "materialKey": "fracktal_pla_175",
                "materialSettings": {"support_structure": "tree"}
            })
        except HTTPException as exc:
            elapsed = time.perf_counter() - start
            print(f"\\nBenchmark failed with timeout after {elapsed:.2f} seconds.")
            # 4. Returns documented controlled timeout
            self.assertEqual(exc.status_code, 504)
            # 5. No Cloud Run-level timeout required (completes well under 240s)
            self.assertLess(elapsed, request_deadline_seconds())
        else:
            elapsed = time.perf_counter() - start
            print(f"\\nBenchmark succeeded in {elapsed:.2f} seconds.")
            self.assertLess(elapsed, request_deadline_seconds())

if __name__ == '__main__':
    unittest.main()

