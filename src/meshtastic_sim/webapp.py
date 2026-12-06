"""Local web map for placing nodes, simulating links, and planning relays."""

from __future__ import annotations

import argparse
import json
import math
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

from .geo import haversine_m
from .geocode import GeocodeError, NominatimGeocoder
from .live import DEFAULT_URL as DEFAULT_LIVE_URL, PublicNodeFeed
from .models import Node, Scenario
from .planning import plan_relays
from .scenario import ScenarioError, parse_scenario
from .simulation import simulate
from .srtm import SrtmTileProvider
from .terrain import (
    DEFAULT_DATASET,
    ElevationProvider,
    OpenTopoDataProvider,
    TerrainError,
)

WEB_DIR = Path(__file__).with_name("web")


def _node_payload(node: Node, elevation: float | None) -> dict:
    return {
        "id": node.id,
        "lat": node.lat,
        "lon": node.lon,
        "tx_power_dbm": node.tx_power_dbm,
        "antenna_gain_dbi": node.antenna_gain_dbi,
        "rx_sensitivity_dbm": node.rx_sensitivity_dbm,
        "elevation_m": elevation,
        "antenna_height_m": node.antenna_height_m,
    }


def _link_payload(link) -> dict:
    return {
        "tx": link.tx,
        "rx": link.rx,
        "distance_m": link.distance_m,
        "path_loss_db": link.path_loss_db,
        "rx_power_dbm": link.rx_power_dbm,
        "margin_db": link.margin_db,
        "terrain_loss_db": link.terrain_loss_db,
        "connected": link.connected,
    }


def simulate_payload(scenario: Scenario, provider: ElevationProvider) -> dict:
    """Run a terrain-aware simulation and build the JSON response."""
    result = simulate(scenario, terrain=provider)
    return {
        "model": dict(result.model),
        "radio": {"frequency_mhz": scenario.radio.frequency_mhz},
        "hop_limit": scenario.hop_limit,
        "nodes": [
            _node_payload(node, result.elevations.get(node.id, node.elevation_m))
            for node in scenario.nodes
        ],
        "links": [_link_payload(link) for link in result.links],
        "clusters": [list(cluster) for cluster in result.clusters],
        "reachability": {
            source: dict(destinations)
            for source, destinations in result.reachability.items()
        },
    }


def _finite(value: object, name: str, minimum: float, maximum: float) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ValueError(f"{name}: expected a number")
    number = float(value)
    if not math.isfinite(number) or not minimum <= number <= maximum:
        raise ValueError(f"{name}: expected a number in [{minimum}, {maximum}]")
    return number


def plan_payload(payload: dict, provider: ElevationProvider) -> dict:
    """Plan relays between two nodes described by a request payload."""
    radio = payload.get("radio")
    if not isinstance(radio, dict):
        raise ValueError("radio: expected an object")
    start = payload.get("start")
    end = payload.get("end")
    if not isinstance(start, dict) or not isinstance(end, dict):
        raise ValueError("start and end are required node objects")

    scenario = parse_scenario(
        {
            "radio": radio,
            "hop_limit": payload.get("hop_limit", 3),
            "nodes": [start, end],
        }
    )
    relay = payload.get("relay") or {}
    if not isinstance(relay, dict):
        raise ValueError("relay: expected an object")

    first, second = scenario.nodes
    plan = plan_relays(
        first,
        second,
        scenario.radio.frequency_mhz,
        provider,
        hop_limit=scenario.hop_limit,
        relay_tx_power_dbm=_finite(
            relay.get("tx_power_dbm", 20.0), "relay.tx_power_dbm", -30.0, 40.0
        ),
        relay_gain_dbi=_finite(
            relay.get("antenna_gain_dbi", 2.15), "relay.antenna_gain_dbi", -20.0, 30.0
        ),
        relay_rx_sensitivity_dbm=_finite(
            relay.get("rx_sensitivity_dbm", -137.0),
            "relay.rx_sensitivity_dbm",
            -160.0,
            -30.0,
        ),
        relay_antenna_height_m=_finite(
            relay.get("antenna_height_m", 10.0),
            "relay.antenna_height_m",
            0.0,
            500.0,
        ),
    )

    relays = [
        _node_payload(node, node.elevation_m)
        | {"distance_m": haversine_m(first.lat, first.lon, node.lat, node.lon)}
        for node in plan.relays
    ]
    return {
        "start": first.id,
        "end": second.id,
        "distance_m": plan.distance_m,
        "relay_count": plan.relay_count,
        "reachable": plan.reachable,
        "within_hop_limit": plan.within_hop_limit,
        "reason": plan.reason,
        "direct_loss_db": plan.direct_loss_db,
        "direct_margin_db": plan.direct_margin_db,
        "relays": relays,
        "hops": [
            {
                "tx": hop.tx,
                "rx": hop.rx,
                "distance_m": hop.distance_m,
                "path_loss_db": hop.path_loss_db,
                "margin_db": hop.margin_db,
                "connected": hop.connected,
            }
            for hop in plan.hops
        ],
        "corridor": [
            {
                "distance_m": sample.distance_m,
                "lat": sample.latitude,
                "lon": sample.longitude,
                "elevation_m": sample.elevation_m,
                "line_height_m": sample.line_height_m,
                "clearance_m": sample.clearance_m,
                "fresnel_radius_m": sample.fresnel_radius_m,
            }
            for sample in plan.corridor
        ],
    }


class MapRequestHandler(BaseHTTPRequestHandler):
    server_version = "meshtastic-sim/0.1"

    def log_message(self, format: str, *args) -> None:  # noqa: A002 - stdlib signature
        pass

    def _send_json(self, status: HTTPStatus, payload: dict) -> None:
        body = json.dumps(payload).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _send_error_json(self, status: HTTPStatus, message: str) -> None:
        self._send_json(status, {"error": message})

    def do_GET(self) -> None:
        parsed = urlparse(self.path)
        if parsed.path in ("/", "/index.html"):
            try:
                body = (WEB_DIR / "index.html").read_bytes()
            except OSError as exc:
                self._send_error_json(HTTPStatus.INTERNAL_SERVER_ERROR, str(exc))
                return
            self.send_response(HTTPStatus.OK)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            return
        if parsed.path == "/api/health":
            self._send_json(HTTPStatus.OK, {"status": "ok"})
            return
        if parsed.path == "/api/geocode":
            query = parse_qs(parsed.query).get("q", [""])[0].strip()
            if not query:
                self._send_error_json(HTTPStatus.BAD_REQUEST, "q is required")
                return
            try:
                limit = int(parse_qs(parsed.query).get("limit", ["5"])[0])
            except ValueError:
                limit = 5
            try:
                places = self.server.geocoder.search(query, limit)  # type: ignore[attr-defined]
            except GeocodeError as exc:
                self._send_error_json(HTTPStatus.BAD_GATEWAY, str(exc))
                return
            self._send_json(
                HTTPStatus.OK, {"results": [place.as_dict() for place in places]}
            )
            return
        if parsed.path == "/api/elevation":
            params = parse_qs(parsed.query)
            try:
                lat = float(params["lat"][0])
                lon = float(params["lon"][0])
            except (KeyError, ValueError):
                self._send_error_json(
                    HTTPStatus.BAD_REQUEST, "lat and lon are required"
                )
                return
            if not (-90.0 <= lat <= 90.0 and -180.0 <= lon <= 180.0):
                self._send_error_json(
                    HTTPStatus.BAD_REQUEST, "lat or lon out of range"
                )
                return
            try:
                elevation = self.server.elevation_provider.elevations(  # type: ignore[attr-defined]
                    [(lat, lon)]
                )[0]
            except TerrainError as exc:
                self._send_error_json(HTTPStatus.BAD_GATEWAY, str(exc))
                return
            self._send_json(
                HTTPStatus.OK,
                {"lat": lat, "lon": lon, "elevation_m": elevation},
            )
            return
        if parsed.path == "/api/live":
            params = parse_qs(parsed.query)
            force = params.get("refresh", ["0"])[0].lower() in ("1", "true")
            bounds = None
            if all(key in params for key in ("south", "west", "north", "east")):
                try:
                    south, west, north, east = (
                        float(params[key][0]) for key in ("south", "west", "north", "east")
                    )
                except ValueError:
                    self._send_error_json(
                        HTTPStatus.BAD_REQUEST, "invalid bounding box"
                    )
                    return
                if not (south <= north and west <= east):
                    self._send_error_json(
                        HTTPStatus.BAD_REQUEST, "invalid bounding box"
                    )
                    return
                bounds = (south, west, north, east)

            nodes, metadata = self.server.live_feed.snapshot(force=force)  # type: ignore[attr-defined]
            if bounds is not None:
                south, west, north, east = bounds
                nodes = [
                    node
                    for node in nodes
                    if south <= node.lat <= north and west <= node.lon <= east
                ]
            limit = 2000
            nodes = nodes[:limit]
            self._send_json(
                HTTPStatus.OK,
                {
                    **metadata,
                    "returned": len(nodes),
                    "nodes": [node.as_dict() for node in nodes],
                },
            )
            return
        self._send_error_json(HTTPStatus.NOT_FOUND, "not found")

    def do_POST(self) -> None:
        length = int(self.headers.get("Content-Length") or 0)
        try:
            payload = json.loads(self.rfile.read(length) or b"{}")
        except json.JSONDecodeError as exc:
            self._send_error_json(HTTPStatus.BAD_REQUEST, f"invalid JSON: {exc}")
            return
        if not isinstance(payload, dict):
            self._send_error_json(HTTPStatus.BAD_REQUEST, "expected a JSON object")
            return

        try:
            provider = self.server.elevation_provider  # type: ignore[attr-defined]
            if self.path == "/api/simulate":
                scenario = parse_scenario(payload)
                response = simulate_payload(scenario, provider)
            elif self.path == "/api/plan":
                response = plan_payload(payload, provider)
            else:
                self._send_error_json(HTTPStatus.NOT_FOUND, "not found")
                return
        except ScenarioError as exc:
            self._send_error_json(HTTPStatus.BAD_REQUEST, str(exc))
            return
        except ValueError as exc:
            self._send_error_json(HTTPStatus.BAD_REQUEST, str(exc))
            return
        except TerrainError as exc:
            self._send_error_json(HTTPStatus.BAD_GATEWAY, str(exc))
            return
        except Exception as exc:  # pragma: no cover - defensive server boundary
            self._send_error_json(HTTPStatus.INTERNAL_SERVER_ERROR, str(exc))
            return

        self._send_json(HTTPStatus.OK, response)


class MapServer(ThreadingHTTPServer):
    daemon_threads = True

    def __init__(
        self,
        address,
        handler,
        provider: ElevationProvider,
        geocoder: NominatimGeocoder,
        live_feed: PublicNodeFeed,
    ) -> None:
        super().__init__(address, handler)
        self.elevation_provider = provider
        self.geocoder = geocoder
        self.live_feed = live_feed


def make_server(
    host: str,
    port: int,
    provider: ElevationProvider | None = None,
    geocoder: NominatimGeocoder | None = None,
    live_feed: PublicNodeFeed | None = None,
) -> MapServer:
    """Create a threaded map server bound to ``host``/``port``."""
    return MapServer(
        (host, port),
        MapRequestHandler,
        provider or SrtmTileProvider(),
        geocoder or NominatimGeocoder(),
        live_feed or PublicNodeFeed(),
    )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="meshtastic-sim-web",
        description="Local map for placing nodes and planning LoRa relays.",
    )
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8765)
    parser.add_argument(
        "--elevation-source",
        choices=("srtm", "api"),
        default="srtm",
        help="local SRTM tiles (default) or the OpenTopoData API",
    )
    parser.add_argument("--dataset", default=DEFAULT_DATASET)
    parser.add_argument("--live-url", default=DEFAULT_LIVE_URL)
    parser.add_argument("--live-max-age-hours", type=float, default=168.0)
    parser.add_argument("--live-refresh-seconds", type=float, default=300.0)
    args = parser.parse_args(argv)

    if args.elevation_source == "srtm":
        provider: ElevationProvider = SrtmTileProvider()
        source = f"local SRTM tiles ({provider.cache_dir})"
    else:
        provider = OpenTopoDataProvider(dataset=args.dataset)
        source = f"OpenTopoData {args.dataset}"
    live_feed = PublicNodeFeed(
        url=args.live_url,
        max_age_hours=args.live_max_age_hours,
        refresh_seconds=args.live_refresh_seconds,
    )
    server = make_server(args.host, args.port, provider, live_feed=live_feed)
    print(
        f"meshtastic-sim map: http://{args.host}:{args.port}/ "
        f"(elevation: {source}; live nodes: {args.live_url})",
        flush=True,
    )
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
