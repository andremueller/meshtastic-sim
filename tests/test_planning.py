"""Tests for corridor-based relay planning."""

import unittest

from meshtastic_sim.models import Node
from meshtastic_sim.planning import plan_relays
from meshtastic_sim.terrain import CallableElevationProvider

FREQUENCY_MHZ = 868.0


def node(lat: float, node_id: str, **overrides) -> Node:
    values = {
        "lat": lat,
        "lon": 9.0,
        "tx_power_dbm": 20.0,
        "antenna_gain_dbi": 2.15,
        "rx_sensitivity_dbm": -137.0,
        "elevation_m": 0.0,
        "antenna_height_m": 10.0,
    }
    values.update(overrides)
    return Node(id=node_id, **values)


FLAT = CallableElevationProvider(lambda lat, lon: 0.0)


class RelayPlanningTests(unittest.TestCase):
    def test_direct_link_needs_no_relay(self):
        plan = plan_relays(node(47.0, "a"), node(47.9, "b"), FREQUENCY_MHZ, FLAT)

        self.assertTrue(plan.reachable)
        self.assertEqual(plan.relay_count, 0)
        self.assertEqual(len(plan.hops), 1)
        self.assertTrue(plan.within_hop_limit)
        self.assertEqual(plan.reason, "ok")

    def test_low_power_needs_relays(self):
        plan = plan_relays(
            node(47.0, "a", tx_power_dbm=0.0, antenna_gain_dbi=0.0, rx_sensitivity_dbm=-120.0),
            node(47.9, "b", tx_power_dbm=0.0, antenna_gain_dbi=0.0, rx_sensitivity_dbm=-120.0),
            FREQUENCY_MHZ,
            FLAT,
            relay_tx_power_dbm=0.0,
            relay_gain_dbi=0.0,
            relay_rx_sensitivity_dbm=-120.0,
        )

        self.assertTrue(plan.reachable)
        self.assertGreaterEqual(plan.relay_count, 5)
        self.assertLessEqual(plan.relay_count, 8)
        self.assertEqual(len(plan.hops), plan.relay_count + 1)
        self.assertTrue(all(hop.connected for hop in plan.hops))
        self.assertTrue(
            all(hop.distance_m <= 18_000 for hop in plan.hops),
            [hop.distance_m for hop in plan.hops],
        )
        self.assertAlmostEqual(
            sum(hop.distance_m for hop in plan.hops), plan.distance_m, delta=10.0
        )

    def test_hop_limit_is_reported(self):
        plan = plan_relays(
            node(47.0, "a", tx_power_dbm=0.0, antenna_gain_dbi=0.0, rx_sensitivity_dbm=-120.0),
            node(47.9, "b", tx_power_dbm=0.0, antenna_gain_dbi=0.0, rx_sensitivity_dbm=-120.0),
            FREQUENCY_MHZ,
            FLAT,
            hop_limit=1,
            relay_tx_power_dbm=0.0,
            relay_gain_dbi=0.0,
            relay_rx_sensitivity_dbm=-120.0,
        )

        self.assertTrue(plan.reachable)
        self.assertFalse(plan.within_hop_limit)
        self.assertIn("hop limit 1", plan.reason)

    def test_single_relay_is_balanced(self):
        plan = plan_relays(
            node(47.0, "a", rx_sensitivity_dbm=-100.0),
            node(47.36, "b", rx_sensitivity_dbm=-100.0),
            FREQUENCY_MHZ,
            FLAT,
            relay_rx_sensitivity_dbm=-100.0,
        )

        self.assertEqual(plan.relay_count, 1)
        self.assertGreater(min(hop.distance_m for hop in plan.hops), 15_000)

    def test_corridor_keeps_endpoint_elevations(self):
        plan = plan_relays(
            node(47.0, "a", elevation_m=1200.0),
            node(47.1, "b", elevation_m=800.0),
            FREQUENCY_MHZ,
            FLAT,
        )

        self.assertEqual(plan.corridor[0].elevation_m, 1200.0)
        self.assertEqual(plan.corridor[-1].elevation_m, 800.0)


if __name__ == "__main__":
    unittest.main()
