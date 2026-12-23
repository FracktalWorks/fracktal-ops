import unittest
from unittest.mock import AsyncMock, patch, MagicMock
from httpx import AsyncClient, ASGITransport
from main import app
from tx_stub import same_client_tx

class TestMaterialDeleteIntegration(unittest.IsolatedAsyncioTestCase):

    async def asyncSetUp(self):
        self.transport = ASGITransport(app=app)
        self.base_url = "http://testserver"

    async def test_delete_in_use_material_returns_409(self):
        fake_material = MagicMock(id="mat-123", name="PLA", pricePerGram=2.0)
        fake_material.name = "PLA"
        with patch("app.api.routes.materials.db") as mock_db:
            mock_db.tx = same_client_tx(mock_db)
            mock_db.material.find_unique = AsyncMock(return_value=fake_material)
            mock_db.quotelineitem.count = AsyncMock(return_value=2)
            mock_db.dfmrule.count = AsyncMock(return_value=1)
            mock_db.machinematerial.count = AsyncMock(return_value=1)
            
            async with AsyncClient(transport=self.transport, base_url=self.base_url, follow_redirects=True) as client:
                from app.api.routes.auth import get_current_user
                async def mock_get_current_user():
                    return {"role": "admin", "id": "admin-id"}
                app.dependency_overrides[get_current_user] = mock_get_current_user
                
                try:
                    res = await client.delete("/api/internal/materials/mat-123")
                    self.assertEqual(res.status_code, 409)
                    self.assertIn("still in use by 2 quote line item(s), 1 DFM rule(s), and 1 machine-material mapping(s)", res.json()["detail"])
                    mock_db.material.delete.assert_not_called()
                finally:
                    app.dependency_overrides.clear()

    async def test_delete_unused_material_returns_200(self):
        fake_material = MagicMock(id="mat-123", name="PLA", pricePerGram=2.0)
        fake_material.name = "PLA"
        
        with patch("app.api.routes.materials.db") as mock_db, \
             patch("app.api.routes.materials.reference_cache") as mock_cache, \
             patch("app.api.routes.materials.write_audit", new_callable=AsyncMock) as mock_audit:
            mock_db.tx = same_client_tx(mock_db)
             
            mock_db.material.find_unique = AsyncMock(return_value=fake_material)
            mock_db.quotelineitem.count = AsyncMock(return_value=0)
            mock_db.dfmrule.count = AsyncMock(return_value=0)
            mock_db.machinematerial.count = AsyncMock(return_value=0)
            mock_db.material.delete = AsyncMock()
            
            async with AsyncClient(transport=self.transport, base_url=self.base_url, follow_redirects=True) as client:
                from app.api.routes.auth import get_current_user
                async def mock_get_current_user():
                    return {"role": "admin", "id": "admin-id"}
                app.dependency_overrides[get_current_user] = mock_get_current_user
                
                try:
                    res = await client.delete("/api/internal/materials/mat-123")
                    self.assertEqual(res.status_code, 200)
                    mock_db.material.delete.assert_called_once_with(where={"id": "mat-123"})
                    mock_cache.invalidate.assert_called_once_with("materials")
                    mock_audit.assert_called_once()
                finally:
                    app.dependency_overrides.clear()

    async def test_delete_nonexistent_material_returns_404(self):
        with patch("app.api.routes.materials.db") as mock_db:
            mock_db.tx = same_client_tx(mock_db)
            mock_db.material.find_unique = AsyncMock(return_value=None)
            
            async with AsyncClient(transport=self.transport, base_url=self.base_url, follow_redirects=True) as client:
                from app.api.routes.auth import get_current_user
                async def mock_get_current_user():
                    return {"role": "admin", "id": "admin-id"}
                app.dependency_overrides[get_current_user] = mock_get_current_user
                
                try:
                    res = await client.delete("/api/internal/materials/mat-123")
                    self.assertEqual(res.status_code, 404)
                    mock_db.material.delete.assert_not_called()
                finally:
                    app.dependency_overrides.clear()

    async def test_delete_material_restrict_failure_handled_safely(self):
        fake_material = MagicMock(id="mat-123", name="PLA", pricePerGram=2.0)
        fake_material.name = "PLA"
        with patch("app.api.routes.materials.db") as mock_db:
            mock_db.tx = same_client_tx(mock_db)
            mock_db.material.find_unique = AsyncMock(return_value=fake_material)
            mock_db.quotelineitem.count = AsyncMock(return_value=0)
            mock_db.dfmrule.count = AsyncMock(return_value=0)
            mock_db.machinematerial.count = AsyncMock(return_value=0)
            
            mock_db.material.delete = AsyncMock(side_effect=Exception("Raw database error: RESTRICT violation"))
            
            async with AsyncClient(transport=self.transport, base_url=self.base_url, follow_redirects=True) as client:
                from app.api.routes.auth import get_current_user
                async def mock_get_current_user():
                    return {"role": "admin", "id": "admin-id"}
                app.dependency_overrides[get_current_user] = mock_get_current_user
                
                try:
                    res = await client.delete("/api/internal/materials/mat-123")
                    self.assertEqual(res.status_code, 500)
                    self.assertIn("Failed to delete material", res.json()["detail"])
                finally:
                    app.dependency_overrides.clear()

if __name__ == "__main__":
    unittest.main()
