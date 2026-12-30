"""
Unit tests for support requests workflow (/api/support-requests).
Covers RBAC, redaction of password hashes & internal notes,
guest access via X-Project-Token, and state machine transitions.
Mocked DB, no network.
"""
import os
import unittest
from datetime import datetime
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

os.environ.setdefault("JWT_SECRET_KEY", "ci-test-secret-not-for-production-use")

from httpx import ASGITransport, AsyncClient

from app.api.routes.auth import get_current_user, get_current_user_optional
from app.api.routes.projects import _issue_project_token, PROJECT_TOKEN_HEADER
from prisma.enums import ProjectStatus
from main import app

PID = "11111111-1111-1111-1111-111111111111"
OTHER_PID = "22222222-2222-2222-2222-222222222222"
CUSTOMER_ID = "33333333-3333-3333-3333-333333333333"
OTHER_CUSTOMER_ID = "44444444-4444-4444-4444-444444444444"
STAFF_ID = "55555555-5555-5555-5555-555555555555"


def make_user(uid: str, role: str, name: str = "Test User", email: str = "test@example.com"):
    return {
        "id": uid,
        "name": name,
        "email": email,
        "role": role,
    }


def make_prisma_user(uid: str, role: str, name: str = "Test User", email: str = "test@example.com"):
    return SimpleNamespace(
        id=uid,
        name=name,
        email=email,
        role=role,
        passwordHash="$2b$12$LEAKED_HASH_SHOULD_NEVER_BE_EXPOSED",
    )


def make_project(
    project_id: str = PID,
    user_id: str = CUSTOMER_ID,
    status: ProjectStatus = ProjectStatus.needs_help,
    internal_notes: str = "Confidential staff internal note",
    notes: str = "Customer notes",
):
    assigned_staff = make_prisma_user(STAFF_ID, "internal", "Staff Member", "staff@example.com")
    customer_user = make_prisma_user(user_id, "customer", "Customer", "customer@example.com") if user_id else None

    activity_log_public = SimpleNamespace(
        id="act-1",
        projectId=project_id,
        quoteLineId=None,
        orderId=None,
        userId=user_id,
        action="note_added",
        details='{"internal": false, "note": "Public note"}',
        createdAt=datetime.utcnow(),
        user=customer_user,
    )
    activity_log_internal = SimpleNamespace(
        id="act-2",
        projectId=project_id,
        quoteLineId=None,
        orderId=None,
        userId=STAFF_ID,
        action="note_added",
        details='{"internal": true, "note": "Internal secret note"}',
        createdAt=datetime.utcnow(),
        user=assigned_staff,
    )

    return SimpleNamespace(
        id=project_id,
        userId=user_id,
        name="Test Support Project",
        status=status,
        customerEmail="customer@example.com",
        notes=notes,
        internalNotes=internal_notes,
        assignedToId=STAFF_ID,
        assignedTo=assigned_staff,
        user=customer_user,
        items=[],
        quoteLineItems=[],
        activityLogs=[activity_log_public, activity_log_internal],
        createdAt=datetime.utcnow(),
        updatedAt=datetime.utcnow(),
    )


def mock_db_for_support(project_obj):
    db_mock = MagicMock()
    db_mock.project.find_unique = AsyncMock(return_value=project_obj)
    db_mock.project.find_many = AsyncMock(return_value=[project_obj] if project_obj else [])
    db_mock.project.update = AsyncMock(return_value=project_obj)
    db_mock.activitylog.create = AsyncMock(return_value=SimpleNamespace(id="new-log"))
    db_mock.activitylog.find_many = AsyncMock(
        return_value=project_obj.activityLogs if project_obj and hasattr(project_obj, "activityLogs") else []
    )
    db_mock.quotelineitem.create = AsyncMock(return_value=SimpleNamespace(id="new-quote-item"))
    return db_mock


class SupportRequestsTests(unittest.IsolatedAsyncioTestCase):
    def tearDown(self):
        app.dependency_overrides.pop(get_current_user, None)
        app.dependency_overrides.pop(get_current_user_optional, None)

    def _as(self, user_dict):
        if user_dict is not None:
            app.dependency_overrides[get_current_user] = lambda: user_dict
            app.dependency_overrides[get_current_user_optional] = lambda: user_dict
        else:
            app.dependency_overrides[get_current_user_optional] = lambda: None

    async def _request(self, db_mock, method: str, url: str, headers: dict = None, json: dict = None):
        with patch("app.api.routes.support.db", db_mock):
            async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
                return await client.request(method, url, headers=headers or {}, json=json)

    # ── 1. Security & Redaction ───────────────────────────────────────────────

    async def test_customer_reads_only_own_request_with_redactions(self):
        """Customer reads their project: internalNotes, internal logs, and passwordHash are stripped."""
        self._as(make_user(CUSTOMER_ID, "customer"))
        proj = make_project(PID, CUSTOMER_ID)
        r = await self._request(mock_db_for_support(proj), "GET", f"/api/support-requests/{PID}")

        self.assertEqual(r.status_code, 200)
        data = r.json()
        self.assertEqual(data["id"], PID)
        self.assertIsNone(data["internalNotes"], "internalNotes must be redacted for customers")

        # Password hashes must never appear anywhere in the payload
        raw_text = r.text
        self.assertNotIn("LEAKED_HASH", raw_text)
        self.assertNotIn("passwordHash", raw_text)

        # Activity logs: internal note must be stripped
        activity_logs = data.get("activityLogs", [])
        self.assertEqual(len(activity_logs), 1)
        self.assertEqual(activity_logs[0]["details"]["note"], "Public note")

    async def test_customer_cannot_read_other_customer_request(self):
        """Customer attempting to read another customer's request gets 404 (prevent probe)."""
        self._as(make_user(CUSTOMER_ID, "customer"))
        other_proj = make_project(PID, OTHER_CUSTOMER_ID)
        r = await self._request(mock_db_for_support(other_proj), "GET", f"/api/support-requests/{PID}")
        self.assertEqual(r.status_code, 404)

    async def test_non_customer_role_with_owner_id_gets_404(self):
        """A token whose role is neither customer nor staff (the legacy "user"
        role) gets the same 404 as on /api/projects, even with the owner's id.
        Support requests follow the project access rule (#596)."""
        self._as(make_user(CUSTOMER_ID, "user"))
        proj = make_project(PID, CUSTOMER_ID)
        r = await self._request(mock_db_for_support(proj), "GET", f"/api/support-requests/{PID}")
        self.assertEqual(r.status_code, 404)
        self.assertEqual(r.json()["detail"], "Support request not found")

    async def test_staff_reads_full_request_including_internal_notes(self):
        """Staff caller gets internalNotes and full activity logs, but passwordHash is still stripped."""
        self._as(make_user(STAFF_ID, "internal"))
        proj = make_project(PID, CUSTOMER_ID)
        r = await self._request(mock_db_for_support(proj), "GET", f"/api/support-requests/{PID}")

        self.assertEqual(r.status_code, 200)
        data = r.json()
        self.assertEqual(data["internalNotes"], "Confidential staff internal note")
        self.assertEqual(len(data.get("activityLogs", [])), 2)
        self.assertNotIn("LEAKED_HASH", r.text)

    # ── 2. Guest Access via X-Project-Token ───────────────────────────────────

    async def test_guest_with_valid_project_token_can_read(self):
        """Guest (unauthenticated) holding valid X-Project-Token can read their request."""
        self._as(None)
        proj = make_project(PID, user_id=None)
        valid_token = _issue_project_token(PID)

        r = await self._request(
            mock_db_for_support(proj),
            "GET",
            f"/api/support-requests/{PID}",
            headers={PROJECT_TOKEN_HEADER: valid_token}
        )
        self.assertEqual(r.status_code, 200)
        data = r.json()
        self.assertEqual(data["id"], PID)
        self.assertIsNone(data["internalNotes"])

    async def test_guest_with_invalid_or_missing_token_gets_404(self):
        """Guest without valid token receives 404."""
        self._as(None)
        proj = make_project(PID, user_id=None)

        # Missing token
        r1 = await self._request(mock_db_for_support(proj), "GET", f"/api/support-requests/{PID}")
        self.assertEqual(r1.status_code, 404)

        # Token for different project
        wrong_token = _issue_project_token(OTHER_PID)
        r2 = await self._request(
            mock_db_for_support(proj),
            "GET",
            f"/api/support-requests/{PID}",
            headers={PROJECT_TOKEN_HEADER: wrong_token}
        )
        self.assertEqual(r2.status_code, 404)

    # ── 3. Notes & RBAC ───────────────────────────────────────────────────────

    async def test_customer_cannot_add_internal_note(self):
        """Customer cannot set internal=True when adding notes."""
        self._as(make_user(CUSTOMER_ID, "customer"))
        proj = make_project(PID, CUSTOMER_ID)

        r = await self._request(
            mock_db_for_support(proj),
            "POST",
            f"/api/support-requests/{PID}/notes",
            json={"internal": True, "note": "Secret"}
        )
        self.assertEqual(r.status_code, 403)

    async def test_customer_can_add_public_note(self):
        """Customer can append public note."""
        self._as(make_user(CUSTOMER_ID, "customer"))
        proj = make_project(PID, CUSTOMER_ID)

        r = await self._request(
            mock_db_for_support(proj),
            "POST",
            f"/api/support-requests/{PID}/notes",
            json={"internal": False, "note": "Please check dimensions"}
        )
        self.assertEqual(r.status_code, 200)

    # ── 4. Workflow State Transitions ─────────────────────────────────────────

    async def test_staff_transitions_follow_rules(self):
        """Staff valid transition succeeds; invalid transition returns 400."""
        self._as(make_user(STAFF_ID, "admin"))
        proj = make_project(PID, CUSTOMER_ID, status=ProjectStatus.needs_help)

        # Valid: needs_help -> in_review
        r_valid = await self._request(
            mock_db_for_support(proj),
            "POST",
            f"/api/support-requests/{PID}/transition",
            json={"status": "in_review", "note": "Reviewing"}
        )
        self.assertEqual(r_valid.status_code, 200)

        # Invalid: needs_help -> quoted (must go through in_review first)
        r_invalid = await self._request(
            mock_db_for_support(proj),
            "POST",
            f"/api/support-requests/{PID}/transition",
            json={"status": "quoted"}
        )
        self.assertEqual(r_invalid.status_code, 400)

    async def test_staff_transition_note_is_never_shown_to_the_customer(self):
        """A staff note on a status change goes to internalNotes; its activity
        log entry must be internal too, or the customer reads it there."""
        import json as _json
        from app.api.routes.support import _serialize_support_request

        self._as(make_user(STAFF_ID, "admin"))
        proj = make_project(PID, CUSTOMER_ID, status=ProjectStatus.needs_help)
        db_mock = mock_db_for_support(proj)
        r = await self._request(db_mock, "POST", f"/api/support-requests/{PID}/transition",
                                json={"status": "in_review", "note": "Customer is price sensitive"})
        self.assertEqual(r.status_code, 200, r.text)
        details = _json.loads(db_mock.activitylog.create.await_args.kwargs["data"]["details"])
        self.assertTrue(details["internal"])

        # As the customer would receive it:
        logged = SimpleNamespace(id="act-x", projectId=PID, quoteLineId=None, orderId=None, userId=STAFF_ID,
                                 action="status_changed", details=_json.dumps(details), createdAt=datetime.now(), user=None)
        seen = _serialize_support_request(SimpleNamespace(**{**vars(proj), "activityLogs": [logged]}), is_staff=False)
        self.assertNotIn("price sensitive", _json.dumps(seen, default=str))

    async def test_customer_transitions_are_restricted(self):
        """Customer can perform authorized transitions (e.g. waiting_for_customer -> in_review), but not staff ones."""
        self._as(make_user(CUSTOMER_ID, "customer"))

        # Authorized customer transition: waiting_for_customer -> in_review
        proj_waiting = make_project(PID, CUSTOMER_ID, status=ProjectStatus.waiting_for_customer)
        r_auth = await self._request(
            mock_db_for_support(proj_waiting),
            "POST",
            f"/api/support-requests/{PID}/transition",
            json={"status": "in_review", "note": "Provided details"}
        )
        self.assertEqual(r_auth.status_code, 200)

        # Unauthorized customer transition: needs_help -> in_review (only staff can take review)
        proj_needs_help = make_project(PID, CUSTOMER_ID, status=ProjectStatus.needs_help)
        r_unauth = await self._request(
            mock_db_for_support(proj_needs_help),
            "POST",
            f"/api/support-requests/{PID}/transition",
            json={"status": "in_review"}
        )
        self.assertEqual(r_unauth.status_code, 400)

    # ── 5. Staff Quote Creation ───────────────────────────────────────────────

    async def test_staff_quote_creation(self):
        """Staff can create quote items and hand off to quoted status."""
        self._as(make_user(STAFF_ID, "internal"))
        proj = make_project(PID, CUSTOMER_ID, status=ProjectStatus.in_review)

        r = await self._request(
            mock_db_for_support(proj),
            "POST",
            f"/api/support-requests/{PID}/create-quote",
            json={
                "items": [
                    {"calculatedPrice": 450.0, "quantity": 2, "folderPath": "quote/abc.stl"}
                ],
                "note": "Custom quote generated"
            }
        )
        self.assertEqual(r.status_code, 200)


if __name__ == "__main__":
    unittest.main()
