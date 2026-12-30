"""The part card's /api/dfm/analyze call and /pricing/calculate score a part
the same way (PR #692): the same admin DfmRule thresholds, so the same DFM
cache key, and the score rounded rather than truncated.

Runs /pricing/calculate through PricingHarness (test_auto_price_50mb.py): a
fake slicer, storage and catalog. No DB, no DFM service.
"""
import os
import unittest
import uuid
from unittest.mock import AsyncMock, patch

os.environ.setdefault("JWT_SECRET_KEY", "ci-test-secret-not-for-production-use")

from app.services import dfm_engine  # noqa: E402
from test_auto_price_50mb import STL, PricingHarness  # noqa: E402

# Before PricingHarness patches it with its fake.
_REAL_ANALYZE = dfm_engine.analyze_with_dfm_engine

# Admin rules for PLA: material-specific overhang/thin-wall, process-wide
# trapped-volume/powder-escape (what pricing sends as explicit limits).
_RULES = {
    "settings": {"DFM_MIN_SCORE": 30.0},
    "processParams": {},
    "charges": [],
    "dfmRules": {"fdm": [
        {"check": "overhang", "threshold": 50.0, "materialId": "mat-pla", "processId": None},
        {"check": "thin_wall", "threshold": 0.8, "materialId": "mat-pla", "processId": None},
        {"check": "trapped_volume", "threshold": 900.0, "materialId": None, "processId": "proc-fdm"},
        {"check": "powder_escape", "threshold": 2.5, "materialId": None, "processId": None},
    ]},
}


class TheDfmScore(PricingHarness):

    async def test_a_057_printability_score_is_57_not_56(self):
        # 0.57 * 100 is 56.99999999999999 in floating point; int() made it 56.
        self.dfm = {"printability_score": 0.57}
        res = await self._calculate()
        self.assertEqual(res.status_code, 200, res.text)
        self.assertEqual(res.json()["dfmScore"], 57)
        self.assertEqual(self.db.quotelineitem.create.call_args.kwargs["data"]["dfmScore"], 57)


class TheDfmCacheKey(PricingHarness):

    async def test_the_route_and_pricing_share_one_cache_key_for_a_material(self):
        keys: list[str] = []

        def record(key, need_auto_orient):
            keys.append(key)
            return {"score": 90, "checks": []}  # a cache hit: no engine call

        async with self._app() as client:
            with patch("app.services.dfm_engine.analyze_with_dfm_engine", new=_REAL_ANALYZE), \
                 patch("app.services.dfm_engine._cache_get", side_effect=record), \
                 patch("app.services.dfm_engine.get_cloud_run_identity_token", return_value=None), \
                 patch("app.services.config.get_config", new=AsyncMock(return_value=_RULES)), \
                 patch("app.services.dfm_policy.get_config", new=AsyncMock(return_value=_RULES)):
                route = await client.post(
                    "/api/dfm/analyze",
                    data={"raw": "true", "materialKey": "pla", "materialId": "mat-pla",
                          "processFamily": "fdm", "autoOrient": "true"},
                    files={"file": ("part.stl", STL, "application/octet-stream")},
                )
                priced = await client.post("/api/pricing/calculate", json={
                    "uploadedFileId": str(uuid.uuid4()),
                    "config": {"processId": "proc-fdm", "materialId": "mat-pla", "quantity": 1, "infillPercent": 20},
                })

        self.assertEqual(route.status_code, 200, route.text)
        self.assertEqual(priced.status_code, 200, priced.text)
        self.assertEqual(len(keys), 2, keys)
        self.assertEqual(keys[0], keys[1])
        # The admin rules are in the key, not the engine's defaults.
        self.assertIn("|pla|fdm|50.000|0.800|900.000|2.500|", keys[0])


if __name__ == "__main__":
    unittest.main()
