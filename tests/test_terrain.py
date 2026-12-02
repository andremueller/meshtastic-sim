"""Tests for terrain sampling and diffraction loss."""

import math
import unittest

from meshtastic_sim.geo import haversine_m, interpolate_great_circle
from meshtastic_sim.models import Node
from meshtastic_sim.terrain import (
    CallableElevationProvider,
    analyze_terrain,
    knife_edge_loss_db,
    resolve_node_elevations,
    sample_count,
    terrain_profile,
)


class KnifeEdgeTests(unittest.TestCase):
    def test_clearance_has_no_loss(self):
        self.assertEqual(knife_edge_loss_db(-1.0), 0.0)

    def test_grazing_incurs_about_six_db(self):
        self.assertAlmostEqual(knife_edge_loss_db(0.0), 6.033, places=3)

    def test_positive_fresnel_parameter(self):
        self.assertAlmostEqual(knife_edge_loss_db(1.0), 13.926, places=3)


class InterpolationTests(unittest.TestCase):
    def test_endpoints_and_midpoint(self):
        points = interpolate_great_circle(47.0, 9.0, 48.0, 9.0, 5)

        self.assertEqual(len(points), 5)
        self.assertAlmostEqual(points[0][0], 47.0, places=6)
        self.assertAlmostEqual(points[-1][0], 48.0, places=6)
        self.assertAlmostEqual(points[2][0], 47.5, places=3)

    def test_coincident_points_repeat(self):
        points = interpolate_great_circle(47.0, 9.0, 47.0, 9.0, 3)
        self.assertEqual(points, [(47.0, 9.0)] * 3)

    def test_sample_count_is_capped(self):
        self.assertEqual(sample_count(0.0), 2)
        self.assertEqual(sample_count(10_000.0), 21)
        self.assertEqual(sample_count(1_000_000.0), 100)


class ProfileTests(unittest.TestCase):
    def test_flat_terrain_with_clear_line_has_no_loss(self):
        points = interpolate_great_circle(47.0, 9.0, 47.018, 9.0, 21)
        profile = analyze_terrain(points, [0.0] * 21, 868.0, 10.0, 10.0)

        self.assertEqual(profile.loss_db, 0.0)
        self.assertFalse(profile.obstructed)
        self.assertIsNotNone(profile.max_v)
        self.assertLess(profile.max_v, -0.78)

    def test_ridge_causes_diffraction(self):
        points = interpolate_great_circle(47.0, 9.0, 47.018, 9.0, 21)
        elevations = [0.0] * 21
        elevations[10] = 300.0
        profile = analyze_terrain(points, elevations, 868.0, 10.0, 10.0)

        self.assertTrue(profile.obstructed)
        self.assertGreater(profile.loss_db, 20.0)
        self.assertEqual(profile.obstruction_index, 10)
        self.assertAlmostEqual(profile.loss_db, profile.single_edge_loss_db)

    def test_two_ridges_add_multiple_edge_loss(self):
        points = interpolate_great_circle(47.0, 9.0, 47.027, 9.0, 31)
        elevations = [0.0] * 31
        elevations[10] = 250.0
        elevations[20] = 250.0
        profile = analyze_terrain(points, elevations, 868.0, 10.0, 10.0)

        self.assertGreater(profile.loss_db, profile.single_edge_loss_db)
        self.assertGreater(profile.loss_db, 40.0)

    def test_first_fresnel_radius(self):
        points = interpolate_great_circle(47.0, 9.0, 47.018, 9.0, 21)
        profile = analyze_terrain(points, [0.0] * 21, 868.0, 10.0, 10.0)
        radius = profile.samples[10].fresnel_radius_m

        wavelength = 299_792_458.0 / (868.0 * 1e6)
        expected = math.sqrt(wavelength * 1000.0 * 1000.0 / 2000.0)
        self.assertAlmostEqual(radius, expected, delta=0.5)

    def test_earth_curvature_obstructs_long_sea_path(self):
        points = interpolate_great_circle(47.0, 9.0, 47.9, 9.0, 100)
        profile = analyze_terrain(points, [0.0] * 100, 868.0, 10.0, 10.0)

        self.assertTrue(profile.obstructed)
        self.assertGreater(profile.loss_db, 0.0)

    def test_terrain_profile_uses_provider(self):
        provider = CallableElevationProvider(lambda lat, lon: 0.0)
        profile = terrain_profile(47.0, 9.0, 47.018, 9.0, 868.0, provider, 10.0, 10.0)

        self.assertAlmostEqual(
            profile.distance_m, haversine_m(47.0, 9.0, 47.018, 9.0), delta=1.0
        )
        self.assertEqual(profile.loss_db, 0.0)

class ElevationResolutionTests(unittest.TestCase):
    def test_known_elevations_skip_provider(self):
        calls = []
        provider = CallableElevationProvider(
            lambda lat, lon: calls.append((lat, lon)) or 500.0
        )
        nodes = (
            Node("a", 47.0, 9.0, 20.0, 0.0, elevation_m=400.0),
            Node("b", 47.1, 9.0, 20.0, 0.0),
        )
        resolved = resolve_node_elevations(nodes, provider)

        self.assertEqual(resolved, {"a": 400.0, "b": 500.0})
        self.assertEqual(calls, [(47.1, 9.0)])


if __name__ == "__main__":
    unittest.main()
