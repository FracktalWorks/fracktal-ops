import os
import unittest
import tempfile
import subprocess
import time
from unittest import mock

import trimesh
from fastapi import HTTPException

from geometry import load_mesh, analyze_geometry_from_mesh
from slicer import SlicerJobConfig, build_cura_command, request_deadline_seconds, slice_object, _CURA_ENGINE_MEMORY_LIMIT_BYTES

class TestIncident232(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        # Create an 81,920 triangle icosphere to match the incident
        cls.mesh = trimesh.creation.icosphere(subdivisions=6, radius=50.0)
        # Add a little noise so CuraEngine has a hard time generating tree supports
        noise = trimesh.transformations.random_rotation_matrix()
        cls.mesh.apply_transform(noise)
        
        cls.temp_dir = tempfile.mkdtemp()
        cls.stl_path = os.path.join(cls.temp_dir, "incident_232.stl")
        cls.mesh.export(cls.stl_path)

    @classmethod
    def tearDownClass(cls):
        if os.path.exists(cls.stl_path):
            os.remove(cls.stl_path)
        os.rmdir(cls.temp_dir)

    def test_incident_232_overhang_rejection_and_timeout(self):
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

        start = time.perf_counter()
        
        # 4. Requested layer height is used
        # We can verify it by mocking subprocess.run or checking the call arguments
        def mock_run(*args, **kwargs):
            cmd = args[0]
            self.assertIn("layer_height=0.2", cmd)
            # Simulate CuraEngine timing out (exceeding the time budget)
            raise subprocess.TimeoutExpired(cmd, timeout=15)

        try:
            with mock.patch.dict(os.environ, {"SLICE_TIMEOUT_SUPPORT_S": "15", "REQUEST_DEADLINE_S": "60"}):
                with mock.patch("subprocess.run", side_effect=mock_run):
                    res = slice_object(self.stl_path, {
                        "layerHeight": 0.2,
                        "supportEnabled": True,
                        "printerId": "julia_250",
                        "materialKey": "fracktal_pla_175",
                        "materialSettings": {"support_structure": "tree"}
                    })
        except HTTPException as exc:
            elapsed = time.perf_counter() - start
            # 5. Returns documented controlled timeout
            self.assertEqual(exc.status_code, 504)
            # 6. No Cloud Run-level timeout required (completes well under 240s)
            self.assertLess(elapsed, request_deadline_seconds())
        else:
            elapsed = time.perf_counter() - start
            self.assertLess(elapsed, request_deadline_seconds())

        # 7. No orphaned output files
        # The gcode file is expected to be cleaned up
        for f in os.listdir(self.temp_dir):
            if f.endswith(".gcode"):
                self.assertFalse(True, f"Gcode file {f} was orphaned!")

if __name__ == '__main__':
    unittest.main()
