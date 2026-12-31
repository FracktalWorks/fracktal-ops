"""
Integration Tests for FastAPI Routes
======================================
Tests public, protected, pricing calculation, and order filtering routes in apps/backend.
Uses httpx.AsyncClient with ASGITransport against the FastAPI app instance.
"""

import asyncio
import time
import unittest
from unittest.mock import AsyncMock, patch, MagicMock
from httpx import AsyncClient, ASGITransport
from main import app
from app.api.core.rate_limit import _request_counts
from tx_stub import same_client_tx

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


class TestBackendRoutesIntegration(unittest.IsolatedAsyncioTestCase):

    async def asyncSetUp(self):
        _request_counts.clear()
        self.transport = ASGITransport(app=app)
        self.base_url = "http://testserver"

    async def test_root_liveness_ping_returns_200(self):
        async with AsyncClient(transport=self.transport, base_url=self.base_url, follow_redirects=True) as client:
            res = await client.get("/")
            self.assertEqual(res.status_code, 200)
            data = res.json()
            self.assertIn("message", data)

    async def test_deep_health_check_returns_503_on_db_down(self):
        """Health endpoint must do a real dependency check and return 503 if DB is unreachable."""
        with patch("main.db") as mock_db:
            mock_db.execute_raw = AsyncMock(side_effect=Exception("DB Connection Refused"))
            async with AsyncClient(transport=self.transport, base_url=self.base_url, follow_redirects=True) as client:
                res = await client.get("/health")
                self.assertEqual(res.status_code, 503)
                data = res.json()
                self.assertEqual(data["detail"]["status"], "unhealthy")

    async def test_deep_health_check_returns_503_on_db_timeout(self):
        """Health endpoint must return 503 if DB queries hang."""
        async def slow_execute(*args, **kwargs):
            await asyncio.sleep(5.0)
            return None

        with patch("main.db") as mock_db:
            mock_db.execute_raw = AsyncMock(side_effect=slow_execute)
            async with AsyncClient(transport=self.transport, base_url=self.base_url, follow_redirects=True) as client:
                res = await client.get("/health")
                self.assertEqual(res.status_code, 503)
                data = res.json()
                self.assertEqual(data["detail"]["status"], "unhealthy")

    async def test_deep_health_check_returns_200_on_success(self):
        with patch("main.db") as mock_db:
            mock_db.execute_raw = AsyncMock(return_value=None)
            async with AsyncClient(transport=self.transport, base_url=self.base_url, follow_redirects=True) as client:
                res = await client.get("/health")
                self.assertEqual(res.status_code, 200)
                data = res.json()
                self.assertEqual(data["status"], "ok")

    async def test_deep_health_check_tolerates_brief_db_slowness(self):
        """A 2.5s DB response (e.g. busy pool) must not trigger a false 503."""
        async def brief_slow(*args, **kwargs):
            await asyncio.sleep(2.5)
            return None

        with patch("main.db") as mock_db:
            mock_db.execute_raw = AsyncMock(side_effect=brief_slow)
            async with AsyncClient(transport=self.transport, base_url=self.base_url, follow_redirects=True) as client:
                res = await client.get("/health")
                self.assertEqual(res.status_code, 200)
                self.assertEqual(res.json()["status"], "ok")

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
            mock_db.tx = same_client_tx(mock_db)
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

        # get_infill_options_public now reads through reference_cache.py
        # (2026-08-28 latency fix), which has its own independent `db`
        # import -- patch.object("app.api.routes.infill.db") alone no
        # longer reaches the actual find_many() call, since that now
        # happens inside reference_cache's module namespace instead.
        from app.services import reference_cache
        reference_cache.invalidate("infill_options")
        with patch("app.api.routes.infill.db"), patch("app.services.reference_cache.db") as mock_db:
            mock_db.infilloption.find_many = AsyncMock(return_value=mock_infills)
            async with AsyncClient(transport=self.transport, base_url=self.base_url, follow_redirects=True) as client:
                res = await client.get("/api/infill/")
                self.assertEqual(res.status_code, 200)
                data = res.json()
                self.assertIn("infillOptions", data)
                self.assertIsInstance(data["infillOptions"], list)
        reference_cache.invalidate("infill_options")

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

        # Same reference_cache.py indirection as test_public_infill_endpoint
        # above -- the actual DB call now happens inside reference_cache's
        # own module namespace, so it needs its own patch target too.
        from app.services import reference_cache
        reference_cache.invalidate("precision_options")
        with patch("app.api.routes.precision.db"), patch("app.services.reference_cache.db") as mock_db:
            mock_db.precisionoption.find_many = AsyncMock(return_value=mock_precisions)
            async with AsyncClient(transport=self.transport, base_url=self.base_url, follow_redirects=True) as client:
                res = await client.get("/api/precision/")
                self.assertEqual(res.status_code, 200)
                data = res.json()
                self.assertIn("precisionLevels", data)
                self.assertIsInstance(data["precisionLevels"], list)
        reference_cache.invalidate("precision_options")

    async def test_quotes_route_requires_auth(self):
        """CRIT-1: /api/quotes/ must reject unauthenticated requests with 401."""
        async with AsyncClient(transport=self.transport, base_url=self.base_url, follow_redirects=True) as client:
            res = await client.get("/api/quotes/")
            self.assertEqual(res.status_code, 401)

    async def test_admin_create_material_requires_auth(self):
        """Protected admin route must reject unauthenticated requests with 401."""
        async with AsyncClient(transport=self.transport, base_url=self.base_url, follow_redirects=True) as client:
            res = await client.post("/api/internal/materials/", json={"name": "Test"})
            self.assertEqual(res.status_code, 401)

    async def test_admin_create_machine_requires_auth(self):
        """Protected admin route must reject unauthenticated requests with 401."""
        async with AsyncClient(transport=self.transport, base_url=self.base_url, follow_redirects=True) as client:
            res = await client.post("/api/internal/machines/", json={"name": "Test Machine"})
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
            res = await client.get("/api/internal/engine/slice-cache/metrics")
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

            with patch("app.api.routes.engine_ops.db") as mock_db:
                mock_db.slicecache.count = AsyncMock(return_value=1)
                mock_db.query_raw = AsyncMock(return_value=[{"total_hits": 5}])
                mock_db.slicecache.find_many = AsyncMock(return_value=mock_entries)

                async with AsyncClient(transport=self.transport, base_url=self.base_url, follow_redirects=True) as client:
                    res = await client.get("/api/internal/engine/slice-cache/metrics")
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

    # ── Task 3: admin CRUD list endpoints must require staff auth ──────────
    # Every admin GET / list route below (materials/machines/processes/
    # infill/precision) previously had no auth at all — only its own
    # POST/PATCH/DELETE were role-gated. These would all have returned 200
    # before the fix.

    async def test_admin_material_list_requires_auth(self):
        async with AsyncClient(transport=self.transport, base_url=self.base_url, follow_redirects=True) as client:
            res = await client.get("/api/internal/materials/")
            self.assertEqual(res.status_code, 401)

    async def test_admin_machine_list_requires_auth(self):
        async with AsyncClient(transport=self.transport, base_url=self.base_url, follow_redirects=True) as client:
            res = await client.get("/api/internal/machines/")
            self.assertEqual(res.status_code, 401)

    async def test_admin_process_list_requires_auth(self):
        async with AsyncClient(transport=self.transport, base_url=self.base_url, follow_redirects=True) as client:
            res = await client.get("/api/internal/processes/")
            self.assertEqual(res.status_code, 401)

    async def test_admin_infill_list_requires_auth(self):
        async with AsyncClient(transport=self.transport, base_url=self.base_url, follow_redirects=True) as client:
            res = await client.get("/api/internal/infill/")
            self.assertEqual(res.status_code, 401)

    async def test_admin_precision_list_requires_auth(self):
        async with AsyncClient(transport=self.transport, base_url=self.base_url, follow_redirects=True) as client:
            res = await client.get("/api/internal/precision/")
            self.assertEqual(res.status_code, 401)

    async def test_public_materials_endpoint_redacts_cost_fields_for_anonymous(self):
        """Task 3 regression test: the public material catalog (meant only
        to populate the customer-facing dropdown) must not leak
        marginPercent/pricePerArea/startupCostBase/machineCostPerHour to an
        anonymous caller. Calls the route function directly (rather than
        over HTTP) so the assertion inspects the actual redacted attribute
        rather than a test-double .dict() override. Would have failed
        before the fix (all four fields would still carry their real
        values)."""
        from app.api.routes.materials import get_materials_public

        class FakeMaterial:
            def __init__(self):
                self.colors = "[]"
                self.marginPercent = 15.0
                self.pricePerArea = 2.0
                self.startupCostBase = 50.0
                self.machineCostPerHour = 100.0

        mat = FakeMaterial()
        with patch("app.api.routes.materials.db") as mock_db:
            mock_db.tx = same_client_tx(mock_db)
            mock_db.material.find_many = AsyncMock(return_value=[mat])
            result = await get_materials_public(current_user=None)

        returned = result["materials"][0]
        self.assertIsNone(returned.marginPercent)
        self.assertIsNone(returned.pricePerArea)
        self.assertIsNone(returned.startupCostBase)
        self.assertIsNone(returned.machineCostPerHour)

    async def test_public_materials_endpoint_keeps_cost_fields_for_staff(self):
        """Same endpoint, called with a staff current_user — cost/margin
        fields must NOT be redacted (internal/admin genuinely needs them,
        e.g. the internal quote builder)."""
        from app.api.routes.materials import get_materials_public

        class FakeMaterial:
            def __init__(self):
                self.colors = "[]"
                self.marginPercent = 15.0
                self.pricePerArea = 2.0
                self.startupCostBase = 50.0
                self.machineCostPerHour = 100.0

        mat = FakeMaterial()
        with patch("app.api.routes.materials.db") as mock_db:
            mock_db.tx = same_client_tx(mock_db)
            mock_db.material.find_many = AsyncMock(return_value=[mat])
            result = await get_materials_public(current_user={"id": "staff-1", "role": "internal"})

        returned = result["materials"][0]
        self.assertEqual(returned.marginPercent, 15.0)
        self.assertEqual(returned.pricePerArea, 2.0)
        self.assertEqual(returned.startupCostBase, 50.0)
        self.assertEqual(returned.machineCostPerHour, 100.0)

    # ── Task 1 & 2: engine_config.py DFM rule bugs ──────────────────────────

    async def test_create_dfm_rule_persists_resolved_process_family(self):
        """Task 1 regression test: create_dfm_rule computed `family` via
        _resolve_process_family but then called db.dfmrule.create with a
        FRESH body.model_dump() instead of the `data` dict that had
        processFamily patched onto it — so a rule created with a processId
        but no explicit processFamily silently saved processFamily=None
        (the global catch-all) instead of the resolved family. This
        assertion on the persisted `processFamily` would have failed
        (found None instead of sla) before the fix."""
        from app.api.routes.engine_pricing_rules import create_dfm_rule, DfmRuleCreate
        from prisma.enums import ProcessFamily

        fake_process = MagicMock(family=ProcessFamily.sla)
        fake_process.name = "SLA Process"
        created_calls = []

        async def fake_create(data, include=None):
            created_calls.append(data)
            return MagicMock(**data)

        # Two patches, not one: create_dfm_rule's own `db` (engine_pricing_
        # rules.py) and resolve_process_family's `db` (engine_shared.py,
        # split out 2026-09-12) are two separate module-level references to
        # the same underlying object -- patching only one leaves the other
        # module still holding the real (disconnected-in-tests) client.
        with patch("app.api.routes.engine_pricing_rules.db") as mock_db, \
             patch("app.api.routes.engine_shared.db", mock_db):
            mock_db.tx = same_client_tx(mock_db)
            mock_db.process.find_unique = AsyncMock(return_value=fake_process)
            mock_db.material.find_unique = AsyncMock(return_value=None)
            mock_db.dfmrule.find_many = AsyncMock(return_value=[])
            mock_db.dfmrule.create = AsyncMock(side_effect=fake_create)
            mock_db.engineconfigaudit.create = AsyncMock(return_value=None)

            body = DfmRuleCreate(
                processId="proc-sla-1",
                check="thin_wall",
                threshold=0.5,
                severity="warning",
                action="warn",
            )
            await create_dfm_rule(body, current_user={"id": "u1", "role": "admin"})

        self.assertEqual(len(created_calls), 1)
        self.assertEqual(created_calls[0]["processFamily"], ProcessFamily.sla)

    async def test_list_dfm_rules_filters_by_process_id(self):
        """Task 2 regression test: GET /dfm-rules?processId=X computed a
        `where` filter but never passed it to find_many() — it always
        returned every rule for every process regardless of the query
        param. This assertion on the find_many call's `where` kwarg would
        have failed (found None) before the fix."""
        from app.api.routes.engine_pricing_rules import list_dfm_rules

        with patch("app.api.routes.engine_pricing_rules.db") as mock_db:
            mock_db.tx = same_client_tx(mock_db)
            mock_db.dfmrule.find_many = AsyncMock(return_value=[])
            await list_dfm_rules(processId="proc-sla-1")

        _, kwargs = mock_db.dfmrule.find_many.call_args
        self.assertEqual(kwargs.get("where"), {"processId": "proc-sla-1"})

    # ── Task 4 & 6: pricing.py DFM-threshold config read + slicer/DFM
    # parallelism ─────────────────────────────────────────────────────────

    async def test_pricing_calculate_dfm_gate_reads_configured_threshold_and_runs_concurrently(self):
        """Combined regression test for Task 4 and Task 6, updated for the
        2026-08-28 fix that folds the score-based gate into dfm_policy.py's
        verdict system instead of a separate hard HTTPException(400).

        Task 4: pricing.py's /calculate DFM gate used to hardcode `< 30`.
        This drives a DFM score of 50 (which would have cleared the old
        hardcoded 30) against a mocked EngineSetting.DFM_MIN_SCORE of 90 —
        the request must be gated on the configured 90, not a hardcoded 30.

        Below-threshold behavior itself changed: previously this raised a
        bare 400 with no price data at all, a different (worse) UX than
        every other "needs manual review" outcome (a dfm_policy.py rule
        firing `consult`/`block`), which returns 200 with the full computed
        price and lets the frontend show it with Confirm disabled and Get
        Help promoted. Now a below-threshold score returns 200 too, with
        dfmVerdict forced to "block" (dfm_policy.py's own most severe
        action) and a synthetic `overall_score` entry in fitReport — same
        graceful path, not a separate cruder one.

        Task 6: the mocked slicer call and DFM call each sleep 0.2s. Total
        wall time must stay well under the ~0.4s two sequential `await`s
        would take — proves they're actually running concurrently via
        asyncio.gather, not sequentially."""
        import uuid as uuid_mod
        from prisma.enums import ProcessFamily

        file_id = str(uuid_mod.uuid4())

        uploaded_file = MagicMock(
            id=file_id,
            fileUrl="http://example.com/models/part.stl",
            originalName="part.stl",
            boundingBoxX=None, boundingBoxY=None, boundingBoxZ=None,
            geometryHash="hash123",
        )
        default_proc = MagicMock(id="proc-fdm-1", family=ProcessFamily.fdm, multiplier=1.0)
        # NOTE: `name=` is a reserved MagicMock constructor kwarg (sets the
        # mock's own repr, not a `.name` attribute) — must be assigned
        # after construction instead.
        pla = MagicMock(
            id="mat-pla-1", family=ProcessFamily.fdm,
            # Production materials store the BARE key (checked read-only against
            # the live DB: 'pla', 'cf-nylon', ...). Issue #248.
            pricePerGram=2.0, density=1.24, slicerMaterialKey="cf-nylon",
            marginPercent=None, pricePerArea=None, startupCostBase=None,
            machineCostPerHour=None, printTemperatureC=200.0,
        )
        pla.name = "PLA"

        slicer_posts = []  # kwargs of every POST the route makes to slicer-service
        spans = {}  # name -> (start, end) of each mocked call, for the overlap check

        class FakeAsyncClient:
            async def __aenter__(self):
                return self

            async def __aexit__(self, *args):
                return False

            async def post(self, *args, **kwargs):
                slicer_posts.append(kwargs)
                started = time.monotonic()
                await asyncio.sleep(0.2)
                spans["slicer"] = (started, time.monotonic())
                resp = MagicMock()
                resp.status_code = 200
                # slicer-service POST /analyze (pricing calls it directly).
                resp.json.return_value = {
                    "geometry": {"volumeMm3": 1000.0, "surfaceAreaMm2": 600.0,
                                 "boundingBox": [10.0, 10.0, 10.0], "triangleCount": 12,
                                 "isManifold": True},
                    "slicer": {"printTimeSeconds": 600.0, "layers": 50, "filamentVolumeMm3": 8000.0,
                               "filamentGrams": 10.0, "massGrams": 10.0, "supportVolumeMm3": 0.0},
                }
                return resp

        async def fake_dfm(*args, **kwargs):
            started = time.monotonic()
            await asyncio.sleep(0.2)
            spans["dfm"] = (started, time.monotonic())
            return {"printability_score": 0.5}  # -> dfm_score 50

        fake_config = {"settings": {"DFM_MIN_SCORE": 90.0}, "dfmRules": {}, "processParams": {}, "charges": []}

        # calculate_price (the real pricing_engine) is mocked here -- this
        # test's job is the DFM gate + concurrency, not the cost formula
        # (see test_pricing_engine.py for that). Below-threshold now falls
        # through past the gate into this call and the quoteLineItem
        # snapshot, which it never used to reach.
        # side_effect (not a static return_value) because the real
        # calculate_price() echoes payload["fitReport"]/["dfmCharges"] straight
        # into its return (pricing_engine.py:279-280) -- a static mock would
        # silently hide whether pricing.py's own fitReport/dfmVerdict plumbing
        # (what this test is actually verifying) ever reached the payload.
        def fake_calculate_price(payload):
            return {
                "unit_price": 500.0,
                "total_price": 500.0,
                "shipping_price": 50.0,
                "break_down": {
                    "material_cost": 100.0,
                    "machineTime_price": 200.0,
                    "support_cost": 0.0,
                    "post_processing_cost": 0.0,
                },
                "calculatedPrice": 500.0,
                "minimumApplied": False,
                "fitReport": payload.get("fitReport"),
                "charges": payload.get("dfmCharges"),
            }
        quote_line_mock = MagicMock(id="ql-test-1")

        # materials/processes/precisionoption/parameterset resolution now
        # reads through reference_cache.py (2026-08-28 latency fix), which
        # has its own independent `db` import -- patching
        # app.api.routes.pricing.db alone no longer reaches those find_many
        # calls, since they now happen inside reference_cache's module
        # namespace instead. process.find_first was also replaced by a
        # filter+min() over the cached active-processes list.
        from app.services import reference_cache
        for key in ("materials", "processes", "precision_options", "parameter_sets", "machines"):
            reference_cache.invalidate(key)

        with patch("app.api.routes.pricing.db") as mock_db, \
             patch("app.services.reference_cache.db") as mock_ref_db, \
             patch("app.api.routes.pricing.storage_service") as mock_storage, \
             patch("app.api.routes.pricing.httpx.AsyncClient") as mock_client_cls, \
             patch("app.api.routes.pricing.calculate_price", side_effect=fake_calculate_price), \
             patch("app.services.dfm_engine.analyze_with_dfm_engine", new=fake_dfm), \
             patch("app.api.routes.pricing.get_cloud_run_identity_token", return_value=None), \
             patch("app.services.config.get_config", new=AsyncMock(return_value=fake_config)):

            mock_db.uploadedfile.find_unique = AsyncMock(return_value=uploaded_file)
            mock_db.uploadedfile.update = AsyncMock()
            mock_ref_db.process.find_many = AsyncMock(return_value=[default_proc])
            mock_ref_db.material.find_many = AsyncMock(return_value=[pla])
            mock_ref_db.precisionoption.find_many = AsyncMock(return_value=[])
            mock_ref_db.parameterset.find_many = AsyncMock(return_value=[])
            mock_db.quotelineitem.create = AsyncMock(return_value=quote_line_mock)
            mock_storage.get_file_content.return_value = (b"fake-stl-bytes", None, 200)
            mock_client_cls.return_value = FakeAsyncClient()

            start = time.monotonic()
            async with AsyncClient(transport=self.transport, base_url=self.base_url, follow_redirects=True) as client:
                res = await client.post("/api/pricing/calculate", json={
                    "uploadedFileId": file_id,
                    "config": {"materialId": "PLA", "infillPercent": 20, "precisionId": "standard", "quantity": 1},
                })
            elapsed = time.monotonic() - start

        for key in ("materials", "processes", "precision_options", "parameter_sets", "machines"):
            reference_cache.invalidate(key)

        self.assertEqual(res.status_code, 200)
        body = res.json()
        self.assertEqual(body["dfmVerdict"], "block")
        # Pricing reads the file via StorageService (not a provider client) and
        # restarts its retention clock -- quote creation re-references the file.
        # The quote line snapshots the priced upload's own name (scoped to this
        # quote; later displays must not look it up by shared fileUrl/hash).
        created = mock_db.quotelineitem.create.call_args.kwargs["data"]
        self.assertEqual(created["configJson"].data["fileName"], "part.stl")
        self.assertEqual(created["configJson"].data["materialId"], "PLA")
        mock_storage.get_file_content.assert_called_once()
        mock_storage.touch.assert_called_once_with(mock_storage.get_file_content.call_args.args[0])
        self.assertEqual(body["unit_price"], 500.0)
        self.assertTrue(
            any(v.get("check") == "overall_score" for v in (body.get("fitReport") or [])),
            f"expected an overall_score entry in fitReport, got {body.get('fitReport')}",
        )
        # Concurrency is proven by the two mocked calls' time SPANS overlapping
        # (each starts before the other ends), which holds however slow or
        # loaded the machine is -- a wall-clock bound (was `elapsed < 0.35`)
        # flaked under load. Run serially (slicer then DFM) the spans would be
        # disjoint. The generous elapsed cap only guards against a hang.
        # Issue #248: the slicer must receive the material key exactly as stored
        # (bare 'cf-nylon'). This route used to send 'fracktal_cf-nylon', which the
        # live slicer-service rejects with 400 'Invalid material id' -- failing every
        # quote for every material that has a slicerMaterialKey.
        self.assertEqual(len(slicer_posts), 1)
        self.assertEqual(slicer_posts[0]["data"]["materialKey"], "cf-nylon")
        self.assertEqual(set(spans), {"slicer", "dfm"})
        (s_start, s_end), (d_start, d_end) = spans["slicer"], spans["dfm"]
        self.assertLess(s_start, d_end, "slicer + DFM calls do not appear to have run concurrently")
        self.assertLess(d_start, s_end, "slicer + DFM calls do not appear to have run concurrently")
        self.assertLess(elapsed, 5.0)

    async def test_pricing_calculate_dfm_failure_forces_review(self):
        """
        Verify that when the DFM service fails or times out, the pricing endpoint
        returns dfmVerdict="consult", dfmScore=None, and downstream order creation
        blocks unless an explicit staff override is provided.
        """
        import uuid as uuid_mod
        from prisma.enums import ProcessFamily
        from app.services import reference_cache

        file_id = str(uuid_mod.uuid4())
        uploaded_file = MagicMock(
            id=file_id,
            fileUrl="http://example.com/models/test.stl",
            originalName="test.stl",
            boundingBoxX=None, boundingBoxY=None, boundingBoxZ=None,
            geometryHash="hash123",
        )
        default_proc = MagicMock(id="proc-fdm-1", family=ProcessFamily.fdm, multiplier=1.0)
        pla = MagicMock(
            id="mat-pla-1", family=ProcessFamily.fdm,
            pricePerGram=2.0, density=1.24, slicerMaterialKey=None,
            marginPercent=None, pricePerArea=None, startupCostBase=None,
            machineCostPerHour=None, printTemperatureC=200.0,
        )
        pla.name = "PLA"
        quote_line_mock = MagicMock(id=str(uuid_mod.uuid4()))

        class FakeAsyncClient:
            async def __aenter__(self): return self
            async def __aexit__(self, *args): return False
            async def post(self, *args, **kwargs):
                resp = MagicMock()
                resp.status_code = 200
                resp.json.return_value = {
                    "geometry": {"volumeMm3": 1000.0},
                    "slicer": {"printTimeSeconds": 600, "filamentGrams": 10.0},
                }
                return resp

        async def fake_dfm_error(*args, **kwargs):
            raise Exception("DFM Timeout Error")

        fake_config = {"settings": {"DFM_MIN_SCORE": 30.0}, "dfmRules": {}, "processParams": {}, "charges": []}

        def fake_calculate_price(payload):
            return {
                "unit_price": 500.0,
                "total_price": 500.0,
                "shipping_price": 50.0,
                "calculatedPrice": 550.0,
                "minimumApplied": False,
                "break_down": {
                    "material_cost": 100.0,
                    "machineTime_price": 200.0,
                    "support_cost": 0.0,
                    "post_processing_cost": 0.0,
                }
            }

        with patch("app.api.routes.pricing.db") as mock_db, \
             patch("app.services.reference_cache.db") as mock_ref_db, \
             patch("app.api.routes.pricing.storage_service.get_file_content") as mock_storage, \
             patch("app.api.routes.pricing.httpx.AsyncClient") as mock_client_cls, \
             patch("app.api.routes.pricing.calculate_price", side_effect=fake_calculate_price), \
             patch("app.services.dfm_engine.analyze_with_dfm_engine", new=fake_dfm_error), \
             patch("app.services.config.get_config", new=AsyncMock(return_value=fake_config)):

            mock_db.uploadedfile.find_unique = AsyncMock(return_value=uploaded_file)
            mock_db.uploadedfile.update = AsyncMock()
            mock_ref_db.process.find_many = AsyncMock(return_value=[default_proc])
            mock_ref_db.material.find_many = AsyncMock(return_value=[pla])
            mock_ref_db.precisionoption.find_many = AsyncMock(return_value=[])
            mock_ref_db.parameterset.find_many = AsyncMock(return_value=[])
            mock_db.quotelineitem.create = AsyncMock(return_value=quote_line_mock)
            mock_storage.return_value = (b"fake-stl-bytes", None, 200)
            mock_client_cls.return_value = FakeAsyncClient()

            async with AsyncClient(transport=self.transport, base_url=self.base_url, follow_redirects=True) as client:
                res = await client.post("/api/pricing/calculate", json={
                    "uploadedFileId": file_id,
                    "processId": "proc-fdm-1",
                    "materialId": "mat-pla-1",
                    "quantity": 1,
                    "config": {
                        "infillPercent": 20.0,
                        "supportEnabled": True,
                    }
                })

        for key in ("materials", "processes", "precision_options", "parameter_sets", "machines"):
            reference_cache.invalidate(key)

        self.assertEqual(res.status_code, 200)
        body = res.json()

        # Verdict should be consult, requiring manual review, and dfmScore should be None
        self.assertEqual(body["dfmVerdict"], "consult")
        self.assertIsNone(body["dfmScore"])

        # Downstream order creation gate verification:
        from app.services.orders import create_order_from_quote_lines
        from fastapi import HTTPException

        fake_quote_failed = MagicMock(
            id="ql-failed-1",
            dfmScore=None,
            dfmVerdict="consult",
            dfmAnalysisJson={"status": "failed", "error": "DFM Timeout Error"},
            calculatedPrice=500.0,
            quantity=1,
            expiresAt=None,
            internalNotes=None
        )

        with patch("app.services.orders.db") as mock_order_db, \
             patch("app.services.config.get_config", new=AsyncMock(return_value=fake_config)):
            mock_order_db.quotelineitem.find_unique = AsyncMock(return_value=fake_quote_failed)
            mock_order_db.uploadedfile.find_unique = AsyncMock(return_value=None)
            mock_order_db.quotelineitem.find_first = AsyncMock(return_value=None)
            mock_order_db.orderitem.find_first = AsyncMock(return_value=None)

            # 1. Blocked without override
            with self.assertRaises(HTTPException) as ctx:
                await create_order_from_quote_lines(quote_ids=["ql-failed-1"])
            self.assertIn("requires manual review", str(ctx.exception.detail))

            # 2. Blocked when override requested without reason
            with self.assertRaises(HTTPException) as ctx:
                await create_order_from_quote_lines(
                    quote_ids=["ql-failed-1"],
                    allow_dfm_override=True,
                    dfm_override_reason=None
                )
            self.assertIn("An override reason is required", str(ctx.exception.detail))



class TestCheckoutShippingWeight(unittest.IsolatedAsyncioTestCase):
    """Regression tests for the 2026-09-18 shipping-cost fix: place_order
    (customer.py) now computes real, weight-based delivery cost from the
    order's actual items instead of a hardcoded flat ₹150 -- these pin the
    two small pure helpers that sum weight for each of place_order's two
    paths (an existing confirmed order vs. the legacy direct-cart
    checkout), independent of DB mocking."""

    def test_sums_existing_order_items_via_their_linked_quote_line(self):
        from app.api.routes.customer import _sum_existing_order_weight_grams

        item_a = MagicMock(quantity=2, quoteLine=MagicMock(filamentGrams=100.0))
        item_b = MagicMock(quantity=1, quoteLine=MagicMock(filamentGrams=50.0))
        # A part with no linked quote line (data-quality gap) contributes 0,
        # not an error -- checkout should never fail over this.
        item_c = MagicMock(quantity=3, quoteLine=None)

        total = _sum_existing_order_weight_grams([item_a, item_b, item_c])
        self.assertEqual(total, 2 * 100.0 + 1 * 50.0)

    def test_sums_cart_items_against_fetched_quote_lines(self):
        from app.api.routes.customer import _sum_cart_weight_grams

        cart_items = [
            MagicMock(quoteLineId="ql-1", quantity=2),
            MagicMock(quoteLineId="ql-2", quantity=1),
        ]
        quote_lines = [
            MagicMock(id="ql-1", filamentGrams=100.0),
            MagicMock(id="ql-2", filamentGrams=50.0),
        ]

        total = _sum_cart_weight_grams(cart_items, quote_lines)
        self.assertEqual(total, 2 * 100.0 + 1 * 50.0)

    def test_multi_item_order_produces_a_real_shipping_charge_not_a_flat_rate(self):
        """End-to-end of the fix's actual point: a 3-part order's real
        combined weight, run through the same compute_shipping_price()
        pricing_engine.py already uses, must NOT equal the old hardcoded
        ₹150 -- it should reflect the real combined weight of everything
        in this one order/shipment."""
        from app.api.routes.customer import _sum_existing_order_weight_grams
        from app.services.money import compute_shipping_price

        items = [
            MagicMock(quantity=1, quoteLine=MagicMock(filamentGrams=g))
            for g in (30.0, 45.0, 20.0)
        ]
        total_weight = _sum_existing_order_weight_grams(items)
        delivery_cost = compute_shipping_price(total_weight)

        self.assertEqual(total_weight, 95.0)
        self.assertNotEqual(delivery_cost, 150.0)
        # 95g * 1.2 buffer / 1000 = 0.114kg -- under the ₹40 floor.
        self.assertEqual(delivery_cost, 40.0)






class TestDfmPolicy(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        from app.api.core.rate_limit import _request_counts
        _request_counts.clear()
        from main import app
        from httpx import ASGITransport
        self.transport = ASGITransport(app=app)
        self.base_url = "http://testserver"

    def _setup_mocks(self, mock_db, mock_ref_db, mock_storage, mock_client_cls, fake_dfm):
        import uuid as uuid_mod
        from prisma.enums import ProcessFamily
        file_id = str(uuid_mod.uuid4())
        uploaded_file = MagicMock(
            id=file_id,
            fileUrl="http://example.com/models/part.stl",
            originalName="part.stl",
            boundingBoxX=None, boundingBoxY=None, boundingBoxZ=None,
            geometryHash="hash123",
        )
        default_proc = MagicMock(id="proc-fdm-1", family=ProcessFamily.fdm, multiplier=1.0)
        pla = MagicMock(
            id="mat-pla-1", family=ProcessFamily.fdm,
            pricePerGram=2.0, density=1.24, slicerMaterialKey=None,
            marginPercent=None, pricePerArea=None, startupCostBase=None,
            machineCostPerHour=None, printTemperatureC=200.0,
        )
        pla.name = "PLA"
        quote_line_mock = MagicMock(id=str(uuid_mod.uuid4()))

        slicer_calls = self.slicer_calls = []

        class FakeAsyncClient:
            async def __aenter__(self): return self
            async def __aexit__(self, *args): return False
            async def post(self, *args, **kwargs):
                slicer_calls.append(kwargs.get("data") or {})
                resp = MagicMock()
                resp.status_code = 200
                resp.json.return_value = {
                    "geometry": {"volumeMm3": 1000.0},
                    "slicer": {"printTimeSeconds": 600, "filamentGrams": 10.0},
                }
                return resp

        mock_db.uploadedfile.find_unique = AsyncMock(return_value=uploaded_file)
        mock_db.uploadedfile.update = AsyncMock()
        mock_ref_db.process.find_many = AsyncMock(return_value=[default_proc])
        mock_ref_db.material.find_many = AsyncMock(return_value=[pla])
        mock_ref_db.precisionoption.find_many = AsyncMock(return_value=[])
        mock_ref_db.parameterset.find_many = AsyncMock(return_value=[])
        mock_db.quotelineitem.create = AsyncMock(return_value=quote_line_mock)
        mock_storage.get_file_content = MagicMock(return_value=(b"fake-stl-bytes", None, 200))
        mock_client_cls.return_value = FakeAsyncClient()
        return file_id

    async def _run_pricing_calc(self, file_id, fake_dfm, config_rules, client_measurements="DEFAULT", config_overrides=None):
        def fake_calculate_price(payload):
            return {
                "unit_price": 500.0,
                "total_price": 500.0,
                "shipping_price": 50.0,
                "calculatedPrice": 550.0,
                "minimumApplied": False,
                "break_down": {
                    "material_cost": 100.0,
                    "machineTime_price": 200.0,
                    "support_cost": 0.0,
                    "post_processing_cost": 0.0,
                },
                "charges": payload.get("dfmCharges", []),
                "fitReport": payload.get("fitReport")
            }

        from prisma.enums import ProcessFamily
        fake_config = {"settings": {"DFM_MIN_SCORE": 30.0}, "dfmRules": {ProcessFamily.fdm.value: config_rules}, "processParams": {}, "charges": []}

        body_payload = {
            "uploadedFileId": None,
            "config": {"materialId": "PLA", "infillPercent": 20, "precisionId": "standard", "quantity": 1, **(config_overrides or {})},
        }
        if client_measurements == "DEFAULT":
            body_payload["dfmMeasurements"] = {
                "score": 99,
                "manifold": True,
                "overhang": 0.0,
                "thin_wall": 99.0,
                "support_burn": 0.0,
                "oversize": False
            }
        elif client_measurements is not None:
            body_payload["dfmMeasurements"] = client_measurements

        from httpx import AsyncClient
        async with AsyncClient(transport=self.transport, base_url=self.base_url, follow_redirects=True) as client:
            with patch("app.api.routes.pricing.db") as mock_db, \
                 patch("app.services.reference_cache.db") as mock_ref_db, \
                 patch("app.api.routes.pricing.storage_service") as mock_storage, \
                 patch("app.api.routes.pricing.httpx.AsyncClient") as mock_client_cls, \
                 patch("app.api.routes.pricing.calculate_price", side_effect=fake_calculate_price), \
                 patch("app.services.dfm_engine.analyze_with_dfm_engine", new=fake_dfm), \
                 patch("app.services.dfm_policy.get_config", new=AsyncMock(return_value=fake_config)):

                real_file_id = self._setup_mocks(mock_db, mock_ref_db, mock_storage, mock_client_cls, fake_dfm)
                body_payload["uploadedFileId"] = real_file_id

                res = await client.post("/api/pricing/calculate", json=body_payload)

        from app.services import reference_cache
        for key in ("materials", "processes", "precision_options", "parameter_sets", "machines"):
            reference_cache.invalidate(key)

        return res

    async def test_server_overhang_violation_wins(self):
        async def fake_dfm(*args, **kwargs):
            return {
                "printability_score": 1.0,
                "manifold": {"is_manifold": True},
                "overhang": {"overhang_percentage": 60.0}
            }

        rules = [
            {"check": "overhang", "threshold": 45.0, "action": "block", "severity": 4, "processFamily": "fdm"}
        ]
        res = await self._run_pricing_calc("test-1", fake_dfm, rules)
        self.assertEqual(res.status_code, 200)
        self.assertEqual(res.json()["dfmVerdict"], "block")

    async def test_server_thin_wall_violation(self):
        async def fake_dfm(*args, **kwargs):
            return {
                "printability_score": 1.0,
                "manifold": {"is_manifold": True},
                "thin_wall": {"min_wall_thickness_mm": 0.5}
            }

        rules = [
            {"check": "thin_wall", "threshold": 0.8, "action": "warn", "severity": 1, "processFamily": "fdm"}
        ]
        res = await self._run_pricing_calc("test-2", fake_dfm, rules)
        self.assertEqual(res.status_code, 200)
        self.assertEqual(res.json()["dfmVerdict"], "warn")

    async def test_server_cavity_and_powder_escape_violations(self):
        async def fake_dfm(*args, **kwargs):
            return {
                "printability_score": 1.0,
                "manifold": {"is_manifold": True},
                "cavity": {
                    "total_trapped_volume_mm3": 5000.0,
                    "narrow_openings": [{"estimated_diameter_mm": 1.5}]
                }
            }

        rules = [
            {"check": "powder_escape", "threshold": 2.0, "action": "surcharge", "severity": 2, "processFamily": "fdm"}
        ]
        res = await self._run_pricing_calc("test-3", fake_dfm, rules)
        self.assertEqual(res.status_code, 200)
        self.assertEqual(res.json()["dfmVerdict"], "surcharge")

    async def test_passing_server_dfm_result(self):
        async def fake_dfm(*args, **kwargs):
            return {
                "printability_score": 0.92,
                "manifold": {"is_manifold": True},
                "overhang": {"overhang_percentage": 12.0},
                "thin_wall": {"min_wall_thickness_mm": 2.0}
            }

        rules = [
            {"check": "overhang", "threshold": 45.0, "action": "block", "severity": 4, "processFamily": "fdm"},
            {"check": "thin_wall", "threshold": 0.8, "action": "block", "severity": 4, "processFamily": "fdm"}
        ]
        res = await self._run_pricing_calc("test-pass", fake_dfm, rules, client_measurements=None)
        self.assertEqual(res.status_code, 200)
        body = res.json()
        self.assertEqual(body["dfmVerdict"], "pass")
        self.assertEqual(body["dfmScore"], 92)

    async def test_no_server_dfm_result_goes_to_manual_review_ignoring_client(self):
        # With no usable server result, client-supplied numbers must not
        # stand in -- even "passing" ones. The line goes to manual review.
        async def fake_dfm(*args, **kwargs):
            return None

        client_measurements = {
            "score": 95,
            "manifold": True,
            "overhang": 0.0,
            "thin_wall": 2.0,
            "support_burn": 0.0,
            "oversize": False
        }
        res = await self._run_pricing_calc("test-fallback", fake_dfm, [], client_measurements=client_measurements)
        self.assertEqual(res.status_code, 200)
        body = res.json()
        self.assertEqual(body["dfmVerdict"], "consult")
        self.assertIsNone(body["dfmScore"])

    async def test_server_dfm_receives_customer_rotation(self):
        """
        Verify that customer-provided rotationXDeg/YDeg/ZDeg are passed
        through to the server DFM engine so that the server evaluates the
        part in the correct orientation.
        """
        rotation_captured = {}
        async def fake_dfm(*args, **kwargs):
            rotation_captured["x"] = kwargs.get("rotation_x_deg", 0.0)
            rotation_captured["y"] = kwargs.get("rotation_y_deg", 0.0)
            rotation_captured["z"] = kwargs.get("rotation_z_deg", 0.0)
            return {
                "printability_score": 1.0,
                "manifold": {"is_manifold": True},
            }

        config_overrides = {
            "rotationXDeg": 90.0,
            "rotationYDeg": -45.0,
            "rotationZDeg": 180.0
        }
        res = await self._run_pricing_calc("test-rot", fake_dfm, [], config_overrides=config_overrides)
        self.assertEqual(res.status_code, 200)
        self.assertEqual(rotation_captured["x"], 90.0)
        self.assertEqual(rotation_captured["y"], -45.0)
        self.assertEqual(rotation_captured["z"], 180.0)

    async def test_dfm_gets_material_key_and_no_generic_thresholds(self):
        """#270: with no admin DfmRule, overhang/thin-wall are omitted so
        DFM-Engine resolves the material's own thresholds from materialKey."""
        seen = []

        async def fake_dfm(*args, **kwargs):
            seen.append({"overhang": args[3], "thin_wall": args[4],
                         "material_key": kwargs.get("material_key")})
            return {"printability_score": 1.0, "manifold": {"is_manifold": True}}

        res = await self._run_pricing_calc("test-270a", fake_dfm, [])
        self.assertEqual(res.status_code, 200)
        # The mocked Material has no slicerMaterialKey, so its name is sent.
        self.assertEqual(seen[-1], {"overhang": None, "thin_wall": None, "material_key": "PLA"})

    async def test_customer_cannot_switch_supports_off(self):
        """Supports are automatic: a guest/customer 'off' is priced as 'auto',
        so the slice allows supports wherever an overhang needs them."""
        async def fake_dfm(*args, **kwargs):
            return {"printability_score": 1.0, "manifold": {"is_manifold": True}}

        for overrides in ({"supportEnabled": False}, {"supportMode": "off"}, {}):
            res = await self._run_pricing_calc("test-sup", fake_dfm, [], config_overrides=overrides)
            self.assertEqual(res.status_code, 200, res.text)
            self.assertEqual(self.slicer_calls[-1].get("supportEnabled"), "true", overrides)
            body = res.json()
            self.assertEqual(body["supportMode"], "auto")
            self.assertFalse(body["supportsRequired"])   # mocked slice has no support volume

    async def test_malformed_dfm_measurements_go_to_manual_review(self):
        # Fail closed without a 500: the quote still returns, but can't pass.
        async def fake_dfm(*args, **kwargs):
            return {
                "printability_score": 1.0,
                "manifold": {"is_manifold": True},
                "overhang": {"overhang_percentage": "invalid_string"}
            }

        res = await self._run_pricing_calc("test-4", fake_dfm, [])
        self.assertEqual(res.status_code, 200)
        body = res.json()
        self.assertEqual(body["dfmVerdict"], "consult")
        self.assertIsNone(body["dfmScore"])

    async def test_malformed_dfm_score_goes_to_manual_review(self):
        async def fake_dfm(*args, **kwargs):
            return {"printability_score": "not-a-number", "manifold": {"is_manifold": True}}

        res = await self._run_pricing_calc("test-5", fake_dfm, [])
        self.assertEqual(res.status_code, 200)
        self.assertEqual(res.json()["dfmVerdict"], "consult")

    async def test_client_thin_wall_percentage_no_longer_triggers_thin_wall_rule(self):
        # The client sends thin_wall as a percentage (0 = no thin walls); the
        # rule compares mm. Server min_wall_thickness_mm 2.0 must pass.
        async def fake_dfm(*args, **kwargs):
            return {
                "printability_score": 0.9,
                "manifold": {"is_manifold": True},
                "thin_wall": {"min_wall_thickness_mm": 2.0},
            }

        rules = [
            {"check": "thin_wall", "threshold": 0.4, "action": "warn", "severity": 2, "processFamily": "fdm"}
        ]
        client_measurements = {
            "score": 90, "manifold": True, "overhang": 0.0,
            "thin_wall": 0.0, "support_burn": 0.0, "oversize": False
        }
        res = await self._run_pricing_calc("test-6", fake_dfm, rules, client_measurements=client_measurements)
        self.assertEqual(res.status_code, 200)
        self.assertEqual(res.json()["dfmVerdict"], "pass")

    async def test_pricing_calculate_dfm_override_vulnerability(self):
        """
        Verify that a client cannot spoof a passing DFM score to bypass
        the server-side DFM analysis when the server-side analysis fails
        the part.
        """
        import uuid as uuid_mod
        from prisma.enums import ProcessFamily
        from app.services import reference_cache

        file_id = str(uuid_mod.uuid4())

        uploaded_file = MagicMock(
            id=file_id,
            fileUrl="http://example.com/models/part.stl",
            originalName="part.stl",
            boundingBoxX=None, boundingBoxY=None, boundingBoxZ=None,
            geometryHash="hash123",
        )
        default_proc = MagicMock(id="proc-fdm-1", family=ProcessFamily.fdm, multiplier=1.0)
        pla = MagicMock(
            id="mat-pla-1", family=ProcessFamily.fdm,
            pricePerGram=2.0, density=1.24, slicerMaterialKey=None,
            marginPercent=None, pricePerArea=None, startupCostBase=None,
            machineCostPerHour=None, printTemperatureC=200.0,
        )
        pla.name = "PLA"
        quote_line_mock = MagicMock(id=str(uuid_mod.uuid4()))

        class FakeAsyncClient:
            async def __aenter__(self): return self
            async def __aexit__(self, *args): return False
            async def post(self, *args, **kwargs):
                resp = MagicMock()
                resp.status_code = 200
                resp.json.return_value = {
                    "geometry": {"volumeMm3": 1000.0},
                    "slicer": {"printTimeSeconds": 600, "filamentGrams": 10.0},
                }
                return resp

        # Mock the server DFM engine returning a FAILING score (10 / 100)
        async def fake_dfm(*args, **kwargs):
            return {"printability_score": 0.1, "manifold": {"is_manifold": False}}

        # Threshold is 30. A server score of 10 should block.
        fake_config = {"settings": {"DFM_MIN_SCORE": 30.0}, "dfmRules": {}, "processParams": {}, "charges": []}

        def fake_calculate_price(payload):
            return {
                "unit_price": 500.0,
                "total_price": 500.0,
                "shipping_price": 50.0,
                "calculatedPrice": 550.0,
                "minimumApplied": False,
                "break_down": {
                    "material_cost": 100.0,
                    "machineTime_price": 200.0,
                    "support_cost": 0.0,
                    "post_processing_cost": 0.0,
                }
            }

        with patch("app.api.routes.pricing.db") as mock_db, \
             patch("app.services.reference_cache.db") as mock_ref_db, \
             patch("app.api.routes.pricing.storage_service") as mock_storage, \
             patch("app.api.routes.pricing.httpx.AsyncClient") as mock_client_cls, \
             patch("app.api.routes.pricing.calculate_price", side_effect=fake_calculate_price), \
             patch("app.services.dfm_engine.analyze_with_dfm_engine", new=fake_dfm), \
             patch("app.api.routes.pricing.get_cloud_run_identity_token", return_value=None), \
             patch("app.services.config.get_config", new=AsyncMock(return_value=fake_config)):

            mock_db.uploadedfile.find_unique = AsyncMock(return_value=uploaded_file)
            mock_db.uploadedfile.update = AsyncMock()
            mock_ref_db.process.find_many = AsyncMock(return_value=[default_proc])
            mock_ref_db.material.find_many = AsyncMock(return_value=[pla])
            mock_ref_db.precisionoption.find_many = AsyncMock(return_value=[])
            mock_ref_db.parameterset.find_many = AsyncMock(return_value=[])
            mock_db.quotelineitem.create = AsyncMock(return_value=quote_line_mock)
            mock_storage.get_file_content = MagicMock(return_value=(b"fake-stl-bytes", None, 200))
            mock_client_cls.return_value = FakeAsyncClient()

            from httpx import ASGITransport
            from main import app
            async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test", follow_redirects=True) as client:
                res = await client.post("/api/pricing/calculate", json={
                    "uploadedFileId": file_id,
                    "config": {"materialId": "PLA", "infillPercent": 20, "precisionId": "standard", "quantity": 1},
                    # SPOOFED DFM: passing score and manifold
                    "dfmMeasurements": {
                        "score": 99,
                        "manifold": True,
                        "overhang": 0.0,
                        "thin_wall": 99.0,
                        "support_burn": 0.0,
                        "oversize": False
                    }
                })

        for key in ("materials", "processes", "precision_options", "parameter_sets", "machines"):
            reference_cache.invalidate(key)

        self.assertEqual(res.status_code, 200)
        body = res.json()

        # Server DFM returned score 10 (0.1), which is < 30.
        # It should NOT use the spoofed client score of 99.
        # Therefore verdict should be block and dfmScore should be 10.
        self.assertEqual(body["dfmVerdict"], "block")
        self.assertEqual(body["dfmScore"], 10)

if __name__ == "__main__":
    unittest.main()
