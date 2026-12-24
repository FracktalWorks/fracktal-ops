"""app.services.access: the shared staff and ownership rules (#596).

The project rule is the one /api/projects enforces; the order rule is the one
POST /api/orders/{id}/payment-intent enforced before it moved here. Pure
functions, no DB, no network.
"""
import os
import unittest
from types import SimpleNamespace

os.environ.setdefault("JWT_SECRET_KEY", "ci-test-secret-not-for-production-use")

from fastapi import HTTPException  # noqa: E402
from starlette.requests import Request  # noqa: E402

from app.api.routes.projects import PROJECT_TOKEN_HEADER, _issue_project_token  # noqa: E402
from app.services.access import (  # noqa: E402
    STAFF_ROLES,
    assert_order_access,
    assert_project_access,
    is_staff,
)

PID = "11111111-1111-1111-1111-111111111111"
OTHER_PID = "22222222-2222-2222-2222-222222222222"
OWNER_ID = "33333333-3333-3333-3333-333333333333"
OTHER_ID = "44444444-4444-4444-4444-444444444444"
STAFF_ID = "55555555-5555-5555-5555-555555555555"


def request(token=None):
    headers = []
    if token is not None:
        headers.append((PROJECT_TOKEN_HEADER.lower().encode(), token.encode()))
    return Request({"type": "http", "method": "GET", "path": "/", "headers": headers})


def user(role, uid=OWNER_ID):
    return {"id": uid, "role": role}


def project(user_id=OWNER_ID):
    return SimpleNamespace(id=PID, userId=user_id)


def order(user_id=OWNER_ID):
    return SimpleNamespace(id="order-1", userId=user_id)


class IsStaffTests(unittest.TestCase):
    def test_staff_roles(self):
        self.assertEqual(STAFF_ROLES, frozenset({"admin", "internal"}))

    def test_dict(self):
        self.assertTrue(is_staff({"role": "admin"}))
        self.assertTrue(is_staff({"role": "internal"}))
        self.assertFalse(is_staff({"role": "customer"}))
        self.assertFalse(is_staff({"role": "user"}))
        self.assertFalse(is_staff({"id": STAFF_ID}))
        self.assertFalse(is_staff({}))

    def test_object(self):
        self.assertTrue(is_staff(SimpleNamespace(role="admin")))
        self.assertTrue(is_staff(SimpleNamespace(role="internal")))
        self.assertFalse(is_staff(SimpleNamespace(role="customer")))
        self.assertFalse(is_staff(SimpleNamespace(role="user")))
        self.assertFalse(is_staff(SimpleNamespace(id=STAFF_ID)))

    def test_none(self):
        self.assertFalse(is_staff(None))

    def test_returns_a_bool(self):
        self.assertIs(is_staff({"role": "admin"}), True)
        self.assertIs(is_staff(None), False)


class ProjectAccessTests(unittest.TestCase):
    def assert_404(self, proj, req, caller, detail=None):
        with self.assertRaises(HTTPException) as ctx:
            if detail is None:
                assert_project_access(proj, req, caller)
            else:
                assert_project_access(proj, req, caller, not_found_detail=detail)
        self.assertEqual(ctx.exception.status_code, 404)
        return ctx.exception

    def test_staff_get_any_project(self):
        assert_project_access(project(), request(), user("admin", STAFF_ID))
        assert_project_access(project(), request(), user("internal", STAFF_ID))
        assert_project_access(project(user_id=None), request(), user("internal", STAFF_ID))

    def test_customer_owner(self):
        assert_project_access(project(), request(), user("customer"))

    def test_customer_who_is_not_the_owner_gets_404(self):
        self.assert_404(project(), request(), user("customer", OTHER_ID))

    def test_legacy_user_role_with_owner_id_gets_404(self):
        # The drift fix: support requests let this caller in, /api/projects never did.
        self.assert_404(project(), request(), user("user"))

    def test_owner_id_only_under_sub_gets_404(self):
        # support.py also read user["sub"]; the project rule reads only "id".
        self.assert_404(project(), request(), {"sub": OWNER_ID, "role": "customer"})

    def test_anonymous_without_token_gets_404(self):
        self.assert_404(project(), request(), None)
        self.assert_404(project(user_id=None), request(), None)

    def test_customer_on_a_guest_project_without_token_gets_404(self):
        self.assert_404(project(user_id=None), request(), user("customer"))

    def test_valid_token(self):
        assert_project_access(project(user_id=None), request(_issue_project_token(PID)), None)
        # A token works for any caller, not only anonymous ones.
        assert_project_access(project(), request(_issue_project_token(PID)), user("customer", OTHER_ID))

    def test_wrong_token_gets_404(self):
        self.assert_404(project(user_id=None), request(_issue_project_token(OTHER_PID)), None)
        self.assert_404(project(user_id=None), request("not-a-jwt"), None)

    def test_default_detail_is_the_projects_message(self):
        exc = self.assert_404(project(), request(), None)
        self.assertEqual(exc.detail, f"Project with id '{PID}' not found.")

    def test_detail_can_be_set(self):
        exc = self.assert_404(project(), request(), None, detail="Support request not found")
        self.assertEqual(exc.detail, "Support request not found")

    def test_project_as_dict(self):
        assert_project_access({"id": PID, "userId": OWNER_ID}, request(), user("customer"))
        self.assert_404({"id": PID, "userId": OWNER_ID}, request(), user("user"))


class OrderAccessTests(unittest.TestCase):
    """Mirrors the payment-intent route's check as it was before #596."""

    PAY = "You do not have permission to pay this order."

    def assert_403(self, ord_, caller):
        with self.assertRaises(HTTPException) as ctx:
            assert_order_access(ord_, caller, detail=self.PAY)
        self.assertEqual(ctx.exception.status_code, 403)
        self.assertEqual(ctx.exception.detail, self.PAY)

    def test_guest_order_is_open_to_anyone(self):
        for caller in (None, user("customer", OTHER_ID), user("user", OTHER_ID), user("admin", STAFF_ID)):
            assert_order_access(order(user_id=None), caller, detail=self.PAY)
        assert_order_access(order(user_id=""), None, detail=self.PAY)

    def test_owner(self):
        assert_order_access(order(), user("customer"), detail=self.PAY)

    def test_owner_with_any_role(self):
        # Unlike the project rule, payments never checked the owner's role.
        assert_order_access(order(), user("user"), detail=self.PAY)

    def test_staff(self):
        assert_order_access(order(), user("admin", STAFF_ID), detail=self.PAY)
        assert_order_access(order(), user("internal", STAFF_ID), detail=self.PAY)

    def test_anonymous_on_an_owned_order_gets_403_not_401(self):
        self.assert_403(order(), None)
        self.assert_403(order(), {})

    def test_another_customer_gets_403(self):
        self.assert_403(order(), user("customer", OTHER_ID))

    def test_caller_without_an_id_gets_403(self):
        self.assert_403(order(), {"role": "customer"})
        self.assert_403(order(), {"sub": OWNER_ID, "role": "customer"})

    def test_default_detail(self):
        with self.assertRaises(HTTPException) as ctx:
            assert_order_access(order(), None)
        self.assertEqual(ctx.exception.status_code, 403)
        self.assertEqual(ctx.exception.detail, "You do not have permission to access this order.")


if __name__ == "__main__":
    unittest.main()
