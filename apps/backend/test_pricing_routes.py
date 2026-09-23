"""
pricing.py route-level unit tests — currently just the staff-only
margin/resolvedMachine visibility gate (_is_staff_caller). Pure function,
no DB/HTTP needed.
"""

import unittest

from app.api.routes.pricing import _is_staff_caller


class TestIsStaffCaller(unittest.TestCase):
    def test_no_token_is_not_staff(self):
        self.assertFalse(_is_staff_caller(None))

    def test_customer_role_is_not_staff(self):
        self.assertFalse(_is_staff_caller({"id": "u1", "role": "customer"}))

    def test_internal_role_is_staff(self):
        self.assertTrue(_is_staff_caller({"id": "u1", "role": "internal"}))

    def test_admin_role_is_staff(self):
        self.assertTrue(_is_staff_caller({"id": "u1", "role": "admin"}))

    def test_unknown_role_is_not_staff(self):
        self.assertFalse(_is_staff_caller({"id": "u1", "role": "something_else"}))


from unittest.mock import patch, AsyncMock, MagicMock
from app.api.routes.pricing import calculate_price_endpoint, PriceRequest

class TestPricingDfm(unittest.IsolatedAsyncioTestCase):
    @patch("app.api.routes.pricing.db")
    @patch("app.services.config.get_config")
    @patch("httpx.AsyncClient.post")
    @patch("app.services.dfm_engine.analyze_with_dfm_engine")
    async def test_calculate_price_passes_process_family_to_dfm(
        self, mock_analyze, mock_post, mock_get_config, mock_db
    ):
        # Mock DB setup to bypass actual database queries
        mock_file = MagicMock()
        mock_file.id = "00000000-0000-0000-0000-000000000001"
        mock_file.boundingBoxX = None
        mock_file.boundingBoxY = None
        mock_file.boundingBoxZ = None
        mock_file.fileUrl = "gs://bucket/00000000-0000-0000-0000-000000000001"
        mock_file.originalName = "test.stl"
        mock_file.contentType = "application/octet-stream"
        mock_file.sizeBytes = 100
        mock_file.hash = "abc"
        mock_db.uploadedfile.find_unique = AsyncMock(return_value=mock_file)

        mock_machine = MagicMock(
            id="mach-1",
            name="Test Machine",
            family="SLS",
            costPerHour=10.0,
            buildVolumeX=200.0,
            buildVolumeY=200.0,
            buildVolumeZ=200.0,
            maxNozzleTempC=300.0,
            dimensions={"x": 200.0, "y": 200.0, "z": 200.0}
        )
        mock_db.machine.find_many = AsyncMock(return_value=[mock_machine])

        mock_slicer_response = MagicMock()
        mock_slicer_response.status_code = 200
        mock_slicer_response.json.return_value = {"geometry": {}, "slicer": {}}
        mock_post.return_value = mock_slicer_response

        mock_config = MagicMock()
        mock_config.processes = [
            MagicMock(id="proc-1", family="SLS")
        ]
        mock_config.materials = [
            MagicMock(id="mat-1", name="Nylon", family="SLS", densityGramsPerCm3=1.0, pricePerGram=0.1, marginPercent=10, startupCostBase=0, machineCostPerHour=0, printTemperatureC=250.0)
        ]
        mock_get_config.return_value = mock_config
        # Patch reference cache after mock_config is ready
        with patch("app.api.routes.pricing.reference_cache.get_active_processes", AsyncMock(return_value=mock_config.processes)):
            with patch("app.api.routes.pricing.reference_cache.get_active_materials", AsyncMock(return_value=mock_config.materials)):
                with patch("app.api.routes.pricing.reference_cache.get_active_machine_materials", AsyncMock(return_value=[])):
                    with patch("app.api.routes.pricing.reference_cache.get_active_precision_options", AsyncMock(return_value=[])):
                        with patch("app.api.routes.pricing.reference_cache.get_active_parameter_sets", AsyncMock(return_value=[])):
                            with patch("app.api.routes.pricing.evaluate_dfm_policy", AsyncMock(return_value={"verdict": "pass", "violations": [], "chargeIds": []})):
                                with patch("app.api.routes.pricing.run_in_threadpool", AsyncMock(return_value=(b"dummy", None, 200))):
                                    with patch("app.api.routes.pricing.compute_startup_cost", return_value={"startup_cost": 10, "precision_mul": 1, "quantity": 1}):
                                        with patch("app.api.routes.pricing.calculate_price", return_value={
                                            "unit_price": 10.0,
                                            "total_price": 10.0,
                                            "calculatedPrice": 10.0,
                                            "minimumApplied": False,
                                            "shipping_price": 0.0,
                                            "break_down": {
                                                "material_cost": 5.0,
                                                "machineTime_price": 3.0,
                                                "support_cost": 0.0,
                                                "post_processing_cost": 2.0,
                                            }
                                        }):
                                            
                                            # Mock the db.quotelineitem.create to return a dummy item
                                            mock_db.quotelineitem.create = AsyncMock(return_value=MagicMock(id="ql-1"))
                                            
                                            mock_analyze.return_value = {}
                
                                            
                                            request = PriceRequest(
                                                uploadedFileId="00000000-0000-0000-0000-000000000001",
                                                config={"materialId": "mat-1", "processId": "proc-1", "precisionId": "prec-1"},
                                            )
                                            
                                            response = await calculate_price_endpoint(request, current_user=None)
                                            
                                            # Verify dfm was called and process_family was correctly passed
                                            mock_analyze.assert_called_once()
                                            _, kwargs = mock_analyze.call_args
                                            # The route should pass "SLS" to process_family
                                            self.assertEqual(kwargs.get("process_family"), "SLS")
                                            
                                            # Verify DB create was called correctly
                                            mock_db.quotelineitem.create.assert_called_once()
                                            
                                            # Verify the response shape
                                            self.assertEqual(response.total_price, 10.0)
                                            self.assertEqual(response.calculatedPrice, 10.0)
                                            self.assertFalse(response.minimumApplied)


if __name__ == "__main__":
    unittest.main()
