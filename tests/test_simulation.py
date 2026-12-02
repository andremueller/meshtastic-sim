"""Tests for link computation, relay semantics, and clustering."""

import unittest

from meshtastic_sim.models import Node, RadioProfile, Scenario
from meshtastic_sim.simulation import (
    compute_links,
    mutual_clusters,
    reachable_within,
    simulate,
)

FREQUENCY_MHZ = 868.0


def node_at(
    offset_km: float,
    node_id: str,
    *,
    tx_power_dbm: float = 10.0,
    antenna_gain_dbi: float = 0.0,
    rx_sensitivity_dbm: float = -120.0,
) -> Node:
    """Place a node along a meridian at the given northward offset."""
    return Node(
        id=node_id,
        lat=47.0 + offset_km / 111.1949,
        lon=9.0,
        tx_power_dbm=tx_power_dbm,
        antenna_gain_dbi=antenna_gain_dbi,
        rx_sensitivity_dbm=rx_sensitivity_dbm,
    )


def link_between(links, tx: str, rx: str):
    for link in links:
        if (link.tx, link.rx) == (tx, rx):
            return link
    raise AssertionError(f"no link {tx} -> {rx}")


class ComputeLinksTests(unittest.TestCase):
    def test_direct_link_connected(self):
        nodes = (node_at(0.0, "a"), node_at(1.0, "b"))
        links = compute_links(nodes, FREQUENCY_MHZ)

        self.assertEqual(len(links), 2)
        for tx, rx in (("a", "b"), ("b", "a")):
            link = link_between(links, tx, rx)
            self.assertTrue(link.connected)
            self.assertAlmostEqual(link.margin_db, 38.782, places=3)

    def test_link_below_sensitivity_disconnected(self):
        nodes = (node_at(0.0, "a"), node_at(100.0, "b"))
        links = compute_links(nodes, FREQUENCY_MHZ)

        for tx, rx in (("a", "b"), ("b", "a")):
            link = link_between(links, tx, rx)
            self.assertFalse(link.connected)
            self.assertAlmostEqual(link.margin_db, -1.219, delta=1e-3)

    def test_asymmetric_link(self):
        nodes = (
            node_at(0.0, "a", tx_power_dbm=10.0, rx_sensitivity_dbm=-100.0),
            node_at(30.0, "b", tx_power_dbm=-10.0, rx_sensitivity_dbm=-140.0),
        )
        links = compute_links(nodes, FREQUENCY_MHZ)

        a_to_b = link_between(links, "a", "b")
        b_to_a = link_between(links, "b", "a")
        self.assertTrue(a_to_b.connected)
        self.assertAlmostEqual(a_to_b.margin_db, 29.24, places=2)
        self.assertFalse(b_to_a.connected)
        self.assertAlmostEqual(b_to_a.margin_db, -30.76, places=2)

    def test_coincident_nodes(self):
        nodes = (node_at(0.0, "a"), node_at(0.0, "b"))
        links = compute_links(nodes, FREQUENCY_MHZ)

        for link in links:
            self.assertAlmostEqual(link.path_loss_db, 31.218, places=3)
            self.assertTrue(link.connected)


class ReachabilityTests(unittest.TestCase):
    def test_hop_limit_counts_relays(self):
        nodes = (
            node_at(0.0, "a", tx_power_dbm=3.0, rx_sensitivity_dbm=-125.0),
            node_at(60.0, "b", tx_power_dbm=3.0, rx_sensitivity_dbm=-125.0),
            node_at(120.0, "c", tx_power_dbm=3.0, rx_sensitivity_dbm=-125.0),
            node_at(180.0, "d", tx_power_dbm=3.0, rx_sensitivity_dbm=-125.0),
        )
        links = compute_links(nodes, FREQUENCY_MHZ)

        # Guard: only adjacent nodes may be directly connected, so the test
        # measures relays rather than accidental long-range links.
        self.assertTrue(link_between(links, "a", "b").connected)
        self.assertFalse(link_between(links, "a", "c").connected)
        self.assertFalse(link_between(links, "b", "d").connected)

        self.assertEqual(reachable_within(links, "a", 0), {"b": 0})
        self.assertEqual(reachable_within(links, "a", 1), {"b": 0, "c": 1})
        self.assertEqual(
            reachable_within(links, "a", 2), {"b": 0, "c": 1, "d": 2}
        )

    def test_unknown_source_raises(self):
        nodes = (node_at(0.0, "a"), node_at(1.0, "b"))
        links = compute_links(nodes, FREQUENCY_MHZ)
        with self.assertRaises(ValueError):
            reachable_within(links, "missing", 0)


class ClusterTests(unittest.TestCase):
    def test_mutual_clusters_and_isolated_node(self):
        nodes = (
            node_at(0.0, "a"),
            node_at(1.0, "b"),
            node_at(222.0, "c"),
            node_at(223.0, "d"),
            node_at(400.0, "e"),
        )
        links = compute_links(nodes, FREQUENCY_MHZ)
        clusters = mutual_clusters([node.id for node in nodes], links)

        self.assertEqual(clusters, (("a", "b"), ("c", "d"), ("e",)))


class SimulateTests(unittest.TestCase):
    def test_simulate_integration(self):
        scenario = Scenario(
            radio=RadioProfile(frequency_mhz=FREQUENCY_MHZ),
            hop_limit=3,
            nodes=(node_at(0.0, "a"), node_at(1.0, "b")),
        )
        result = simulate(scenario)

        self.assertEqual(len(result.links), 2)
        self.assertEqual(set(result.reachability), {"a", "b"})
        self.assertEqual(result.reachability["a"], {"b": 0})
        self.assertEqual(result.reachability["b"], {"a": 0})
        self.assertEqual(result.clusters, (("a", "b"),))


if __name__ == "__main__":
    unittest.main()
