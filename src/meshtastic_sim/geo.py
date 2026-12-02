"""Geographic helpers (great-circle distances only)."""

from __future__ import annotations

import math

EARTH_RADIUS_M = 6_371_000.0


def haversine_m(lat1_deg: float, lon1_deg: float, lat2_deg: float, lon2_deg: float) -> float:
    """Great-circle distance in meters between two WGS84 decimal-degree points.

    No elevation, geoid, or ellipsoid correction is applied.
    """
    lat1 = math.radians(lat1_deg)
    lat2 = math.radians(lat2_deg)
    dlat = lat2 - lat1
    dlon = math.radians(lon2_deg - lon1_deg)
    a = math.sin(dlat / 2.0) ** 2 + math.cos(lat1) * math.cos(lat2) * math.sin(dlon / 2.0) ** 2
    return 2.0 * EARTH_RADIUS_M * math.asin(math.sqrt(min(1.0, a)))


def interpolate_great_circle(
    lat1_deg: float,
    lon1_deg: float,
    lat2_deg: float,
    lon2_deg: float,
    count: int,
) -> list[tuple[float, float]]:
    """Sample ``count`` evenly spaced points along the great-circle arc.

    Endpoints are included. Coincident endpoints yield repeated points.
    """
    if count < 1:
        raise ValueError("count must be at least 1")
    if count == 1:
        return [(lat1_deg, lon1_deg)]

    phi1 = math.radians(lat1_deg)
    phi2 = math.radians(lat2_deg)
    lambda1 = math.radians(lon1_deg)
    lambda2 = math.radians(lon2_deg)
    dlat = phi2 - phi1
    dlon = lambda2 - lambda1
    a = math.sin(dlat / 2.0) ** 2 + math.cos(phi1) * math.cos(phi2) * math.sin(dlon / 2.0) ** 2
    angle = 2.0 * math.asin(math.sqrt(min(1.0, a)))

    if angle < 1e-12:
        return [(lat1_deg, lon1_deg)] * count

    sin_angle = math.sin(angle)
    points = []
    for index in range(count):
        fraction = index / (count - 1)
        weight1 = math.sin((1.0 - fraction) * angle) / sin_angle
        weight2 = math.sin(fraction * angle) / sin_angle
        x = weight1 * math.cos(phi1) * math.cos(lambda1) + weight2 * math.cos(phi2) * math.cos(lambda2)
        y = weight1 * math.cos(phi1) * math.sin(lambda1) + weight2 * math.cos(phi2) * math.sin(lambda2)
        z = weight1 * math.sin(phi1) + weight2 * math.sin(phi2)
        points.append(
            (
                math.degrees(math.atan2(z, math.sqrt(x * x + y * y))),
                math.degrees(math.atan2(y, x)),
            )
        )
    return points
