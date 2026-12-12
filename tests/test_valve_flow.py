from dataclasses import replace

import pytest

from ggdt.core.simulation import simulate
from ggdt.model import GunSpec, Settings, apply_automation, circle_area, to_design
from ggdt.optimizer.valve_flow import Measurement, fit_valve_flow

SETTINGS = Settings(user_valve_flow=True)
SEAT = circle_area(GunSpec().valve_seat_diameter)
TRUE_FLOW = 0.27 * SEAT


def measured_velocity(pressure, flow=TRUE_FLOW):
    spec = apply_automation(replace(GunSpec(), reservoir_pressure=pressure,
                                    valve_flow_area=flow), SETTINGS)
    return simulate(to_design(spec, SETTINGS)).muzzle_velocity


def test_recovers_the_flow_that_produced_the_measurements():
    measurements = [Measurement(p, measured_velocity(p)) for p in (4e5, 7e5, 10e5)]
    result = fit_valve_flow(GunSpec(), Settings(), measurements)
    for fit in result.fits:
        assert fit.flow_area == pytest.approx(TRUE_FLOW, rel=1e-3)
    assert result.average_flow_area == pytest.approx(TRUE_FLOW, rel=1e-3)


def test_average_of_different_flows():
    flows = (0.2 * SEAT, 0.4 * SEAT)
    measurements = [Measurement(7e5, measured_velocity(7e5, f)) for f in flows]
    result = fit_valve_flow(GunSpec(), Settings(), measurements)
    # Near full flow, velocity barely changes with flow, so the simulation's fixed
    # time step limits how exactly the flow can be recovered.
    assert result.average_flow_area == pytest.approx(sum(flows) / 2, rel=5e-3)


def test_impossible_measurements_are_reported():
    result = fit_valve_flow(GunSpec(), Settings(), [Measurement(7e5, 2000.0),
                                                    Measurement(-1.0, 100.0),
                                                    Measurement(7e5, 0.0)])
    assert all(f.flow_area is None and f.note for f in result.fits)
    assert result.average_flow_area is None


def test_good_rows_are_kept_when_others_fail():
    good = Measurement(7e5, measured_velocity(7e5))
    result = fit_valve_flow(GunSpec(), Settings(), [good, Measurement(7e5, 2000.0)])
    assert result.average_flow_area == pytest.approx(TRUE_FLOW, rel=1e-3)


def test_design_pressure_is_not_changed():
    spec = GunSpec()
    fit_valve_flow(spec, Settings(), [Measurement(4e5, measured_velocity(4e5))])
    assert spec.reservoir_pressure == GunSpec().reservoir_pressure


def test_velocity_below_the_breakaway_jump_is_reported():
    # With friction, a little flow doesn't move the projectile at all, so muzzle
    # velocity jumps from zero; a velocity inside that gap can't be matched.
    sticky = replace(GunSpec(), friction_pressure=4e5)
    result = fit_valve_flow(sticky, Settings(), [Measurement(7e5, 1.0)])
    fit = result.fits[0]
    if fit.flow_area is not None:  # if it matched, it must genuinely reproduce 1 m/s
        spec = apply_automation(replace(sticky, valve_flow_area=fit.flow_area), SETTINGS)
        assert simulate(to_design(spec, SETTINGS)).muzzle_velocity == pytest.approx(1.0, abs=0.1)
    else:
        assert fit.note
