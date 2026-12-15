"""What DFM data is stored, and how (2026-12-15 review).

1. Every stored DFM report (and a failed run's record) carries `_provenance`:
   the inputs the backend sent, the gate's threshold, the backend release and
   the engine version when DFM-Engine reports one, so a score can be
   explained after the engine, a DfmRule or a material's thresholds change.
2. A priced project item carries the server's DFM result from its quote line
   (score, verdict and when it was checked), never the browser's.
Mocked DB, no network.
"""
import os
import unittest
from datetime import datetime, timezone
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

os.environ.setdefault("JWT_SECRET_KEY", "ci-test-secret-not-for-production-use")

from httpx import ASGITransport, AsyncClient  # noqa: E402

from app.api.routes.auth import get_current_user_optional  # noqa: E402
from app.services.dfm_findings import summarize  # noqa: E402
from app.services.dfm_provenance import PROVENANCE_KEY, build_dfm_provenance, with_provenance  # noqa: E402
from app.services.orders import DfmState, get_dfm_state  # noqa: E402
from main import app  # noqa: E402

NOW = datetime(2026, 12, 15, 6, 30, tzinfo=timezone.utc)


def _prov(**kw):
    base = dict(material_key="fracktal_pla", process_family="FDM", rotation_deg=(90, None, 0),
                overhang_threshold=None, thin_wall_limit=0.8, trapped_volume_limit=1000.0,
                powder_escape_limit=3.0, dfm_min_score=30.0, release="backend-00042", now=NOW)
    base.update(kw)
    return build_dfm_provenance(**base)


class ProvenanceTests(unittest.TestCase):
    def test_it_records_what_was_sent_and_by_which_build(self):
        p = _prov()
        self.assertEqual(p["analyzedAt"], "2026-12-15T06:30:00+00:00")
        self.assertEqual(p["backendRelease"], "backend-00042")
        self.assertEqual(p["dfmMinScore"], 30.0)
        self.assertEqual(p["inputs"], {
            "materialKey": "fracktal_pla", "processFamily": "FDM", "rotationDeg": [90.0, None, 0.0],
            # None: the backend sent no overhang threshold; DFM-Engine used the material's own.
            "overhangThresholdDeg": None, "thinWallLimitMm": 0.8,
            "trappedVolumeLimitMm3": 1000.0, "powderEscapeLimitMm": 3.0,
        })

    def test_the_engine_version_is_taken_when_the_engine_reports_one(self):
        self.assertIsNone(_prov(dfm_result={"printability_score": 0.9})["dfmEngineVersion"])
        self.assertEqual(_prov(dfm_result={"engine_version": "dfm@8308b557"})["dfmEngineVersion"], "dfm@8308b557")
        # A generic "version" key is not taken as the engine's build.
        self.assertIsNone(_prov(dfm_result={"version": "1.0.0"})["dfmEngineVersion"])

    def test_the_engines_report_is_not_changed(self):
        report = {"printability_score": 0.9, "manifold": {"is_watertight": True}}
        stored = with_provenance(report, _prov())
        self.assertNotIn(PROVENANCE_KEY, report)
        self.assertEqual(stored["printability_score"], 0.9)
        self.assertIn(PROVENANCE_KEY, stored)


class ReadersStillWorkTests(unittest.TestCase):
    """The added key must not change what the gate or staff see."""

    def test_a_failed_run_is_still_a_failure_to_the_gate_and_to_staff(self):
        failed = with_provenance({"status": "failed", "error": "timeout", "code": "DFM_UNAVAILABLE"}, _prov())
        quote = SimpleNamespace(dfmScore=None, dfmVerdict=None, dfmAnalysisJson=failed)
        self.assertEqual(get_dfm_state(quote, 30.0), DfmState.FAILED_OR_TIMED_OUT)
        self.assertEqual(summarize(failed)[0]["check"], "dfm")

    def test_a_clean_run_reads_the_same_with_or_without_provenance(self):
        report = {"manifold": {"is_watertight": False, "boundary_edge_count": 12},
                  "thin_wall": {"has_thin_walls": False}}
        self.assertEqual(summarize(with_provenance(report, _prov())), summarize(report))
        quote = SimpleNamespace(dfmScore=None, dfmVerdict="pass", dfmAnalysisJson=with_provenance(report, _prov()))
        self.assertEqual(get_dfm_state(quote, 30.0), DfmState.PASSED)


class ProjectItemDfmTests(unittest.IsolatedAsyncioTestCase):
    def tearDown(self):
        app.dependency_overrides.pop(get_current_user_optional, None)

    async def _create(self, item):
        app.dependency_overrides[get_current_user_optional] = lambda: None
        checked = datetime(2026, 12, 10, 9, 0, tzinfo=timezone.utc)
        quote = SimpleNamespace(id="00000000-0000-0000-0000-0000000000a1", dfmScore=41, dfmVerdict="warn",
                                calculatedPrice=120.0, createdAt=checked)
        db = MagicMock()
        db.quotelineitem.find_unique = AsyncMock(side_effect=lambda where: quote if where["id"] == quote.id else None)
        db.project.create = AsyncMock(return_value=SimpleNamespace(id="p1", name="P", items=[]))
        with patch("app.api.routes.projects.db", db):
            async with AsyncClient(transport=ASGITransport(app=app), base_url="http://t") as c:
                r = await c.post("/api/projects/", json={"name": "P", "items": [item]})
        self.assertEqual(r.status_code, 201, r.text)
        return db.project.create.await_args.kwargs["data"]["items"]["create"][0], quote

    async def test_a_priced_item_takes_the_servers_dfm_whatever_the_browser_sent(self):
        stored, quote = await self._create({
            "fileName": "bracket.stl", "quoteLineId": "00000000-0000-0000-0000-0000000000a1",
            "dfmScore": 99, "dfmVerdict": "pass", "dfmCheckedAt": "2030-01-01T00:00:00Z",
        })
        self.assertEqual((stored["dfmScore"], stored["dfmVerdict"]), (41, "warn"))
        self.assertEqual(stored["dfmCheckedAt"], quote.createdAt)
        self.assertEqual(stored["unitPrice"], 120.0)

    async def test_an_unknown_quote_line_keeps_the_browsers_values(self):
        stored, _ = await self._create({"fileName": "x.stl", "quoteLineId": "00000000-0000-0000-0000-0000000000ff",
                                        "dfmScore": 77, "dfmVerdict": "warn"})
        self.assertEqual((stored["dfmScore"], stored["dfmVerdict"]), (77, "warn"))

    async def test_editing_a_project_also_takes_the_servers_dfm(self):
        """PATCH /api/projects/{id} replaces the items the same way POST creates them."""
        from app.api.routes.auth import get_current_user_optional as optional_user
        app.dependency_overrides[optional_user] = lambda: {"id": "s1", "role": "internal", "email": "s@x.in"}
        checked = datetime(2026, 12, 10, 9, 0, tzinfo=timezone.utc)
        quote = SimpleNamespace(id="00000000-0000-0000-0000-0000000000a1", dfmScore=41, dfmVerdict="warn",
                                calculatedPrice=120.0, createdAt=checked)
        created = {}

        class _Tx:
            async def __aenter__(self):
                tx = MagicMock()
                tx.projectitem.delete_many = AsyncMock()

                async def update(where, data, include=None):
                    created["items"] = data["items"]["create"]
                    return SimpleNamespace(id="p1", items=[])
                tx.project.update = AsyncMock(side_effect=update)
                return tx

            async def __aexit__(self, *a):
                return False

        db = MagicMock()
        db.project.find_unique = AsyncMock(return_value=SimpleNamespace(id="p1", userId=None, status="draft", items=[]))
        db.quotelineitem.find_unique = AsyncMock(side_effect=lambda where: quote if where["id"] == quote.id else None)
        db.tx = MagicMock(return_value=_Tx())
        with patch("app.api.routes.projects.db", db), \
             patch("app.api.routes.projects.placed_quote_line_ids", AsyncMock(return_value=set())):
            async with AsyncClient(transport=ASGITransport(app=app), base_url="http://t") as c:
                r = await c.patch("/api/projects/00000000-0000-0000-0000-000000000001", json={"items": [{
                    "fileName": "bracket.stl", "quoteLineId": quote.id,
                    "dfmScore": 99, "dfmVerdict": "pass", "dfmCheckedAt": "2030-01-01T00:00:00Z",
                }]})
        self.assertEqual(r.status_code, 200, r.text)
        item = created["items"][0]
        self.assertEqual((item["dfmScore"], item["dfmVerdict"], item["dfmCheckedAt"]), (41, "warn", checked))

    async def test_an_unpriced_item_keeps_the_browsers_upload_time_values(self):
        stored, _ = await self._create({"fileName": "draft.stl", "dfmScore": 77, "dfmVerdict": "warn"})
        self.assertEqual((stored["dfmScore"], stored["dfmVerdict"]), (77, "warn"))
        self.assertNotIn("unitPrice", stored)


if __name__ == "__main__":
    unittest.main()
