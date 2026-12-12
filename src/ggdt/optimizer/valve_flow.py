"""Valve flow calculator: find the valve flow that matches measured shots.

The original's "Cv/Kv/Eff Calculator" (frmCv, FUN_00425b30). You enter up to
ten measurements of reservoir pressure and the muzzle velocity it gave (for
example from a chronograph). For each one, the calculator finds the effective
valve flow area that makes the simulated muzzle velocity match, with the rest
of the design unchanged. The average is a calibrated valve flow for the design.

The original bisected between zero and the seat area until the velocity matched
to about 1 m/s or ft/s, and left the last row's pressure in the design. Here each
row is solved with Brent's method to a relative tolerance of 1e-4, and the
design's own pressure is not changed. A measurement that no flow can reproduce
(the velocity is above what a fully open seat gives, for example) is reported
instead of being given a meaningless value.
"""

from dataclasses import dataclass, replace

from scipy.optimize import brentq

from ggdt.core.simulation import simulate
from ggdt.model import GunSpec, Settings, apply_automation, circle_area, to_design, validate

RELATIVE_TOLERANCE = 1e-4
SMALLEST_FLOW_FRACTION = 1e-4  # of the seat area, the lower search limit
MATCH_TOLERANCE = 0.01         # a solution must reproduce the velocity to 1 %


@dataclass
class Measurement:
    pressure: float   # Pa gauge
    velocity: float   # m/s


@dataclass
class FlowFit:
    measurement: Measurement
    flow_area: float | None  # m^2; None when no flow reproduces the measurement
    note: str = ""


@dataclass
class FlowCalibration:
    fits: list[FlowFit]

    @property
    def average_flow_area(self) -> float | None:
        areas = [f.flow_area for f in self.fits if f.flow_area is not None]
        return sum(areas) / len(areas) if areas else None


def _muzzle_velocity(spec: GunSpec, settings: Settings) -> float:
    shot = simulate(to_design(spec, settings))
    if shot.projectile_position[-1] <= spec.barrel_length:
        return 0.0  # never left the barrel
    return shot.muzzle_velocity


def fit_valve_flow(spec: GunSpec, settings: Settings,
                   measurements: list[Measurement]) -> FlowCalibration:
    """Find, for each measurement, the valve flow area that reproduces it."""
    # The flow is what we solve for, so it must not be recalculated automatically.
    fixed = replace(settings, user_valve_flow=True)
    base = apply_automation(spec, fixed)
    seat_area = circle_area(base.valve_seat_diameter)
    fits = []
    for m in measurements:
        trial = replace(base, reservoir_pressure=m.pressure)
        checks = validate(replace(trial, valve_flow_area=seat_area), fixed)
        if checks.errors:
            fits.append(FlowFit(m, None, checks.errors[0]))
            continue
        if m.velocity <= 0:
            fits.append(FlowFit(m, None, "The measured velocity must be greater than zero."))
            continue

        def mismatch(area, trial=trial, target=m.velocity):
            return _muzzle_velocity(replace(trial, valve_flow_area=area), fixed) - target

        lo, hi = SMALLEST_FLOW_FRACTION * seat_area, seat_area
        at_lo, at_hi = mismatch(lo), mismatch(hi)
        if at_hi < 0:
            fits.append(FlowFit(m, None, "Faster than this design can shoot, even with the valve "
                                         "flowing its full seat area."))
        elif at_lo > 0:
            fits.append(FlowFit(m, None, "Slower than this design shoots with almost no valve "
                                         "flow."))
        else:
            area = brentq(mismatch, lo, hi, rtol=RELATIVE_TOLERANCE)
            # Velocity jumps from zero when the flow becomes just enough for the
            # projectile to leave the barrel; a root at that jump is not a match.
            if abs(mismatch(area)) > max(MATCH_TOLERANCE * m.velocity, 0.1):
                fits.append(FlowFit(m, None, "Slower than this design can shoot: with less "
                                             "flow the projectile doesn't leave the barrel."))
            else:
                fits.append(FlowFit(m, area))
    return FlowCalibration(fits)
