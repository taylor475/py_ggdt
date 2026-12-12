"""The input fields of the main window, described as data.

Each field edits one GunSpec attribute. Its quantity kind decides the unit it is
shown in; `valves` limits it to the valve types that use it; `calculated` says
when the program fills it in itself (from the automation settings), in which
case it is shown read-only.
"""

from collections.abc import Callable
from dataclasses import dataclass

from ggdt.core.simulation import BARREL_SEAL, CHAMBER_SEAL, GENERIC, HAMMER
from ggdt.model import Settings

PISTON_VALVES = (CHAMBER_SEAL, BARREL_SEAL)


def _never(_: Settings) -> bool:
    return False


@dataclass(frozen=True)
class Field:
    attr: str
    label: str
    kind: str
    group: str
    valves: tuple[int, ...] | None = None
    calculated: Callable[[Settings], bool] = _never
    tooltip: str = ""


RESERVOIR, VALVE, BARREL, PROJECTILE = "Reservoir", "Valve", "Barrel", "Projectile"
GROUPS = (RESERVOIR, VALVE, BARREL, PROJECTILE)

FIELDS = (
    Field("reservoir_temperature", "Temperature", "temperature", RESERVOIR,
          tooltip="Gas temperature in the reservoir, also used as the ambient temperature."),
    Field("reservoir_pressure", "Pressure", "gauge_pressure", RESERVOIR,
          tooltip="Gauge pressure: the pressure above atmospheric."),
    Field("reservoir_outer_diameter", "Outer diameter", "length", RESERVOIR),
    Field("reservoir_inner_diameter", "Inner diameter", "length", RESERVOIR,
          tooltip="For a reservoir around the barrel (coaxial). 0 for a plain tube."),
    Field("reservoir_length", "Length", "length", RESERVOIR,
          calculated=lambda s: not s.volume_from_length),
    Field("reservoir_volume", "Volume", "volume", RESERVOIR,
          calculated=lambda s: s.volume_from_length),

    Field("valve_count", "Number of valves", "count", VALVE),
    Field("valve_seat_diameter", "Seat diameter", "length", VALVE),
    Field("valve_flow_area", "Flow", "valve_flow", VALVE,
          calculated=lambda s: not s.user_valve_flow,
          tooltip="Effective flow: % of the seat area, or a Cv or Kv coefficient."),
    Field("open_time", "Open time", "time", VALVE, valves=(GENERIC,)),
    Field("dwell_time", "Dwell time", "time", VALVE, valves=(GENERIC,)),
    Field("dead_volume", "Dead volume", "volume", VALVE,
          calculated=lambda s: not s.user_dead_volume,
          tooltip="Gas volume between the valve and the projectile."),
    Field("piston_diameter", "Piston diameter", "length", VALVE, valves=PISTON_VALVES,
          calculated=lambda s: not s.user_piston_diameter),
    Field("piston_mass", "Piston mass", "piston_mass", VALVE, valves=PISTON_VALVES,
          calculated=lambda s: not s.user_piston_mass),
    Field("vent_diameter", "Pilot vent diameter", "length", VALVE, valves=PISTON_VALVES,
          calculated=lambda s: not s.user_piston_diameter),
    Field("pilot_volume", "Pilot volume", "volume", VALVE, valves=PISTON_VALVES,
          calculated=lambda s: not s.user_pilot_volume),
    Field("hammer_force", "Hammer force", "force", VALVE, valves=(HAMMER,)),
    Field("hammer_travel", "Hammer travel", "length", VALVE, valves=(HAMMER,)),
    Field("hammer_mass", "Hammer mass", "piston_mass", VALVE, valves=(HAMMER,)),

    Field("bore_diameter", "Bore", "length", BARREL),
    Field("barrel_length", "Length", "length", BARREL),

    Field("projectile_diameter", "Diameter", "length", PROJECTILE),
    Field("projectile_mass", "Mass", "projectile_mass", PROJECTILE),
    Field("projectile_start", "Start position", "length", PROJECTILE,
          tooltip="Distance from the breech end of the barrel."),
    Field("friction_pressure", "Friction", "pressure", PROJECTILE,
          tooltip="Pressure needed to start the projectile moving."),
)
