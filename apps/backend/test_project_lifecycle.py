"""Ordered parts leave the project; the project is 'ordered' only when empty.

Checkout used to set the WHOLE project to 'ordered'. In a mixed project
(#343: ready parts checked out, flagged parts sent to engineers together)
that overwrote 'needs_help', and the flagged parts vanished from the
engineers' queue and the customer's Projects page. Mocked DB.
"""
import os
import unittest
from datetime import datetime, timezone
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

os.environ.setdefault("JWT_SECRET_KEY", "ci-test-secret-not-for-production-use")

from app.services import project_lifecycle as pl  # noqa: E402


def item(id, quote_line=None, help=False):
    return SimpleNamespace(id=id, quoteLineId=quote_line, helpRequested=help)


def mock_db(project):
    db = MagicMock()
    db.project.find_unique = AsyncMock(return_value=project)
    db.project.update = AsyncMock()
    db.projectitem.delete_many = AsyncMock()
    db.quotelineitem.find_many = AsyncMock(return_value=[])
    return db


ORDER = SimpleNamespace(id="o1", items=[SimpleNamespace(quoteLineId="ql-ready-1"), SimpleNamespace(quoteLineId="ql-ready-2")])


class SettleProjectAfterOrder(unittest.IsolatedAsyncioTestCase):
    async def test_mixed_project_keeps_the_flagged_parts_with_the_engineers(self):
        project = SimpleNamespace(id="p1", status="needs_help", items=[
            item("a", "ql-ready-1"), item("b", "ql-ready-2"), item("c", "ql-flagged", help=True),
        ])
        db = mock_db(project)
        with patch.object(pl, "db", db):
            status = await pl.settle_project_after_order("p1", ORDER)
        self.assertEqual(status, "needs_help")
        db.projectitem.delete_many.assert_awaited_once_with(where={"id": {"in": ["a", "b"]}})
        db.project.update.assert_not_awaited()

    async def test_a_fully_ordered_project_is_ordered_and_empty(self):
        project = SimpleNamespace(id="p1", status="configuring", items=[item("a", "ql-ready-1"), item("b", "ql-ready-2")])
        db = mock_db(project)
        with patch.object(pl, "db", db):
            status = await pl.settle_project_after_order("p1", ORDER)
        self.assertEqual(status, "ordered")
        db.projectitem.delete_many.assert_awaited_once()
        db.project.update.assert_awaited_once_with(where={"id": "p1"}, data={"status": "ordered"})

    async def test_unticked_parts_stay_in_the_project(self):
        project = SimpleNamespace(id="p1", status="configuring", items=[item("a", "ql-ready-1"), item("x", "ql-later")])
        db = mock_db(project)
        with patch.object(pl, "db", db):
            status = await pl.settle_project_after_order("p1", ORDER)
        self.assertEqual(status, "configuring")
        db.project.update.assert_not_awaited()

    async def test_a_legacy_project_without_quote_lines_is_ordered_unless_with_engineers(self):
        legacy = SimpleNamespace(id="p1", status="configuring", items=[item("a"), item("b")])
        db = mock_db(legacy)
        with patch.object(pl, "db", db):
            self.assertEqual(await pl.settle_project_after_order("p1", ORDER), "ordered")
        flagged = SimpleNamespace(id="p2", status="needs_help", items=[item("a"), item("c", help=True)])
        db = mock_db(flagged)
        with patch.object(pl, "db", db):
            self.assertEqual(await pl.settle_project_after_order("p2", ORDER), "needs_help")
        db.project.update.assert_not_awaited()


class ReviewSubmission(unittest.IsolatedAsyncioTestCase):
    async def test_an_unpriced_part_submitted_for_review_leaves_the_project_too(self):
        croc = SimpleNamespace(id="c", quoteLineId=None, helpRequested=False, fileUrl="https://h/api/files/quote/croc.stl")
        project = SimpleNamespace(id="p1", status="configuring", items=[item("a", "ql-ready-1"), croc])
        db = mock_db(project)
        order = SimpleNamespace(id="o3", items=[
            SimpleNamespace(quoteLineId="ql-ready-1", folderPath="https://h/api/files/quote/a.stl"),
            SimpleNamespace(quoteLineId=None, folderPath="https://h/api/files/quote/croc.stl?exp=1&sig=2"),
        ])
        with patch.object(pl, "db", db):
            status = await pl.settle_project_after_order("p1", order)
        self.assertEqual(status, "ordered")
        db.projectitem.delete_many.assert_awaited_once_with(where={"id": {"in": ["a", "c"]}})


class StaffQuotedParts(unittest.IsolatedAsyncioTestCase):
    async def test_paying_the_staff_quote_orders_the_parts_sent_to_engineers(self):
        project = SimpleNamespace(id="p1", status="quote_accepted", items=[item("c", "ql-calc", help=True)])
        db = mock_db(project)
        db.quotelineitem.find_many = AsyncMock(return_value=[
            SimpleNamespace(id="ql-staff", projectId="p1", sentById="staff-1", statusActorId=None),
        ])
        order = SimpleNamespace(id="o2", items=[SimpleNamespace(quoteLineId="ql-staff")])
        with patch.object(pl, "db", db):
            status = await pl.settle_project_after_order("p1", order)
        self.assertEqual(status, "ordered")
        db.projectitem.delete_many.assert_awaited_once_with(where={"id": {"in": ["c"]}})


class PlacedQuoteLines(unittest.IsolatedAsyncioTestCase):
    async def test_only_placed_orders_count(self):
        rows = [
            SimpleNamespace(quoteLineId="q-paid", order=SimpleNamespace(status="paid")),
            SimpleNamespace(quoteLineId="q-precheckout", order=SimpleNamespace(status="model_confirmed")),
            SimpleNamespace(quoteLineId="q-cancelled", order=SimpleNamespace(status="cancelled")),
        ]
        db = MagicMock()
        db.orderitem.find_many = AsyncMock(return_value=rows)
        with patch.object(pl, "db", db):
            got = await pl.placed_quote_line_ids(["q-paid", "q-precheckout", "q-cancelled", None])
        self.assertEqual(got, {"q-paid"})


class OrderDisplayName(unittest.TestCase):
    def test_an_order_never_shows_an_empty_or_numbered_project_name(self):
        from app.api.routes.customer import order_display_name
        created = datetime(2026, 10, 13, 6, 0, tzinfo=timezone.utc)
        parts = [SimpleNamespace(fileName="gear.stl"), SimpleNamespace(fileName="Bracket.stl")]
        self.assertEqual(order_display_name(SimpleNamespace(projectName="Project 7", items=parts, createdAt=created)),
                         "Bracket + 1 part · 13 Oct")
        self.assertEqual(order_display_name(SimpleNamespace(projectName=None, items=parts[:1], createdAt=created)),
                         "gear · 13 Oct")
        self.assertEqual(order_display_name(SimpleNamespace(projectName="Drone frame", items=parts, createdAt=created)),
                         "Drone frame")


if __name__ == "__main__":
    unittest.main()
