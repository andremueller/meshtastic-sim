"""Tests for free-space path loss."""

import unittest

from meshtastic_sim.propagation import fspl_db


class FsplTests(unittest.TestCase):
    def test_one_kilometer_at_868_mhz(self):
        self.assertAlmostEqual(fspl_db(1000.0, 868.0), 91.218, delta=1e-3)

    def test_one_meter_at_868_mhz(self):
        self.assertAlmostEqual(fspl_db(1.0, 868.0), 31.218, delta=1e-3)

    def test_zero_distance_is_clamped(self):
        self.assertEqual(fspl_db(0.0, 868.0), fspl_db(1.0, 868.0))


if __name__ == "__main__":
    unittest.main()
