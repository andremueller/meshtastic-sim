"""Tests for the local SRTM tile provider using synthetic HGT data."""

import struct
import tempfile
import unittest
from pathlib import Path

from meshtastic_sim.srtm import SrtmTileProvider, tile_name, tile_url
from meshtastic_sim.terrain import TerrainError


def write_tile(path: Path, side: int = 11) -> None:
    values = [row * 100 + column for row in range(side) for column in range(side)]
    path.write_bytes(struct.pack(f">{len(values)}h", *values))


class TileNameTests(unittest.TestCase):
    def test_names(self):
        self.assertEqual(tile_name(47, 9), "N47E009")
        self.assertEqual(tile_name(-1, -1), "S01W001")
        self.assertEqual(tile_name(0, 0), "N00E000")

    def test_url(self):
        self.assertEqual(
            tile_url("N47E009", "https://example.test/skadi"),
            "https://example.test/skadi/N47/N47E009.hgt.gz",
        )


class SrtmProviderTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.cache = Path(self._tmp.name)
        write_tile(self.cache / "N47E009.hgt")

    def provider(self, **kwargs) -> SrtmTileProvider:
        provider = SrtmTileProvider(cache_dir=self.cache, **kwargs)
        self.addCleanup(provider.close)
        return provider

    def test_bilinear_sample(self):
        provider = self.provider()
        values = provider.elevations([(47.95, 9.05)])

        self.assertAlmostEqual(values[0], 50.5, delta=1e-6)

    def test_exact_grid_point(self):
        provider = self.provider()
        values = provider.elevations([(47.9, 9.1)])

        self.assertAlmostEqual(values[0], 101.0, delta=1e-6)

    def test_empty_request(self):
        provider = self.provider()
        self.assertEqual(provider.elevations([]), [])

    def test_tiles_are_reused(self):
        provider = self.provider()
        provider.elevations([(47.1, 9.1), (47.2, 9.2)])
        self.assertEqual(len(provider._tiles), 1)

    def test_missing_tile_download_failure(self):
        provider = self.provider(base_url="http://127.0.0.1:9", timeout=2)
        with self.assertRaises(TerrainError):
            provider.elevations([(10.5, 10.5)])


if __name__ == "__main__":
    unittest.main()
