"""
Unit tests for customer email normalization and order snapshot resolution (Issue #448).
"""

import unittest
from types import SimpleNamespace
from unittest.mock import MagicMock

from app.services.customer_snapshot import (
    normalize_customer_email,
    build_order_customer_snapshot,
    resolve_order_customer_identity,
)


class TestNormalizeCustomerEmail(unittest.TestCase):
    def test_strip_and_lowercase(self):
        self.assertEqual(normalize_customer_email("  Test.User@Example.COM  "), "test.user@example.com")
        self.assertEqual(normalize_customer_email("ALICE@FRACKTAL.IN"), "alice@fracktal.in")
        self.assertEqual(normalize_customer_email("bob@example.com"), "bob@example.com")

    def test_empty_or_none(self):
        self.assertEqual(normalize_customer_email(""), "")
        self.assertEqual(normalize_customer_email("   "), "")
        self.assertEqual(normalize_customer_email(None), "")
        self.assertEqual(normalize_customer_email(123), "")


class TestBuildOrderCustomerSnapshot(unittest.TestCase):
    def test_build_snapshot_with_nested_address(self):
        customer_input = SimpleNamespace(
            fullName="  Alice Smith  ",
            email="Alice@Corp.com",
            phone=" +91 9876543210 ",
            company=" Acme Corp ",
        )
        delivery_input = SimpleNamespace(
            address=SimpleNamespace(
                line1=" 123 Industrial Area ",
                line2=" Phase 2 ",
                city=" Bangalore ",
                state=" Karnataka ",
                postalCode=" 560001 ",
                country=" India ",
            )
        )

        snapshot = build_order_customer_snapshot(
            customer_input=customer_input,
            delivery_input=delivery_input,
            normalized_email="alice@corp.com",
        )

        self.assertEqual(snapshot["billingName"], "Alice Smith")
        self.assertEqual(snapshot["billingCompany"], "Acme Corp")
        self.assertEqual(snapshot["contactEmail"], "alice@corp.com")
        self.assertEqual(snapshot["contactPhone"], "+91 9876543210")
        self.assertEqual(snapshot["deliveryLine1"], "123 Industrial Area")
        self.assertEqual(snapshot["deliveryLine2"], "Phase 2")
        self.assertEqual(snapshot["deliveryCity"], "Bangalore")
        self.assertEqual(snapshot["deliveryState"], "Karnataka")
        self.assertEqual(snapshot["deliveryPincode"], "560001")
        self.assertEqual(snapshot["deliveryCountry"], "India")

    def test_build_snapshot_with_empty_strings_sets_none(self):
        customer_input = {
            "fullName": "   ",
            "email": " bob@example.com ",
            "phone": "",
            "company": None,
        }
        delivery_input = {
            "address": {
                "line1": "",
                "line2": None,
                "city": " ",
                "state": "",
                "postalCode": " ",
            }
        }

        snapshot = build_order_customer_snapshot(
            customer_input=customer_input,
            delivery_input=delivery_input,
        )

        self.assertIsNone(snapshot["billingName"])
        self.assertIsNone(snapshot["billingCompany"])
        self.assertEqual(snapshot["contactEmail"], "bob@example.com")
        self.assertIsNone(snapshot["contactPhone"])
        self.assertIsNone(snapshot["deliveryLine1"])
        self.assertIsNone(snapshot["deliveryLine2"])
        self.assertIsNone(snapshot["deliveryCity"])
        self.assertIsNone(snapshot["deliveryState"])
        self.assertIsNone(snapshot["deliveryPincode"])


class TestResolveOrderCustomerIdentity(unittest.TestCase):
    def test_prefers_order_snapshot_over_customer_row(self):
        mock_customer = SimpleNamespace(
            name="Old Mutated Name",
            company="Old Company",
            email="old_email@example.com",
            phone="1111111111",
            address="Old Address",
            city="Old City",
            state="Old State",
            pincode="000000",
        )
        mock_order = MagicMock(
            customer=mock_customer,
            billingName="Order Snapshot Name",
            billingCompany="Order Snapshot Company",
            contactEmail="snapshot@example.com",
            contactPhone="9999999999",
            deliveryLine1="Snapshot Line 1",
            deliveryLine2="Suite 4",
            deliveryCity="Snapshot City",
            deliveryState="Snapshot State",
            deliveryPincode="123456",
            deliveryCountry="India",
        )

        identity = resolve_order_customer_identity(mock_order)

        self.assertEqual(identity["name"], "Order Snapshot Name")
        self.assertEqual(identity["company"], "Order Snapshot Company")
        self.assertEqual(identity["email"], "snapshot@example.com")
        self.assertEqual(identity["phone"], "9999999999")
        self.assertEqual(identity["line1"], "Snapshot Line 1")
        self.assertEqual(identity["line2"], "Suite 4")
        self.assertEqual(identity["city"], "Snapshot City")
        self.assertEqual(identity["state"], "Snapshot State")
        self.assertEqual(identity["pincode"], "123456")
        self.assertEqual(identity["country"], "India")
        self.assertIn("Snapshot Line 1, Suite 4, Snapshot City, Snapshot State 123456, India", identity["formatted_address"])

    def test_legacy_order_falls_back_to_customer_row(self):
        mock_customer = SimpleNamespace(
            name="Legacy Customer",
            company="Legacy Co",
            email="Legacy@Company.com",
            phone="5551234567",
            address="Legacy St",
            city="Legacy City",
            state="Legacy State",
            pincode="999999",
        )
        mock_order = MagicMock(
            customer=mock_customer,
            billingName=None,
            billingCompany=None,
            contactEmail=None,
            contactPhone=None,
            deliveryLine1=None,
            deliveryLine2=None,
            deliveryCity=None,
            deliveryState=None,
            deliveryPincode=None,
            deliveryCountry=None,
        )

        identity = resolve_order_customer_identity(mock_order)

        self.assertEqual(identity["name"], "Legacy Customer")
        self.assertEqual(identity["company"], "Legacy Co")
        self.assertEqual(identity["email"], "legacy@company.com")
        self.assertEqual(identity["phone"], "5551234567")
        self.assertEqual(identity["line1"], "Legacy St")
        self.assertEqual(identity["city"], "Legacy City")
        self.assertEqual(identity["state"], "Legacy State")
        self.assertEqual(identity["pincode"], "999999")
        self.assertIn("Legacy St, Legacy City, Legacy State 999999", identity["formatted_address"])


if __name__ == "__main__":
    unittest.main()
