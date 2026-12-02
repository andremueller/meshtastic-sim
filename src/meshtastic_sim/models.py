"""Domain model for the minimal simulation slice."""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class RadioProfile:
    """Radio settings shared by every node in a scenario."""

    frequency_mhz: float


@dataclass(frozen=True, slots=True)
class Node:
    """A node with a WGS84 position and its radio parameters."""

    id: str
    lat: float
    lon: float
    tx_power_dbm: float
    antenna_gain_dbi: float
    rx_sensitivity_dbm: float = -137.0
    elevation_m: float | None = None
    antenna_height_m: float = 0.0


@dataclass(frozen=True, slots=True)
class Scenario:
    """A loaded scenario: radio profile, relay budget, and nodes."""

    radio: RadioProfile
    hop_limit: int
    nodes: tuple[Node, ...]


@dataclass(frozen=True, slots=True)
class Link:
    """A directed link between two nodes.

    ``connected`` is derived from ``margin_db`` so no inconsistent boolean can
    be stored alongside the computed margin.
    """

    tx: str
    rx: str
    distance_m: float
    path_loss_db: float
    rx_power_dbm: float
    margin_db: float
    terrain_loss_db: float = 0.0

    @property
    def connected(self) -> bool:
        """Whether the received power reaches the receiver's sensitivity."""
        return self.margin_db >= 0.0
