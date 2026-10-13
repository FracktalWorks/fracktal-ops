"""
Tests for Issue #343: Mixed projects DFM grading, unified help flow, and whole-project quoting.
Tests:
1. POST /api/projects/{id}/request-quote security & behavior.
2. POST /api/projects/{id}/request-help security & behavior.
3. Server-authoritative order rejection of consult/block quote lines in confirm-order.
"""

import os
import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch
from fastapi import HTTPException

os.environ.setdefault("JWT_SECRET_KEY", "ci-test-secret-not-for-production-use")

from httpx import ASGITransport, AsyncClient

from app.api.routes.auth import get_current_user_optional
from app.api.routes.projects import _issue_project_token
from app.services.orders import create_order_from_quote_lines
from main import app

PID = "11111111-1111-1111-1111-111111111111"
ITEM_ID = "item-alpha-123"
OWNER_ID = "33333333-3333-3333-3333-333333333333"


def mock_project_item():
    return SimpleNamespace(
        id=ITEM_ID,
        projectId=PID,
        fileName="Bracket",
        fileUrl="https://files.example.com/bracket.stl",
        materialName="PLA",
        processName="FDM",
        quantity=1,
        unitPrice=150.0,
        totalPrice=150.0,
        dfmScore=65,
        dfmVerdict="consult",
        dfmReasons=["Thin walls detected"],
        helpRequested=False,
        helpRequestedAt=None,
        fileId="file-123",
        quoteLineId="ql-123",
    )


def mock_project(user_id=None, items=None):
    if items is None:
        items = [mock_project_item()]
    return SimpleNamespace(
        id=PID,
        userId=user_id,
        name="Project Mixed Batch",
        customerEmail="test@example.com",
        customerName="Test User",
        customerPhone="9876543210",
        status="configuring",
        notes=None,
        totalPrice=150.0,
        items=items,
        quoteRequests=[],
        activityLog=[],
    )


def mock_db(proj):
    db = MagicMock()
    db.project.find_unique = AsyncMock(return_value=proj)
    db.project.update = AsyncMock(return_value=proj)
    db.projectitem.find_unique = AsyncMock(return_value=proj.items[0] if proj and proj.items else None)
    db.projectitem.update = AsyncMock(return_value=proj.items[0] if proj and proj.items else None)
    db.activitylog.create = AsyncMock()
    return db


class MixedProjectsApiTests(unittest.IsolatedAsyncioTestCase):
    def tearDown(self):
        app.dependency_overrides.pop(get_current_user_optional, None)

    def _as(self, user):
        app.dependency_overrides[get_current_user_optional] = lambda: user

    async def _call(self, db, method, path, headers=None, **kw):
        with patch("app.api.routes.projects.db", db):
            async with AsyncClient(transport=ASGITransport(app=app), base_url="http://t") as c:
                return await c.request(method, path, headers=headers or {}, **kw)

    # ── Request Project Quote ──────────────────────────────────────────

    async def test_request_quote_without_token_is_refused(self):
        self._as(None)
        db = mock_db(mock_project())
        r = await self._call(db, "POST", f"/api/projects/{PID}/request-quote", json={"notes": "Quote all"})
        self.assertEqual(r.status_code, 404)
        db.project.update.assert_not_awaited()

    async def test_request_quote_with_token_updates_status_and_creates_no_order(self):
        self._as(None)
        proj = mock_project()
        db = mock_db(proj)
        token = _issue_project_token(PID)

        r = await self._call(
            db,
            "POST",
            f"/api/projects/{PID}/request-quote",
            headers={"X-Project-Token": token},
            json={"notes": "Please review whole project"},
        )
        self.assertEqual(r.status_code, 200)
        self.assertIn("project", r.json())
        db.project.update.assert_awaited_once()
        update_args = db.project.update.await_args[1]["data"]
        self.assertEqual(update_args["status"], "needs_help")

    # ── Request Item Help ──────────────────────────────────────────────

    async def test_request_item_help_without_token_is_refused(self):
        self._as(None)
        db = mock_db(mock_project())
        r = await self._call(
            db,
            "POST",
            f"/api/projects/{PID}/request-help",
            json={"itemId": ITEM_ID, "description": "Need assistance"},
        )
        self.assertEqual(r.status_code, 404)
        db.projectitem.update.assert_not_awaited()

    async def test_request_item_help_with_token_marks_item_help_requested(self):
        self._as(None)
        proj = mock_project()
        db = mock_db(proj)
        token = _issue_project_token(PID)

        r = await self._call(
            db,
            "POST",
            f"/api/projects/{PID}/request-help",
            headers={"X-Project-Token": token},
            json={"itemId": ITEM_ID, "description": "Need wall thickness review"},
        )
        self.assertEqual(r.status_code, 200)
        self.assertIn("project", r.json())
        db.projectitem.update.assert_awaited_once()
        item_update_args = db.projectitem.update.await_args[1]["data"]
        self.assertTrue(item_update_args["helpRequested"])

    async def test_request_item_help_invalid_item_returns_404(self):
        self._as(None)
        proj = mock_project()
        db = mock_db(proj)
        token = _issue_project_token(PID)

        r = await self._call(
            db,
            "POST",
            f"/api/projects/{PID}/request-help",
            headers={"X-Project-Token": token},
            json={"itemId": "non-existent-item", "description": "Help"},
        )
        self.assertEqual(r.status_code, 404)


class ServerAuthoritativeDfmOrderTests(unittest.IsolatedAsyncioTestCase):
    async def test_create_order_rejects_consult_without_staff_reason(self):
        mock_line = SimpleNamespace(
            id="ql-consult-1",
            file=SimpleNamespace(name="part.stl"),
            quantity=1,
            unitPrice=100.0,
            unitPricePaise=10000,
            material=SimpleNamespace(name="PLA"),
            process=SimpleNamespace(name="FDM"),
            color="White",
            dfmScore=60,
            dfmVerdict="consult",
            staffDecision=None,
            staffDecisionReason=None,
            internalNotes=None,
            expiresAt=None,
        )

        db = MagicMock()
        db.quotelineitem.find_unique = AsyncMock(return_value=mock_line)
        db.orderitem.find_first = AsyncMock(return_value=None)

        with patch("app.services.orders.db", db):
            with self.assertRaises(HTTPException) as ctx:
                await create_order_from_quote_lines(
                    quote_ids=["ql-consult-1"],
                    customer_id="cust-1",
                )
            self.assertEqual(ctx.exception.status_code, 400)
            self.assertIn("requires manual review", ctx.exception.detail)
            self.assertIn("consult", ctx.exception.detail.lower())

    async def test_create_order_rejects_block_without_staff_reason(self):
        mock_line = SimpleNamespace(
            id="ql-block-1",
            file=SimpleNamespace(name="part.stl"),
            quantity=1,
            unitPrice=100.0,
            unitPricePaise=10000,
            material=SimpleNamespace(name="PLA"),
            process=SimpleNamespace(name="FDM"),
            color="White",
            dfmScore=30,
            dfmVerdict="block",
            staffDecision=None,
            staffDecisionReason=None,
            internalNotes=None,
            expiresAt=None,
        )

        db = MagicMock()
        db.quotelineitem.find_unique = AsyncMock(return_value=mock_line)
        db.orderitem.find_first = AsyncMock(return_value=None)

        with patch("app.services.orders.db", db):
            with self.assertRaises(HTTPException) as ctx:
                await create_order_from_quote_lines(
                    quote_ids=["ql-block-1"],
                    customer_id="cust-1",
                )
            self.assertEqual(ctx.exception.status_code, 400)
            self.assertIn("manual review", ctx.exception.detail)
            self.assertIn("block", ctx.exception.detail.lower())


if __name__ == "__main__":
    unittest.main()
