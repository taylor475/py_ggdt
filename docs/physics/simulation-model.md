# GGDT 4.6 simulation model (reconstruction notes)

Reconstructed from a Ghidra decompilation of the original `ggdt4.6.exe`.
Addresses (`FUN_xxxxxxxx`, `DAT_xxxxxxxx`) refer to that binary, so every
statement here can be checked against the decompiled source.

Confidence markers:

- **[confirmed]**: read directly from decompiled arithmetic.
- **[inferred]**: the variable's meaning is deduced from how it is used; the
  math itself is confirmed.
- **[gap]**: operands or constants were lost in decompilation; must be recovered
  from the binary or matched against the original program's output.

## 1. What the program models

A pneumatic gun. A **reservoir** of compressed gas discharges through a **valve**
into a **barrel**, accelerating a **projectile**. The gas state in each volume is
tracked as mass and temperature. Pressure follows from the ideal gas law with
temperature-dependent gas properties.

## 2. Integration scheme

[confirmed] `FUN_0042d890` (main loop)

- Fixed time step `dt = 1e-5 s` (constant `0x3ee4f8b588e368f1`).
- Explicit (forward Euler) integration: each step computes flows from the
  current state, then updates every state variable.
- Order of operations per step:
  1. `FUN_0042f0d0`: projectile force, acceleration, velocity, position.
  2. `FUN_0042e920`: valve motion (depends on valve type).
  3. `FUN_0042e030`: main valve flow and projectile blow-by flow.
  4. `FUN_0042df10`: pilot chamber flows (valve types 0 and 1 only).
  5. Reservoir update, barrel update, pilot chamber update (inline in the main loop).
  6. Every 25 steps, append a row to the chart (`FUN_004381b0`).
  7. `t += dt`, then check stop conditions (`FUN_0042fde0`).
- After the loop, results are displayed (`FUN_0042f680`) and warnings are
  checked (`FUN_00433790`).

### Stop conditions [confirmed] `FUN_0042fde0`

The simulation stops when any of these is true:

- `t > 0.01 s` and projectile velocity `<= 0` (projectile stalled)
- `t > 0.25 s` (hard time limit)
- projectile position `>` barrel length (projectile left the muzzle)

## 3. Gas properties

### Gas constant [confirmed math, gap in table] `FUN_00434a40`

`R = 8314 / M` (J/kg·K), where `M` is the molar mass of the selected gas.

- The only case Ghidra recovered is `M = 28.966` (air).
- **[gap]** The program offers 7 gases (`comboGas`). Their molar masses sit in a
  switch jump table at `0x00434bb8` that Ghidra could not decode.

### Ratio of specific heats γ(T) [confirmed for one gas] `FUN_004350b0`

Piecewise linear in temperature `T` (K). Recovered values (air):

| Range | γ(T) |
|---|---|
| T ≤ 350 K | `1.401 + (-0.003 / 100) · (T - 250)` |
| T > 350 K | `1.398 + (-0.062 / 650) · (T - 350)` |

This gives γ = 1.401 at 250 K, 1.398 at 350 K and 1.336 at 1000 K, which
matches published values for air. **[gap]** The other gases' values are in the
jump table at `0x00435450`.

### Specific heat at constant pressure c_p(T) [confirmed for one gas] `FUN_00434be0`

In kJ/kg·K, same piecewise form (air):

| Range | c_p(T) |
|---|---|
| T ≤ 350 K | `1.003 + (0.005 / 100) · (T - 250)` |
| T > 350 K | `1.008 + (0.134 / 650) · (T - 350)` |

**[gap]** Other gases: jump table at `0x00435038`.

### Specific heat at constant volume [confirmed] `FUN_00435060`

`c_v(T) = c_p(T) / γ(T)` in kJ/kg·K. The energy equations multiply by 1000 to
convert to J/kg·K.

### Liquefaction check [confirmed structure, gap in table] `FUN_00433d60`

Run after the simulation. It compares the final gas state against a
per-gas saturation curve and sets the "Possible gas liquification" warning.
The recovered case contains constants 126.25, 63.15 and 3,397,800 (`0x4149eeac…`),
which look like a critical temperature, triple point and critical pressure (Pa).
**[gap]** Exact formula operands were lost in VB Variant arithmetic; table at `0x004341e8`.

## 4. Orifice mass flow [mostly confirmed] `FUN_00435480`

`mdot = flow(A, p1, T1, p2, T2)` with sign: positive when `p1 > p2`.

1. Upstream is whichever side has the higher pressure.
2. γ is taken at the upstream temperature.
3. Mach number from the pressure ratio, capped at 1 (choked flow):
   `M = sqrt( 2/(γ-1) · ((p_up/p_down)^((γ-1)/γ) - 1) )`, `M ≤ 1`
4. Isentropic mass flux:
   `mdot = A · p_up · sqrt(γ / (R · T_up)) · M · (1 + (γ-1)/2 · M²)^(-(γ+1)/(2(γ-1)))`
5. Multiplied by an empirical correction `(1 + 0.462 · x^n)`.
   **[gap]** The base `x` and exponent `n` of this correction were lost
   (`__vbaPowerR8()` with no recovered operands).

**[gap]** Ghidra shows `_DAT_00443134` (reservoir pressure) in step 4 where the
upstream pressure should be. This is probably an aliasing artefact (the
caller often passes `&DAT_00443134` as `p1`), but it must be checked.

## 5. State variables

[inferred] meanings of the main globals:

| Address | Meaning | Units |
|---|---|---|
| `4431c4` | time `t` | s |
| `44312c` | reservoir volume | m³ |
| `4431cc` | reservoir gas mass | kg |
| `4431dc` | reservoir density | kg/m³ |
| `4431d4` | reservoir temperature (held constant) | K |
| `443134` | reservoir pressure | Pa |
| `4432d0` | barrel gas mass | kg |
| `4432c0` | barrel gas volume | m³ |
| `4432c8` | barrel gas density | kg/m³ |
| `4431b4` | barrel gas temperature | K |
| `4431bc` | barrel gas pressure | Pa |
| `443194` | projectile position | m |
| `44318c` | projectile velocity | m/s |
| `443184` | projectile acceleration | m/s² |
| `4432b0` | projectile start position | m |
| `4431a4` | barrel length | m |
| `44319c` | bore area | m² |
| `44317c` | projectile cross-section area | m² |
| `443174` | projectile mass | kg |
| `4432a0` | projectile friction force | N |
| `4431ac` | valve dead volume | m³ |
| `4430c0` | atmospheric pressure | Pa |
| `4430c8` | atmospheric air density | kg/m³ |
| `4431e4` | valve type (`comboValve` index 0–4) | — |
| `4431e8` | number of valves | — |
| `443164` | valve lift (opening) | m |
| `44316c` | maximum valve lift | m |
| `44314c` | valve seat flow area | m² |
| `4432d8` | mass flow reservoir → barrel | kg/s |
| `4432e0` | blow-by mass flow past projectile | kg/s |

**[gap]** `FUN_0042fe60`, which reads the input fields into these globals, timed
out in Ghidra. The mapping above is deduced from usage and should be confirmed
against that routine.

## 6. Equations per step

### Projectile [confirmed] `FUN_0042f0d0`

- Gas force on the base, minus the force of the air ahead of it:
  `F = (p_base - p_front) · A_proj`
  - `p_base` and `p_front` are stagnation-corrected values from
    `FUN_00434810` (isentropic `p/p0 = (1 + (γ-1)/2 · M²)^(-γ/(γ-1))`) and
    `FUN_00434210` (a shock relation, used once the air ahead goes supersonic).
- Friction: if the projectile is stationary and `F < friction`, it doesn't move;
  otherwise `friction / 2` is subtracted (dynamic friction is half of static).
- The column of air ahead of the projectile is accelerated with it:
  `a = (F - friction/2) / (m_proj + ρ_air · A_bore · (L_barrel - x))`
- Update: `v += a·dt`, `x += v·dt + a·dt²/2`. Position can't go below the
  start position.
- Work done on the projectile this step: `W = Δx · F` (`4432b8`), used in the
  barrel energy equation.

### Valve [confirmed] `FUN_0042e920`, by valve type

- **Types 0 and 1 (pilot / piston valves):** a piston of mass `44315c` is driven
  by reservoir, barrel and pilot-chamber pressures acting on the seat and piston
  areas, minus a spring-like bias of `3 psi · (1 + lift / max_lift / 10)`
  (`20684.28 Pa` = 3 psi). Types 0 and 1 differ in which pressures act on which
  face. The piston bounces off both end stops with a restitution of 0.05.
- **Type 2:** opens fully at the first step after `t = 0`.
- **Type 3 (hammer-struck valve):** lift follows from hammer force, mass and
  distance, using a closed-form expression with a square root. Partially
  confirmed; some intermediate values were lost.
- **Type 4 (timed valve):** lift ramps open linearly over the opening time,
  stays fully open for the dwell time, then closes linearly.

### Main valve flow [confirmed] `FUN_0042e030`

- Flow area = `lift / max_lift · seat_area · number_of_valves`.
- Barrel choking warnings:
  - area > 65 % of the bore area: "Barrel potentially choking flow", area limited to 0.65 · bore
  - area > 95 %: "Barrel choking flow", area limited to 0.95 · bore
- Reservoir → barrel flow uses `FUN_00435480`. If this step's flow would push the
  barrel pressure above the reservoir pressure, the flow is reduced so the two
  just equalise.
- Blow-by past the projectile: flow area `0.05 · (A_bore - A_proj)`, from
  the barrel to the air ahead of the projectile.

### Pilot chamber [confirmed] `FUN_0042df10`, valve types 0 and 1

- Fills from the reservoir through a bleed orifice of area
  `min(vent_area / 20, 8e-8 m²)`.
- Empties to atmosphere through the vent area.
- If the chamber would go below zero mass, outflow is clamped.

### Volume updates [confirmed] main loop

Reservoir (temperature held constant):

```
m_res -= (mdot_valve + n_valves · mdot_pilot_in) · dt
ρ_res  = m_res / V_res
p_res  = ρ_res · R · T_res
```

Barrel (energy balance, explicit):

```
m_new = m_old + (mdot_in - mdot_blowby) · dt        (floored at 1e-20)
V     = x_proj · A_bore + V_dead
T_new = ( c_v·T_res·mdot_in·dt
        + (T_old - W / (c_v·1000) / m_old) · m_old
        - T_old · mdot_blowby · dt ) / m_new          (floored at 1 K)
p     = (m_new / V) · R · T_new
```

The pilot chamber uses the same form, with half the piston work
(`/ 2.0`) and a floor that holds the previous temperature instead of 1 K.

## 7. Outputs

[confirmed] `FUN_0042f680`, `FUN_004357b0`

- Shot time (ms), pressure drop in the reservoir (bar or psi), muzzle velocity
  (m/s or ft/s), muzzle energy (J or ft·lbf, factor 0.7377).
- Time-series export columns: time (ms), projectile acceleration (g), velocity,
  position, reservoir pressure, barrel pressure, barrel temperature, valve position.

## 8. Notes for the rewrite

- Redrawing the chart every 25 steps is the likely cause of most of the original's
  slowness. The new version should compute everything first and draw once.
- With `dt = 1e-5 s`, a 20 ms shot is 2,000 steps. Compiled with Numba, this
  should take well under a millisecond, so the optimizer can afford thousands of runs.
- To reproduce the original's results exactly, keep the same step order, the same
  fixed `dt` and the same clamps (`1e-20`, `1 K`, `0.05` restitution).

## 9. Open gaps (to resolve)

1. Gas tables for the other 6 gases (jump tables at `0x00434bb8`, `0x00435038`,
   `0x00435450`, `0x004341e8`).
2. Input-reading routine `FUN_0042fe60` (Ghidra timed out).
3. Operands lost in VB Variant arithmetic: `FUN_00434210`, `FUN_00434810`,
   `FUN_00433d60`, and the correction term at the end of `FUN_00435480`.
4. Valve type 3 (hammer) intermediate values.
5. Optimizer (`frmOptimizer`, `FUN_0043c430`, `FUN_0043dca0`, `FUN_0043f030`): not yet read.
