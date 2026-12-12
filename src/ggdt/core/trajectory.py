"""Exterior ballistics: the projectile's flight after it leaves the muzzle.

A point mass with aerodynamic drag and gravity, as in the original's Ballistic
Calculator (FUN_0042c160). Drag is 0.5 * rho * v^2 * A * Cd, with the drag
coefficient rising linearly above 300 m/s and doubled above 335 m/s as a simple
transonic drag rise. The time step grows during long flights: 1 ms for the first
second, then 2, 5 and 10 ms.

Launch and impact are at the same height. The original stopped at the first
step below launch height and reported that step's range; this interpolates to
the exact crossing. The original also updated the position with the
already-updated velocity plus half the acceleration term, counting the
acceleration 1.5 times per step; this uses the velocity from the start of the step.
"""

import math
from dataclasses import dataclass

import numpy as np
from numba import njit
from scipy.optimize import minimize_scalar

GRAVITY = 9.806          # m/s^2, as in the original
MAX_FLIGHT_TIME = 600.0  # s, safety stop


@dataclass
class Trajectory:
    x: np.ndarray            # m, downrange distance
    y: np.ndarray            # m, height above launch
    range: float             # m
    apogee: float            # m
    time_to_apogee: float    # s
    time_of_flight: float    # s
    elevation: float         # degrees


@njit(cache=True)
def _drag_factor(speed):
    if speed > 335.0:
        return 2.0
    if speed > 300.0:
        return 1.0 + (speed - 300.0) / 35.0
    return 1.0


@njit(cache=True)
def _fly(v0, elevation_deg, mass, drag_area, air_density):
    n_max = 200_000
    xs = np.empty(n_max)
    ys = np.empty(n_max)
    angle = math.radians(elevation_deg)
    vx = v0 * math.cos(angle)
    vy = v0 * math.sin(angle)
    x = 0.0
    y = 0.0
    t = 0.0
    apogee = 0.0
    t_apogee = 0.0
    n = 0
    xs[0] = 0.0
    ys[0] = 0.0
    n = 1
    while n < n_max and t < MAX_FLIGHT_TIME:
        if t < 1.0:
            dt = 0.001
        elif t < 2.0:
            dt = 0.002
        elif t < 3.0:
            dt = 0.005
        else:
            dt = 0.01
        speed = math.sqrt(vx * vx + vy * vy)
        drag = 0.5 * air_density * speed * speed * drag_area * _drag_factor(speed)
        if speed > 0.0:
            ax = -drag * vx / speed / mass
            ay = -drag * vy / speed / mass - GRAVITY
        else:
            ax = 0.0
            ay = -GRAVITY
        x_prev, y_prev = x, y
        x += vx * dt + 0.5 * ax * dt * dt
        y += vy * dt + 0.5 * ay * dt * dt
        vx += ax * dt
        vy += ay * dt
        t += dt
        if y > apogee:
            apogee = y
            t_apogee = t
        if y < 0.0:
            # Interpolate to the moment the projectile returns to launch height
            f = y_prev / (y_prev - y)
            x = x_prev + f * (x - x_prev)
            t = t - dt + f * dt
            y = 0.0
            xs[n] = x
            ys[n] = y
            n += 1
            break
        xs[n] = x
        ys[n] = y
        n += 1
    return xs[:n], ys[:n], x, apogee, t_apogee, t


def fly(muzzle_velocity: float, elevation: float, mass: float, diameter: float,
        drag_coefficient: float, air_density: float = 1.225) -> Trajectory:
    """Compute one trajectory. Elevation in degrees; SI units otherwise."""
    drag_area = math.pi / 4.0 * diameter ** 2 * drag_coefficient
    xs, ys, rng, apogee, t_apogee, t_flight = _fly(
        muzzle_velocity, elevation, mass, drag_area, air_density)
    return Trajectory(xs.copy(), ys.copy(), rng, apogee, t_apogee, t_flight, elevation)


def max_range(muzzle_velocity: float, mass: float, diameter: float,
              drag_coefficient: float, air_density: float = 1.225) -> Trajectory:
    """The trajectory at the elevation giving the longest range (to 0.01 degrees).

    The original stepped down from 45 degrees in whole degrees.
    """
    def neg_range(elevation):
        return -fly(muzzle_velocity, elevation, mass, diameter, drag_coefficient, air_density).range

    best = minimize_scalar(neg_range, bounds=(1.0, 89.0), method="bounded",
                           options={"xatol": 0.01})
    return fly(muzzle_velocity, float(best.x), mass, diameter, drag_coefficient, air_density)
