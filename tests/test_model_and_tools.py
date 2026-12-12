import math
from dataclasses import replace

import pytest

from ggdt.core.simulation import BURST_DISC, CHAMBER_SEAL, HAMMER, simulate
from ggdt.core.trajectory import GRAVITY, fly, max_range
from ggdt.io.gdt import GdtFormatError, read_gdt
from ggdt.io.project import ProjectFormatError, load_project, save_project
from ggdt.model import (
    GunSpec,
    Settings,
    apply_automation,
    atmosphere,
    chamber_area,
    circle_area,
    to_design,
    validate,
)
from ggdt.scaler import ScaleItem, scale
from ggdt.units import INCH, OUNCE, PSI, UnitSettings, from_si, to_si

SETTINGS = Settings()
SPEC = apply_automation(GunSpec(), SETTINGS)


# --- units ---------------------------------------------------------------------

IMPERIAL = UnitSettings(metric_temperature=False, metric_pressure=False, metric_length=False,
                        metric_piston_mass=False, projectile_mass_unit="grain",
                        valve_flow_mode="cv")


@pytest.mark.parametrize("units", [UnitSettings(), IMPERIAL])
@pytest.mark.parametrize("kind", ["temperature", "gauge_pressure", "length", "volume", "velocity",
                                  "energy", "piston_mass", "force", "projectile_mass", "time",
                                  "valve_flow", "altitude"])
def test_unit_round_trip(kind, units):
    si = to_si(kind, 12.5, units, seat_area=1e-4)
    assert from_si(kind, si, units, seat_area=1e-4) == pytest.approx(12.5)


def test_unit_values():
    assert to_si("temperature", 68.0, IMPERIAL) == pytest.approx(293.15)
    assert to_si("gauge_pressure", 100.0, IMPERIAL) == pytest.approx(100 * PSI)
    assert to_si("length", 1.0, IMPERIAL) == INCH
    assert to_si("projectile_mass", 7000.0, IMPERIAL) == pytest.approx(16 * OUNCE)
    assert to_si("valve_flow", 50.0, UnitSettings(), seat_area=2e-4) == pytest.approx(1e-4)


# --- model ---------------------------------------------------------------------

def test_sea_level_atmosphere():
    p, rho = atmosphere(0.0)
    assert p == pytest.approx(101330.0)
    assert rho == pytest.approx(1.225)
    p_fit, rho_fit = atmosphere(1e-9)
    assert p_fit == pytest.approx(101306, rel=1e-4)
    assert rho_fit == pytest.approx(1.225, rel=1e-3)
    p_high, rho_high = atmosphere(3000.0)
    assert p_high == pytest.approx(70100, rel=0.01)   # standard atmosphere at 3 km
    assert rho_high == pytest.approx(0.909, rel=0.01)


def test_automation_rules():
    s = SPEC
    seat = circle_area(s.valve_seat_diameter)
    assert s.reservoir_volume == pytest.approx(chamber_area(s) * s.reservoir_length)
    assert s.valve_flow_area == pytest.approx(0.35 * seat)
    assert s.piston_diameter == pytest.approx(math.sqrt(2) * s.valve_seat_diameter)
    swept = circle_area(s.piston_diameter) * s.valve_seat_diameter / 4
    assert s.pilot_volume == pytest.approx(1.2 * swept)
    assert s.dead_volume == pytest.approx(
        math.pi / 4 * (s.piston_diameter ** 2 - s.valve_seat_diameter ** 2) * s.valve_seat_diameter)
    assert 0 < s.piston_mass < 0.05


def test_volume_defines_length_when_chosen():
    settings = Settings(volume_from_length=False)
    s = apply_automation(replace(GunSpec(), reservoir_volume=1e-3), settings)
    assert s.reservoir_length == pytest.approx(1e-3 / chamber_area(s))


def test_user_values_are_kept():
    settings = Settings(user_valve_flow=True, user_piston_mass=True)
    s = apply_automation(replace(GunSpec(), valve_flow_area=1e-5, piston_mass=0.123), settings)
    assert s.valve_flow_area == 1e-5
    assert s.piston_mass == 0.123


def test_default_design_is_valid_and_fires():
    checks = validate(SPEC, SETTINGS)
    assert checks.errors == []
    shot = simulate(to_design(SPEC, SETTINGS))
    assert shot.projectile_position[-1] > SPEC.barrel_length


def test_gauge_pressure_becomes_absolute():
    design = to_design(SPEC, SETTINGS)
    assert design.reservoir_pressure == pytest.approx(SPEC.reservoir_pressure + 101330.0)


def test_validation_errors():
    assert validate(replace(SPEC, projectile_mass=0), SETTINGS).errors
    assert validate(replace(SPEC, reservoir_volume=0), SETTINGS).errors
    bad_piston = replace(SPEC, valve_type=CHAMBER_SEAL, piston_diameter=SPEC.valve_seat_diameter)
    assert validate(bad_piston, SETTINGS).errors
    assert validate(replace(SPEC, valve_type=HAMMER, hammer_force=0), SETTINGS).errors
    assert validate(replace(SPEC, valve_flow_area=10.0), SETTINGS).warnings


# --- trajectory ------------------------------------------------------------------

def test_vacuum_trajectory_matches_projectile_motion():
    v, angle = 50.0, 30.0
    t = fly(v, angle, mass=0.01, diameter=0.02, drag_coefficient=0.0)
    expected = v ** 2 * math.sin(math.radians(2 * angle)) / GRAVITY
    assert t.range == pytest.approx(expected, rel=1e-3)
    assert t.apogee == pytest.approx((v * math.sin(math.radians(angle))) ** 2 / (2 * GRAVITY),
                                     rel=1e-3)
    assert t.time_of_flight == pytest.approx(2 * v * math.sin(math.radians(angle)) / GRAVITY,
                                             rel=1e-3)


def test_drag_shortens_range_and_lowers_best_angle():
    vacuum = max_range(150.0, 0.01, 0.02, 0.0)
    assert vacuum.elevation == pytest.approx(45.0, abs=0.1)
    draggy = max_range(150.0, 0.01, 0.02, 0.5)
    assert draggy.range < vacuum.range
    assert draggy.elevation < 45.0


# --- scaler ----------------------------------------------------------------------

def test_scaler_rules():
    settings = Settings(user_valve_flow=True, user_piston_diameter=True, user_piston_mass=True,
                        user_pilot_volume=True, user_dead_volume=True)
    base = apply_automation(GunSpec(reservoir_inner_diameter=0.01), settings)
    s = scale(base, settings, 2.0, set(ScaleItem))
    assert s.barrel_length == 2 * base.barrel_length
    assert s.bore_diameter == 2 * base.bore_diameter
    assert s.reservoir_inner_diameter == 2 * base.reservoir_inner_diameter
    assert s.reservoir_outer_diameter == 2 * base.reservoir_outer_diameter
    assert s.reservoir_length == 2 * base.reservoir_length
    assert s.valve_flow_area == pytest.approx(4 * base.valve_flow_area)
    assert s.pilot_volume == pytest.approx(8 * base.pilot_volume)
    assert s.projectile_diameter == base.projectile_diameter  # not scaled, as in the original


def test_scaler_only_scales_chosen_items():
    s = scale(SPEC, SETTINGS, 3.0, {ScaleItem.BARREL_LENGTH})
    assert s.barrel_length == 3 * SPEC.barrel_length
    assert s.bore_diameter == SPEC.bore_diameter


# --- files -------------------------------------------------------------------------

def test_project_round_trip(tmp_path):
    spec = replace(SPEC, comments="test gun", valve_type=BURST_DISC)
    settings = Settings(units=IMPERIAL, altitude=1500.0, user_dead_volume=True)
    path = tmp_path / "gun.ggdt"
    save_project(path, spec, settings)
    spec2, settings2 = load_project(path)
    assert spec2 == spec
    assert settings2 == settings


def test_project_rejects_other_files(tmp_path):
    path = tmp_path / "other.ggdt"
    path.write_text('{"something": 1}')
    with pytest.raises(ProjectFormatError):
        load_project(path)


def _gdt_text(config, design, custom=(0, 0, 0, 0, 0)):
    lines = ["4.6", *[str(v) for v in config], "my gun", *[str(v) for v in design],
             *[str(v) for v in custom], *["0.00"] * 20]
    return "\r\n".join(lines) + "\r\n"


def test_read_gdt_imperial(tmp_path):
    config = [0] * 26
    config[5] = -1    # Cv
    config[9] = -1    # projectile mass in ounces
    config[11] = 1    # volume from length
    config[17] = 0.0  # altitude
    design = [1, 68, 100, 2, 0, 12, 37.7, 2, 1, 2.5, 0.75, 2, 5, 0.1, 1.06, 0.5, 0.15, 0.2,
              0.787, 39.37, 1, 0.35, 0.78, 0.8, 11.2, 0.8, 1.8]
    path = tmp_path / "gun.gdt"
    path.write_bytes(_gdt_text(config, design).encode("cp1252"))
    spec, settings = read_gdt(path)
    assert spec.comments == "my gun"
    assert spec.gas == 1 and spec.valve_type == 2
    assert not settings.units.metric_length
    assert settings.units.valve_flow_mode == "cv"
    assert settings.units.projectile_mass_unit == "oz"
    assert spec.reservoir_temperature == pytest.approx(293.15)
    assert spec.reservoir_pressure == pytest.approx(100 * PSI)
    assert spec.barrel_length == pytest.approx(39.37 * INCH)
    assert spec.valve_flow_area == pytest.approx(2.5 * 0.169942e-4)
    assert spec.projectile_mass == pytest.approx(0.35 * OUNCE)
    assert spec.open_time == pytest.approx(0.002)


def test_read_gdt_rejects_short_files(tmp_path):
    path = tmp_path / "short.gdt"
    path.write_text("4.6\n1\n2\n")
    with pytest.raises(GdtFormatError):
        read_gdt(path)
