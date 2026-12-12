# Ballistic calculator, gun scaler and automatic values

Reconstructed from the Ghidra export of `ggdt4.6.exe`.

## Ballistic calculator (`frmBallistic`, `FUN_0042c160`)

Implemented in `src/ggdt/core/trajectory.py`.

A point mass launched at the muzzle velocity and elevation, from and back to
launch height, with gravity (9.806 m/s²) and drag:

```
drag = 0.5 · ρ_air · v² · A · Cd · k(v)
k(v) = 1                        for v ≤ 300 m/s
       1 + (v − 300) / 35       for 300 < v ≤ 335 m/s
       2                        above 335 m/s     (a simple transonic drag rise)
```

`A` is the projectile's cross-section and `ρ_air` the air density at the set
altitude. The time step is 1 ms for the first second of flight, then 2, 5 and
10 ms after 1, 2 and 3 seconds.

Outputs: range, apogee, time to apogee, time to impact, and the trajectory.

**Max range:** the original started at 45° and lowered the elevation one degree
at a time until the range stopped increasing. The rewrite searches 1–89° with
bounded Brent minimisation to 0.01°.

**Changes from the original:**

- The original updated the position using the already-updated velocity *plus*
  half the acceleration term, counting the acceleration 1.5 times per step
  (range 0.2 % short in a vacuum test). Fixed here and in the interior
  simulation (bug 11 in `simulation-model.md`).
- The original reported the range at the first step below launch height. The
  rewrite interpolates to the exact crossing.
- Projectile mass in ounces and grains used the original's ounce factor (bug 6).

## Gun scaler (`frmScaler`, `FUN_00422900`)

Implemented in `src/ggdt/scaler.py`. Each selected item is multiplied by the
scale factor `k`; dependent values follow:

| Item | Scaled |
|---|---|
| Barrel length | barrel length |
| Barrel bore | bore diameter, reservoir inner diameter |
| Valve seat | seat and piston diameter (× k), flow area (× k²), piston mass, pilot volume, dead volume (× k³) |
| Reservoir length | reservoir length |
| Reservoir OD | reservoir outer diameter |

Afterwards, values set to be calculated automatically are recalculated. In the
original, a flow given as efficiency (% of seat area) was left unchanged, which
scales the flow area by k² through the seat; a Cv or Kv value was multiplied by
k². The rewrite stores the flow area itself and multiplies it by k², which is
the same in both cases.

## Reservoir geometry

The reservoir is an annulus: `volume = π/4 · (OD² − ID²) · length`. This fits a
coaxial gun, where the reservoir surrounds the barrel; scaling the bore also
scales the reservoir ID. A plain tube has ID 0. The setting "Volume defined by
length" decides which of length and volume is entered and which is calculated.

## Automatic values (`FUN_00439090`)

Unless the user chooses to enter them (Settings), these are calculated:

| Value | Rule |
|---|---|
| Valve flow area | 35 % of the seat area |
| Piston diameter | √2 × seat diameter (twice the seat area) |
| Pilot vent diameter | 0.15 in, set together with the piston diameter |
| Piston mass | `1.3 g/cm³ · π · (0.15 · d²/4 + 0.1 · d)`, d in cm |
| Pilot volume | `π/4 · d_piston² · 0.3 · d_seat` (1.2 × the piston's swept volume) |
| Dead volume | `π/4 · (d_piston² − d_seat²) · d_seat` |

The original evaluated the piston-mass rule with `d` in whichever length unit
was on screen, so the same piston weighed about 2.6 g in metric and 4.5 g in
imperial. The rewrite always uses cm (bug 10 in `simulation-model.md`).

## Validation thresholds

Two warning thresholds were lost in decompilation (both compare against a value
Ghidra shows only as `__vbaFpR8()`). The rewrite uses:

- "Valve flow coefficient optimistic": flow area above 60 % of the seat area
  ("impossibly large" above 100 %, as in the original).
- "Pilot volume too small": not more than the piston's swept volume
  (`A_piston · d_seat / 4`); "marginal": below 1.1 × that.

These can be replaced with the original values if they are recovered from the
`.exe` (around `0x432b41` and `0x433133`).
