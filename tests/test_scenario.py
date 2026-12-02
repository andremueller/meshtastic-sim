"""Tests for the strict scenario loader."""

import json
import tempfile
import unittest
from pathlib import Path

from meshtastic_sim.scenario import ScenarioError, load_scenario


class ScenarioLoaderTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self._counter = 0

    def path_for(self, payload) -> Path:
        self._counter += 1
        path = Path(self._tmp.name) / f"scenario-{self._counter}.json"
        if isinstance(payload, str):
            path.write_text(payload, encoding="utf-8")
        else:
            path.write_text(json.dumps(payload), encoding="utf-8")
        return path

    def base(self) -> dict:
        return {
            "radio": {"frequency_mhz": 868.0},
            "hop_limit": 3,
            "nodes": [
                {
                    "id": "a",
                    "lat": 47.0,
                    "lon": 9.0,
                    "tx_power_dbm": 20.0,
                    "antenna_gain_dbi": 2.15,
                },
                {
                    "id": "b",
                    "lat": 48.0,
                    "lon": 10.0,
                    "tx_power_dbm": 17.0,
                    "antenna_gain_dbi": 0.0,
                    "rx_sensitivity_dbm": -130.0,
                },
            ],
        }

    def assert_rejected(self, payload):
        with self.assertRaises(ScenarioError):
            load_scenario(self.path_for(payload))

    def test_valid_with_default_sensitivity(self):
        scenario = load_scenario(self.path_for(self.base()))

        self.assertEqual(scenario.hop_limit, 3)
        self.assertEqual(scenario.radio.frequency_mhz, 868.0)
        self.assertEqual(len(scenario.nodes), 2)
        self.assertEqual(scenario.nodes[0].rx_sensitivity_dbm, -137.0)
        self.assertEqual(scenario.nodes[1].rx_sensitivity_dbm, -130.0)
        self.assertEqual(scenario.nodes[0].lat, 47.0)
        self.assertEqual(scenario.nodes[1].lon, 10.0)

    def test_terrain_fields_accepted(self):
        data = self.base()
        data["nodes"][0]["elevation_m"] = 559.0
        data["nodes"][0]["antenna_height_m"] = 10.0
        scenario = load_scenario(self.path_for(data))

        self.assertEqual(scenario.nodes[0].elevation_m, 559.0)
        self.assertEqual(scenario.nodes[0].antenna_height_m, 10.0)
        self.assertIsNone(scenario.nodes[1].elevation_m)
        self.assertEqual(scenario.nodes[1].antenna_height_m, 0.0)

    def test_negative_antenna_height_rejected(self):
        data = self.base()
        data["nodes"][0]["antenna_height_m"] = -1
        self.assert_rejected(data)

    def test_infinite_elevation_rejected(self):
        raw = json.dumps(self.base()).replace('"antenna_gain_dbi": 2.15', '"antenna_gain_dbi": 2.15, "elevation_m": Infinity', 1)
        self.assert_rejected(raw)

    def test_duplicate_node_id_rejected(self):
        data = self.base()
        data["nodes"][1]["id"] = "a"
        self.assert_rejected(data)

    def test_unknown_top_level_key_rejected(self):
        data = self.base()
        data["terrain"] = "flat"
        self.assert_rejected(data)

    def test_unknown_node_key_rejected(self):
        data = self.base()
        data["nodes"][0]["height_m"] = 10
        self.assert_rejected(data)

    def test_hop_limit_out_of_range_rejected(self):
        data = self.base()
        data["hop_limit"] = 8
        self.assert_rejected(data)

    def test_boolean_hop_limit_rejected(self):
        data = self.base()
        data["hop_limit"] = True
        self.assert_rejected(data)

    def test_latitude_out_of_range_rejected(self):
        data = self.base()
        data["nodes"][0]["lat"] = 91
        self.assert_rejected(data)

    def test_zero_frequency_rejected(self):
        data = self.base()
        data["radio"]["frequency_mhz"] = 0
        self.assert_rejected(data)

    def test_empty_nodes_rejected(self):
        data = self.base()
        data["nodes"] = []
        self.assert_rejected(data)

    def test_nan_power_rejected(self):
        raw = json.dumps(self.base()).replace("17.0", "NaN")
        self.assert_rejected(raw)

    def test_invalid_json_rejected(self):
        self.assert_rejected("{not json")

    def test_missing_file_rejected(self):
        path = Path(self._tmp.name) / "does-not-exist.json"
        with self.assertRaises(ScenarioError):
            load_scenario(path)


if __name__ == "__main__":
    unittest.main()
