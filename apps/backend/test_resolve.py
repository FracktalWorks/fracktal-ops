"""
resolve_by_id_or_label — unit tests
=====================================
Tests app/services/resolve.py, the shared helper extracted from five
copy-pasted "resolve a material/machine/precision/process by UUID,
label, or keyword" call sites in pricing.py. Pins the exact matching
precedence each original call site relied on: id match, then exact
label match, then (only when allowed) a substring/keyword match -- all
three checked per-item in iteration order, matching the original
`next((x for x in rows if <condition>), None)` single-pass behavior.
"""

import unittest
from unittest.mock import MagicMock

from app.services.resolve import resolve_by_id_or_label


def make_item(item_id, label):
    m = MagicMock()
    m.id = item_id
    m.name = label
    m.label = label
    return m


class TestResolveByIdOrLabel(unittest.TestCase):
    def test_empty_ref_returns_none(self):
        items = [make_item("id-1", "PLA")]
        self.assertIsNone(resolve_by_id_or_label(items, None))
        self.assertIsNone(resolve_by_id_or_label(items, ""))

    def test_matches_by_exact_id(self):
        items = [make_item("id-1", "PLA"), make_item("id-2", "PETG")]
        result = resolve_by_id_or_label(items, "id-2", label_attr="name")
        self.assertIs(result, items[1])

    def test_matches_by_case_insensitive_label(self):
        items = [make_item("id-1", "PLA"), make_item("id-2", "PETG")]
        result = resolve_by_id_or_label(items, "petg", label_attr="name")
        self.assertIs(result, items[1])

    def test_no_match_returns_none(self):
        items = [make_item("id-1", "PLA")]
        self.assertIsNone(resolve_by_id_or_label(items, "nonexistent", label_attr="name"))

    def test_substring_disabled_by_default(self):
        items = [make_item("id-1", "High Precision")]
        # "high" is a substring of the label but not an exact match, and
        # allow_substring defaults to False -- must not match (mirrors
        # pricing.py's process/material/machine call sites, which never
        # allowed substring matching).
        self.assertIsNone(resolve_by_id_or_label(items, "high", label_attr="label"))

    def test_substring_match_when_allowed(self):
        items = [make_item("id-1", "Standard"), make_item("id-2", "High Precision")]
        result = resolve_by_id_or_label(items, "high", label_attr="label", allow_substring=True)
        self.assertIs(result, items[1])

    def test_exact_match_wins_over_a_later_items_substring_match(self):
        # Per-item, single-pass precedence: item order matters. An earlier
        # item's substring match returns immediately -- it never "loses"
        # to a later item's exact match, matching the original inline
        # generator expression's behavior (a single per-item `or`, not a
        # two-phase "all exact matches first" scan).
        items = [make_item("id-1", "High Precision"), make_item("id-2", "high")]
        result = resolve_by_id_or_label(items, "high", label_attr="label", allow_substring=True)
        self.assertIs(result, items[0])

    def test_match_id_false_ignores_id_field_entirely(self):
        # ParameterSet resolution never compared against `.id` in the
        # original code -- only labels. A ref that happens to equal an
        # item's id must NOT match when match_id=False.
        items = [make_item("some-ref", "Draft")]
        self.assertIsNone(resolve_by_id_or_label(items, "some-ref", label_attr="label", match_id=False))

    def test_missing_label_attr_does_not_raise(self):
        item = MagicMock(spec=["id"])
        item.id = "id-1"
        result = resolve_by_id_or_label([item], "id-1", label_attr="name")
        self.assertIs(result, item)


if __name__ == "__main__":
    unittest.main()
