"""Unit tests for customer-address Google Maps navigation helpers."""

import sys
from pathlib import Path
from urllib.parse import parse_qs, urlparse
import unittest

_ROOT_DIR = Path(__file__).resolve().parent.parent
for _p in (str(_ROOT_DIR), str(_ROOT_DIR / "backend"), str(_ROOT_DIR / "frontend")):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from frontend import navigation_utils


class TestGoogleMapsNavigation(unittest.TestCase):
    def test_standard_address_builds_driving_directions_url(self):
        addr = "42 MG Road, Indiranagar, Bengaluru 560038"
        url = navigation_utils.build_google_maps_directions_url(addr)
        self.assertIsNotNone(url)
        self.assertTrue(url.startswith("https://www.google.com/maps/dir/?"))

        parsed = urlparse(url)
        self.assertEqual(parsed.scheme, "https")
        self.assertEqual(parsed.netloc, "www.google.com")
        self.assertEqual(parsed.path, "/maps/dir/")

        qs = parse_qs(parsed.query)
        self.assertEqual(qs.get("api"), ["1"])
        self.assertEqual(qs.get("travelmode"), ["driving"])
        self.assertEqual(qs.get("destination"), [addr])

    def test_special_characters_apartment_numbers_and_symbols_are_properly_encoded(self):
        addr = "Apt #4B, Tower A/2, 12th Cross & 5th Main (Near Park + Metro), Bengaluru, KA 560001"
        url = navigation_utils.build_google_maps_directions_url(addr)
        self.assertIsNotNone(url)

        # Raw #, &, and spaces must not appear unencoded inside the query value
        query_part = url.split("?", 1)[1]
        self.assertNotIn(" ", query_part)
        self.assertNotIn("#", query_part)
        self.assertIn("%23", query_part)
        self.assertIn("%26", query_part)
        self.assertIn("%2C", query_part)
        self.assertIn("%2F", query_part)
        self.assertIn("%2B", query_part)

        # Round-trip decode must reproduce the exact original address
        qs = parse_qs(urlparse(url).query)
        self.assertEqual(qs.get("destination"), [addr])
        self.assertEqual(qs.get("travelmode"), ["driving"])

    def test_missing_or_blank_addresses_return_none(self):
        for bad in (None, "", "   ", "\t\n  ", 12345):
            self.assertIsNone(navigation_utils.build_google_maps_directions_url(bad))

    def test_assigned_collector_on_active_booking_is_authorized(self):
        booking = {
            "id": 10,
            "customer_id": 9,
            "collector_id": 11,
            "status": "in_progress",
            "address": "Flat 302, Greenview Residency, Koramangala",
        }
        collector = {"id": 11, "role": "collector", "name": "testc"}

        self.assertTrue(navigation_utils.can_collector_navigate_to_booking(booking, collector))
        details = navigation_utils.get_authorized_navigation_details(booking, collector)
        self.assertTrue(details["allowed"])
        self.assertEqual(details["address"], booking["address"])
        self.assertIsNotNone(details["url"])
        self.assertEqual(parse_qs(urlparse(details["url"]).query)["destination"], [booking["address"]])

    def test_unassigned_collector_and_customer_are_blocked(self):
        booking = {
            "id": 10,
            "customer_id": 9,
            "collector_id": 11,
            "status": "in_progress",
            "address": "Flat 302, Greenview Residency, Koramangala",
        }
        other_collector = {"id": 99, "role": "collector"}
        customer = {"id": 9, "role": "customer"}

        for unauthorized_user in (other_collector, customer, None, {}):
            self.assertFalse(navigation_utils.can_collector_navigate_to_booking(booking, unauthorized_user))
            details = navigation_utils.get_authorized_navigation_details(booking, unauthorized_user)
            self.assertFalse(details["allowed"])
            self.assertIsNone(details["address"])
            self.assertIsNone(details["url"])

    def test_inactive_booking_statuses_are_blocked(self):
        collector = {"id": 11, "role": "collector"}
        for status in ("Open", "completed", "Completed", "Cancelled", "cancelled"):
            booking = {
                "id": 10,
                "customer_id": 9,
                "collector_id": 11,
                "status": status,
                "address": "123 Park Street",
            }
            self.assertFalse(navigation_utils.can_collector_navigate_to_booking(booking, collector))
            details = navigation_utils.get_authorized_navigation_details(booking, collector)
            self.assertFalse(details["allowed"])
            self.assertIsNone(details["url"])

    def test_authorized_collector_with_missing_address_handled_gracefully(self):
        booking = {
            "id": 10,
            "customer_id": 9,
            "collector_id": 11,
            "status": "in_progress",
            "address": "   ",
        }
        collector = {"id": 11, "role": "collector"}

        details = navigation_utils.get_authorized_navigation_details(booking, collector)
        self.assertTrue(details["allowed"])
        self.assertIsNone(details["address"])
        self.assertIsNone(details["url"])
        self.assertTrue(details["reason"])


if __name__ == "__main__":
    unittest.main()
