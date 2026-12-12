# GGDT 4.6 optimizer (reconstruction notes)

Reconstructed from the Ghidra export of `ggdt4.6.exe` (form `frmOptimizer`).
Implemented in `src/ggdt/optimizer/optimize.py`.

## Modes

The form offers three modes (option buttons in the "Optimization Method" frame).
Their explanation texts are quoted from the program.

| Mode | Routine | What changes | Goal (from the original's explanation text) |
|---|---|---|---|
| Fixed Barrel | `FUN_0043dca0` | chamber size | "Chamber length is modified until acceleration is zero when the projectile exits the muzzle." |
| Fixed Chamber | `FUN_0043f030` | barrel length | "Barrel length is modified until acceleration is zero when the projectile exits the muzzle." |
| Fixed Length | `FUN_0043c430` | split of chamber + barrel length | "Barrel to chamber length ratio is modified to determine maximum velocity." |

The chamber is a tube of fixed inner diameter, so changing its length changes
its volume. Depending on a configuration setting, the original edits either the
chamber volume or its length; the two stay consistent through the inner diameter.

## How the original searched

Each search re-runs the full simulation and reads results from the last rows of
its data table. Each stops when the relative change is below 1 % (`0.01`).

- **Fixed Length:** bisection on the chamber length between 0 and the overall
  length. The slope of muzzle velocity is estimated by re-running with the chamber
  0.1 % larger (`× 1.001`); a positive slope moves the lower bound up, otherwise
  the upper bound comes down.
- **Fixed Barrel:** secant step. Exit acceleration is measured at the current
  chamber size and at 0.1 % larger, and the straight line through them is
  extrapolated to zero. A negative result halves the chamber instead.
- **Fixed Chamber:** a single run per step. The last two rows of the data table
  (position and acceleration) define a straight line, extrapolated to zero
  acceleration to give the next barrel length.

## Results displayed

Chamber length and volume, barrel length and volume (`π/4 · bore² · length`),
length ratio and volume ratio, all rounded to 2 decimals. The explanation text
describes the ratios as barrel to chamber.

## The rewrite

**Decision (2026-12-11): Fixed Chamber finds maximum muzzle velocity** instead of
the original's zero-acceleration criterion. Fixed Length already did.

Why they differ: the model accelerates the air column ahead of the projectile
along with it, and a longer barrel holds more air. So the barrel where the
acceleration at the muzzle reaches zero is longer than the fastest barrel. For
the default test design (589 cc chamber), the zero-acceleration barrel is 5.22 m
(195.2 m/s); the fastest is 4.47 m (196.0 m/s).

**Decision (2026-12-11): Fixed Barrel finds the smallest chamber that reaches
95 % of the achievable velocity**, with the percentage adjustable. Muzzle
velocity only rises with chamber size, levelling off towards a limit, so there is
no maximum to search for. The original's zero-acceleration rule gave 75 cc and
86.7 m/s for the test design, about half of what its barrel can achieve.

For the test design (1 m barrel, limit 167.4 m/s):

| Share of limit | Chamber | Velocity |
|---|---|---|
| 90 % | 573 cc | 150.7 m/s |
| 95 % | 1,169 cc | 159.0 m/s |
| 99 % | 6,063 cc | 165.7 m/s |

The last few percent of velocity cost a much larger chamber.

Methods (SciPy, instead of the original's 1 % searches):

- **Fixed Barrel:** the achievable velocity is the muzzle velocity with a chamber
  10,000 times the gas volumes in play (reservoir, dead volume and barrel), whose
  pressure stays practically constant. The chamber is then halved until it falls
  short of the target, and Brent's method (`brentq`, relative tolerance 1e-4)
  solves between that and the unlimited chamber.
- **Fixed Chamber:** double the barrel length until velocity stops rising, then
  maximise velocity on that range.
- **Fixed Length:** maximise velocity over the split.

Maximising is a 41-point scan followed by bounded Brent minimisation
(`minimize_scalar`) between the best point's neighbours, so a bumpy velocity
curve can't trap the search. A projectile that never leaves the barrel counts as
zero velocity.

Each mode takes roughly 10–60 simulated shots, about 5–55 ms in total.
