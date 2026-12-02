"""Local SRTM HGT tiles downloaded from AWS Open Data (Skadi).

Tiles are lazily fetched, decompressed into a local cache, memory-mapped, and
sampled bilinearly. No third-party libraries are required.
"""

from __future__ import annotations

import gzip
import math
import mmap
import os
import shutil
import threading
import urllib.error
import urllib.request
from collections.abc import Sequence
from pathlib import Path

from .terrain import ElevationProvider, TerrainError

DEFAULT_BASE_URL = "https://s3.amazonaws.com/elevation-tiles-prod/skadi"
DEFAULT_CACHE_DIR = Path(
    os.environ.get(
        "MESHTASTIC_SIM_DEM_CACHE",
        str(Path.home() / ".cache" / "meshtastic-sim" / "srtm"),
    )
)
VOID_VALUE = -32768


def tile_name(lat_floor: int, lon_floor: int) -> str:
    """Return the SRTM tile identifier, e.g. ``N47E009``."""
    latitude = f"{'N' if lat_floor >= 0 else 'S'}{abs(lat_floor):02d}"
    longitude = f"{'E' if lon_floor >= 0 else 'W'}{abs(lon_floor):03d}"
    return f"{latitude}{longitude}"


def tile_url(name: str, base_url: str = DEFAULT_BASE_URL) -> str:
    """Return the Skadi download URL for a tile identifier."""
    return f"{base_url.rstrip('/')}/{name[:3]}/{name}.hgt.gz"


class _Tile:
    """A memory-mapped SRTM height tile."""

    def __init__(self, path: Path, lat_floor: int, lon_floor: int) -> None:
        self.path = path
        self.lat_floor = lat_floor
        self.lon_floor = lon_floor
        self._file = path.open("rb")
        try:
            size = os.fstat(self._file.fileno()).st_size
            if size < 8 or size % 2:
                raise TerrainError(f"invalid SRTM tile {path.name}")
            samples = size // 2
            side = int(round(math.sqrt(samples)))
            if side * side != samples or side < 2:
                raise TerrainError(f"invalid SRTM tile {path.name}")
            self.side = side
            self.scale = side - 1
            self._map = mmap.mmap(self._file.fileno(), 0, access=mmap.ACCESS_READ)
        except Exception:
            self._file.close()
            raise

    def _raw(self, row: int, column: int) -> float | None:
        row = min(self.scale, max(0, row))
        column = min(self.scale, max(0, column))
        offset = 2 * (row * self.side + column)
        value = int.from_bytes(self._map[offset : offset + 2], "big", signed=True)
        if value == VOID_VALUE:
            return None
        return float(value)

    def sample(self, lat: float, lon: float) -> float:
        """Bilinearly interpolated ground elevation in meters."""
        y = (self.lat_floor + 1 - lat) * self.scale
        x = (lon - self.lon_floor) * self.scale
        y = min(float(self.scale), max(0.0, y))
        x = min(float(self.scale), max(0.0, x))
        y0 = min(self.scale - 1, int(y))
        x0 = min(self.scale - 1, int(x))
        fy = y - y0
        fx = x - x0

        weighted = 0.0
        weight_sum = 0.0
        for row, column, weight in (
            (y0, x0, (1 - fy) * (1 - fx)),
            (y0, x0 + 1, (1 - fy) * fx),
            (y0 + 1, x0, fy * (1 - fx)),
            (y0 + 1, x0 + 1, fy * fx),
        ):
            if weight <= 0:
                continue
            value = self._raw(row, column)
            if value is None:
                continue
            weighted += value * weight
            weight_sum += weight
        if weight_sum == 0:
            return 0.0
        return weighted / weight_sum

    def close(self) -> None:
        self._map.close()
        self._file.close()


class SrtmTileProvider(ElevationProvider):
    """Elevation provider backed by cached 1-arcsecond SRTM tiles."""

    def __init__(
        self,
        cache_dir: str | Path | None = None,
        base_url: str = DEFAULT_BASE_URL,
        *,
        timeout: float = 120.0,
    ) -> None:
        self.cache_dir = Path(cache_dir) if cache_dir is not None else DEFAULT_CACHE_DIR
        self.base_url = base_url
        self.timeout = timeout
        self._tiles: dict[tuple[int, int], _Tile] = {}
        self._lock = threading.Lock()

    def elevations(self, points: Sequence[tuple[float, float]]) -> list[float]:
        if not points:
            return []
        return [self._tile_for(lat, lon).sample(lat, lon) for lat, lon in points]

    def close(self) -> None:
        """Close all memory-mapped tiles."""
        with self._lock:
            for tile in self._tiles.values():
                tile.close()
            self._tiles.clear()

    def _tile_for(self, lat: float, lon: float) -> _Tile:
        lat_floor = math.floor(lat)
        lon_floor = math.floor(lon)
        key = (lat_floor, lon_floor)
        with self._lock:
            tile = self._tiles.get(key)
            if tile is not None:
                return tile
            name = tile_name(lat_floor, lon_floor)
            path = self.cache_dir / f"{name}.hgt"
            if not path.exists():
                self._download(name, path)
            tile = _Tile(path, lat_floor, lon_floor)
            self._tiles[key] = tile
            return tile

    def _download(self, name: str, path: Path) -> None:
        url = tile_url(name, self.base_url)
        self.cache_dir.mkdir(parents=True, exist_ok=True)
        compressed = path.with_name(path.name + ".part.gz")
        temporary = path.with_name(path.name + ".part")
        request = urllib.request.Request(
            url, headers={"User-Agent": "meshtastic-sim/0.1 (local terrain planner)"}
        )
        try:
            with urllib.request.urlopen(request, timeout=self.timeout) as response:
                with compressed.open("wb") as handle:
                    shutil.copyfileobj(response, handle, length=1 << 20)
        except urllib.error.HTTPError as exc:
            compressed.unlink(missing_ok=True)
            raise TerrainError(
                f"SRTM tile {name} unavailable (HTTP {exc.code}); use the API source"
            ) from exc
        except (urllib.error.URLError, TimeoutError, OSError) as exc:
            compressed.unlink(missing_ok=True)
            raise TerrainError(f"SRTM tile {name} download failed: {exc}") from exc

        try:
            with gzip.open(compressed, "rb") as source, temporary.open("wb") as target:
                shutil.copyfileobj(source, target, length=1 << 20)
            temporary.replace(path)
        except (OSError, EOFError) as exc:
            raise TerrainError(f"SRTM tile {name} is corrupt: {exc}") from exc
        finally:
            compressed.unlink(missing_ok=True)
            temporary.unlink(missing_ok=True)
