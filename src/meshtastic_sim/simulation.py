"""Link computation, reachability, clustering, and the simulation entry point."""

from __future__ import annotations

from collections import deque
from collections.abc import Sequence
from dataclasses import dataclass, field

from .geo import haversine_m
from .models import Link, Node, Scenario
from .propagation import fspl_db
from .terrain import ElevationProvider, resolve_node_elevations, terrain_profile

MODEL_INFO = {
    "propagation": "free_space",
    "terrain_modeled": False,
    "traffic_modeled": False,
    "note": "Optimistic upper bound; not a delivery guarantee.",
}

TERRAIN_MODEL_INFO = {
    "propagation": "free_space+bullington",
    "terrain_modeled": True,
    "traffic_modeled": False,
    "note": "SRTM terrain with Bullington multiple-edge diffraction; optimistic upper bound.",
}


@dataclass(frozen=True, slots=True)
class SimulationResult:
    """Derived links, mutual-link clusters, and per-source reachability."""

    links: tuple[Link, ...]
    clusters: tuple[tuple[str, ...], ...]
    reachability: dict[str, dict[str, int]]
    elevations: dict[str, float] = field(default_factory=dict)
    model: dict[str, object] = field(default_factory=lambda: dict(MODEL_INFO))


def compute_links(
    nodes: Sequence[Node],
    frequency_mhz: float,
    terrain: ElevationProvider | None = None,
    elevations: dict[str, float] | None = None,
) -> tuple[Link, ...]:
    """Compute one directed link for every ordered pair of distinct nodes.

    With a terrain provider, each unordered pair is sampled once and the same
    diffraction loss applies to both directions. Asymmetry comes only from
    differing transmit power, antenna gain, receiver sensitivity, or antenna
    height of the two endpoints.
    """
    if terrain is not None and elevations is None:
        elevations = resolve_node_elevations(nodes, terrain)

    pair_loss: dict[tuple[str, str], float] = {}
    if terrain is not None and elevations is not None:
        for index, first in enumerate(nodes):
            for second in nodes[index + 1 :]:
                profile = terrain_profile(
                    first.lat,
                    first.lon,
                    second.lat,
                    second.lon,
                    frequency_mhz,
                    terrain,
                    elevations[first.id] + first.antenna_height_m,
                    elevations[second.id] + second.antenna_height_m,
                )
                pair_loss[tuple(sorted((first.id, second.id)))] = profile.loss_db

    links: list[Link] = []
    for tx in nodes:
        for rx in nodes:
            if tx.id == rx.id:
                continue
            distance_m = haversine_m(tx.lat, tx.lon, rx.lat, rx.lon)
            terrain_loss_db = pair_loss.get(tuple(sorted((tx.id, rx.id))), 0.0)
            path_loss_db = fspl_db(distance_m, frequency_mhz) + terrain_loss_db
            rx_power_dbm = (
                tx.tx_power_dbm
                + tx.antenna_gain_dbi
                - path_loss_db
                + rx.antenna_gain_dbi
            )
            margin_db = rx_power_dbm - rx.rx_sensitivity_dbm
            links.append(
                Link(
                    tx=tx.id,
                    rx=rx.id,
                    distance_m=distance_m,
                    path_loss_db=path_loss_db,
                    rx_power_dbm=rx_power_dbm,
                    margin_db=margin_db,
                    terrain_loss_db=terrain_loss_db,
                )
            )
    links.sort(key=lambda link: (link.tx, link.rx))
    return tuple(links)


def reachable_within(
    links: Sequence[Link],
    source_id: str,
    hop_limit: int,
    node_ids: Sequence[str] | None = None,
) -> dict[str, int]:
    """Destinations reachable from ``source_id`` and their minimum relay count.

    The hop limit is a relay budget: a path may use at most ``hop_limit + 1``
    edges, and a directly connected destination needs zero relays. When
    ``node_ids`` is omitted, nodes are inferred from the link endpoints.
    """
    if node_ids is None:
        known = {link.tx for link in links} | {link.rx for link in links}
    else:
        known = set(node_ids)
    if source_id not in known:
        raise ValueError(f"unknown source node {source_id!r}")

    adjacency: dict[str, list[str]] = {node_id: [] for node_id in known}
    for link in links:
        if link.connected:
            adjacency[link.tx].append(link.rx)

    depths = {source_id: 0}
    queue = deque([source_id])
    while queue:
        current = queue.popleft()
        depth = depths[current]
        if depth >= hop_limit + 1:
            continue
        for neighbor in adjacency[current]:
            if neighbor not in depths:
                depths[neighbor] = depth + 1
                queue.append(neighbor)

    return {
        node_id: depth - 1
        for node_id, depth in depths.items()
        if node_id != source_id
    }


def mutual_clusters(
    node_ids: Sequence[str], links: Sequence[Link]
) -> tuple[tuple[str, ...], ...]:
    """Connected components over links that are connected in both directions.

    Isolated nodes form singleton clusters. Nodes inside a cluster are sorted
    alphabetically; clusters are ordered by descending size, then first id.
    """
    mutual: dict[str, set[str]] = {node_id: set() for node_id in node_ids}
    directed: dict[tuple[str, str], bool] = {
        (link.tx, link.rx): link.connected for link in links
    }
    for (tx, rx), connected in directed.items():
        if connected and directed.get((rx, tx), False):
            mutual[tx].add(rx)
            mutual[rx].add(tx)

    seen: set[str] = set()
    clusters: list[tuple[str, ...]] = []
    for node_id in node_ids:
        if node_id in seen:
            continue
        component: list[str] = []
        queue = deque([node_id])
        seen.add(node_id)
        while queue:
            current = queue.popleft()
            component.append(current)
            for neighbor in mutual[current]:
                if neighbor not in seen:
                    seen.add(neighbor)
                    queue.append(neighbor)
        clusters.append(tuple(sorted(component)))

    clusters.sort(key=lambda cluster: (-len(cluster), cluster[0]))
    return tuple(clusters)


def simulate(
    scenario: Scenario, terrain: ElevationProvider | None = None
) -> SimulationResult:
    """Run the full slice: links, clusters, and reachability per source.

    Without a terrain provider the model stays free-space only.
    """
    node_ids = [node.id for node in scenario.nodes]
    elevations = (
        resolve_node_elevations(scenario.nodes, terrain)
        if terrain is not None
        else {}
    )
    links = compute_links(
        scenario.nodes,
        scenario.radio.frequency_mhz,
        terrain=terrain,
        elevations=elevations if terrain is not None else None,
    )
    reachability = {
        node_id: reachable_within(
            links, node_id, scenario.hop_limit, node_ids=node_ids
        )
        for node_id in node_ids
    }
    clusters = mutual_clusters(node_ids, links)
    return SimulationResult(
        links=links,
        clusters=clusters,
        reachability=reachability,
        elevations=dict(elevations),
        model=dict(TERRAIN_MODEL_INFO if terrain is not None else MODEL_INFO),
    )
