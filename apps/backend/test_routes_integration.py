"""
Integration Tests for FastAPI Routes
======================================
Tests public, protected, pricing calculation, and order filtering routes in apps/backend.
Uses httpx.AsyncClient with ASGITransport against the FastAPI app instance.
"""

import unittest
from unittest.mock import AsyncMock, patch, MagicMock
from httpx import AsyncClient, ASGITransport
from main import app


class TestBackendRoutesIntegration(unittest.IsolatedAsyncioTestCase):

    async def asyncSetUp(self):
        self.transport = ASGITransport(app=app)
        self.base_url = "http://testserver"

    async def test_root_health_check_returns_200(self):
        async with AsyncClient(transport=self.transport, base_url=self.base_url, follow_redirects=True) as client:
            res = await client.get("/")
            self.assertEqual(res.status_code, 200)
            data = res.json()
            self.assertIn("message", data)

    async def test_public_materials_endpoint(self):
        mock_materials = [
            MagicMock(
                id="mat-pla-01",
                name="PLA Standard",
                costPerGram=0.10,
                densityGcm3=1.24,
                marginPercent=1.5,
                pricePerArea=0.05,
                startupCostBase=50.0,
                printerCostPerHour=100.0,
                processId="proc-fdm-1",
            )
        ]
        mock_materials[0].dict = lambda: {
            "id": "mat-pla-01",
            "name": "PLA Standard",
            "costPerGram": 0.10,
            "densityGcm3": 1.24,
            "marginPercent": 1.5,
            "pricePerArea": 0.05,
            "startupCostBase": 50.0,
            "printerCostPerHour": 100.0,
            "processId": "proc-fdm-1",
        }

        with patch("app.api.routes.materials.db") as mock_db:
            mock_db.material.find_many = AsyncMock(return_value=mock_materials)
            async with AsyncClient(transport=self.transport, base_url=self.base_url, follow_redirects=True) as client:
                res = await client.get("/api/materials/")
                self.assertEqual(res.status_code, 200)
                data = res.json()
                self.assertIn("materials", data)
                self.assertIsInstance(data["materials"], list)

    async def test_public_infill_endpoint(self):
        mock_infills = [
            MagicMock(
                id="inf-20",
                name="20% Grid",
                densityPercent=20,
                multiplier=1.0,
            )
        ]
        mock_infills[0].dict = lambda: {
            "id": "inf-20",
            "name": "20% Grid",
            "densityPercent": 20,
            "multiplier": 1.0,
        }

        with patch("app.api.routes.infill.db") as mock_db:
            mock_db.infilloption.find_many = AsyncMock(return_value=mock_infills)
            async with AsyncClient(transport=self.transport, base_url=self.base_url, follow_redirects=True) as client:
                res = await client.get("/api/infill/")
                self.assertEqual(res.status_code, 200)
                data = res.json()
                self.assertIn("infillOptions", data)
                self.assertIsInstance(data["infillOptions"], list)

    async def test_public_precision_endpoint(self):
        mock_precisions = [
            MagicMock(
                id="prec-std",
                name="Standard 0.2mm",
                multiplier=1.0,
            )
        ]
        mock_precisions[0].dict = lambda: {
            "id": "prec-std",
            "name": "Standard 0.2mm",
            "multiplier": 1.0,
        }

        with patch("app.api.routes.precision.db") as mock_db:
            mock_db.precisionoption.find_many = AsyncMock(return_value=mock_precisions)
            async with AsyncClient(transport=self.transport, base_url=self.base_url, follow_redirects=True) as client:
                res = await client.get("/api/precision/")
                self.assertEqual(res.status_code, 200)
                data = res.json()
                self.assertIn("precisionLevels", data)
                self.assertIsInstance(data["precisionLevels"], list)

    async def test_quotes_route_requires_auth(self):
        """CRIT-1: /api/quotes/ must reject unauthenticated requests with 401."""
        async with AsyncClient(transport=self.transport, base_url=self.base_url, follow_redirects=True) as client:
            res = await client.get("/api/quotes/")
            self.assertEqual(res.status_code, 401)

    async def test_admin_create_material_requires_auth(self):
        """Protected admin route must reject unauthenticated requests with 401."""
        async with AsyncClient(transport=self.transport, base_url=self.base_url, follow_redirects=True) as client:
            res = await client.post("/api/admin/materials/", json={"name": "Test"})
            self.assertEqual(res.status_code, 401)

    async def test_admin_create_machine_requires_auth(self):
        """Protected admin route must reject unauthenticated requests with 401."""
        async with AsyncClient(transport=self.transport, base_url=self.base_url, follow_redirects=True) as client:
            res = await client.post("/api/admin/machines/", json={"name": "Test Machine"})
            self.assertEqual(res.status_code, 401)

    async def test_anonymous_orders_all_without_ids_returns_empty_orders_dict(self):
        """CRIT-2: Anonymous requests to /api/customers/orders/all without ids= parameter must return empty orders structure."""
        async with AsyncClient(transport=self.transport, base_url=self.base_url, follow_redirects=True) as client:
            res = await client.get("/api/customers/orders/all")
            self.assertEqual(res.status_code, 200)
            data = res.json()
            self.assertEqual(data, {"orders": [], "total": 0})

    async def test_pricing_calculate_validation_error(self):
        """POST /api/pricing/calculate without required fields must return 422 Unprocessable Entity."""
        async with AsyncClient(transport=self.transport, base_url=self.base_url, follow_redirects=True) as client:
            res = await client.post("/api/pricing/calculate", json={})
            self.assertEqual(res.status_code, 422)

    async def test_slice_cache_metrics_requires_admin_auth(self):
        """Protected admin route must reject unauthenticated requests with 401."""
        async with AsyncClient(transport=self.transport, base_url=self.base_url, follow_redirects=True) as client:
            res = await client.get("/api/admin/engine/slice-cache/metrics")
            self.assertEqual(res.status_code, 401)

    async def test_slice_cache_metrics_returns_correct_aggregation(self):
        """Telemetry route must compute correct hitRatePercent and return the aggregations."""
        from app.api.routes.auth import get_current_user
        async def mock_get_current_user():
            return {"role": "admin", "id": "admin-id"}
            
        app.dependency_overrides[get_current_user] = mock_get_current_user
        
        try:
            mock_entries = [
                MagicMock(
                    id="entry-1",
                    fileHash="hash-1",
                    hitCount=5,
                    lastAccessedAt="2026-08-12T00:00:00Z",
                    createdAt="2026-08-11T00:00:00Z"
                )
            ]
            mock_entries[0].configJson = {"infillPercent": "20"}
            
            with patch("app.api.routes.engine_config.db") as mock_db:
                mock_db.slicecache.count = AsyncMock(return_value=1)
                mock_db.query_raw = AsyncMock(return_value=[{"total_hits": 5}])
                mock_db.slicecache.find_many = AsyncMock(return_value=mock_entries)
                
                async with AsyncClient(transport=self.transport, base_url=self.base_url, follow_redirects=True) as client:
                    res = await client.get("/api/admin/engine/slice-cache/metrics")
                    self.assertEqual(res.status_code, 200)
                    data = res.json()
                    
                    self.assertEqual(data["cachedCount"], 1)
                    self.assertEqual(data["totalHits"], 5)
                    self.assertEqual(data["totalMisses"], 1)
                    self.assertEqual(data["totalRequests"], 6)
                    self.assertEqual(data["hitRatePercent"], 83.33)
                    self.assertEqual(len(data["topEntries"]), 1)
                    self.assertEqual(data["topEntries"][0]["id"], "entry-1")
                    self.assertEqual(data["topEntries"][0]["hitCount"], 5)
        finally:
            app.dependency_overrides.clear()


if __name__ == "__main__":
    unittest.main()
