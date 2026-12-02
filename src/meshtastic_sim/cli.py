"""Command-line interface for the minimal simulation slice."""

from __future__ import annotations

import argparse
import json
import sys
from collections.abc import Sequence
from pathlib import Path

from .models import Scenario
from .scenario import ScenarioError, load_scenario
from .simulation import SimulationResult, simulate
from .srtm import SrtmTileProvider
from .terrain import OpenTopoDataProvider, TerrainError
from .visualize import render_html

MODEL_LINE = (
    "Model: free-space path loss (optimistic upper bound); terrain, "
    "obstruction, fading, and traffic are not modeled."
)
TERRAIN_MODEL_LINE = (
    "Model: free-space path loss plus Bullington multiple-edge terrain "
    "diffraction (SRTM, 4/3 Earth); traffic, fading, and clutter are not "
    "modeled."
)


def _build_report(scenario: Scenario, result: SimulationResult) -> dict:
    return {
        "model": dict(result.model),
        "radio": {"frequency_mhz": scenario.radio.frequency_mhz},
        "hop_limit": scenario.hop_limit,
        "nodes": [
            {
                "id": node.id,
                "lat": node.lat,
                "lon": node.lon,
                "tx_power_dbm": node.tx_power_dbm,
                "antenna_gain_dbi": node.antenna_gain_dbi,
                "rx_sensitivity_dbm": node.rx_sensitivity_dbm,
                "elevation_m": result.elevations.get(node.id, node.elevation_m),
                "antenna_height_m": node.antenna_height_m,
            }
            for node in scenario.nodes
        ],
        "links": [
            {
                "tx": link.tx,
                "rx": link.rx,
                "distance_m": link.distance_m,
                "path_loss_db": link.path_loss_db,
                "rx_power_dbm": link.rx_power_dbm,
                "margin_db": link.margin_db,
                "terrain_loss_db": link.terrain_loss_db,
                "connected": link.connected,
            }
            for link in result.links
        ],
        "clusters": [list(cluster) for cluster in result.clusters],
        "reachability": {
            source: dict(destinations)
            for source, destinations in result.reachability.items()
        },
    }


def _print_text(scenario: Scenario, result: SimulationResult, source: str | None) -> None:
    connected = sum(1 for link in result.links if link.connected)
    model_line = TERRAIN_MODEL_LINE if result.model["terrain_modeled"] else MODEL_LINE
    lines = [
        f"Scenario: {len(scenario.nodes)} nodes, "
        f"{scenario.radio.frequency_mhz:.1f} MHz, hop limit {scenario.hop_limit}",
        model_line,
        f"Links ({len(result.links)} directed, {connected} connected):",
    ]
    for link in result.links:
        status = "connected" if link.connected else "below sensitivity"
        terrain = (
            f", terrain +{link.terrain_loss_db:.1f} dB"
            if link.terrain_loss_db > 0.0
            else ""
        )
        lines.append(
            f"  {link.tx} -> {link.rx}: {link.distance_m / 1000.0:.1f} km, "
            f"FSPL {link.path_loss_db - link.terrain_loss_db:.1f} dB{terrain}, "
            f"rx {link.rx_power_dbm:.1f} dBm, "
            f"margin {link.margin_db:.1f} dB [{status}]"
        )

    lines.append(f"Mutual-link clusters ({len(result.clusters)}):")
    for cluster in result.clusters:
        lines.append(f"  [{', '.join(cluster)}]")

    if source is not None:
        lines.append(
            f"Reachable from {source} within hop limit {scenario.hop_limit} "
            "(relay count):"
        )
        destinations = sorted(
            result.reachability[source].items(), key=lambda item: (item[1], item[0])
        )
        if not destinations:
            lines.append("  (no other node reachable)")
        for node_id, relays in destinations:
            lines.append(f"  {node_id}: {relays} relay(s)")

    print("\n".join(lines))


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="meshtastic-sim",
        description="Simulate directed free-space links and mesh reachability.",
    )
    parser.add_argument("scenario", type=Path, help="path to a JSON scenario")
    parser.add_argument(
        "--json", action="store_true", help="emit the full report as JSON"
    )
    parser.add_argument(
        "--html",
        metavar="PATH",
        type=Path,
        help="write a self-contained interactive HTML report",
    )
    parser.add_argument("--source", metavar="NODE_ID", help="show reachability from a node")
    parser.add_argument(
        "--terrain",
        action="store_true",
        help="use SRTM elevation data for terrain loss",
    )
    parser.add_argument(
        "--terrain-source",
        choices=("srtm", "api"),
        default="srtm",
        help="local SRTM tiles (default) or the OpenTopoData API",
    )
    args = parser.parse_args(argv)

    if args.json and args.source is not None:
        parser.error("--source cannot be combined with --json")
    if args.html is not None and args.json:
        parser.error("--html cannot be combined with --json")

    try:
        scenario = load_scenario(args.scenario)
    except ScenarioError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2

    node_ids = {node.id for node in scenario.nodes}
    if args.source is not None and args.source not in node_ids:
        print(f"error: unknown source node {args.source!r}", file=sys.stderr)
        return 2

    terrain = None
    if args.terrain:
        terrain = (
            SrtmTileProvider()
            if args.terrain_source == "srtm"
            else OpenTopoDataProvider()
        )
    try:
        result = simulate(scenario, terrain=terrain)
    except TerrainError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2

    if args.html is not None:
        try:
            args.html.write_text(
                render_html(scenario, result, source=args.source), encoding="utf-8"
            )
        except OSError as exc:
            print(f"error: cannot write {args.html}: {exc}", file=sys.stderr)
            return 2
        return 0

    if args.json:
        print(json.dumps(_build_report(scenario, result), indent=2, sort_keys=True))
    else:
        _print_text(scenario, result, args.source)
    return 0
