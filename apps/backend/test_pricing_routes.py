"""
pricing.py route-level unit tests — the staff-only margin/resolvedMachine
visibility gate (_is_staff_caller) and the materialKey sent to slicer-service
(_slicer_material_key, issue #248). Pure functions, no DB/HTTP needed.
"""

import unittest

from app.api.routes.pricing import _is_staff_caller, _slicer_material_key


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


class TestSlicerMaterialKey(unittest.TestCase):
    """Issue #248. The live slicer-service resolves a BARE key ("pla",
    "cf-nylon") or the full canonical stem ("fracktal_pla_175") and answers
    the half-prefixed shape ("fracktal_pla") with 400 Invalid material id --
    verified against the live service 2026-09-24. This route used to build
    that half-prefixed shape, failing every quote for every material that
    has a slicerMaterialKey."""

    def test_bare_database_key_is_sent_unchanged(self):
        for key in ("pla", "cf-nylon", "petg", "abs+", "tpu85a", "ultem9085"):
            self.assertEqual(_slicer_material_key({"slicerMaterialKey": key, "label": "X"}), key)

    def test_never_invents_the_half_prefixed_shape(self):
        for key in ("pla", "cf-nylon", "petg"):
            self.assertFalse(
                _slicer_material_key({"slicerMaterialKey": key}).startswith("fracktal_"),
                f"{key!r} must not gain a fracktal_ prefix",
            )

    def test_a_full_canonical_stem_is_passed_through_untouched(self):
        self.assertEqual(
            _slicer_material_key({"slicerMaterialKey": "fracktal_pla_175"}), "fracktal_pla_175"
        )

    def test_falls_back_to_the_label_then_to_pla(self):
        self.assertEqual(_slicer_material_key({"slicerMaterialKey": None, "label": "ABS"}), "ABS")
        self.assertEqual(_slicer_material_key({"slicerMaterialKey": "", "label": "ABS"}), "ABS")
        self.assertEqual(_slicer_material_key({"slicerMaterialKey": None}), "PLA")
        self.assertEqual(_slicer_material_key({}), "PLA")
        self.assertEqual(_slicer_material_key(None), "PLA")

    def test_surrounding_whitespace_is_stripped(self):
        # production labels carry trailing spaces ('PLA ', 'ABS ')
        self.assertEqual(_slicer_material_key({"slicerMaterialKey": None, "label": "PLA "}), "PLA")
        self.assertEqual(_slicer_material_key({"slicerMaterialKey": " pla "}), "pla")


if __name__ == "__main__":
    unittest.main()
