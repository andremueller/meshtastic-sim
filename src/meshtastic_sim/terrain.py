"""Terrain elevation lookup and terrain-aware path loss.

Elevations come from an :class:`ElevationProvider`. The default web/CLI path
uses cached 1-arcsecond SRTM tiles; an OpenTopoData client is available as a
fallback. Path loss adds Bullington multiple-edge diffraction over the sampled
terrain profile, including Earth curvature (4/3 Earth radius).
"""

from __future__ import annotations

import json
import math
import os
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from pathlib import Path

from .geo import EARTH_RADIUS_M, haversine_m, interpolate_great_circle
from .models import Node
from .propagation import SPEED_OF_LIGHT_M_S

EARTH_RADIUS_FACTOR = 4.0 / 3.0
MAX_REQUEST_POINTS = 100
DEFAULT_DATASET = "srtm30m"
DEFAULT_CACHE_PATH = Path(
    os.environ.get(
        "MESHTASTIC_SIM_CACHE",
        str(Path.home() / ".cache" / "meshtastic-sim" / "elevation.json"),
    )
)


class TerrainError(RuntimeError):
    """Elevation data could not be obtained."""


class ElevationProvider:
    """Interface returning ground elevation in meters for (lat, lon) points."""

    def elevations(self, points: Sequence[tuple[float, float]]) -> list[float]:
        raise NotImplementedError


class CallableElevationProvider(ElevationProvider):
    """In-memory provider backed by a function, used for tests and offline demos."""

    def __init__(self, function: Callable[[float, float], float]) -> None:
        self._function = function

    def elevations(self, points: Sequence[tuple[float, float]]) -> list[float]:
        return [float(self._function(lat, lon)) for lat, lon in points]


def _cache_key(dataset: str, lat: float, lon: float) -> str:
    return f"{dataset}|{lat:.4f},{lon:.4f}"


class OpenTopoDataProvider(ElevationProvider):
    """OpenTopoData client with a JSON disk cache and request rate limiting."""

    def __init__(
        self,
        dataset: str = DEFAULT_DATASET,
        cache_path: str | Path | None = None,
        *,
        base_url: str = "https://api.opentopodata.org/v1",
        timeout: float = 30.0,
        min_interval: float = 1.05,
        retries: int = 3,
    ) -> None:
        self.dataset = dataset
        self.cache_path = Path(cache_path) if cache_path is not None else DEFAULT_CACHE_PATH
        self.base_url = base_url.rstrip("/")
        self.timeout = timeout
        self.min_interval = min_interval
        self.retries = retries
        self._lock = threading.Lock()
        self._last_request = 0.0
        self._cache: dict[str, float] = self._load_cache()

    def _load_cache(self) -> dict[str, float]:
        try:
            raw = json.loads(self.cache_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            return {}
        if not isinstance(raw, dict):
            return {}
        return {str(key): float(value) for key, value in raw.items() if isinstance(value, (int, float))}

    def _save_cache(self) -> None:
        try:
            self.cache_path.parent.mkdir(parents=True, exist_ok=True)
            temporary = self.cache_path.with_suffix(".tmp")
            temporary.write_text(json.dumps(self._cache), encoding="utf-8")
            temporary.replace(self.cache_path)
        except OSError:
            # A cache write failure must not discard successfully fetched data.
            pass

    def elevations(self, points: Sequence[tuple[float, float]]) -> list[float]:
        if not points:
            return []
        keys = [_cache_key(self.dataset, lat, lon) for lat, lon in points]
        with self._lock:
            missing = []
            seen = set()
            for key, point in zip(keys, points):
                if key not in self._cache and key not in seen:
                    seen.add(key)
                    missing.append((key, point))

        for start in range(0, len(missing), MAX_REQUEST_POINTS):
            chunk = missing[start : start + MAX_REQUEST_POINTS]
            values = self._fetch([point for _, point in chunk])
            with self._lock:
                for (key, _), value in zip(chunk, values):
                    self._cache[key] = value
            self._save_cache()

        with self._lock:
            return [self._cache[key] for key in keys]

    def _fetch(self, points: Sequence[tuple[float, float]]) -> list[float]:
        locations = "|".join(f"{lat:.6f},{lon:.6f}" for lat, lon in points)
        url = (
            f"{self.base_url}/{self.dataset}?locations="
            + urllib.parse.quote(locations, safe=",|")
        )
        request = urllib.request.Request(
            url, headers={"User-Agent": "meshtastic-sim/0.1 (terrain planning)"}
        )

        last_error: Exception | None = None
        for attempt in range(self.retries):
            with self._lock:
                wait = self.min_interval - (time.monotonic() - self._last_request)
            if wait > 0:
                time.sleep(wait)
            try:
                with urllib.request.urlopen(request, timeout=self.timeout) as response:
                    payload = json.load(response)
            except (urllib.error.URLError, TimeoutError, json.JSONDecodeError) as exc:
                last_error = exc
            else:
                if payload.get("status") != "OK":
                    last_error = TerrainError(
                        f"elevation service returned status {payload.get('status')!r}"
                    )
                else:
                    results = payload.get("results", [])
                    if len(results) != len(points):
                        raise TerrainError(
                            f"elevation service returned {len(results)} results "
                            f"for {len(points)} points"
                        )
                    values = []
                    for result in results:
                        elevation = result.get("elevation")
                        values.append(float(elevation) if elevation is not None else 0.0)
                    return values
            with self._lock:
                self._last_request = time.monotonic()
            if attempt < self.retries - 1:
                time.sleep(1.5 * (attempt + 1))

        raise TerrainError(f"elevation lookup failed: {last_error}")


@dataclass(frozen=True, slots=True)
class TerrainSample:
    """One point of a terrain profile."""

    distance_m: float
    latitude: float
    longitude: float
    elevation_m: float
    effective_elevation_m: float
    line_height_m: float
    clearance_m: float
    fresnel_v: float | None
    fresnel_radius_m: float = 0.0


@dataclass(frozen=True, slots=True)
class TerrainProfile:
    """Terrain profile and derived diffraction loss for one link."""

    distance_m: float
    samples: tuple[TerrainSample, ...]
    loss_db: float
    max_v: float | None
    obstructed: bool
    obstruction_index: int | None
    single_edge_loss_db: float = 0.0


def knife_edge_loss_db(v: float) -> float:
    """ITU-R P.526 single knife-edge diffraction loss in dB."""
    if v <= -0.78:
        return 0.0
    return 6.9 + 20.0 * math.log10(math.sqrt((v - 0.1) ** 2 + 1.0) + v - 0.1)


def sample_count(distance_m: float, spacing_m: float = 500.0, maximum: int = 100) -> int:
    """Number of profile samples, capped so one API request suffices."""
    if distance_m <= 0:
        return 2
    return max(2, min(maximum, int(distance_m / spacing_m) + 1))


def analyze_terrain(
    points: Sequence[tuple[float, float]],
    elevations: Sequence[float],
    frequency_mhz: float,
    start_height_m: float,
    end_height_m: float,
    *,
    earth_radius_factor: float = EARTH_RADIUS_FACTOR,
) -> TerrainProfile:
    """Compute a terrain profile and multiple-edge diffraction loss.

    ``start_height_m`` and ``end_height_m`` are absolute antenna elevations.
    Terrain elevation is raised by the Earth-curvature bulge. A single-edge
    Fresnel parameter is computed for every sample, and a Bullington
    equivalent edge combines the two dominant obstacles; the larger of the
    single-edge and equivalent-edge losses is used.
    """
    if len(points) != len(elevations):
        raise ValueError("points and elevations must have the same length")
    if len(points) < 2:
        raise ValueError("a terrain profile needs at least two points")

    distances = [0.0]
    for (lat1, lon1), (lat2, lon2) in zip(points, points[1:]):
        distances.append(distances[-1] + haversine_m(lat1, lon1, lat2, lon2))
    total = distances[-1]

    wavelength = SPEED_OF_LIGHT_M_S / (frequency_mhz * 1e6)
    max_v: float | None = None
    obstruction_index: int | None = None
    samples: list[TerrainSample] = []

    for index, ((lat, lon), elevation) in enumerate(zip(points, elevations)):
        distance = distances[index]
        fraction = distance / total if total > 0 else 0.0
        bulge = (
            (distance * (total - distance))
            / (2.0 * earth_radius_factor * EARTH_RADIUS_M)
            if total > 0
            else 0.0
        )
        effective = elevation + bulge
        line = start_height_m + (end_height_m - start_height_m) * fraction
        clearance = line - effective

        fresnel_v: float | None = None
        fresnel_radius = 0.0
        if 0 < index < len(points) - 1 and total > 0:
            d1 = distance
            d2 = total - distance
            if d1 > 0 and d2 > 0:
                factor = math.sqrt(2.0 / wavelength * (1.0 / d1 + 1.0 / d2))
                fresnel_v = -clearance * factor
                fresnel_radius = math.sqrt(wavelength * d1 * d2 / total)
                if max_v is None or fresnel_v > max_v:
                    max_v = fresnel_v
                    obstruction_index = index

        samples.append(
            TerrainSample(
                distance_m=distance,
                latitude=lat,
                longitude=lon,
                elevation_m=elevation,
                effective_elevation_m=effective,
                line_height_m=line,
                clearance_m=clearance,
                fresnel_v=fresnel_v,
                fresnel_radius_m=fresnel_radius,
            )
        )

    single_edge_loss = knife_edge_loss_db(max_v) if max_v is not None else 0.0
    if max_v is None or max_v <= -0.78:
        loss = 0.0
    else:
        loss = max(
            single_edge_loss, _bullington_loss(samples, total, wavelength)
        )
    return TerrainProfile(
        distance_m=total,
        samples=tuple(samples),
        loss_db=loss,
        max_v=max_v,
        obstructed=max_v is not None and max_v > 0.0,
        obstruction_index=obstruction_index,
        single_edge_loss_db=single_edge_loss,
    )


def _bullington_loss(
    samples: Sequence[TerrainSample], total: float, wavelength: float
) -> float:
    """Bullington equivalent-edge loss from the two dominant obstacles.

    The obstacle with the steepest angle from each terminal defines a ray; the
    intersection of both rays yields an equivalent knife edge. The method is
    stable for smooth Earth-curvature profiles where recursive Deygout
    over-counts edges.
    """
    interior = [
        sample
        for sample in samples[1:-1]
        if sample.distance_m > 0 and total - sample.distance_m > 0
    ]
    if not interior:
        return 0.0

    start = samples[0].line_height_m
    end = samples[-1].line_height_m

    def angle_from_start(sample: TerrainSample) -> float:
        return (sample.effective_elevation_m - start) / sample.distance_m

    def angle_from_end(sample: TerrainSample) -> float:
        return (sample.effective_elevation_m - end) / (total - sample.distance_m)

    left = max(interior, key=angle_from_start)
    right = max(interior, key=angle_from_end)
    if left is right:
        return knife_edge_loss_db(
            left.fresnel_v if left.fresnel_v is not None else -1.0
        )

    slope_left = (left.effective_elevation_m - start) / left.distance_m
    slope_right = -(right.effective_elevation_m - end) / (total - right.distance_m)
    denominator = slope_left - slope_right
    if abs(denominator) < 1e-12:
        return 0.0

    distance = (end - slope_right * total - start) / denominator
    if not 0 < distance < total:
        return 0.0

    equivalent_height = start + slope_left * distance
    direct_line = start + (end - start) * (distance / total)
    factor = math.sqrt(2.0 / wavelength * (1.0 / distance + 1.0 / (total - distance)))
    v = -(direct_line - equivalent_height) * factor
    return knife_edge_loss_db(v)


def terrain_profile(
    lat1: float,
    lon1: float,
    lat2: float,
    lon2: float,
    frequency_mhz: float,
    provider: ElevationProvider,
    start_height_m: float,
    end_height_m: float,
    *,
    spacing_m: float = 500.0,
) -> TerrainProfile:
    """Sample and analyse the terrain profile between two coordinates."""
    distance = haversine_m(lat1, lon1, lat2, lon2)
    points = interpolate_great_circle(
        lat1, lon1, lat2, lon2, sample_count(distance, spacing_m)
    )
    elevations = provider.elevations(points)
    return analyze_terrain(
        points, elevations, frequency_mhz, start_height_m, end_height_m
    )


def resolve_node_elevations(
    nodes: Sequence[Node], provider: ElevationProvider
) -> dict[str, float]:
    """Ground elevation per node, fetching only nodes without a known value."""
    resolved: dict[str, float] = {}
    pending: list[Node] = []
    for node in nodes:
        if node.elevation_m is not None:
            resolved[node.id] = node.elevation_m
        else:
            pending.append(node)
    if pending:
        values = provider.elevations([(node.lat, node.lon) for node in pending])
        for node, value in zip(pending, values):
            resolved[node.id] = value
    return resolved
