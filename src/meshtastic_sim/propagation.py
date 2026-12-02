"""Propagation model: free-space path loss only."""

from __future__ import annotations

import math

SPEED_OF_LIGHT_M_S = 299_792_458.0
MIN_DISTANCE_M = 1.0


def fspl_db(distance_m: float, frequency_mhz: float) -> float:
    """Free-space path loss in dB.

    Distances below ``MIN_DISTANCE_M`` are clamped to 1 m so coincident nodes
    do not produce ``log10(0)``. There is no empirical attenuation, terrain,
    or Fresnel-zone term.
    """
    distance_m = max(distance_m, MIN_DISTANCE_M)
    return 20.0 * math.log10(
        4.0 * math.pi * distance_m * frequency_mhz * 1e6 / SPEED_OF_LIGHT_M_S
    )
