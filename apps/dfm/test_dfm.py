import unittest
from models import GeometryOutput, SlicerOutput
from dfm_logic import run_pre_slice_checks, run_post_slice_checks, evaluate_dfm_report

class TestDFMLogic(unittest.TestCase):
    def test_manifold_and_volume_checks(self):
        # Test non-manifold
        geom = GeometryOutput(
            volumeMm3=1000.0,
            surfaceAreaMm2=600.0,
            boundingBox=[10.0, 10.0, 10.0],
            triangleCount=12,
            isManifold=False
        )
        checks = run_pre_slice_checks(geom, {"materialId": "PLA", "printerId": "snowflake"})
        check_ids = [c.checkId for c in checks]
        self.assertIn("MESH_001", check_ids)

        # Test zero volume
        geom_zero = GeometryOutput(
            volumeMm3=0.0,
            surfaceAreaMm2=600.0,
            boundingBox=[10.0, 10.0, 10.0],
            triangleCount=12,
            isManifold=True
        )
        checks_zero = run_pre_slice_checks(geom_zero, {"materialId": "PLA", "printerId": "snowflake"})
        check_ids_zero = [c.checkId for c in checks_zero]
        self.assertIn("MESH_002", check_ids_zero)

    def test_build_volume_checks(self):
        # Test over-sized part for snowflake (200x200x210)
        geom = GeometryOutput(
            volumeMm3=50000.0,
            surfaceAreaMm2=12000.0,
            boundingBox=[250.0, 10.0, 10.0],
            triangleCount=120,
            isManifold=True
        )
        checks = run_pre_slice_checks(geom, {"materialId": "PLA", "printerId": "snowflake"})
        check_ids = [c.checkId for c in checks]
        self.assertIn("VOL_001", check_ids)

    def test_material_compatibility(self):
        # ABS requires heated bed, julia_basic doesn't have it
        geom = GeometryOutput(
            volumeMm3=1000.0,
            surfaceAreaMm2=600.0,
            boundingBox=[10.0, 10.0, 10.0],
            triangleCount=120,
            isManifold=True
        )
        checks = run_pre_slice_checks(geom, {"materialId": "ABS", "printerId": "julia_basic"})
        check_ids = [c.checkId for c in checks]
        self.assertIn("MAT_001", check_ids)

    def test_post_slice_support(self):
        geom = GeometryOutput(
            volumeMm3=1000.0,
            surfaceAreaMm2=600.0,
            boundingBox=[10.0, 10.0, 10.0],
            triangleCount=120,
            isManifold=True
        )
        slicer = SlicerOutput(
            printTimeSeconds=3600.0,
            filamentGrams=10.0,
            filamentMeters=2.5,
            massGrams=10.0,
            layers=50,
            supportVolumeMm3=400.0, # 40% support ratio (>30%)
            infillVolumeMm3=400.0,
            shellVolumeMm3=200.0
        )
        checks = run_post_slice_checks(slicer, geom, {"printerId": "snowflake"})
        check_ids = [c.checkId for c in checks]
        self.assertIn("SUP_001", check_ids)

if __name__ == "__main__":
    unittest.main()
