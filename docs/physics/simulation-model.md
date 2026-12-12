# GGDT 4.6 simulation model (reconstruction notes)

Reconstructed from `ggdt4.6.exe` using a Ghidra decompilation, then by reading the
machine code directly wherever Ghidra lost values (jump tables, VB Variant
arithmetic, one function Ghidra could not decompile). Addresses (`FUN_xxxxxxxx`,
`0x443xxx`) refer to that binary, so every statement can be checked against it.

Status: **the simulator is fully recovered.** Section 10 lists the behaviours of the
original that look like bugs; each needs a decision before implementation.
The optimizer has not been read yet.

## 1. What the program models

A pneumatic gun. A **reservoir** of compressed gas discharges through a **valve**
into a **barrel**, accelerating a **projectile**. Gas in each volume is tracked as
mass and temperature; pressure follows from the ideal gas law with
temperature-dependent properties.

Selectable gases (`comboGas`, index 0–6): Air, CO₂, Hydrogen, Helium, Nitrogen,
Steam, Custom.

Valve types (`comboValve`, index 0–4): Chamber Seal, Barrel Seal, Burst Disc,
Hammer, Generic.

## 2. Integration scheme

`FUN_0042d890` (main loop)

- Fixed time step `dt = 1e-5 s`.
- Explicit (forward Euler): each step computes flows from the current state, then
  updates every state variable.
- Order per step:
  1. `FUN_0042f0d0`: projectile force, acceleration, velocity, position.
  2. `FUN_0042e920`: valve motion (depends on valve type).
  3. `FUN_0042e030`: main valve flow and projectile blow-by flow.
  4. `FUN_0042df10`: pilot chamber flows (Chamber Seal and Barrel Seal only).
  5. Reservoir, barrel and pilot-chamber updates (inline in the main loop).
  6. Every 25 steps, append a row to the chart (`FUN_004381b0`).
  7. `t += dt`, then check stop conditions (`FUN_0042fde0`).
- After the loop: results display (`FUN_0042f680`), warnings (`FUN_00433790`).

### Stop conditions `FUN_0042fde0`

Stop when any is true:

- `t > 0.01 s` and projectile velocity `<= 0` (projectile stalled)
- `t > 0.25 s`
- projectile position `>` barrel length (left the muzzle)

## 3. Gas properties

### Gas constant `FUN_00434a40`

`R = 8314 / M` J/(kg·K).

| Gas | M (kg/kmol) |
|---|---|
| Air | 28.966 |
| CO₂ | 44.01 |
| Hydrogen | 2.016 |
| Helium | 4.002 |
| Nitrogen | 28.013 |
| Steam | 18.015 |
| Custom | user value (custom-gas form, record offset `+0x20`) |

### γ(T) `FUN_004350b0` and c_p(T) `FUN_00434be0`

Piecewise linear in T (kelvin), switching at 350 K:

```
T < 350 K :  value = a_lo + s_lo · (T - 250)
T ≥ 350 K :  value = a_hi + s_hi · (T - 350)
```

γ:

| Gas | a_lo | s_lo | a_hi | s_hi |
|---|---|---|---|---|
| Air | 1.401 | −0.003/100 | 1.398 | −0.062/650 |
| CO₂ | 1.314 | −0.046/100 | 1.268 | −0.087/650 |
| Hydrogen | 1.416 | −0.016/100 | 1.400 | −0.020/650 |
| Helium | constant **1.384** (see §10) | | | |
| Nitrogen | 1.400 | −0.001/100 | 1.399 | −0.058/650 |
| Steam | constant **1.7** (see §10) | | | |
| Custom | `g0 + g1·T` (record offsets `+0x10`, `+0x18`) | | | |

c_p in kJ/(kg·K):

| Gas | a_lo | s_lo | a_hi | s_hi |
|---|---|---|---|---|
| Air | 1.003 | 0.005/100 | 1.008 | 0.134/650 |
| CO₂ | 0.791 | 0.104/100 | 0.895 | 0.339/650 |
| Hydrogen | 14.051 | 0.376/100 | 14.427 | 0.556/650 |
| Helium | constant 5.193 | | | |
| Nitrogen | 1.039 | 0.002/100 | 1.041 | 0.126/650 |
| Steam | `(6.97 + 0.003464·T − 4.83e-7·T²) / 0.018015` at all T (see §10) | | | |
| Custom | `c0 + c1·T` (record offsets `+0x00`, `+0x08`) | | | |

### c_v `FUN_00435060`

`c_v(T) = c_p(T) / γ(T)` in kJ/(kg·K); energy equations multiply by 1000.

## 4. Atmosphere

- Default: `p_atm = 101330 Pa`, `ρ_air = 1.225 kg/m³` (`0x4430c0`, `0x4430c8`).
- Optional altitude `h` (metres; entered in feet when imperial units are selected)
  in the config form, `FUN_0042ae40` area:

```
p_atm = 1 / (9.87112869543132e-06 + 1.17197158509061e-09·h + 8.20619500918129e-14·h²
             + 4.24431702536488e-18·h³ + 2.20462329250301e-22·h⁴ + 1.4696038908295e-26·h⁵)
ρ_air = 1 / (0.816329267409428 + 7.89656837331484e-05·h + 4.70772116155895e-09·h²
             + 1.53644444040785e-13·h³ + 4.51715967589257e-18·h⁴ + 1.63058118831337e-21·h⁵)
```

## 5. Orifice mass flow `FUN_00435480`

`flow(A, p1, T1, p2, T2)`; positive when `p1 > p2`, negative otherwise.

```
(p_up, T_up, p_dn) = side with the higher pressure, then the other side
γ    = γ(T_up)
M    = min(1, sqrt( 2/(γ-1) · ((p_up/p_dn)^((γ-1)/γ) - 1) ))
flux = A · P_RES · M · sqrt(γ / (R · T_up)) / (1 + (γ-1)/2 · M²)^((γ+1)/(2(γ-1)))
mdot = sign · flux · (1 + 0.462 · (M - 1)²)
```

`P_RES` is the **reservoir** pressure (`0x443134`), hard-coded, not `p_up` (see §10).
The last factor is an empirical correction: 1 at choked flow, 1.462 as M → 0.

## 6. Inputs and derived quantities

`FUN_0042fe60` (read from machine code; Ghidra timed out). Each field has metric
and imperial variants; conversion factors are in the code at the listed addresses.

| Global | Meaning | Source field |
|---|---|---|
| `4431d4` | reservoir temperature (K, held constant) | `txtResTemp` (°C or °F) |
| `443134` | reservoir pressure (Pa) | `txtResPres` (bar or psi) |
| `44312c` | reservoir volume (m³) | `txtResVol` (cc or in³) |
| `4431dc` | reservoir density = `p / (R·T)` | derived |
| `4431cc` | reservoir gas mass = `ρ · V` | derived |
| `4431e4` | valve type | `comboValve` |
| `4431e8` | number of valves | `txtValNum` |
| `4431f0` | open time, Generic valve (s) | `txtValOpen` (ms) |
| `4431f8` | dwell time, Generic valve (s) | `txtValDwell` (ms) |
| `443238` | pilot vent area (m²) | `txtValVent` (diameter) |
| `443144` | valve seat area (m²) | `txtValSeat` (diameter) |
| `443240` | seat circumference = `π · d_seat` | derived |
| `44316c` | maximum valve lift = `d_seat / 4` | derived |
| `44314c` | effective valve flow area (m²) | `txtValCoef`: Cv (×0.196419…), Kv (×0.169942…) or % of seat area |
| `443154` | valve piston area (m²) | `txtValPDiam` (diameter) |
| `44315c` | valve piston mass (kg) | `txtValPMas` |
| `44313c` | pilot chamber volume (m³) | `txtValPVol` |
| `443280` | hammer mass (kg) | `txtVHamMass` |
| `443278` | hammer force (N) | `txtVHamForce` |
| `443288` | hammer travel (m) | `txtVHamDist` |
| `443298` | hammer: `F · dist / (p_res · A_seat)` | derived |
| `443290` | hammer: `8 · m_ham · 443298² / F / dist` | derived |
| `44317c` | projectile area (m²) | `txtProDiam` (diameter) |
| `443194` | projectile position (m); start value from field | `txtProInit` |
| `4432b0` | projectile start position | copy of the above |
| `4432a0` | friction force (N) = friction pressure × projectile area | `txtProFric` (bar or psi) |
| `443174` | projectile mass (kg) | `txtProMas` (g, oz or grains) |
| `44319c` | bore area (m²) | `txtBarBore` (diameter) |
| `4431a4` | barrel length (m) | `txtBarLen` |
| `4431ac` | valve dead volume (m³); `0` is replaced by `5e-7` | `txtValDVol` |

Initial state: projectile at rest; barrel gas at `p_atm` and the reservoir
temperature; barrel volume `x0 · A_bore + V_dead`. Pilot chamber starts at a
pressure balancing the piston (uses the 3 psi bias, `20684.28 Pa`), at the
reservoir temperature.

## 7. Equations per step

### Projectile `FUN_0042f0d0`

Gas speeds of sound:

```
a_b   = sqrt(γ(T_b) · R · T_b)         barrel gas
a_air = sqrt(γ(T_res) · R · T_res)     "air" ahead (uses the propellant gas, see §10)
M_b   = v / a_b,   M_air = v / a_air
```

Pressure on the base (gas expanding behind a moving projectile):

```
if M_b ≤ 1:  p_base = p_b · iso(γ_b, M_b)
else:        p_base = (ρ_b · v² / γ_b) · iso(γ_b, 1)
iso(γ, M) = (1 + (γ-1)/2 · M²)^(-γ/(γ-1))          FUN_00434810
```

Pressure on the front (air ahead compressed):

```
p_front = p_atm / iso(γ_air, M_air)
if M_air > 1:  p_front = p_front / shock(γ_air, M_air)        (see §10)
shock(γ, M) = ((γ+1)/2)^((γ+1)/(γ-1)) · M^(2γ/(γ-1))
              / [ (1 + (γ-1)/2 · M²)^(γ/(γ-1)) · (γM² - (γ-1)/2)^(1/(γ-1)) ]   FUN_00434210
```

`shock` is the normal-shock stagnation-pressure ratio `p02/p01`.

Force and motion:

```
F = (p_base - p_front) · A_proj
if v == 0 and F < friction:  F = friction / 2          (stays at rest)
net = F - friction / 2
if net > 0:  a = net / (m + ρ_air · A_bore · (L - x))   (air column ahead moves too)
else:        a = net / m
v += a · dt
x += v · dt + a · dt² / 2         (uses the updated v)
if x < x0:   x = x0, v = 0, a = 0
W = (x_new - x_old) · F           (work, used in the barrel energy balance)
```

### Valve motion `FUN_0042e920`

- **Chamber Seal (0) and Barrel Seal (1):** a piston of mass `m_p` moves under

  ```
  Seal 0: F = A_seat·p_res + (A_piston - A_seat)·p_b    - A_piston·p_pilot
  Seal 1: F = A_seat·p_b   + (A_piston - A_seat)·p_res  - A_piston·p_pilot
  F -= (A_seat or A_piston - A_seat) · 20684.28 · (1 + lift / max_lift / 10)
  ```

  (the bias term uses `A_seat` for type 0 and `A_piston - A_seat` for type 1).
  Then `a = F / m_p`, `v += a·dt`, `lift += v·dt + a·dt²/2`. At either end stop
  the piston rebounds with `v = -0.05 · v`. Piston work `(Δlift) · F` is
  removed from the pilot chamber's energy.
- **Burst Disc (2):** fully open from the first step after `t = 0`.
- **Hammer (3):** closed form from `443290`, `443298`, hammer mass, force and
  travel. The valve opens along a parabola, stays open, then closes ballistically
  under reservoir pressure: `lift = max_lift - (A_seat·p_res·0.5 / m_ham)·(t - t_open - t_hold)²`.
  Clamped to `[0, max_lift]`. Exact phase times are at `0x42ebb0`–`0x42ef90`.
- **Generic (4):** opens linearly over the open time, stays fully open for the
  dwell time, then closes linearly over the open time.

### Main valve flow `FUN_0042e030`

```
area = lift / max_lift · A_flow · n_valves
if area > 0.65 · A_bore:  warn "Barrel potentially choking flow"; area = 0.65 · A_bore
if area > 0.95 · A_bore:  warn "Barrel choking flow";             area = 0.95 · A_bore
mdot_in = flow(area, p_res, T_res, p_b, T_b)
```

If the step would push the barrel pressure above the reservoir pressure,
`mdot_in` is reduced so the two just equalise.

Blow-by past the projectile:

```
p_up   = p_b · (1 + (γ_b-1)/2 · M_b²)^(-γ_b/(γ_b-1))        same as p_base, M_b uncapped
p_dn   = p_atm / (1 + 0.1995 · M²)^(-1.399/0.399)            air ahead, γ fixed at 1.399
mdot_out = flow(0.05 · (A_bore - A_proj), p_up, T_b, p_dn, ·)
```

It is limited so the barrel pressure can't drop below `p_atm`, and is skipped
while the barrel is below atmospheric pressure. The Mach number used in `p_dn`
comes from a square root whose argument Ghidra lost (`0x42e650`–`0x42e6c0`); it is
most likely `v / a_air`. To be confirmed against reference runs.

### Pilot chamber `FUN_0042df10` (valve types 0 and 1)

```
bleed area = min(A_vent / 20, 8e-8 m²)
mdot_pilot_in  = flow(bleed, p_res, T_res, p_pilot, T_pilot)
mdot_pilot_out = flow(A_vent, p_pilot, T_pilot, p_atm, T_res)
if m_pilot + (in - out)·dt < 0:  out = in + m_pilot/dt - 1e-10
```

### Volume updates (main loop)

Reservoir (isothermal):

```
m_res -= (mdot_in + n_valves · mdot_pilot_in) · dt
ρ_res  = m_res / V_res
p_res  = ρ_res · R · T_res
```

Barrel:

```
m_new = m_old + (mdot_in - mdot_out) · dt        (if < 0, set to 1e-20)
V     = x · A_bore + V_dead
c_v   = c_v(T_old)
T_new = ( T_res · mdot_in · dt
        + (T_old - W / (c_v · 1000) / m_old) · m_old
        - T_old · mdot_out · dt ) / m_new         (if < 1 K, set to 1 K)
p_b   = (m_new / V) · R · T_new
```

Pilot chamber: the same form, with half the piston work and a temperature floor
that keeps the previous value instead of 1 K.

## 8. Liquefaction warning `FUN_00433d60`

Run once, after the shot, on the final barrel pressure and temperature:

```
if T > T_c:  no warning
B = (T_c - T_tp) / (P_c² - P_tp²);   A = T_c - B · P_c²
if T < A + B · p²:  warn "Possible gas liquification"
```

| Gas | T_c (K) | T_tp (K) | P_c (Pa) | P_tp (Pa) |
|---|---|---|---|---|
| Air, Nitrogen | 126.25 | 63.15 | 3,399,000 | 12,500 |
| CO₂ | 304.15 | 216.55 | 7,380,000 | 519,000 |
| Hydrogen | 31.15 | 13.95 | 1,315,000 | 7,210 |
| Helium | 5.15 | 2.17 | 227,500 | 5,170 |
| Steam | 647.0 | 273.16 | 22,060,000 | 607.95 |
| Custom | 2000 | 1 | 1e8 | 1 |

## 9. Outputs

`FUN_0042f680`, `FUN_004357b0`

- Shot time (ms), reservoir pressure drop (bar or psi), muzzle velocity (m/s or
  ft/s), muzzle energy (J or ft·lbf; factor 0.7377).
- Export columns: time (ms), acceleration (g), velocity, position, reservoir
  pressure, barrel pressure, barrel temperature, valve position.

## 10. Bugs in the original, and how the rewrite handles them

**Decision (2026-12-11): all bugs are fixed, with no legacy mode.** Results from
the rewrite will differ from GGDT 4.6, so the rewrite is verified against known
physics (see `tests/`) rather than against the original's outputs.

| # | Original behaviour | Rewrite |
|---|---|---|
| 1 | Helium γ = 1.384, Steam γ = 1.7 (look swapped) | Helium γ = 5/3; steam γ = c_p / (c_p − R) |
| 2 | Steam c_p about 1,000× too large (cal/mol not converted) | `(6.97 + 0.003464·T − 4.83e-7·T²) · 4.184 / 18.015` kJ/(kg·K) |
| 3 | Every orifice flow uses the reservoir pressure as the driving pressure | Uses the actual upstream pressure |
| 4 | Supersonic front pressure divided by the shock ratio | Multiplied (gives the pitot pressure `p02`) |
| 5 | Air ahead of the projectile uses the propellant gas's R and γ | Uses air's R and γ, at ambient (= reservoir) temperature |
| 6 | Ounces convert as 28.409091 g | 28.349523125 g (applies in the unit-conversion layer) |
| 7 | When blow-by would drop the barrel below atmospheric pressure, the clamped outflow has the wrong sign, so the barrel gains mass | Correct sign: `out = (m_b − m_target) / dt` |
| 8 | Pilot-chamber clamp adds kg to kg/s: `out = in·dt + m/dt − 1e-10` | `out = in + m/dt`; the mass is then floored at 1e-20 kg |
| 9 | Piston valve position update uses `lift/2 · dt²` where it should use `a/2 · dt²` | Uses `a/2 · dt²` (the effect was negligible) |
| 10 | Automatic piston mass evaluated in the on-screen length unit, so a piston weighed different amounts in cm and inches | Always evaluated in cm |
| 11 | Position updated with the already-updated velocity plus `a/2 · dt²`, counting the acceleration 1.5 times per step (projectile, piston valve, and trajectory) | Uses the velocity from the start of the step |

Bugs 7–11 were found while implementing; they fall under the same decision.

### Model simplifications kept as they are

These are modelling choices rather than bugs, so the rewrite keeps them. Changing
them would alter results substantially; each could become an option later.

- **The reservoir is isothermal.** Its temperature stays constant as it empties;
  a real reservoir cools.
- **Gas flowing in and out of the barrel carries `c_v·T`, not `c_p·T`.** A full
  energy balance would multiply the inflow and outflow terms by γ, which raises
  barrel temperature and pressure while the valve is open.
- **One gas fills everything.** The barrel starts full of the propellant gas at
  atmospheric pressure, not air.
- **Dynamic friction is half the static friction** and always opposes forward motion.

## 11. Notes for the rewrite

- Redrawing the chart every 25 steps was likely most of the original's slowness.
  The rewrite computes the whole shot, then draws once.
- Implemented in `src/ggdt/core/`: about 0.3–0.5 ms per shot after the one-time
  Numba compile (cached to disk after the first run).
- **Reservoir pressure input is gauge pressure.** The original's results display
  computes the starting pressure as `p_atm + entered value`. The core works in
  absolute pressure; the input layer must add `p_atm`.
- If the piston mass is entered as 0, the original uses 1e-5 kg.

## 12. Remaining work

1. ~~Read the optimizer~~ Done: see [optimizer.md](optimizer.md).
2. ~~Exterior ballistics, scaler, automatic values~~ Done: see [tools.md](tools.md).
3. Recover two input-validation thresholds that Ghidra lost: "Valve coef
   optimistic" (`0x432b41` area) and "Pilot volume marginal / too small"
   (`0x433133` area). Assumed values are in use (see tools.md); the originals
   need another look at the `.exe`.
4. ~~Units and the `.gdt` reader~~ Done: see [file-formats.md](../file-formats.md).
   The configuration-slot mapping still needs checking against a real `.gdt` file.
5. ~~User interface~~ Done.
6. The Cv/Kv/efficiency calculator (`frmCv`, Tools › Valve in the original) is
   not yet rebuilt.
