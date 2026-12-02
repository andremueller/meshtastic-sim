"""Tests for Nominatim result parsing (no network access)."""

import unittest

from meshtastic_sim.geocode import NominatimGeocoder


class ParseTests(unittest.TestCase):
    def test_parses_coordinates_and_bounding_box(self):
        place = NominatimGeocoder._parse(
            {
                "display_name": "Ulm, Baden-Württemberg, Deutschland",
                "lat": "48.4011",
                "lon": "9.9876",
                "boundingbox": ["48.30", "48.50", "9.90", "10.10"],
            }
        )

        self.assertIsNotNone(place)
        self.assertEqual(place.name, "Ulm, Baden-Württemberg, Deutschland")
        self.assertAlmostEqual(place.lat, 48.4011)
        self.assertEqual(place.bounding_box, (48.30, 48.50, 9.90, 10.10))

    def test_missing_coordinates_rejected(self):
        self.assertIsNone(
            NominatimGeocoder._parse({"display_name": "Nowhere", "lat": "x", "lon": "1"})
        )

    def test_invalid_bounding_box_is_ignored(self):
        place = NominatimGeocoder._parse(
            {
                "display_name": "Ulm",
                "lat": "48.4",
                "lon": "9.98",
                "boundingbox": ["bad", "values", "here", "x"],
            }
        )

        self.assertIsNotNone(place)
        self.assertIsNone(place.bounding_box)

    def test_non_dict_entry_rejected(self):
        self.assertIsNone(NominatimGeocoder._parse("Ulm"))


if __name__ == "__main__":
    unittest.main()
