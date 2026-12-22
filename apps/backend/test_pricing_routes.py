"""
pricing.py route-level unit tests — the staff-only margin/resolvedMachine
visibility gate (_is_staff_caller) and the materialKey sent to slicer-service
(_slicer_material_key, issue #248). Pure functions, no DB/HTTP needed.
"""

import unittest
from unittest.mock import AsyncMock, MagicMock, patch

from app.api.routes.pricing import (
    PriceRequest,
    _is_staff_caller,
    _slicer_material_key,
    calculate_price_endpoint,
)


# Route tests, not rate-limit tests: the compute limiter is shared process
# state, so a fast suite making >20 /calculate calls a minute from one test
# client 429s. Switched off for this module only (the limiter itself is
# covered by test_compute_rate_limit.py).
_rate_limit_patch = None


def setUpModule():
    global _rate_limit_patch
    from unittest.mock import patch as _patch
    _rate_limit_patch = _patch("app.api.core.rate_limit.ComputeRateLimit.__call__", new=_no_rate_limit)
    _rate_limit_patch.start()


def tearDownModule():
    if _rate_limit_patch:
        _rate_limit_patch.stop()


async def _no_rate_limit(self, request):
    return None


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


class TestSlicerMaterialKey(unittest.TestCase):
    """Issue #248. The live slicer-service resolves a BARE key ("pla",
    "cf-nylon") or the full canonical stem ("fracktal_pla_175") and answers
    the half-prefixed shape ("fracktal_pla") with 400 Invalid material id --
    verified against the live service 2026-09-24. This route used to build
    that half-prefixed shape, failing every quote for every material that
    has a slicerMaterialKey."""

    def test_bare_database_key_is_sent_unchanged(self):
        for key in ("pla", "cf-nylon", "petg", "abs+", "tpu85a", "ultem9085"):
            self.assertEqual(_slicer_material_key({"slicerMaterialKey": key, "label": "X"}), key)

    def test_never_invents_the_half_prefixed_shape(self):
        for key in ("pla", "cf-nylon", "petg"):
            self.assertFalse(
                _slicer_material_key({"slicerMaterialKey": key}).startswith("fracktal_"),
                f"{key!r} must not gain a fracktal_ prefix",
            )

    def test_a_full_canonical_stem_is_passed_through_untouched(self):
        self.assertEqual(
            _slicer_material_key({"slicerMaterialKey": "fracktal_pla_175"}), "fracktal_pla_175"
        )

    def test_falls_back_to_the_label_then_to_pla(self):
        self.assertEqual(_slicer_material_key({"slicerMaterialKey": None, "label": "ABS"}), "ABS")
        self.assertEqual(_slicer_material_key({"slicerMaterialKey": "", "label": "ABS"}), "ABS")
        self.assertEqual(_slicer_material_key({"slicerMaterialKey": None}), "PLA")
        self.assertEqual(_slicer_material_key({}), "PLA")
        self.assertEqual(_slicer_material_key(None), "PLA")

    def test_surrounding_whitespace_is_stripped(self):
        # production labels carry trailing spaces ('PLA ', 'ABS ')
        self.assertEqual(_slicer_material_key({"slicerMaterialKey": None, "label": "PLA "}), "PLA")
        self.assertEqual(_slicer_material_key({"slicerMaterialKey": " pla "}), "pla")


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

    @patch("app.api.routes.pricing.db")
    @patch("app.services.config.get_config")
    @patch("httpx.AsyncClient.post")
    @patch("app.services.dfm_engine.analyze_with_dfm_engine")
    async def test_calculate_price_handles_dfm_complexity_notice(
        self, mock_analyze, mock_post, mock_get_config, mock_db
    ):
        from app.services.dfm_engine import DfmComplexityNotice
        mock_file = MagicMock()
        mock_file.id = "00000000-0000-0000-0000-000000000001"
        mock_file.boundingBoxX = None
        mock_file.boundingBoxY = None
        mock_file.boundingBoxZ = None
        mock_file.fileUrl = "gs://bucket/00000000-0000-0000-0000-000000000001"
        mock_file.originalName = "complex.stl"
        mock_file.contentType = "application/octet-stream"
        mock_file.sizeBytes = 100
        mock_file.hash = "abc"
        mock_db.uploadedfile.find_unique = AsyncMock(return_value=mock_file)

        mock_machine = MagicMock(
            id="mach-1",
            name="Test Machine",
            family="FDM",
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
            MagicMock(id="proc-1", family="FDM")
        ]
        mock_config.materials = [
            MagicMock(id="mat-1", name="PLA", family="FDM", densityGramsPerCm3=1.24, pricePerGram=0.1, marginPercent=10, startupCostBase=0, machineCostPerHour=0, printTemperatureC=210.0)
        ]
        mock_get_config.return_value = mock_config

        with patch("app.api.routes.pricing.reference_cache.get_active_processes", AsyncMock(return_value=mock_config.processes)):
            with patch("app.api.routes.pricing.reference_cache.get_active_materials", AsyncMock(return_value=mock_config.materials)):
                with patch("app.api.routes.pricing.reference_cache.get_active_machine_materials", AsyncMock(return_value=[])):
                    with patch("app.api.routes.pricing.reference_cache.get_active_precision_options", AsyncMock(return_value=[])):
                        with patch("app.api.routes.pricing.reference_cache.get_active_parameter_sets", AsyncMock(return_value=[])):
                            with patch("app.api.routes.pricing.run_in_threadpool", AsyncMock(return_value=(b"dummy", None, 200))):
                                with patch("app.api.routes.pricing.compute_startup_cost", return_value={"startup_cost": 10, "precision_mul": 1, "quantity": 1}):
                                    with patch("app.api.routes.pricing.calculate_price", side_effect=lambda payload: {
                                        "unit_price": 25.0,
                                        "total_price": 25.0,
                                        "calculatedPrice": 25.0,
                                        "minimumApplied": False,
                                        "shipping_price": 0.0,
                                        "break_down": {
                                            "material_cost": 10.0,
                                            "machineTime_price": 10.0,
                                            "support_cost": 0.0,
                                            "post_processing_cost": 5.0,
                                        },
                                        "fitReport": payload.get("fitReport"),
                                    }):
                                        mock_db.quotelineitem.create = AsyncMock(return_value=MagicMock(id="ql-complex"))
                                        mock_analyze.side_effect = DfmComplexityNotice("Exceeds cap", triangle_count=309223, limit=250000)

                                        request = PriceRequest(
                                            uploadedFileId="00000000-0000-0000-0000-000000000001",
                                            config={"materialId": "mat-1", "processId": "proc-1", "precisionId": "prec-1"},
                                        )

                                        response = await calculate_price_endpoint(request, current_user=None)

                                        # Pricing succeeds
                                        self.assertEqual(response.total_price, 25.0)
                                        # DFM verdict is consult
                                        self.assertEqual(response.dfmVerdict, "consult")
                                        self.assertIsNone(response.dfmScore)

                                        # fitReport carries structured DFM_TRIANGLE_LIMIT violation
                                        self.assertIsNotNone(response.fitReport)
                                        violations = [v for v in response.fitReport if v.get("code") == "DFM_TRIANGLE_LIMIT"]
                                        self.assertEqual(len(violations), 1)
                                        self.assertEqual(violations[0]["check"], "dfm_complexity")
                                        self.assertEqual(violations[0]["action"], "consult")

                                        # DB quotelineitem was created with consult and persisted dfmAnalysisJson
                                        mock_db.quotelineitem.create.assert_called_once()
                                        _, call_kwargs = mock_db.quotelineitem.create.call_args
                                        created_data = call_kwargs["data"]
                                        self.assertEqual(created_data["dfmVerdict"], "consult")
                                        self.assertIsNone(created_data["dfmScore"])

                                        # The failure record carries how the run was made (2026-12-15).
                                        stored = created_data["dfmAnalysisJson"].data
                                        self.assertEqual(stored["status"], "failed")
                                        self.assertEqual(stored["code"], "DFM_TRIANGLE_LIMIT")
                                        prov = stored["_provenance"]
                                        self.assertEqual(set(prov), {"analyzedAt", "backendRelease", "dfmEngineVersion", "inputs", "dfmMinScore"})
                                        self.assertEqual(set(prov["inputs"]), {"materialKey", "processFamily", "rotationDeg", "overhangThresholdDeg",
                                                                              "thinWallLimitMm", "trappedVolumeLimitMm3", "powderEscapeLimitMm"})
                                        self.assertEqual(prov["inputs"]["rotationDeg"], [0.0, 0.0, 0.0])
                                        self.assertEqual(prov["inputs"]["trappedVolumeLimitMm3"], 1000.0)
                                        self.assertIsNotNone(prov["dfmMinScore"])


if __name__ == "__main__":
    unittest.main()

