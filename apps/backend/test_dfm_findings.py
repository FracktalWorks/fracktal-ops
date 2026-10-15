"""Staff see what the DFM check measured on each part, worst first, and the
order response no longer carries the raw analysis (per-face index lists)."""
import os
import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

os.environ.setdefault("JWT_SECRET_KEY", "ci-test-secret-not-for-production-use")

from httpx import ASGITransport, AsyncClient  # noqa: E402

from app.services.dfm_findings import summarize  # noqa: E402

ANALYSIS = {
    "manifold": {"is_watertight": False, "boundary_edge_count": 214, "hole_count": 3,
                 "non_manifold_edge_count": 0, "has_inverted_normals": False},
    "overhang": {"overhang_percentage": 32.4, "threshold_angle_deg": 45.0,
                 "overhang_face_indices": list(range(5000))},
    "thin_wall": {"has_thin_walls": True, "thin_wall_percentage": 2.1,
                  "min_wall_thickness_mm": 0.6, "limit_mm": 0.8, "thin_face_indices": list(range(800))},
    "cavity": {"has_trapped_cavity": False},
    "printability_score": 0.61,
}


class Summary(unittest.TestCase):
    def test_measurements_worst_first(self):
        found = summarize(ANALYSIS)
        self.assertEqual([f["check"] for f in found], ["mesh", "thin_wall", "overhang"])
        self.assertEqual(found[0], {"check": "mesh", "severity": "fail", "text": "Mesh is not watertight (214 open edges)"})
        self.assertIn("thinnest 0.60 mm, limit 0.80 mm", found[1]["text"])
        self.assertEqual(found[1]["severity"], "warn")  # 2.1% of the part
        self.assertEqual(found[2]["text"], "Overhang on 32% of the surface beyond 45° — heavy supports")

    def test_a_clean_part_has_no_findings(self):
        self.assertEqual(summarize({"manifold": {"is_watertight": True}, "overhang": {"overhang_percentage": 0}}), [])

    def test_failed_analysis_and_missing_data(self):
        self.assertEqual(summarize({"status": "failed", "error": "timeout"})[0]["check"], "dfm")
        self.assertEqual(summarize(None), [])
        self.assertEqual(summarize("garbage"), [])

    def test_cavity_wording(self):
        one = summarize({"cavity": {"has_trapped_cavity": True, "cavity_count": 1, "total_trapped_volume_mm3": 1200}})
        self.assertEqual(one[0]["text"], "1 trapped cavity (1,200 mm³)")
        many = summarize({"cavity": {"has_trapped_cavity": True, "cavity_count": 3}})
        self.assertEqual(many[0]["text"], "3 trapped cavities")


class OrderResponse(unittest.IsolatedAsyncioTestCase):
    async def test_items_carry_findings_not_the_raw_analysis(self):
        from main import app
        from app.api.routes.auth import get_current_user_optional
        app.dependency_overrides[get_current_user_optional] = lambda: {"id": "s1", "role": "internal"}
        self.addCleanup(app.dependency_overrides.pop, get_current_user_optional, None)

        order = MagicMock()
        order.userId = None
        order.model_dump.return_value = {
            "id": "o1", "createdAt": "2026-10-15", "projectName": "Bracket",
            "items": [{"id": "i1", "quoteLine": {"dfmAnalysisJson": ANALYSIS, "configJson": {}}}],
            "quoteLineItems": [{"id": "q1", "dfmAnalysisJson": ANALYSIS}],
        }
        db = MagicMock()
        db.order.find_unique = AsyncMock(return_value=order)
        with patch("app.api.routes.customer.db", db), \
             patch("app.api.routes.customer.order_display_name", return_value="Bracket"):
            async with AsyncClient(transport=ASGITransport(app=app), base_url="http://t") as c:
                r = await c.get("/api/customers/orders/o1")
        self.assertEqual(r.status_code, 200, r.text)
        body = r.json()
        item = body["items"][0]
        self.assertEqual(item["dfmFindings"][0]["text"], "Mesh is not watertight (214 open edges)")
        self.assertNotIn("dfmAnalysisJson", item["quoteLine"])
        self.assertNotIn("dfmAnalysisJson", body["quoteLineItems"][0])
        self.assertNotIn("overhang_face_indices", r.text)


if __name__ == "__main__":
    unittest.main()
