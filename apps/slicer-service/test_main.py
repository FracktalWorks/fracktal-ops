import unittest
from fastapi.testclient import TestClient
import tempfile
import os
import trimesh
from unittest.mock import patch
from main import app

class TestMain(unittest.TestCase):
    def setUp(self):
        self.client = TestClient(app)

    def test_analyze_rotation_applied(self):
        # Create a cone
        mesh = trimesh.creation.cone(radius=10.0, height=30.0)
        
        with tempfile.NamedTemporaryFile(suffix=".stl", delete=False) as f:
            mesh.export(f.name, file_type="stl")
            temp_path = f.name
        
        try:
            # Mock slice_object and os.remove
            with patch("main.slice_object") as mock_slice, patch("os.remove") as mock_remove:
                mock_slice.return_value = {
                    "gcodePath": "dummy.gcode",
                    "logOutput": "Print time (s): 3600\nFilament (mm^3): 1000.0\n"
                }
                
                with open(temp_path, "rb") as file_obj:
                    response = self.client.post(
                        "/analyze",
                        files={"file": ("cone.stl", file_obj, "application/octet-stream")},
                        data={"rotationX": 180.0}
                    )
                
                self.assertEqual(response.status_code, 200)
                
                call_args = mock_slice.call_args[0]
                passed_temp_path = call_args[0]
                
                rotated_mesh = trimesh.load(passed_temp_path, force="mesh")
                
                self.assertLess(rotated_mesh.bounds[0][2], -10.0, f"Expected Z min < -10, got {rotated_mesh.bounds[0][2]}")
                self.assertLess(rotated_mesh.bounds[1][2], 10.0, f"Expected Z max < 10, got {rotated_mesh.bounds[1][2]}")
                
        finally:
            if os.path.exists(temp_path):
                os.remove(temp_path)

