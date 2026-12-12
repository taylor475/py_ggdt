"""The gun as the user describes it, and how it becomes simulator input.

`GunSpec` holds what the user enters (diameters, lengths, gauge pressure and so
on), in SI units. `Settings` holds the unit choices and the "automation" options
from the original's configuration form: values the program calculates itself
unless the user chooses to enter them.

`apply_automation` fills in the calculated values, `validate` checks the design
the way the original did before a run, and `to_design` turns a spec into the
`GunDesign` the simulator takes.
"""

import math
from dataclasses import dataclass, field, replace

import numpy as np

from ggdt.core.gases import AIR, CUSTOM
from ggdt.core.simulation import (
    BARREL_SEAL,
    CHAMBER_SEAL,
    GENERIC,
    HAMMER,
    STANDARD_AIR_DENSITY,
    STANDARD_PRESSURE,
    GunDesign,
)
from ggdt.units import INCH, UnitSettings

# Automatic-value rules from the original (FUN_00439090).
AUTO_FLOW_FRACTION = 0.35          # effective flow area / seat area
AUTO_PISTON_DIAMETER_RATIO = math.sqrt(2.0)
AUTO_VENT_DIAMETER = 0.15 * INCH   # m
AUTO_PISTON_DENSITY = 1.3          # g/cm^3, a plastic piston
AUTO_PILOT_VOLUME_FACTOR = 0.3     # x piston area x seat diameter

# Thresholds for warnings. The original's values for these two checks were lost
# in decompilation; these are chosen to match its intent (see docs).
OPTIMISTIC_FLOW_FRACTION = 0.6     # flow area above this share of the seat area
PILOT_VOLUME_MARGIN = 1.1          # pilot volume below this many swept volumes
                                   # (the automatic pilot volume is 1.2 swept volumes)


@dataclass
class Settings:
    """Unit choices, automation options and environment."""

    units: UnitSettings = field(default_factory=UnitSettings)
    volume_from_length: bool = True    # reservoir volume follows from its length
    user_valve_flow: bool = False      # otherwise 35 % of the seat area
    user_piston_diameter: bool = False # otherwise sqrt(2) x seat diameter
    user_piston_mass: bool = False     # otherwise estimated from the piston diameter
    user_pilot_volume: bool = False    # otherwise from piston and seat size
    user_dead_volume: bool = False     # otherwise from piston and seat size
    altitude: float = 0.0              # m


@dataclass
class GunSpec:
    """A gun design as entered by the user. SI units; pressures are gauge."""

    comments: str = ""

    # Gas and reservoir
    gas: int = AIR
    custom_gas: list[float] = field(default_factory=lambda: [1.0, 0.0, 1.4, 0.0, 28.966])
    reservoir_temperature: float = 293.15       # K
    reservoir_pressure: float = 7e5             # Pa gauge (7 bar)
    reservoir_outer_diameter: float = 0.05      # m
    reservoir_inner_diameter: float = 0.0       # m (0 for a plain tube)
    reservoir_length: float = 0.3               # m
    reservoir_volume: float = 0.0               # m^3 (calculated when volume_from_length)

    # Valve
    valve_type: int = BARREL_SEAL
    valve_count: float = 1.0
    valve_seat_diameter: float = 0.02           # m
    valve_flow_area: float = 0.0                # m^2 effective (calculated unless user-defined)
    open_time: float = 0.002                    # s (generic valve)
    dwell_time: float = 0.005                   # s (generic valve)
    dead_volume: float = 0.0                    # m^3
    piston_diameter: float = 0.0                # m
    piston_mass: float = 0.0                    # kg
    vent_diameter: float = AUTO_VENT_DIAMETER   # m
    pilot_volume: float = 0.0                   # m^3
    hammer_force: float = 50.0                  # N
    hammer_travel: float = 0.02                 # m
    hammer_mass: float = 0.05                   # kg

    # Barrel
    bore_diameter: float = 0.02                 # m
    barrel_length: float = 1.0                  # m

    # Projectile
    friction_pressure: float = 0.0              # Pa needed to start the projectile moving
    projectile_mass: float = 0.01               # kg
    projectile_diameter: float = 0.0199         # m
    projectile_start: float = 0.02              # m from the breech


def circle_area(diameter: float) -> float:
    return math.pi / 4.0 * diameter * diameter


def chamber_area(spec: GunSpec) -> float:
    """Cross-section of the reservoir: an annulus between its OD and ID."""
    return math.pi / 4.0 * (spec.reservoir_outer_diameter ** 2 - spec.reservoir_inner_diameter ** 2)


def atmosphere(altitude: float) -> tuple[float, float]:
    """Air pressure (Pa) and density (kg/m^3) at an altitude in metres.

    Polynomial fits from the original program; at sea level they give 101,306 Pa
    and 1.225 kg/m^3.
    """
    if altitude == 0.0:
        return STANDARD_PRESSURE, STANDARD_AIR_DENSITY
    h = altitude
    p = 1.0 / (9.87112869543132e-06 + 1.17197158509061e-09 * h + 8.20619500918129e-14 * h ** 2
               + 4.24431702536488e-18 * h ** 3 + 2.20462329250301e-22 * h ** 4
               + 1.4696038908295e-26 * h ** 5)
    rho = 1.0 / (0.816329267409428 + 7.89656837331484e-05 * h + 4.70772116155895e-09 * h ** 2
                 + 1.53644444040785e-13 * h ** 3 + 4.51715967589257e-18 * h ** 4
                 + 1.63058118831337e-21 * h ** 5)
    return p, rho


def auto_piston_mass(piston_diameter: float) -> float:
    """Estimated piston mass (kg): a plastic disc with a short skirt.

    The original evaluated this with the diameter in the user's length unit, so
    it gave different masses for the same piston in cm and inches. This uses cm.
    """
    d = piston_diameter * 100.0  # cm
    grams = AUTO_PISTON_DENSITY * math.pi * (0.15 * d * d / 4.0 + 0.1 * d)
    return grams / 1000.0


def apply_automation(spec: GunSpec, settings: Settings) -> GunSpec:
    """Return a copy of spec with the automatically calculated values filled in."""
    s = replace(spec)
    area = chamber_area(s)
    if settings.volume_from_length:
        s.reservoir_volume = area * s.reservoir_length
    elif area > 0:
        s.reservoir_length = s.reservoir_volume / area

    seat_area = circle_area(s.valve_seat_diameter)
    if not settings.user_valve_flow:
        s.valve_flow_area = AUTO_FLOW_FRACTION * seat_area
    if not settings.user_piston_diameter:
        s.piston_diameter = AUTO_PISTON_DIAMETER_RATIO * s.valve_seat_diameter
        s.vent_diameter = AUTO_VENT_DIAMETER
    if not settings.user_piston_mass:
        s.piston_mass = auto_piston_mass(s.piston_diameter)
    if not settings.user_pilot_volume:
        s.pilot_volume = (circle_area(s.piston_diameter) * AUTO_PILOT_VOLUME_FACTOR
                          * s.valve_seat_diameter)
    if not settings.user_dead_volume:
        s.dead_volume = (math.pi / 4.0 * (s.piston_diameter ** 2 - s.valve_seat_diameter ** 2)
                         * s.valve_seat_diameter)
    return s


def to_design(spec: GunSpec, settings: Settings) -> GunDesign:
    """Convert a (fully calculated) spec into simulator input."""
    p_atm, rho_air = atmosphere(settings.altitude)
    projectile_area = circle_area(spec.projectile_diameter)
    return GunDesign(
        gas=spec.gas,
        custom_gas=np.array(spec.custom_gas, dtype=float),
        reservoir_pressure=spec.reservoir_pressure + p_atm,
        reservoir_temperature=spec.reservoir_temperature,
        reservoir_volume=spec.reservoir_volume,
        valve_type=spec.valve_type,
        valve_count=spec.valve_count,
        valve_seat_area=circle_area(spec.valve_seat_diameter),
        valve_flow_area=spec.valve_flow_area,
        valve_dead_volume=spec.dead_volume,
        piston_area=circle_area(spec.piston_diameter),
        piston_mass=spec.piston_mass,
        pilot_volume=spec.pilot_volume,
        pilot_vent_area=circle_area(spec.vent_diameter),
        hammer_mass=spec.hammer_mass,
        hammer_force=spec.hammer_force,
        hammer_travel=spec.hammer_travel,
        open_time=spec.open_time,
        dwell_time=spec.dwell_time,
        bore_area=circle_area(spec.bore_diameter),
        barrel_length=spec.barrel_length,
        projectile_area=projectile_area,
        projectile_mass=spec.projectile_mass,
        projectile_start=spec.projectile_start,
        friction_force=spec.friction_pressure * projectile_area,
        atmospheric_pressure=p_atm,
        air_density=rho_air,
    )


@dataclass
class Checks:
    errors: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)


def validate(spec: GunSpec, settings: Settings) -> Checks:
    """Check a (fully calculated) spec before simulating it.

    Errors make the design impossible to simulate; warnings flag doubtful values.
    Messages follow the original program's checks (FUN_00432a30), plus a few for
    values the rewrite would otherwise divide by.
    """
    c = Checks()
    err, warn = c.errors.append, c.warnings.append
    piston_valve = spec.valve_type in (CHAMBER_SEAL, BARREL_SEAL)

    if spec.reservoir_volume <= 0:
        err("Reservoir volume must be greater than zero.")
    if spec.reservoir_temperature <= 0:
        err("Reservoir temperature must be above absolute zero.")
    if spec.reservoir_pressure <= 0:
        err("Reservoir pressure must be above atmospheric.")
    if spec.valve_seat_diameter <= 0:
        err("Valve seat diameter must be greater than zero.")
    if spec.valve_count < 1:
        err("There must be at least one valve.")
    if spec.bore_diameter <= 0 or spec.barrel_length <= 0:
        err("Barrel bore and length must be greater than zero.")
    if spec.projectile_mass <= 0:
        err("Projectile mass must be greater than zero.")
    if spec.projectile_diameter <= 0:
        err("Projectile diameter must be greater than zero.")
    if spec.projectile_start >= spec.barrel_length:
        err("The projectile starts beyond the muzzle.")
    if spec.gas == CUSTOM and (spec.custom_gas[4] <= 0 or spec.custom_gas[2] <= 1.0):
        err("Custom gas needs a molar mass above 0 and gamma above 1.")

    seat_area = circle_area(spec.valve_seat_diameter)
    if seat_area > 0:
        if spec.valve_flow_area > seat_area:
            warn("Valve flow coefficient is impossibly large (flow area exceeds the seat area).")
        elif spec.valve_flow_area > OPTIMISTIC_FLOW_FRACTION * seat_area:
            warn("Valve flow coefficient is optimistic.")
    if spec.valve_flow_area <= 0:
        err("Valve flow must be greater than zero.")

    if piston_valve:
        if spec.valve_seat_diameter >= spec.piston_diameter:
            err("Valve seat diameter must be smaller than the piston diameter.")
        if spec.piston_mass <= 0:
            warn("Piston mass is zero; a minimal mass will be used.")
        swept = circle_area(spec.piston_diameter) * spec.valve_seat_diameter / 4.0
        if spec.pilot_volume <= swept:
            err("Pilot volume is too small: the piston would sweep all of it.")
        elif spec.pilot_volume < PILOT_VOLUME_MARGIN * swept:
            warn("Pilot volume is marginal.")
        if spec.vent_diameter <= 0:
            err("Pilot vent diameter must be greater than zero.")
    if spec.valve_type == HAMMER and min(spec.hammer_force, spec.hammer_travel,
                                         spec.hammer_mass) <= 0:
        err("Hammer force, travel and mass must all be greater than zero.")
    if spec.valve_type == GENERIC and spec.open_time <= 0:
        err("Valve open time must be greater than zero.")

    if spec.dead_volume == 0:
        warn("Valve dead volume is zero; a minimal volume will be used.")
    if spec.projectile_diameter > spec.bore_diameter:
        warn("Projectile diameter is larger than the barrel bore.")
    return c
