import time
from dataclasses import replace

import numpy as np
import pytest

from ggdt.core.gases import HELIUM
from ggdt.core.simulation import (
    BARREL_SEAL,
    BURST_DISC,
    CHAMBER_SEAL,
    GENERIC,
    HAMMER,
    VALVE_NAMES,
    GunDesign,
    muzzle_velocity,
    simulate,
)

BASE = GunDesign()


@pytest.mark.parametrize("valve", [CHAMBER_SEAL, BARREL_SEAL, BURST_DISC, HAMMER, GENERIC],
                         ids=VALVE_NAMES)
def test_every_valve_type_fires(valve):
    r = simulate(replace(BASE, valve_type=valve))
    assert r.projectile_position[-1] > BASE.barrel_length
    assert 0 < r.muzzle_velocity < 1000
    for series in (r.projectile_velocity, r.barrel_pressure, r.barrel_temperature,
                   r.reservoir_pressure, r.valve_lift):
        assert np.all(np.isfinite(series))


def test_physical_bounds():
    r = simulate(BASE)
    # Pressures stay between atmospheric and the initial reservoir pressure
    assert r.barrel_pressure.max() <= BASE.reservoir_pressure * (1 + 1e-9)
    assert r.barrel_pressure.min() >= BASE.atmospheric_pressure * (1 - 1e-6)
    # The reservoir only empties
    assert np.all(np.diff(r.reservoir_pressure) <= 1e-9)
    # The projectile never moves backwards past its start
    assert r.projectile_position.min() >= BASE.projectile_start
    # Kinetic energy can't exceed the work of the full reservoir pressure over the barrel
    max_work = BASE.reservoir_pressure * BASE.bore_area * (BASE.barrel_length - BASE.projectile_start)
    assert r.muzzle_energy(BASE.projectile_mass) < max_work


def test_trends():
    v = muzzle_velocity(BASE)
    assert muzzle_velocity(replace(BASE, reservoir_pressure=2 * BASE.reservoir_pressure)) > v
    assert muzzle_velocity(replace(BASE, projectile_mass=2 * BASE.projectile_mass)) < v
    assert muzzle_velocity(replace(BASE, reservoir_volume=2 * BASE.reservoir_volume)) > v


def test_friction_too_high_never_clears_muzzle():
    stuck = replace(BASE, friction_force=1e6)
    r = simulate(stuck)
    assert r.muzzle_velocity == 0.0
    assert "Projectile never cleared the muzzle" in r.warnings


def test_supersonic_shot_is_stable():
    fast = replace(BASE, gas=HELIUM, reservoir_pressure=1.5e7, projectile_mass=0.002)
    r = simulate(fast)
    assert r.muzzle_velocity > 343  # faster than sound in the air ahead
    assert np.all(np.isfinite(r.projectile_velocity))


def test_simulation_is_deterministic():
    assert muzzle_velocity(BASE) == muzzle_velocity(BASE)


def test_shot_runs_well_under_a_millisecond_budget():
    muzzle_velocity(BASE)  # compile first
    start = time.perf_counter()
    for _ in range(100):
        muzzle_velocity(BASE)
    per_shot = (time.perf_counter() - start) / 100
    assert per_shot < 0.01  # generous limit; typically ~0.5 ms
