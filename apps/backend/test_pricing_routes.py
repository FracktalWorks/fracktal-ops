"""
pricing.py route-level unit tests — currently just the staff-only
margin/resolvedMachine visibility gate (_is_staff_caller). Pure function,
no DB/HTTP needed.
"""

import unittest

from app.api.routes.pricing import _is_staff_caller


class TestIsStaffCaller(unittest.TestCase):
    def test_no_token_is_not_staff(self):
        self.assertFalse(_is_staff_caller(None))

    def test_customer_role_is_not_staff(self):
        self.assertFalse(_is_staff_caller({"id": "u1", "role": "customer"}))

    def test_internal_role_is_staff(self):
        self.assertTrue(_is_staff_caller({"id": "u1", "role": "internal"}))

    def test_admin_role_is_staff(self):
        self.assertTrue(_is_staff_caller({"id": "u1", "role": "admin"}))

    def test_unknown_role_is_not_staff(self):
        self.assertFalse(_is_staff_caller({"id": "u1", "role": "something_else"}))


if __name__ == "__main__":
    unittest.main()
