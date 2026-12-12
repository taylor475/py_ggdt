"""Gun optimizer: size the chamber or barrel for best performance.

Three modes, matching the original GGDT 4.6 optimizer:

- **Fixed barrel**: find the smallest chamber (reservoir) that reaches a chosen
  share, 95 % by default, of the highest velocity this barrel can achieve.
  Velocity only rises with chamber size, levelling off towards that limit, so
  there is no maximum to search for. (The original stopped where acceleration
  at the muzzle reached zero, which can leave much of the barrel's potential unused.)
- **Fixed chamber**: change the barrel length to get the highest muzzle velocity.
  (The original stopped where acceleration at the muzzle reached zero. Because
  the model accelerates the air column ahead of the projectile, that barrel is
  longer than the fastest one.)
- **Fixed length**: keep the overall length (chamber + barrel) and change how it
  is split between them, to get the highest muzzle velocity.

The chamber is treated as a tube of constant cross-section, so its length and
volume change together: ``volume = chamber_area * chamber_length``.

The original searched with 1 % tolerance using finite differences and
straight-line extrapolation, because each simulated shot took seconds. Here a
shot takes under a millisecond, so the searches use robust bracketing solvers
from SciPy with much tighter tolerances.
"""

from dataclasses import dataclass, replace

import numpy as np
from scipy.optimize import brentq, minimize_scalar

from ggdt.core.simulation import GunDesign, ShotResult, simulate

RELATIVE_TOLERANCE = 1e-4
MAX_BRACKET_STEPS = 40
SCAN_POINTS = 41
DEFAULT_VELOCITY_FRACTION = 0.95
# A chamber this many times larger than the gas volumes in play behaves as
# unlimited: its pressure stays practically constant during the shot.
UNLIMITED_CHAMBER_FACTOR = 1e4


class OptimizationError(RuntimeError):
    """The optimizer could not find a solution for this design."""


@dataclass
class OptimizationResult:
    """The optimized design and the quantities the original displayed."""

    design: GunDesign
    shot: ShotResult
    chamber_length: float   # m
    chamber_volume: float   # m^3
    barrel_length: float    # m
    barrel_volume: float    # m^3, bore area x barrel length
    evaluations: int        # number of simulated shots
    velocity_limit: float | None = None  # m/s, fixed barrel: velocity with an unlimited chamber

    @property
    def muzzle_velocity(self) -> float:
        return self.shot.muzzle_velocity

    @property
    def length_ratio(self) -> float:
        """Barrel length divided by chamber length."""
        return self.barrel_length / self.chamber_length

    @property
    def volume_ratio(self) -> float:
        """Barrel volume divided by chamber volume."""
        return self.barrel_volume / self.chamber_volume


class _Counter:
    def __init__(self):
        self.count = 0

    def run(self, design: GunDesign) -> ShotResult:
        self.count += 1
        return simulate(design)


def _result(design, chamber_area, counter, velocity_limit=None):
    shot = counter.run(design)
    return OptimizationResult(
        design=design,
        shot=shot,
        chamber_length=design.reservoir_volume / chamber_area,
        chamber_volume=design.reservoir_volume,
        barrel_length=design.barrel_length,
        barrel_volume=design.bore_area * design.barrel_length,
        evaluations=counter.count,
        velocity_limit=velocity_limit,
    )


def optimize_fixed_barrel(design: GunDesign, chamber_area: float,
                          velocity_fraction: float = DEFAULT_VELOCITY_FRACTION,
                          ) -> OptimizationResult:
    """Find the smallest chamber reaching a share of the barrel's achievable velocity.

    velocity_fraction is that share, between 0 and 1 (default 0.95).
    """
    if not 0.0 < velocity_fraction < 1.0:
        raise ValueError("velocity_fraction must be between 0 and 1.")
    counter = _Counter()

    def velocity(volume):
        return -_neg_muzzle_velocity(counter, replace(design, reservoir_volume=volume))

    # The achievable velocity: the same gun with an effectively unlimited chamber.
    gas_volumes = (design.reservoir_volume + design.valve_dead_volume
                   + design.bore_area * design.barrel_length)
    unlimited = UNLIMITED_CHAMBER_FACTOR * gas_volumes
    limit = velocity(unlimited)
    if limit <= 0.0:
        raise OptimizationError(
            "The projectile never leaves the barrel, even with an unlimited chamber. "
            "The barrel may be too long, or friction too high.")
    target = velocity_fraction * limit

    # Find a chamber that falls short of the target, then solve between it and
    # the unlimited chamber (velocity rises steadily with chamber size).
    lo = design.reservoir_volume
    steps = 0
    while velocity(lo) >= target:
        lo /= 2.0
        steps += 1
        if steps > MAX_BRACKET_STEPS:
            raise OptimizationError("Could not find a chamber small enough.")
    volume = brentq(lambda v: velocity(v) - target, lo, unlimited, rtol=RELATIVE_TOLERANCE)
    return _result(replace(design, reservoir_volume=volume), chamber_area, counter, limit)


def _maximize(neg_velocity, lo, hi):
    """Minimise neg_velocity on [lo, hi]: a coarse scan, then bounded Brent.

    The scan stops a bumpy velocity curve from trapping the search; the
    refinement then works between the neighbours of the best scan point.
    """
    grid = np.linspace(lo, hi, SCAN_POINTS)
    values = [neg_velocity(x) for x in grid]
    best = int(np.argmin(values))
    a = grid[max(best - 1, 0)]
    b = grid[min(best + 1, len(grid) - 1)]
    refined = minimize_scalar(neg_velocity, bounds=(a, b), method="bounded",
                              options={"xatol": RELATIVE_TOLERANCE * (hi - lo)})
    if refined.fun <= values[best]:
        return float(refined.x), float(refined.fun)
    return float(grid[best]), float(values[best])


def _neg_muzzle_velocity(counter, design):
    shot = counter.run(design)
    if shot.projectile_position[-1] <= design.barrel_length:
        return 0.0  # never left the barrel
    return -shot.muzzle_velocity


def optimize_fixed_chamber(design: GunDesign, chamber_area: float) -> OptimizationResult:
    """Find the barrel length that gives the highest muzzle velocity."""
    counter = _Counter()
    x0 = design.projectile_start

    def neg_velocity(length):
        return _neg_muzzle_velocity(counter, replace(design, barrel_length=length))

    # Shortest useful barrel: just past the projectile's starting position.
    lo = x0 + max(1e-3, 0.01 * (design.barrel_length - x0))
    # Double the barrel until velocity stops rising, so the peak is inside [lo, hi].
    hi = max(design.barrel_length, 2.0 * lo)
    steps = 0
    while neg_velocity(2.0 * hi) < neg_velocity(hi):
        hi *= 2.0
        steps += 1
        if steps > MAX_BRACKET_STEPS:
            raise OptimizationError("Muzzle velocity keeps rising with any barrel length.")
    length, best = _maximize(neg_velocity, lo, 2.0 * hi)
    if best == 0.0:
        raise OptimizationError("The projectile never leaves the barrel in this design.")
    return _result(replace(design, barrel_length=length), chamber_area, counter)


def optimize_fixed_length(design: GunDesign, chamber_area: float) -> OptimizationResult:
    """Split a fixed overall length between chamber and barrel for maximum velocity."""
    counter = _Counter()
    x0 = design.projectile_start
    chamber_length = design.reservoir_volume / chamber_area
    total = chamber_length + design.barrel_length

    min_barrel = x0 + 1e-3
    lo, hi = 0.01 * total, total - min_barrel
    if hi <= lo:
        raise OptimizationError("The overall length is too short to optimize.")

    def split(c):
        return replace(design, reservoir_volume=c * chamber_area, barrel_length=total - c)

    c, best = _maximize(lambda c: _neg_muzzle_velocity(counter, split(c)), lo, hi)
    if best == 0.0:
        raise OptimizationError("No split of this length lets the projectile leave the barrel.")
    return _result(split(c), chamber_area, counter)
