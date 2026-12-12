"""Gun Scaler: resize parts of a design by a common factor.

Follows the original's Gun Scaler (FUN_00422900). Each option scales a group of
dimensions; quantities that depend on them come "along for the ride":

- barrel length: barrel length
- barrel bore: bore diameter and the reservoir's inner diameter
- valve seat: seat diameter and piston diameter (x k), flow area (x k^2),
  piston mass, pilot volume and dead volume (x k^3)
- reservoir length: reservoir length
- reservoir OD: reservoir outer diameter

Values set to be calculated automatically are recalculated afterwards, so they
follow the scaled dimensions.
"""

from dataclasses import replace
from enum import Enum

from ggdt.model import GunSpec, Settings, apply_automation


class ScaleItem(Enum):
    BARREL_LENGTH = "Barrel length"
    BARREL_BORE = "Barrel bore (and reservoir ID)"
    VALVE_SEAT = "Valve seat (flow, piston, pilot and dead volume)"
    RESERVOIR_LENGTH = "Reservoir length"
    RESERVOIR_OD = "Reservoir OD"


def scale(spec: GunSpec, settings: Settings, factor: float, items: set[ScaleItem]) -> GunSpec:
    """Return a copy of spec with the chosen items scaled by factor."""
    if factor <= 0:
        raise ValueError("The scale factor must be greater than zero.")
    k = factor
    s = replace(spec)
    if ScaleItem.RESERVOIR_OD in items:
        s.reservoir_outer_diameter *= k
    if ScaleItem.RESERVOIR_LENGTH in items:
        s.reservoir_length *= k
    if ScaleItem.VALVE_SEAT in items:
        s.valve_seat_diameter *= k
        s.valve_flow_area *= k * k
        s.piston_diameter *= k
        s.piston_mass *= k ** 3
        s.pilot_volume *= k ** 3
        s.dead_volume *= k ** 3
    if ScaleItem.BARREL_BORE in items:
        s.bore_diameter *= k
        s.reservoir_inner_diameter *= k
    if ScaleItem.BARREL_LENGTH in items:
        s.barrel_length *= k
    return apply_automation(s, settings)
