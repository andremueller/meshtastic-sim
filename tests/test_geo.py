"""Tests for great-circle distance."""

import unittest

from meshtastic_sim.geo import haversine_m


class HaversineTests(unittest.TestCase):
    def test_one_degree_of_latitude(self):
        self.assertAlmostEqual(
            haversine_m(47.0, 9.0, 48.0, 9.0), 111_194.9, delta=1.0
        )

    def test_symmetry(self):
        forward = haversine_m(47.0, 9.0, 48.4011, 9.9876)
        backward = haversine_m(48.4011, 9.9876, 47.0, 9.0)
        self.assertEqual(forward, backward)

    def test_identical_points(self):
        self.assertEqual(haversine_m(47.0, 9.0, 47.0, 9.0), 0.0)


if __name__ == "__main__":
    unittest.main()
