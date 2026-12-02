"""Relay planning along a terrain-sampled corridor.

Relays are placed on the great-circle corridor between two endpoints. A
dynamic program over profile samples minimises the number of relays, using the
same knife-edge terrain model as the mesh simulation. This is a planning
heuristic: real sites may be off the corridor and need a survey.
"""

from __future__ import annotations

from dataclasses import dataclass

from .geo import haversine_m, interpolate_great_circle
from .models import Node
from .propagation import fspl_db
from .terrain import (
    ElevationProvider,
    TerrainSample,
    analyze_terrain,
    sample_count,
)


@dataclass(frozen=True, slots=True)
class Hop:
    """One directed hop of a planned relay chain."""

    tx: str
    rx: str
    distance_m: float
    path_loss_db: float
    margin_db: float
    connected: bool


@dataclass(frozen=True, slots=True)
class RelayPlan:
    """Relay chain, hops, and the corridor used for planning."""

    relays: tuple[Node, ...]
    hops: tuple[Hop, ...]
    corridor: tuple[TerrainSample, ...]
    distance_m: float
    relay_count: int
    reachable: bool
    within_hop_limit: bool
    direct_loss_db: float
    direct_margin_db: float
    reason: str


def plan_relays(
    start: Node,
    end: Node,
    frequency_mhz: float,
    terrain: ElevationProvider,
    *,
    hop_limit: int = 7,
    relay_tx_power_dbm: float = 20.0,
    relay_gain_dbi: float = 2.15,
    relay_rx_sensitivity_dbm: float = -137.0,
    relay_antenna_height_m: float = 10.0,
    spacing_m: float = 500.0,
) -> RelayPlan:
    """Plan the fewest relay nodes that connect ``start`` to ``end``.

    The returned plan is empty with ``reachable=False`` when no chain exists.
    ``within_hop_limit`` reports whether the relay count fits the relay budget.
    """
    distance_m = haversine_m(start.lat, start.lon, end.lat, end.lon)
    count = sample_count(distance_m, spacing_m)
    points = interpolate_great_circle(start.lat, start.lon, end.lat, end.lon, count)
    elevations = terrain.elevations(points)
    if start.elevation_m is not None:
        elevations[0] = start.elevation_m
    if end.elevation_m is not None:
        elevations[-1] = end.elevation_m

    start_height = elevations[0] + start.antenna_height_m
    end_height = elevations[-1] + end.antenna_height_m
    direct = analyze_terrain(
        points, elevations, frequency_mhz, start_height, end_height
    )
    direct_loss = fspl_db(direct.distance_m, frequency_mhz) + direct.loss_db
    direct_margin = (
        start.tx_power_dbm
        + start.antenna_gain_dbi
        - direct_loss
        + end.antenna_gain_dbi
        - end.rx_sensitivity_dbm
    )

    last = count - 1

    def node_at(index: int) -> Node:
        if index == 0:
            return start
        if index == last:
            return end
        return Node(
            id=f"relay-{index}",
            lat=points[index][0],
            lon=points[index][1],
            tx_power_dbm=relay_tx_power_dbm,
            antenna_gain_dbi=relay_gain_dbi,
            rx_sensitivity_dbm=relay_rx_sensitivity_dbm,
            elevation_m=elevations[index],
            antenna_height_m=relay_antenna_height_m,
        )

    def height_at(index: int) -> float:
        if index == 0:
            return start_height
        if index == last:
            return end_height
        return elevations[index] + relay_antenna_height_m

    metrics: dict[tuple[int, int], tuple[float, float, float]] = {}

    def evaluate(first: int, second: int) -> tuple[float, float, float]:
        key = (first, second)
        if key not in metrics:
            profile = analyze_terrain(
                points[first : second + 1],
                elevations[first : second + 1],
                frequency_mhz,
                height_at(first),
                height_at(second),
            )
            tx = node_at(first)
            rx = node_at(second)
            total_loss = fspl_db(profile.distance_m, frequency_mhz) + profile.loss_db
            margin = (
                tx.tx_power_dbm
                + tx.antenna_gain_dbi
                - total_loss
                + rx.antenna_gain_dbi
                - rx.rx_sensitivity_dbm
            )
            metrics[key] = (total_loss, profile.distance_m, margin)
        return metrics[key]

    infinity = float("inf")
    best = [infinity] * count
    quality = [-infinity] * count
    parent: list[int | None] = [None] * count
    best[0] = 0
    quality[0] = infinity
    for first in range(count):
        if best[first] == infinity:
            continue
        for second in range(first + 1, count):
            _, _, margin = evaluate(first, second)
            if margin < 0.0:
                continue
            edges = best[first] + 1
            worst_margin = min(quality[first], margin)
            if edges < best[second] or (
                edges == best[second]
                and worst_margin > quality[second] + 1e-9
            ):
                best[second] = edges
                quality[second] = worst_margin
                parent[second] = first

    if best[last] == infinity:
        return RelayPlan(
            relays=(),
            hops=(),
            corridor=direct.samples,
            distance_m=distance_m,
            relay_count=0,
            reachable=False,
            within_hop_limit=False,
            direct_loss_db=direct_loss,
            direct_margin_db=direct_margin,
            reason="no relay chain found within the sampled corridor",
        )

    chain: list[int] = []
    cursor: int | None = last
    while cursor is not None:
        chain.append(cursor)
        cursor = parent[cursor]
    chain.reverse()

    relays = tuple(node_at(index) for index in chain[1:-1])
    hops = []
    for first, second in zip(chain, chain[1:]):
        loss, hop_distance, margin = evaluate(first, second)
        hops.append(
            Hop(
                tx=node_at(first).id,
                rx=node_at(second).id,
                distance_m=hop_distance,
                path_loss_db=loss,
                margin_db=margin,
                connected=margin >= 0.0,
            )
        )

    relay_count = len(relays)
    within = relay_count <= hop_limit
    reason = "ok" if within else f"{relay_count} relays exceed hop limit {hop_limit}"
    return RelayPlan(
        relays=relays,
        hops=tuple(hops),
        corridor=direct.samples,
        distance_m=distance_m,
        relay_count=relay_count,
        reachable=True,
        within_hop_limit=within,
        direct_loss_db=direct_loss,
        direct_margin_db=direct_margin,
        reason=reason,
    )
