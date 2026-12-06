"""HTTP-level tests for the local map server."""

import json
import threading
import unittest
import urllib.error
import urllib.request

from meshtastic_sim.geocode import GeocodeError, Place
from meshtastic_sim.live import LiveNode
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


class FakeGeocoder:
    def __init__(self):
        self.calls = []
        self.error = None
        self.results = [
            Place(
                name="Wangen im Allgäu, Baden-Württemberg, Deutschland",
                lat=47.6856552,
                lon=9.8342247,
                bounding_box=(47.6029327, 47.7737434, 9.7273425, 9.8984816),
            )
        ]

    def search(self, query, limit=5):
        self.calls.append((query, limit))
        if self.error:
            raise self.error
        return self.results


class FakeLiveFeed:
    def __init__(self):
        self.calls = []
        self.nodes = [
            LiveNode(
                id="!live1",
                name="Live Node",
                short_name="LIVE",
                lat=47.7,
                lon=9.8,
                altitude_m=600.0,
                role="CLIENT",
                hardware="HELTEC_V3",
                last_heard="2026-12-06T11:00:00Z",
                position_updated_at="2026-12-06T11:00:00Z",
            ),
            LiveNode(
                id="!live2",
                name="Far Node",
                short_name=None,
                lat=10.0,
                lon=10.0,
                altitude_m=None,
                role=None,
                hardware=None,
                last_heard="2026-12-06T11:00:00Z",
                position_updated_at=None,
            ),
        ]

    def snapshot(self, force=False):
        self.calls.append(force)
        return list(self.nodes), {
            "source": "test feed",
            "url": "http://example.test/nodes",
            "fetched_at": "2026-12-06T11:00:00+00:00",
            "count": len(self.nodes),
            "max_age_hours": 24.0,
            "error": None,
        }


class WebAppTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        provider = CallableElevationProvider(lambda lat, lon: 0.0)
        cls.geocoder = FakeGeocoder()
        cls.live_feed = FakeLiveFeed()
        cls.server = make_server(
            "127.0.0.1", 0, provider, cls.geocoder, cls.live_feed
        )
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

    def test_geocode_search(self):
        status, data = self.json_request(
            "/api/geocode?q=Wangen%20im%20Allg%C3%A4u"
        )

        self.assertEqual(status, 200)
        self.assertEqual(len(data["results"]), 1)
        place = data["results"][0]
        self.assertIn("Wangen", place["name"])
        self.assertAlmostEqual(place["lat"], 47.6856552)
        self.assertEqual(len(place["bounding_box"]), 4)
        self.assertEqual(self.geocoder.calls[-1][0], "Wangen im Allgäu")

    def test_geocode_requires_query(self):
        status, data = self.json_request("/api/geocode?q=%20")

        self.assertEqual(status, 400)
        self.assertIn("q is required", data["error"])

    def test_geocode_failure_is_bad_gateway(self):
        self.geocoder.error = GeocodeError("upstream down")
        try:
            status, data = self.json_request("/api/geocode?q=Ulm")
        finally:
            self.geocoder.error = None

        self.assertEqual(status, 502)
        self.assertIn("upstream down", data["error"])

    def test_live_nodes_filtered_by_bounds(self):
        status, data = self.json_request(
            "/api/live?south=47.0&west=9.0&north=48.0&east=10.0"
        )

        self.assertEqual(status, 200)
        self.assertEqual(data["returned"], 1)
        self.assertEqual(data["nodes"][0]["id"], "!live1")
        self.assertEqual(data["count"], 2)

    def test_live_refresh_flag(self):
        self.json_request("/api/live?refresh=1")
        self.assertTrue(self.live_feed.calls[-1])

    def test_live_invalid_bounds(self):
        status, data = self.json_request(
            "/api/live?south=50&west=9&north=40&east=10"
        )

        self.assertEqual(status, 400)
        self.assertIn("bounding box", data["error"])

    def test_elevation_lookup(self):
        status, data = self.json_request("/api/elevation?lat=47.6&lon=9.8")

        self.assertEqual(status, 200)
        self.assertAlmostEqual(data["lat"], 47.6)
        self.assertEqual(data["elevation_m"], 0.0)

    def test_elevation_requires_coordinates(self):
        status, data = self.json_request("/api/elevation?lat=47.6")

        self.assertEqual(status, 400)
        self.assertIn("lat and lon", data["error"])

    def test_elevation_rejects_out_of_range(self):
        status, data = self.json_request("/api/elevation?lat=91&lon=9.8")

        self.assertEqual(status, 400)
        self.assertIn("out of range", data["error"])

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
