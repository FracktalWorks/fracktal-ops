"""
Invoice PDF generation — unit tests
=====================================
Tests app/services/invoice.py::generate_invoice_pdf against a realistic
mocked Order (with items), matching this repo's established mock-object
test pattern (see test_machine_selection.py's make_machine helper). Only
checks that a real, non-empty, valid PDF comes out (the "%PDF" magic
bytes header) -- not pixel-perfect content, per the task's own scope.
"""

import unittest
from datetime import datetime
from unittest.mock import MagicMock

from app.services.invoice import generate_invoice_pdf


def make_order_item(file_name, material, process, qty, unit_price, total_price):
    item = MagicMock()
    item.fileName = file_name
    item.materialName = material
    item.processName = process
    item.quantity = qty
    item.unitPrice = unit_price
    item.totalPrice = total_price
    return item


def make_order(order_number="FQ-0001", items=None, subtotal=1000.0, tax=180.0, delivery=50.0, total=1230.0):
    order = MagicMock()
    order.orderNumber = order_number
    order.createdAt = datetime(2026, 8, 20, 10, 30)
    order.subtotal = subtotal
    order.taxAmount = tax
    order.deliveryCost = delivery
    order.totalAmount = total
    order.items = items if items is not None else []
    return order


class TestGenerateInvoicePdf(unittest.TestCase):
    def test_produces_real_valid_pdf_bytes(self):
        order = make_order(
            items=[
                make_order_item("bracket.stl", "PLA", "FDM", 2, 150.0, 300.0),
                make_order_item("housing.stl", "PETG", "FDM", 1, 700.0, 700.0),
            ]
        )
        pdf_bytes = generate_invoice_pdf(order, customer_name="Jane Doe", customer_email="jane@example.com")
        self.assertIsInstance(pdf_bytes, bytes)
        self.assertGreater(len(pdf_bytes), 0)
        # The PDF magic bytes header -- proof this is a real, parseable
        # PDF document, not just arbitrary bytes.
        self.assertTrue(pdf_bytes.startswith(b"%PDF"))
        self.assertIn(b"%%EOF", pdf_bytes[-64:] + pdf_bytes[-2048:])

    def test_handles_an_order_with_no_items(self):
        order = make_order(items=[])
        pdf_bytes = generate_invoice_pdf(order)
        self.assertTrue(pdf_bytes.startswith(b"%PDF"))
        self.assertGreater(len(pdf_bytes), 0)

    def test_handles_missing_customer_info(self):
        order = make_order(items=[make_order_item("part.stl", "ABS", "FDM", 1, 100.0, 100.0)])
        pdf_bytes = generate_invoice_pdf(order, customer_name=None, customer_email=None)
        self.assertTrue(pdf_bytes.startswith(b"%PDF"))

    def test_tolerant_of_missing_optional_order_fields(self):
        # A minimal order-shaped object missing several attrs entirely --
        # getattr(..., default) fallbacks in generate_invoice_pdf must
        # keep this from raising, since this runs from a best-effort
        # try/except in customer.py's order-confirmation email path and
        # must never block a real order/email over a PDF-only failure.
        order = MagicMock(spec=["orderNumber", "items"])
        order.orderNumber = "FQ-0002"
        order.items = []
        pdf_bytes = generate_invoice_pdf(order)
        self.assertTrue(pdf_bytes.startswith(b"%PDF"))


if __name__ == "__main__":
    unittest.main()
