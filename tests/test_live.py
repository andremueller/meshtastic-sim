"""Tests for the public Meshtastic node feed."""

import json
import threading
import unittest
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from meshtastic_sim.live import PublicNodeFeed, parse_nodes


def payload() -> dict:
    return {
        "nodes": [
            {
                "node_id_hex": "!a1",
                "long_name": "Recent",
                "latitude": 476858000,
                "longitude": 98342000,
                "altitude": 559,
                "role_name": "CLIENT",
                "hardware_model_name": "HELTEC_V3",
                "updated_at": "2026-12-06T11:30:00Z",
                "position_updated_at": "2026-12-06T11:29:00Z",
            },
            {
                "node_id_hex": "!a2",
                "long_name": "Old",
                "latitude": 480000000,
                "longitude": 100000000,
                "updated_at": "2026-12-01T11:30:00Z",
            },
            {
                "node_id_hex": "!a3",
                "long_name": "No position",
                "latitude": None,
                "longitude": None,
                "updated_at": "2026-12-06T11:30:00Z",
            },
            {
                "node_id_hex": "!a4",
                "short_name": "SHORT",
                "latitude": 470000000,
                "longitude": 90000000,
                "updated_at": "2026-12-06T11:00:00Z",
            },
        ]
    }


class ParseTests(unittest.TestCase):
    def test_converts_coordinates_and_filters(self):
        nodes = parse_nodes(
            payload(),
            max_age_hours=24,
            now=datetime(2026, 12, 6, 12, 0, tzinfo=timezone.utc),
        )

        self.assertEqual([node.id for node in nodes], ["!a1", "!a4"])
        self.assertAlmostEqual(nodes[0].lat, 47.6858)
        self.assertAlmostEqual(nodes[0].lon, 9.8342)
        self.assertEqual(nodes[0].altitude_m, 559.0)
        self.assertEqual(nodes[0].role, "CLIENT")
        self.assertEqual(nodes[0].hardware, "HELTEC_V3")

    def test_short_name_fallback(self):
        nodes = parse_nodes(
            payload(),
            max_age_hours=24,
            now=datetime(2026, 12, 6, 12, 0, tzinfo=timezone.utc),
        )
        self.assertEqual(nodes[1].name, "SHORT")

    def test_all_positions_when_age_disabled(self):
        nodes = parse_nodes(
            payload(),
            max_age_hours=0,
            now=datetime(2026, 12, 6, 12, 0, tzinfo=timezone.utc),
        )
        self.assertEqual({node.id for node in nodes}, {"!a1", "!a2", "!a4"})

    def test_invalid_payload(self):
        self.assertEqual(parse_nodes(None), [])
        self.assertEqual(parse_nodes({"nodes": "nope"}), [])


class _Handler(BaseHTTPRequestHandler):
    calls = 0

    def log_message(self, format, *args):
        pass

    def do_GET(self):
        type(self).calls += 1
        body = json.dumps(payload()).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)


class FeedTests(unittest.TestCase):
    def setUp(self):
        _Handler.calls = 0
        self.server = ThreadingHTTPServer(("127.0.0.1", 0), _Handler)
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)
        self.feed = PublicNodeFeed(
            url=f"http://127.0.0.1:{self.server.server_address[1]}/nodes",
            max_age_hours=0,
            refresh_seconds=3600,
        )

    def test_caches_snapshot(self):
        nodes, meta = self.feed.snapshot()
        self.assertEqual(len(nodes), 3)
        self.assertEqual(meta["count"], 3)
        self.assertEqual(_Handler.calls, 1)

        self.feed.snapshot()
        self.assertEqual(_Handler.calls, 1)

        self.feed.snapshot(force=True)
        self.assertEqual(_Handler.calls, 2)

    def test_error_keeps_last_snapshot(self):
        self.feed.snapshot()
        self.feed.url = "http://127.0.0.1:9/nodes"
        nodes, meta = self.feed.snapshot(force=True)

        self.assertEqual(len(nodes), 3)
        self.assertIsNotNone(meta["error"])


if __name__ == "__main__":
    unittest.main()
