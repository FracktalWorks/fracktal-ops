"""Dates shown to people are in Indian time (app/services/local_time.py).

The database stores UTC, so anything stamped between 00:00 and 05:30 IST is
still the previous day in UTC: an order placed at 00:30 IST on 24 Dec used to
print as 23 Dec on its order summary PDF.
"""

import os
import unittest
from datetime import datetime, timezone
from unittest.mock import MagicMock, patch

os.environ.setdefault("JWT_SECRET_KEY", "ci-test-secret-not-for-production-use")

from app.services import invoice  # noqa: E402
from app.services.local_time import IST, as_ist, format_ist_date  # noqa: E402


class FormatIstDate(unittest.TestCase):
    def test_just_after_midnight_in_india_is_the_next_day(self):
        # 19:00 UTC on the 23rd is 00:30 IST on the 24th.
        self.assertEqual(format_ist_date(datetime(2026, 12, 23, 19, 0, tzinfo=timezone.utc)), "24 Dec 2026")

    def test_just_before_midnight_in_india_is_the_same_day(self):
        # 18:29 UTC on the 23rd is 23:59 IST on the 23rd.
        self.assertEqual(format_ist_date(datetime(2026, 12, 23, 18, 29, tzinfo=timezone.utc)), "23 Dec 2026")

    def test_a_naive_datetime_is_taken_as_utc(self):
        self.assertEqual(format_ist_date(datetime(2026, 12, 23, 19, 0)), "24 Dec 2026")
        self.assertEqual(format_ist_date(datetime(2026, 12, 23, 18, 29)), "23 Dec 2026")

    def test_an_ist_datetime_keeps_its_day(self):
        self.assertEqual(format_ist_date(datetime(2026, 12, 24, 0, 30, tzinfo=IST)), "24 Dec 2026")

    def test_same_format_as_before(self):
        # Day with a leading zero, short month, full year: the old %d %b %Y.
        self.assertEqual(format_ist_date(datetime(2026, 1, 5, 6, 0, tzinfo=timezone.utc)), "05 Jan 2026")

    def test_as_ist_converts_and_keeps_the_instant(self):
        utc = datetime(2026, 12, 23, 19, 0, tzinfo=timezone.utc)
        ist = as_ist(utc)
        self.assertEqual((ist.day, ist.hour, ist.minute), (24, 0, 30))
        self.assertEqual(ist, utc)
        self.assertEqual(as_ist(datetime(2026, 12, 23, 19, 0)), utc)


class InvoiceDate(unittest.TestCase):
    """The order summary PDF's "Date:" row."""

    def _date_row(self, order):
        tables = []
        real_table = invoice.Table

        def spy(data, *args, **kwargs):
            tables.append(data)
            return real_table(data, *args, **kwargs)

        with patch("app.services.invoice.Table", side_effect=spy):
            pdf = invoice.generate_invoice_pdf(order, customer_name="Jane", customer_email="jane@example.com")
        self.assertTrue(pdf.startswith(b"%PDF"))
        rows = [row for data in tables for row in data if row and row[0] == "Date:"]
        self.assertEqual(len(rows), 1, tables)
        return rows[0][1]

    def _order(self, created_at):
        order = MagicMock()
        order.orderNumber = "FW-1001"
        order.createdAt = created_at
        order.subtotal = 100.0
        order.taxAmount = 18.0
        order.deliveryCost = 0.0
        order.totalAmount = 118.0
        order.items = []
        return order

    def test_an_order_placed_at_0030_ist_is_dated_that_day(self):
        order = self._order(datetime(2026, 12, 23, 19, 0, tzinfo=timezone.utc))
        self.assertEqual(self._date_row(order), "24 Dec 2026")

    def test_no_created_at_uses_today_in_india(self):
        class FixedClock(datetime):
            """It is 00:30 IST on 24 Dec (19:00 UTC on the 23rd)."""
            INSTANT = datetime(2026, 12, 23, 19, 0, tzinfo=timezone.utc)

            @classmethod
            def now(cls, tz=None):
                return cls.INSTANT.astimezone(tz) if tz else cls.INSTANT.replace(tzinfo=None)

            @classmethod
            def utcnow(cls):
                return cls.INSTANT.replace(tzinfo=None)

        with patch("app.services.invoice.datetime", FixedClock):
            self.assertEqual(self._date_row(self._order(None)), "24 Dec 2026")


if __name__ == "__main__":
    unittest.main()
