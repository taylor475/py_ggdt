"""Display units and conversion to and from SI.

The program works in SI internally. What the user sees depends on the unit
settings, which mirror the original GGDT's configuration form: each group can be
metric or imperial independently.
"""

from dataclasses import dataclass

# Exact conversion factors (the original used rounded values in places).
INCH = 0.0254                  # m
FOOT = 0.3048                  # m
PSI = 6894.757293168           # Pa
BAR = 1e5                      # Pa
OUNCE = 0.028349523125         # kg
GRAIN = 6.479891e-5            # kg
POUND_FORCE = 4.4482216152605  # N
FOOT_POUND = 1.3558179483314   # J
STANDARD_GRAVITY = 9.80665     # m/s^2

PROJECTILE_MASS_UNITS = ("g", "oz", "grain")
VALVE_FLOW_MODES = ("efficiency", "cv", "kv")

# Effective flow area per unit of valve flow coefficient, as used by the original.
CV_AREA = 0.169942e-4  # m^2 per Cv
KV_AREA = 0.196419e-4  # m^2 per Kv


@dataclass
class UnitSettings:
    """Which unit system each group of quantities is shown in."""

    metric_temperature: bool = True   # degC, otherwise degF
    metric_pressure: bool = True      # bar, otherwise psi
    metric_length: bool = True        # cm, cc, m/s, J; otherwise in, in^3, ft/s, ft*lbf
    metric_piston_mass: bool = True   # piston and hammer: g and N, otherwise oz and lbf
    projectile_mass_unit: str = "g"   # g, oz or grain
    valve_flow_mode: str = "efficiency"  # efficiency (% of seat area), cv or kv


# Each quantity kind maps to (label, factor, offset) for metric and imperial:
# SI value = display value * factor + offset.
_KINDS = {
    "length": (("cm", 0.01), ("in", INCH)),
    "volume": (("cc", 1e-6), ("in³", INCH ** 3)),
    "velocity": (("m/s", 1.0), ("ft/s", FOOT)),
    "energy": (("J", 1.0), ("ft·lbf", FOOT_POUND)),
    "pressure": (("bar", BAR), ("psi", PSI)),
    "piston_mass": (("g", 1e-3), ("oz", OUNCE)),
    "force": (("N", 1.0), ("lbf", POUND_FORCE)),
    "altitude": (("m", 1.0), ("ft", FOOT)),
    "distance": (("m", 1.0), ("ft", FOOT)),  # trajectory range and height
}

_GROUP = {
    "length": "metric_length",
    "volume": "metric_length",
    "velocity": "metric_length",
    "energy": "metric_length",
    "altitude": "metric_length",
    "distance": "metric_length",
    "pressure": "metric_pressure",
    "piston_mass": "metric_piston_mass",
    "force": "metric_piston_mass",
}

_FIXED = {
    "time": ("ms", 1e-3),
    "count": ("", 1.0),
    "acceleration": ("g", STANDARD_GRAVITY),
    "ratio": ("", 1.0),
    "angle": ("°", 1.0),
    "drag": ("", 1.0),
}

_PROJECTILE_MASS = {"g": ("g", 1e-3), "oz": ("oz", OUNCE), "grain": ("gr", GRAIN)}


def unit_label(kind: str, units: UnitSettings) -> str:
    """The unit symbol shown next to a value of this kind."""
    if kind == "temperature":
        return "°C" if units.metric_temperature else "°F"
    if kind == "gauge_pressure":
        return "bar" if units.metric_pressure else "psig"
    if kind == "projectile_mass":
        return _PROJECTILE_MASS[units.projectile_mass_unit][0]
    if kind == "valve_flow":
        return {"efficiency": "%", "cv": "Cv", "kv": "Kv"}[units.valve_flow_mode]
    if kind in _FIXED:
        return _FIXED[kind][0]
    metric, imperial = _KINDS[kind]
    return metric[0] if getattr(units, _GROUP[kind]) else imperial[0]


def _factor(kind: str, units: UnitSettings) -> float:
    if kind == "gauge_pressure":
        kind = "pressure"
    if kind == "projectile_mass":
        return _PROJECTILE_MASS[units.projectile_mass_unit][1]
    if kind in _FIXED:
        return _FIXED[kind][1]
    metric, imperial = _KINDS[kind]
    return metric[1] if getattr(units, _GROUP[kind]) else imperial[1]


def to_si(kind: str, value: float, units: UnitSettings, seat_area: float = 0.0) -> float:
    """Convert a displayed value to SI.

    Temperatures go to kelvin. Gauge pressures stay gauge (pascals above
    atmospheric). Valve flow goes to an effective flow area in m^2, which for
    the efficiency mode needs the valve seat area.
    """
    if kind == "temperature":
        if units.metric_temperature:
            return value + 273.15
        return (value - 32.0) * 5.0 / 9.0 + 273.15
    if kind == "valve_flow":
        if units.valve_flow_mode == "cv":
            return value * CV_AREA
        if units.valve_flow_mode == "kv":
            return value * KV_AREA
        return value / 100.0 * seat_area
    return value * _factor(kind, units)


def from_si(kind: str, value: float, units: UnitSettings, seat_area: float = 0.0) -> float:
    """Convert an SI value to the displayed unit (inverse of to_si)."""
    if kind == "temperature":
        if units.metric_temperature:
            return value - 273.15
        return (value - 273.15) * 9.0 / 5.0 + 32.0
    if kind == "valve_flow":
        if units.valve_flow_mode == "cv":
            return value / CV_AREA
        if units.valve_flow_mode == "kv":
            return value / KV_AREA
        return 100.0 * value / seat_area if seat_area > 0 else 0.0
    return value / _factor(kind, units)
