"""Project names come from their content and never renumber.

"Project <n>" names were shown by position, so ordering one renamed the
others, and staff saw many customers' projects all called "Project 1".
Mirrors apps/frontend/src/lib/__tests__/projectName.test.ts. No DB.
"""
import unittest
from datetime import datetime, timezone
from types import SimpleNamespace

from app.services.project_names import display_name_of, is_auto_name, project_display_name, with_display_name

CREATED = datetime(2026, 10, 13, 6, 0, tzinfo=timezone.utc)  # 13 Oct in India


class ProjectDisplayNameTests(unittest.TestCase):
    def test_auto_names_are_built_from_the_parts_and_the_day(self):
        self.assertEqual(project_display_name("Project 7", ["gear.stl", "Bracket.STL", "clip.stl", "arm.3mf"], CREATED),
                         "arm + 3 parts · 13 Oct")
        self.assertEqual(project_display_name("Project 1", ["Bracket.stl", "clip.stl"], CREATED), "Bracket + 1 part · 13 Oct")
        self.assertEqual(project_display_name("", ["Bracket.stl"], CREATED), "Bracket · 13 Oct")
        self.assertEqual(project_display_name("Project", [], CREATED), "Untitled project · 13 Oct")

    def test_a_name_the_customer_typed_is_kept(self):
        self.assertEqual(project_display_name("  Drone frame v2 ", ["a.stl"], CREATED), "Drone frame v2")
        self.assertFalse(is_auto_name("Project Alpha"))
        self.assertTrue(is_auto_name("project 12"))

    def test_it_does_not_renumber_when_other_projects_change(self):
        # The name depends only on this project's own content and day.
        a = project_display_name("Project 2", ["clip.stl"], CREATED)
        self.assertEqual(a, project_display_name("Project 1", ["clip.stl"], CREATED))

    def test_old_hash_file_names_read_as_part(self):
        self.assertEqual(project_display_name("Project 1", ["06c56dc2" + "0" * 56 + ".stl"], CREATED), "Part · 13 Oct")

    def test_day_is_india_time(self):
        late_utc = datetime(2026, 10, 12, 20, 0, tzinfo=timezone.utc)  # 01:30 on 13 Oct IST
        self.assertEqual(project_display_name("Project 1", ["a.stl"], late_utc), "a · 13 Oct")
        self.assertEqual(project_display_name("Project 1", ["a.stl"], "2026-10-12T20:00:00Z"), "a · 13 Oct")

    def test_rows_get_display_name_without_changing_the_stored_name(self):
        row = SimpleNamespace(name="Project 3", createdAt=CREATED, items=[SimpleNamespace(fileName="hinge.stl")])
        self.assertEqual(display_name_of(row), "hinge · 13 Oct")
        d = with_display_name({"name": "Project 3", "createdAt": CREATED, "items": []})
        self.assertEqual(d["name"], "Project 3")
        self.assertIn("displayName", d)


if __name__ == "__main__":
    unittest.main()
