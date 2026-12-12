"""Read design files saved by the original GGDT (``.gdt``).

Format, from the original's save and load routines (FUN_004372d0, FUN_00436750).
Plain text, one value per line, written with Visual Basic's ``Print #``:

1. program version, e.g. ``4.6``
2. 26 configuration values (unit and automation settings, altitude)
3. the comments line
4. 27 design values, in the units the configuration selects
5. 5 custom-gas values
6. 20 placeholder lines (``0.00``)

Every value is stored as the text the user typed, so the configuration decides
how to read it. Pressures are gauge.

The meaning of each configuration slot is inferred from how the program uses it;
see docs/file-formats.md.
"""

import re
from pathlib import Path

from ggdt.model import GunSpec, Settings, circle_area
from ggdt.units import UnitSettings, to_si

CONFIG_COUNT = 26
DESIGN_FIELDS = (
    # (GunSpec attribute, quantity kind)
    ("gas", "index"),
    ("reservoir_temperature", "temperature"),
    ("reservoir_pressure", "gauge_pressure"),
    ("reservoir_outer_diameter", "length"),
    ("reservoir_inner_diameter", "length"),
    ("reservoir_length", "length"),
    ("reservoir_volume", "volume"),
    ("valve_type", "index"),
    ("valve_count", "count"),
    ("valve_flow_area", "valve_flow"),
    ("valve_seat_diameter", "length"),
    ("open_time", "time"),
    ("dwell_time", "time"),
    ("dead_volume", "volume"),
    ("piston_diameter", "length"),
    ("piston_mass", "piston_mass"),
    ("vent_diameter", "length"),
    ("pilot_volume", "volume"),
    ("bore_diameter", "length"),
    ("barrel_length", "length"),
    ("friction_pressure", "gauge_pressure"),
    ("projectile_mass", "projectile_mass"),
    ("projectile_diameter", "length"),
    ("projectile_start", "length"),
    ("hammer_force", "force"),
    ("hammer_travel", "length"),
    ("hammer_mass", "piston_mass"),
)


class GdtFormatError(ValueError):
    """The file is not a readable GGDT design file."""


_LEADING_NUMBER = re.compile(r"[+-]?(\d+\.?\d*|\.\d+)([eE][+-]?\d+)?")


def _number(text: str) -> float:
    """Parse a number the way the original's Val() did.

    Accepts a comma or a point as the decimal mark, reads the leading number and
    ignores anything after it, and treats an empty or non-numeric value as 0.
    """
    text = text.strip().strip('"').strip().replace(",", ".")
    match = _LEADING_NUMBER.match(text)
    return float(match.group(0)) if match else 0.0


def _settings_from_config(config: list[float]) -> Settings:
    def on(i):
        return config[i] != 0.0

    if on(10):
        mass_unit = "grain"
    elif on(9):
        mass_unit = "oz"
    else:
        mass_unit = "g"
    if on(4):
        flow_mode = "kv"
    elif on(5):
        flow_mode = "cv"
    else:
        flow_mode = "efficiency"
    units = UnitSettings(
        metric_temperature=on(1),
        metric_pressure=on(2),
        metric_length=on(3),
        metric_piston_mass=on(7),
        projectile_mass_unit=mass_unit,
        valve_flow_mode=flow_mode,
    )
    return Settings(
        units=units,
        volume_from_length=on(11),
        user_valve_flow=on(12),
        user_piston_diameter=on(13),
        user_piston_mass=on(14),
        user_pilot_volume=on(15),
        user_dead_volume=on(16),
        altitude=config[17],
    )


def read_gdt(path: str | Path) -> tuple[GunSpec, Settings]:
    """Read a .gdt file into a spec (SI units) and its settings."""
    raw = Path(path).read_bytes().decode("cp1252", errors="replace")
    lines = raw.splitlines()
    needed = 1 + CONFIG_COUNT + 1 + len(DESIGN_FIELDS) + 5
    if len(lines) < needed:
        raise GdtFormatError(
            f"Expected at least {needed} lines, found {len(lines)}. "
            "This does not look like a GGDT design file.")

    config = [_number(v) for v in lines[1:1 + CONFIG_COUNT]]
    settings = _settings_from_config(config)
    comments = lines[1 + CONFIG_COUNT].strip()
    values = [_number(v) for v in lines[2 + CONFIG_COUNT:2 + CONFIG_COUNT + len(DESIGN_FIELDS)]]
    custom_start = 2 + CONFIG_COUNT + len(DESIGN_FIELDS)
    custom = [_number(v) for v in lines[custom_start:custom_start + 5]]

    raw_fields = dict(zip((name for name, _ in DESIGN_FIELDS), values, strict=True))
    seat_area = circle_area(to_si("length", raw_fields["valve_seat_diameter"], settings.units))
    spec = GunSpec(comments=comments)
    for (name, kind), value in zip(DESIGN_FIELDS, values, strict=True):
        if kind == "index":
            setattr(spec, name, int(value))
        else:
            setattr(spec, name, to_si(kind, value, settings.units, seat_area=seat_area))
    if any(custom):
        spec.custom_gas = custom
    if not 0 <= spec.gas <= 6:
        raise GdtFormatError(f"Unknown gas number {spec.gas}.")
    if not 0 <= spec.valve_type <= 4:
        raise GdtFormatError(f"Unknown valve type number {spec.valve_type}.")
    return spec, settings
