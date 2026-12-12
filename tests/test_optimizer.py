import math
import time
from dataclasses import replace

import pytest

from ggdt.core.simulation import GunDesign, muzzle_velocity, simulate
from ggdt.optimizer.optimize import (
    optimize_fixed_barrel,
    optimize_fixed_chamber,
    optimize_fixed_length,
)

CHAMBER_AREA = math.pi / 4 * 0.05 ** 2   # 50 mm inner-diameter chamber tube
BASE = GunDesign(reservoir_volume=CHAMBER_AREA * 0.3, barrel_length=1.0)


def exit_acceleration(design):
    return simulate(design).projectile_acceleration[-1]


def test_fixed_chamber_maximizes_velocity():
    r = optimize_fixed_chamber(BASE, CHAMBER_AREA)
    for factor in (0.9, 0.98, 1.02, 1.1):
        other = replace(r.design, barrel_length=factor * r.barrel_length)
        assert r.muzzle_velocity >= muzzle_velocity(other)
    assert r.chamber_volume == BASE.reservoir_volume


def test_fastest_barrel_is_shorter_than_zero_acceleration_barrel():
    # The air column ahead of the projectile makes long barrels slower, so the
    # projectile is still (slightly) accelerating when it leaves the fastest barrel.
    r = optimize_fixed_chamber(BASE, CHAMBER_AREA)
    assert exit_acceleration(r.design) > 0


def test_fixed_barrel_reaches_95_percent_of_achievable_velocity():
    r = optimize_fixed_barrel(BASE, CHAMBER_AREA)
    assert r.muzzle_velocity == pytest.approx(0.95 * r.velocity_limit, rel=1e-3)
    # It is the smallest such chamber: a smaller one falls short
    smaller = replace(r.design, reservoir_volume=0.9 * r.chamber_volume)
    assert muzzle_velocity(smaller) < 0.95 * r.velocity_limit
    # The limit is what a huge chamber gives
    huge = replace(BASE, reservoir_volume=1000 * r.chamber_volume)
    assert muzzle_velocity(huge) == pytest.approx(r.velocity_limit, rel=2e-3)
    assert r.barrel_length == BASE.barrel_length


def test_fixed_barrel_fraction_is_adjustable():
    r90 = optimize_fixed_barrel(BASE, CHAMBER_AREA, velocity_fraction=0.90)
    r99 = optimize_fixed_barrel(BASE, CHAMBER_AREA, velocity_fraction=0.99)
    assert r90.muzzle_velocity == pytest.approx(0.90 * r90.velocity_limit, rel=1e-3)
    assert r99.muzzle_velocity == pytest.approx(0.99 * r99.velocity_limit, rel=1e-3)
    assert r90.chamber_volume < r99.chamber_volume


@pytest.mark.parametrize("fraction", [0.0, 1.0, 1.5, -0.1])
def test_fixed_barrel_rejects_invalid_fraction(fraction):
    with pytest.raises(ValueError):
        optimize_fixed_barrel(BASE, CHAMBER_AREA, velocity_fraction=fraction)


def test_fixed_length_maximizes_velocity():
    total = BASE.reservoir_volume / CHAMBER_AREA + BASE.barrel_length
    r = optimize_fixed_length(BASE, CHAMBER_AREA)
    assert r.chamber_length + r.barrel_length == pytest.approx(total)
    for factor in (0.9, 1.1):
        c = r.chamber_length * factor
        other = replace(BASE, reservoir_volume=c * CHAMBER_AREA, barrel_length=total - c)
        assert r.muzzle_velocity >= muzzle_velocity(other)


def test_reported_ratios():
    r = optimize_fixed_chamber(BASE, CHAMBER_AREA)
    assert r.length_ratio == pytest.approx(r.barrel_length / r.chamber_length)
    assert r.barrel_volume == pytest.approx(BASE.bore_area * r.barrel_length)
    assert r.volume_ratio == pytest.approx(r.barrel_volume / r.chamber_volume)


@pytest.mark.parametrize("optimize", [optimize_fixed_barrel, optimize_fixed_chamber,
                                      optimize_fixed_length])
def test_optimizer_runs_in_under_a_second(optimize):
    optimize(BASE, CHAMBER_AREA)  # compile first
    start = time.perf_counter()
    optimize(BASE, CHAMBER_AREA)
    assert time.perf_counter() - start < 1.0
