import unittest
from unittest.mock import AsyncMock, patch, MagicMock
from scripts.fix_high_precision_204 import fix_high_precision

class TestFixHighPrecision(unittest.IsolatedAsyncioTestCase):

    async def test_fixes_0_12_to_0_15(self):
        fake_option = MagicMock(label="High", layerHeightMm=0.12)
        
        with patch("scripts.fix_high_precision_204.Prisma") as mock_prisma_class:
            mock_db = MagicMock()
            mock_prisma_class.return_value = mock_db
            
            mock_db.connect = AsyncMock()
            mock_db.disconnect = AsyncMock()
            mock_db.precisionoption.find_unique = AsyncMock(return_value=fake_option)
            mock_db.precisionoption.update = AsyncMock()
            
            await fix_high_precision()
            
            mock_db.precisionoption.update.assert_called_once_with(
                where={"label": "High"},
                data={"layerHeightMm": 0.15}
            )

    async def test_ignores_if_already_0_15(self):
        fake_option = MagicMock(label="High", layerHeightMm=0.15)
        
        with patch("scripts.fix_high_precision_204.Prisma") as mock_prisma_class:
            mock_db = MagicMock()
            mock_prisma_class.return_value = mock_db
            
            mock_db.connect = AsyncMock()
            mock_db.disconnect = AsyncMock()
            mock_db.precisionoption.find_unique = AsyncMock(return_value=fake_option)
            mock_db.precisionoption.update = AsyncMock()
            
            await fix_high_precision()
            
            mock_db.precisionoption.update.assert_not_called()

    async def test_ignores_if_unexpected_value(self):
        fake_option = MagicMock(label="High", layerHeightMm=0.10)
        
        with patch("scripts.fix_high_precision_204.Prisma") as mock_prisma_class:
            mock_db = MagicMock()
            mock_prisma_class.return_value = mock_db
            
            mock_db.connect = AsyncMock()
            mock_db.disconnect = AsyncMock()
            mock_db.precisionoption.find_unique = AsyncMock(return_value=fake_option)
            mock_db.precisionoption.update = AsyncMock()
            
            await fix_high_precision()
            
            mock_db.precisionoption.update.assert_not_called()

    async def test_handles_missing_row(self):
        with patch("scripts.fix_high_precision_204.Prisma") as mock_prisma_class:
            mock_db = MagicMock()
            mock_prisma_class.return_value = mock_db
            
            mock_db.connect = AsyncMock()
            mock_db.disconnect = AsyncMock()
            mock_db.precisionoption.find_unique = AsyncMock(return_value=None)
            mock_db.precisionoption.update = AsyncMock()
            
            await fix_high_precision()
            
            mock_db.precisionoption.update.assert_not_called()

if __name__ == "__main__":
    unittest.main()
