"""Place search through Nominatim with caching and request throttling."""

from __future__ import annotations

import json
import math
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass


class GeocodeError(RuntimeError):
    """A place search failed."""


@dataclass(frozen=True, slots=True)
class Place:
    """One geocoding result."""

    name: str
    lat: float
    lon: float
    bounding_box: tuple[float, float, float, float] | None

    def as_dict(self) -> dict:
        return {
            "name": self.name,
            "lat": self.lat,
            "lon": self.lon,
            "bounding_box": list(self.bounding_box) if self.bounding_box else None,
        }


class NominatimGeocoder:
    """Nominatim client honoring the public usage policy.

    Requests are serialized to at most one per ``min_interval`` and repeated
    queries are served from memory. The public service must not be used for
    bulk geocoding; results are cached for the life of the server.
    """

    def __init__(
        self,
        base_url: str = "https://nominatim.openstreetmap.org",
        *,
        timeout: float = 15.0,
        min_interval: float = 1.1,
        language: str = "de",
    ) -> None:
        self.base_url = base_url.rstrip("/")
        self.timeout = timeout
        self.min_interval = min_interval
        self.language = language
        self._lock = threading.Lock()
        self._last_request = 0.0
        self._cache: dict[tuple[str, int], list[Place]] = {}

    def search(self, query: str, limit: int = 5) -> list[Place]:
        """Return up to ``limit`` places matching ``query``."""
        normalized = query.strip()
        if not normalized:
            return []
        limit = max(1, min(limit, 8))
        key = (normalized.casefold(), limit)

        with self._lock:
            if key in self._cache:
                return list(self._cache[key])

        params = urllib.parse.urlencode(
            {
                "format": "jsonv2",
                "q": normalized,
                "limit": limit,
                "accept-language": self.language,
            }
        )
        request = urllib.request.Request(
            f"{self.base_url}/search?{params}",
            headers={"User-Agent": "meshtastic-sim/0.1 (local terrain planner)"},
        )

        with self._lock:
            wait = self.min_interval - (time.monotonic() - self._last_request)
        if wait > 0:
            time.sleep(wait)
        try:
            with urllib.request.urlopen(request, timeout=self.timeout) as response:
                payload = json.load(response)
        except (urllib.error.URLError, TimeoutError, json.JSONDecodeError) as exc:
            raise GeocodeError(f"place search failed: {exc}") from exc
        with self._lock:
            self._last_request = time.monotonic()

        if not isinstance(payload, list):
            raise GeocodeError("place search returned an unexpected response")

        places = []
        for entry in payload:
            place = self._parse(entry)
            if place is not None:
                places.append(place)
        with self._lock:
            self._cache[key] = places
        return list(places)

    @staticmethod
    def _parse(entry: object) -> Place | None:
        if not isinstance(entry, dict):
            return None
        name = entry.get("display_name")
        try:
            lat = float(entry["lat"])
            lon = float(entry["lon"])
        except (KeyError, TypeError, ValueError):
            return None
        if not isinstance(name, str) or not name:
            return None
        if not math.isfinite(lat) or not math.isfinite(lon):
            return None

        box = entry.get("boundingbox")
        bounding_box = None
        if isinstance(box, list) and len(box) == 4:
            try:
                bounding_box = tuple(float(value) for value in box)
            except (TypeError, ValueError):
                bounding_box = None
        return Place(name=name, lat=lat, lon=lon, bounding_box=bounding_box)
