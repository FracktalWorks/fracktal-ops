import unittest
from datetime import datetime, timezone
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

from app.api.routes.quotes import (
    _normalize_email,
    _resolve_group_recipient,
    _resolve_quote_recipient,
    _serialize_line_item,
    send_quote_line_item,
)


class _AttrDict(dict):
    def __getattr__(self, key):
        try:
            return self[key]
        except KeyError as exc:
            raise AttributeError(key) from exc


class TestQuoteRecipientResolution(unittest.IsolatedAsyncioTestCase):
    def test_normalize_and_resolve_recipient_fallback_order(self):
        self.assertIsNone(_normalize_email(None))
        self.assertIsNone(_normalize_email("   "))
        self.assertEqual(_normalize_email("  a@b.in  "), "a@b.in")

        customer = SimpleNamespace(email="  cust@example.com ", name="Asha", company="Fracktal")
        order = SimpleNamespace(contactEmail="order@example.com", billingName="Order Name", billingCompany="Order Co", customer=None)
        project = SimpleNamespace(customerEmail="proj@example.com", customerName="Proj Name")

        self.assertEqual(
            _resolve_quote_recipient(customer, order, project),
            ("cust@example.com", "Asha", "Fracktal"),
        )

        blank_customer = SimpleNamespace(email="   ", name="Asha", company="Fracktal")
        self.assertEqual(
            _resolve_quote_recipient(blank_customer, order, project),
            ("order@example.com", "Order Name", "Order Co"),
        )

        blank_order = SimpleNamespace(contactEmail=" ", billingName=None, billingCompany=None, customer=None)
        self.assertEqual(
            _resolve_quote_recipient(blank_customer, blank_order, project),
            ("proj@example.com", "Proj Name", None),
        )

        blank_project = SimpleNamespace(customerEmail="   ", customerName="Proj Name")
        self.assertEqual(
            _resolve_quote_recipient(blank_customer, blank_order, blank_project),
            (None, "there", None),
        )

    def test_resolve_group_recipient_skips_whitespace_items(self):
        line_blank = SimpleNamespace(
            customer=SimpleNamespace(email="   ", name="Blank", company=None),
            order=None,
            project=SimpleNamespace(customerEmail=" ", customerName=None),
        )
        line_with_email = SimpleNamespace(
            customer=SimpleNamespace(email="  sibling@example.com ", name="Sibling", company="Fracktal"),
            order=None,
            project=None,
        )
        self.assertEqual(
            _resolve_group_recipient([line_blank, line_with_email]),
            ("sibling@example.com", "Sibling", "Fracktal"),
        )

    def test_serialize_line_item_exposes_normalized_fallback_emails(self):
        item = _AttrDict(
            id="q-1",
            createdAt=datetime(2026, 12, 1, tzinfo=timezone.utc),
            statusUpdatedAt=None,
            sentAt=None,
            customer=SimpleNamespace(id="c-1", name="Asha", email="   "),
            order=SimpleNamespace(
                id="o-1",
                orderNumber="ORD-1",
                status="placed",
                contactEmail=" order@example.com ",
                customer=None,
                subtotal=100.0,
                taxAmount=18.0,
                deliveryCost=0.0,
                totalAmount=118.0,
            ),
            project=SimpleNamespace(
                id="p-1",
                name="Proj 1",
                status="draft",
                customerEmail=" proj@example.com ",
            ),
            material=None,
            process=None,
            machine=None,
        )
        serialized = _serialize_line_item(item)
        self.assertIsNone(serialized["customer"]["email"])
        self.assertEqual(serialized["order"]["contactEmail"], "order@example.com")
        self.assertEqual(serialized["project"]["customerEmail"], "proj@example.com")

    async def test_send_quote_line_item_with_whitespace_emails_returns_email_sent_false(self):
        existing = _AttrDict(
            id="q-1",
            status="draft",
            orderId=None,
            quoteGroupId=None,
            calculatedPrice=100.0,
            quantity=1,
            model_dump=lambda: {
                "id": "q-1",
                "status": "draft",
                "calculatedPrice": 100.0,
                "quantity": 1,
            },
        )
        updated = _AttrDict(
            id="q-1",
            status="sent",
            orderId=None,
            quoteGroupId=None,
            createdAt=datetime(2026, 12, 1, tzinfo=timezone.utc),
            statusUpdatedAt=datetime(2026, 12, 1, tzinfo=timezone.utc),
            sentAt=datetime(2026, 12, 1, tzinfo=timezone.utc),
            customer=SimpleNamespace(id="c-1", name="Asha", email="   "),
            order=None,
            project=SimpleNamespace(id="p-1", name="Proj", status="draft", customerEmail="  ", customerName="Asha"),
            material=None,
            process=None,
            machine=None,
        )

        db_mock = MagicMock()
        db_mock.quotelineitem.find_unique = AsyncMock(return_value=existing)
        db_mock.quotelineitem.update = AsyncMock(return_value=updated)

        with patch("app.api.routes.quotes.db", db_mock), \
             patch("app.services.email.send_email_async", AsyncMock()) as send_mail_mock:
            result = await send_quote_line_item("q-1", current_user={"id": "staff-1", "role": "internal"})

        self.assertFalse(result["emailSent"])
        self.assertIsNone(result["recipientEmail"])
        send_mail_mock.assert_not_awaited()


if __name__ == "__main__":
    unittest.main()
