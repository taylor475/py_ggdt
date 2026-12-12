"""The rewrite's own project format: JSON, SI units.

A project file holds the unit and automation settings and the gun spec. All
values are SI (metres, kilograms, seconds, pascals gauge, kelvin), whatever
units the user displays them in, so files don't depend on display settings.
"""

import json
from dataclasses import asdict, fields
from pathlib import Path

from ggdt.model import GunSpec, Settings
from ggdt.units import UnitSettings

FORMAT_NAME = "ggdt-project"
FORMAT_VERSION = 1
FILE_SUFFIX = ".ggdt"


class ProjectFormatError(ValueError):
    """The file is not a readable project file."""


def save_project(path: str | Path, spec: GunSpec, settings: Settings) -> None:
    data = {
        "format": FORMAT_NAME,
        "version": FORMAT_VERSION,
        "units": "SI; pressures are gauge, temperatures in kelvin",
        "settings": asdict(settings),
        "gun": asdict(spec),
    }
    Path(path).write_text(json.dumps(data, indent=2), encoding="utf-8")


def _build(cls, values: dict):
    """Create cls from a dict, ignoring unknown keys and keeping defaults for missing ones."""
    known = {f.name for f in fields(cls)}
    return cls(**{k: v for k, v in values.items() if k in known})


def load_project(path: str | Path) -> tuple[GunSpec, Settings]:
    try:
        data = json.loads(Path(path).read_text(encoding="utf-8"))
    except (json.JSONDecodeError, UnicodeDecodeError) as e:
        raise ProjectFormatError(f"Not a valid project file: {e}") from e
    if data.get("format") != FORMAT_NAME:
        raise ProjectFormatError("Not a GGDT project file.")
    if data.get("version", 0) > FORMAT_VERSION:
        raise ProjectFormatError(
            "This project was saved by a newer version of GGDT. Please update the program.")
    settings_data = dict(data.get("settings", {}))
    units = _build(UnitSettings, settings_data.pop("units", {}))
    settings = _build(Settings, settings_data)
    settings.units = units
    spec = _build(GunSpec, data.get("gun", {}))
    return spec, settings
