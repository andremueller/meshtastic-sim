"""HTTP-level tests for the local map server."""

import json
import threading
import unittest
import urllib.error
import urllib.request

from meshtastic_sim.terrain import CallableElevationProvider
from meshtastic_sim.webapp import make_server


def node_dict(node_id: str, lat: float, **overrides) -> dict:
    data = {
        "id": node_id,
        "lat": lat,
        "lon": 9.0,
        "tx_power_dbm": 20.0,
        "antenna_gain_dbi": 2.15,
        "rx_sensitivity_dbm": -137.0,
        "antenna_height_m": 10.0,
    }
    data.update(overrides)
    return data


class WebAppTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        provider = CallableElevationProvider(lambda lat, lon: 0.0)
        cls.server = make_server("127.0.0.1", 0, provider)
        cls.thread = threading.Thread(target=cls.server.serve_forever, daemon=True)
        cls.thread.start()
        cls.base = f"http://127.0.0.1:{cls.server.server_address[1]}"

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()
        cls.thread.join(timeout=5)

    def request(self, path: str, payload=None):
        data = None
        headers = {}
        method = "GET"
        if payload is not None:
            data = json.dumps(payload).encode("utf-8")
            headers["Content-Type"] = "application/json"
            method = "POST"
        request = urllib.request.Request(
            self.base + path, data=data, headers=headers, method=method
        )
        try:
            with urllib.request.urlopen(request, timeout=15) as response:
                return response.status, response.read(), response.headers
        except urllib.error.HTTPError as exc:
            return exc.code, exc.read(), exc.headers

    def json_request(self, path: str, payload=None):
        status, body, _ = self.request(path, payload)
        return status, json.loads(body)

    def test_index_serves_map(self):
        status, body, headers = self.request("/")

        self.assertEqual(status, 200)
        self.assertIn("text/html", headers["Content-Type"])
        self.assertIn(b"meshtastic-sim map", body)
        self.assertIn(b"leaflet", body.lower())

    def test_simulate_with_terrain(self):
        payload = {
            "radio": {"frequency_mhz": 868.0},
            "hop_limit": 3,
            "nodes": [node_dict("a", 47.0), node_dict("b", 47.009)],
        }
        status, data = self.json_request("/api/simulate", payload)

        self.assertEqual(status, 200)
        self.assertEqual(len(data["links"]), 2)
        self.assertEqual(data["model"]["terrain_modeled"], True)
        self.assertEqual(data["nodes"][0]["elevation_m"], 0.0)
        self.assertEqual(data["clusters"], [["a", "b"]])
        self.assertEqual(set(data["reachability"]), {"a", "b"})

    def test_plan_relays(self):
        payload = {
            "radio": {"frequency_mhz": 868.0},
            "hop_limit": 7,
            "start": node_dict(
                "a", 47.0, tx_power_dbm=0.0, antenna_gain_dbi=0.0, rx_sensitivity_dbm=-120.0
            ),
            "end": node_dict(
                "b", 47.9, tx_power_dbm=0.0, antenna_gain_dbi=0.0, rx_sensitivity_dbm=-120.0
            ),
            "relay": {
                "tx_power_dbm": 0.0,
                "antenna_gain_dbi": 0.0,
                "rx_sensitivity_dbm": -120.0,
                "antenna_height_m": 10.0,
            },
        }
        status, data = self.json_request("/api/plan", payload)

        self.assertEqual(status, 200)
        self.assertTrue(data["reachable"])
        self.assertGreater(data["relay_count"], 0)
        self.assertEqual(len(data["hops"]), data["relay_count"] + 1)
        self.assertEqual(len(data["relays"]), data["relay_count"])
        self.assertTrue(all(relay["distance_m"] >= 0 for relay in data["relays"]))
        self.assertGreater(len(data["corridor"]), 1)

    def test_invalid_scenario_is_rejected(self):
        status, data = self.json_request(
            "/api/simulate", {"radio": {}, "hop_limit": 3, "nodes": []}
        )

        self.assertEqual(status, 400)
        self.assertIn("error", data)

    def test_malformed_json_is_rejected(self):
        request = urllib.request.Request(
            self.base + "/api/simulate",
            data=b"{not json",
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        try:
            with urllib.request.urlopen(request, timeout=15) as response:
                status = response.status
                payload = json.loads(response.read())
        except urllib.error.HTTPError as exc:
            status = exc.code
            payload = json.loads(exc.read())

        self.assertEqual(status, 400)
        self.assertIn("invalid JSON", payload["error"])


if __name__ == "__main__":
    unittest.main()
