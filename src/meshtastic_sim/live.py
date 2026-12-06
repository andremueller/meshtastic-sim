"""Live public Meshtastic nodes from the MeshMap API.

The feed is a public snapshot of nodes heard over MQTT. Positions are stored
as integer ten-millionths of a degree and are converted to decimal degrees
here. The snapshot is cached so map panning does not refetch the full list.
"""

from __future__ import annotations

import gzip
import json
import math
import threading
import time
import urllib.error
import urllib.request
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone

DEFAULT_URL = "https://meshtastic.liamcottle.net/api/v1/nodes"
SOURCE_NAME = "meshtastic.liamcottle.net (public MeshMap)"
COORDINATE_SCALE = 10_000_000.0


@dataclass(frozen=True, slots=True)
class LiveNode:
    """A real Meshtastic node reported by the public feed."""

    id: str
    name: str
    short_name: str | None
    lat: float
    lon: float
    altitude_m: float | None
    role: str | None
    hardware: str | None
    last_heard: str | None
    position_updated_at: str | None

    def as_dict(self) -> dict:
        return {
            "id": self.id,
            "name": self.name,
            "short_name": self.short_name,
            "lat": self.lat,
            "lon": self.lon,
            "altitude_m": self.altitude_m,
            "role": self.role,
            "hardware": self.hardware,
            "last_heard": self.last_heard,
            "position_updated_at": self.position_updated_at,
        }


def _parse_timestamp(value: object) -> datetime | None:
    if not isinstance(value, str) or not value:
        return None
    try:
        return datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None


def _coordinate(value: object, limit: float) -> float | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    number = float(value) / COORDINATE_SCALE
    if not math.isfinite(number) or abs(number) > limit:
        return None
    return number


def parse_nodes(
    payload: object,
    *,
    max_age_hours: float = 24.0,
    now: datetime | None = None,
) -> list[LiveNode]:
    """Convert a MeshMap API payload into positioned, recently heard nodes."""
    if not isinstance(payload, dict):
        return []
    raw_nodes = payload.get("nodes")
    if not isinstance(raw_nodes, list):
        return []

    now = now or datetime.now(timezone.utc)
    cutoff = now - timedelta(hours=max_age_hours) if max_age_hours > 0 else None
    parsed: list[tuple[datetime | None, LiveNode]] = []

    for entry in raw_nodes:
        if not isinstance(entry, dict):
            continue
        lat = _coordinate(entry.get("latitude"), 90.0)
        lon = _coordinate(entry.get("longitude"), 180.0)
        if lat is None or lon is None:
            continue

        updated = _parse_timestamp(entry.get("updated_at"))
        if cutoff is not None and (updated is None or updated < cutoff):
            continue

        node_id = entry.get("node_id_hex") or entry.get("node_id") or entry.get("id")
        if not isinstance(node_id, str) or not node_id:
            continue
        name = entry.get("long_name") or entry.get("short_name") or node_id
        altitude = entry.get("altitude")
        if isinstance(altitude, bool) or not isinstance(altitude, (int, float)):
            altitude = None

        parsed.append(
            (
                updated,
                LiveNode(
                    id=node_id,
                    name=str(name),
                    short_name=(
                        str(entry["short_name"])
                        if isinstance(entry.get("short_name"), str)
                        else None
                    ),
                    lat=lat,
                    lon=lon,
                    altitude_m=float(altitude) if altitude is not None else None,
                    role=(
                        str(entry["role_name"])
                        if isinstance(entry.get("role_name"), str)
                        else None
                    ),
                    hardware=(
                        str(entry["hardware_model_name"])
                        if isinstance(entry.get("hardware_model_name"), str)
                        else None
                    ),
                    last_heard=(
                        entry["updated_at"]
                        if isinstance(entry.get("updated_at"), str)
                        else None
                    ),
                    position_updated_at=(
                        entry["position_updated_at"]
                        if isinstance(entry.get("position_updated_at"), str)
                        else None
                    ),
                ),
            )
        )

    parsed.sort(
        key=lambda item: item[0] or datetime.min.replace(tzinfo=timezone.utc),
        reverse=True,
    )
    return [node for _, node in parsed]


class PublicNodeFeed:
    """Cached client for the public MeshMap node API."""

    def __init__(
        self,
        url: str = DEFAULT_URL,
        *,
        max_age_hours: float = 168.0,
        refresh_seconds: float = 300.0,
        timeout: float = 60.0,
        max_nodes: int = 30_000,
    ) -> None:
        self.url = url
        self.max_age_hours = max_age_hours
        self.refresh_seconds = refresh_seconds
        self.timeout = timeout
        self.max_nodes = max_nodes
        self._lock = threading.Lock()
        self._nodes: list[LiveNode] = []
        self._etag: str | None = None
        self._last_attempt = 0.0
        self._fetched_at: str | None = None
        self._error: str | None = None

    def snapshot(self, *, force: bool = False) -> tuple[list[LiveNode], dict]:
        """Return cached nodes and metadata, refreshing when due."""
        with self._lock:
            now = time.monotonic()
            due = (
                force
                or self._last_attempt == 0.0
                or now - self._last_attempt >= self.refresh_seconds
            )
            if due:
                self._last_attempt = now
                self._refresh()
            return list(self._nodes), self._metadata()

    def _metadata(self) -> dict:
        return {
            "source": SOURCE_NAME,
            "url": self.url,
            "fetched_at": self._fetched_at,
            "count": len(self._nodes),
            "max_age_hours": self.max_age_hours,
            "error": self._error,
        }

    def _refresh(self) -> None:
        headers = {
            "User-Agent": "meshtastic-sim/0.1 (local terrain planner)",
            "Accept-Encoding": "gzip",
        }
        if self._etag:
            headers["If-None-Match"] = self._etag
        request = urllib.request.Request(self.url, headers=headers)
        try:
            with urllib.request.urlopen(request, timeout=self.timeout) as response:
                body = response.read()
                encoding = response.headers.get("Content-Encoding", "").lower()
                if encoding == "gzip":
                    body = gzip.decompress(body)
                etag = response.headers.get("ETag")
        except urllib.error.HTTPError as exc:
            if exc.code == 304:
                self._error = None
                return
            self._error = f"public node feed: HTTP {exc.code}"
            return
        except (urllib.error.URLError, TimeoutError, OSError) as exc:
            self._error = f"public node feed: {exc}"
            return

        try:
            payload = json.loads(body)
        except (json.JSONDecodeError, UnicodeDecodeError) as exc:
            self._error = f"public node feed: invalid JSON ({exc})"
            return

        nodes = parse_nodes(payload, max_age_hours=self.max_age_hours)
        self._nodes = nodes[: self.max_nodes]
        self._etag = etag
        self._fetched_at = datetime.now(timezone.utc).isoformat()
        self._error = None
