"""Interior ballistics simulation of a pneumatic gun.

A reservoir of compressed gas discharges through a valve into the barrel and
accelerates the projectile. The model and its step order follow the original
GGDT 4.6 program (docs/physics/simulation-model.md), with the bugs listed in
section 10 of that document corrected.

Everything here is in SI units: m, m^2, m^3, kg, s, Pa, K, N.
Unit conversion for display belongs to the user interface, not this module.
"""

import math
from dataclasses import dataclass, field

import numpy as np
from numba import njit

from .gases import (
    AIR,
    NO_CUSTOM_GAS,
    gas_constant,
    heat_capacity_ratio,
    isentropic_pressure_ratio,
    may_liquefy,
    normal_shock_total_pressure_ratio,
    orifice_mass_flow,
    specific_heat_cv,
)

# Valve types, in the order of the original program's valve list.
CHAMBER_SEAL, BARREL_SEAL, BURST_DISC, HAMMER, GENERIC = range(5)
VALVE_NAMES = ("Chamber seal", "Barrel seal", "Burst disc", "Hammer", "Generic")

TIME_STEP = 1e-5            # s, fixed, as in the original
MAX_TIME = 0.25             # s, hard stop
STALL_CHECK_AFTER = 0.01    # s, stop if the projectile has stalled after this
PILOT_BIAS = 20684.28       # Pa (3 psi) spring-like bias on piston valves
DEFAULT_DEAD_VOLUME = 5e-7  # m^3, used when the dead volume is entered as 0
DEFAULT_PISTON_MASS = 1e-5  # kg, used when the piston mass is entered as 0

STANDARD_PRESSURE = 101330.0     # Pa
STANDARD_AIR_DENSITY = 1.225     # kg/m^3

_MAX_STEPS = round(MAX_TIME / TIME_STEP) + 3


@dataclass
class GunDesign:
    """A complete gun design. All values in SI units; pressures are absolute."""

    # Gas
    gas: int = AIR
    custom_gas: np.ndarray = field(default_factory=lambda: NO_CUSTOM_GAS.copy())

    # Reservoir
    reservoir_pressure: float = 101330.0 + 689476.0  # Pa absolute
    reservoir_temperature: float = 293.15            # K, also taken as ambient
    reservoir_volume: float = 1e-3                   # m^3

    # Valve
    valve_type: int = BURST_DISC
    valve_count: float = 1.0
    valve_seat_area: float = math.pi / 4 * 0.02 ** 2   # m^2
    valve_flow_area: float = math.pi / 4 * 0.02 ** 2   # m^2, effective (from Cv, Kv or % of seat)
    valve_dead_volume: float = 1e-5                    # m^3
    piston_area: float = math.pi / 4 * 0.03 ** 2       # m^2 (piston valves)
    piston_mass: float = 0.02                          # kg (piston valves)
    pilot_volume: float = 1e-5                         # m^3 (piston valves)
    pilot_vent_area: float = math.pi / 4 * 0.004 ** 2  # m^2 (piston valves)
    hammer_mass: float = 0.05                          # kg (hammer valve)
    hammer_force: float = 50.0                         # N (hammer valve)
    hammer_travel: float = 0.02                        # m (hammer valve)
    open_time: float = 0.002                           # s (generic valve)
    dwell_time: float = 0.005                          # s (generic valve)

    # Barrel
    bore_area: float = math.pi / 4 * 0.02 ** 2   # m^2
    barrel_length: float = 1.0                   # m

    # Projectile
    projectile_area: float = math.pi / 4 * 0.0199 ** 2  # m^2
    projectile_mass: float = 0.01                       # kg
    projectile_start: float = 0.02                      # m from the breech
    friction_force: float = 0.0                         # N, static breakaway force

    # Atmosphere
    atmospheric_pressure: float = STANDARD_PRESSURE
    air_density: float = STANDARD_AIR_DENSITY


@dataclass
class ShotResult:
    """Time histories and summary values of one simulated shot."""

    time: np.ndarray                  # s
    projectile_acceleration: np.ndarray  # m/s^2
    projectile_velocity: np.ndarray   # m/s
    projectile_position: np.ndarray   # m
    reservoir_pressure: np.ndarray    # Pa
    barrel_pressure: np.ndarray       # Pa
    barrel_temperature: np.ndarray    # K
    valve_lift: np.ndarray            # m
    warnings: list[str]

    @property
    def muzzle_velocity(self) -> float:
        return float(self.projectile_velocity[-1])

    @property
    def shot_time(self) -> float:
        return float(self.time[-1])

    def muzzle_energy(self, projectile_mass: float) -> float:
        return 0.5 * projectile_mass * self.muzzle_velocity ** 2

    @property
    def reservoir_pressure_drop(self) -> float:
        return float(self.reservoir_pressure[0] - self.reservoir_pressure[-1])


# Indices into the packed parameter array passed to the compiled kernel.
(P_RES, T_RES, V_RES, VALVE, N_VALVES, A_SEAT, A_FLOW, V_DEAD, A_PISTON, M_PISTON,
 V_PILOT, A_VENT, M_HAMMER, F_HAMMER, D_HAMMER, T_OPEN, T_DWELL, A_BORE, L_BARREL,
 A_PROJ, M_PROJ, X0, FRICTION, P_ATM, RHO_AIR, N_PARAMS) = range(26)

# Warning flags returned by the kernel.
(W_CHOKE_POTENTIAL, W_CHOKE, W_NOT_CLEARED, W_TOO_LONG, W_LIQUEFY, N_FLAGS) = range(6)

WARNING_TEXT = {
    W_CHOKE_POTENTIAL: "Barrel potentially choking flow",
    W_CHOKE: "Barrel choking flow",
    W_NOT_CLEARED: "Projectile never cleared the muzzle",
    W_TOO_LONG: "Barrel unnecessarily long (projectile slowing at the muzzle)",
    W_LIQUEFY: "Possible gas liquefaction",
}


def _pack(design: GunDesign) -> np.ndarray:
    p = np.zeros(N_PARAMS)
    p[P_RES] = design.reservoir_pressure
    p[T_RES] = design.reservoir_temperature
    p[V_RES] = design.reservoir_volume
    p[VALVE] = design.valve_type
    p[N_VALVES] = design.valve_count
    p[A_SEAT] = design.valve_seat_area
    p[A_FLOW] = design.valve_flow_area
    p[V_DEAD] = design.valve_dead_volume if design.valve_dead_volume > 0 else DEFAULT_DEAD_VOLUME
    p[A_PISTON] = design.piston_area
    p[M_PISTON] = design.piston_mass if design.piston_mass > 0 else DEFAULT_PISTON_MASS
    p[V_PILOT] = design.pilot_volume
    p[A_VENT] = design.pilot_vent_area
    p[M_HAMMER] = design.hammer_mass
    p[F_HAMMER] = design.hammer_force
    p[D_HAMMER] = design.hammer_travel
    p[T_OPEN] = design.open_time
    p[T_DWELL] = design.dwell_time
    p[A_BORE] = design.bore_area
    p[L_BARREL] = design.barrel_length
    p[A_PROJ] = design.projectile_area
    p[M_PROJ] = design.projectile_mass
    p[X0] = design.projectile_start
    p[FRICTION] = design.friction_force
    p[P_ATM] = design.atmospheric_pressure
    p[RHO_AIR] = design.air_density
    return p


def simulate(design: GunDesign) -> ShotResult:
    """Simulate one shot and return its time histories."""
    custom = np.asarray(design.custom_gas, dtype=np.float64)
    out, n, flags = _run(_pack(design), int(design.gas), custom)
    warnings = [WARNING_TEXT[k] for k in range(N_FLAGS) if flags[k]]
    return ShotResult(
        time=out[0, :n].copy(),
        projectile_acceleration=out[1, :n].copy(),
        projectile_velocity=out[2, :n].copy(),
        projectile_position=out[3, :n].copy(),
        reservoir_pressure=out[4, :n].copy(),
        barrel_pressure=out[5, :n].copy(),
        barrel_temperature=out[6, :n].copy(),
        valve_lift=out[7, :n].copy(),
        warnings=warnings,
    )


def muzzle_velocity(design: GunDesign) -> float:
    """Muzzle velocity only (m/s); cheaper entry point for the optimizer."""
    custom = np.asarray(design.custom_gas, dtype=np.float64)
    out, n, _ = _run(_pack(design), int(design.gas), custom)
    return float(out[2, n - 1])


@njit(cache=True)
def _run(prm, gas, custom):
    dt = TIME_STEP
    R = gas_constant(gas, custom)
    R_air = gas_constant(AIR, custom)

    p_atm = prm[P_ATM]
    rho_air = prm[RHO_AIR]
    T_res = prm[T_RES]             # reservoir temperature, also used as ambient
    V_res = prm[V_RES]
    valve = int(prm[VALVE])
    n_valves = prm[N_VALVES]
    A_seat = prm[A_SEAT]
    A_flow = prm[A_FLOW]
    V_dead = prm[V_DEAD]
    A_piston = prm[A_PISTON]
    m_piston = prm[M_PISTON]
    V_pilot0 = prm[V_PILOT]
    A_vent = prm[A_VENT]
    m_hammer = prm[M_HAMMER]
    F_hammer = prm[F_HAMMER]
    d_hammer = prm[D_HAMMER]
    t_open = prm[T_OPEN]
    t_dwell = prm[T_DWELL]
    A_bore = prm[A_BORE]
    L = prm[L_BARREL]
    A_proj = prm[A_PROJ]
    m_proj = prm[M_PROJ]
    x0 = prm[X0]
    friction = prm[FRICTION]

    # Valve geometry: full lift is reached when the curtain area equals the seat area.
    max_lift = math.sqrt(4.0 * A_seat / math.pi) / 4.0

    # Reservoir
    p_res = prm[P_RES]
    m_res = p_res / (R * T_res) * V_res

    # Projectile
    x = x0
    v = 0.0
    a = 0.0

    # Barrel gas: starts at atmospheric pressure and ambient temperature
    T_b = T_res
    p_b = p_atm
    V_b = x * A_bore + V_dead
    m_b = p_b / (R * T_b) * V_b

    # Valve state
    lift = 0.0
    v_piston = 0.0
    work_piston = 0.0

    # Hammer valve: peak lift from energy balance, and total open/close time
    hammer_peak = 0.0
    hammer_period = 0.0
    if valve == HAMMER:
        hammer_peak = F_hammer * d_hammer / (p_res * A_seat)
        hammer_period = math.sqrt(8.0 * m_hammer * hammer_peak ** 2 / (F_hammer * d_hammer))

    # Pilot chamber (piston valves): starts at the pressure that balances the piston
    p_pil = 0.0
    T_pil = T_res
    m_pil = 0.0
    V_pil = V_pilot0
    if valve == CHAMBER_SEAL:
        p_pil = (A_seat * (p_res - PILOT_BIAS) + (A_piston - A_seat) * p_atm) / A_piston
    elif valve == BARREL_SEAL:
        p_pil = ((A_piston - A_seat) * (p_res - PILOT_BIAS) + A_seat * p_atm) / A_piston
    if valve == CHAMBER_SEAL or valve == BARREL_SEAL:
        m_pil = p_pil / (R * T_pil) * V_pil

    mdot_in = 0.0
    mdot_out = 0.0
    pil_in = 0.0
    pil_out = 0.0

    flags = np.zeros(N_FLAGS, dtype=np.bool_)
    out = np.empty((8, _MAX_STEPS))
    n = 0
    t = 0.0

    # Ambient air ahead of the projectile: always air, at ambient temperature
    gamma_air = heat_capacity_ratio(AIR, T_res, custom)
    sound_air = math.sqrt(gamma_air * R_air * T_res)

    while True:
        # --- 1. Projectile -------------------------------------------------
        gamma_b = heat_capacity_ratio(gas, T_b, custom)
        mach_b = v / math.sqrt(gamma_b * R * T_b)
        if mach_b <= 1.0:
            p_base = p_b * isentropic_pressure_ratio(gamma_b, mach_b)
        else:
            rho_b = m_b / V_b
            p_base = rho_b * v * v / gamma_b * isentropic_pressure_ratio(gamma_b, 1.0)

        mach_air = v / sound_air
        p_front = p_atm / isentropic_pressure_ratio(gamma_air, mach_air)
        if mach_air > 1.0:
            p_front *= normal_shock_total_pressure_ratio(gamma_air, mach_air)

        force = (p_base - p_front) * A_proj
        if v == 0.0 and force < friction:
            force = friction / 2.0
        net = force - friction / 2.0
        if net > 0.0:
            # The column of air ahead of the projectile is accelerated with it
            a = net / (m_proj + rho_air * A_bore * (L - x))
        else:
            a = net / m_proj

        x_old = x
        x += v * dt + 0.5 * a * dt * dt
        v += a * dt
        if x < x0:
            x = x0
            v = 0.0
            a = 0.0
        work_proj = (x - x_old) * force

        # --- 2. Valve motion -----------------------------------------------
        if valve == CHAMBER_SEAL or valve == BARREL_SEAL:
            lift_old = lift
            if valve == CHAMBER_SEAL:
                f_v = A_seat * p_res + (A_piston - A_seat) * p_b - p_pil * A_piston
                bias_area = A_seat
            else:
                f_v = p_b * A_seat + (A_piston - A_seat) * p_res - p_pil * A_piston
                bias_area = A_piston - A_seat
            f_v -= bias_area * PILOT_BIAS * (1.0 + lift / max_lift / 10.0)
            a_piston = f_v / m_piston
            lift += v_piston * dt + 0.5 * a_piston * dt * dt
            v_piston += a_piston * dt
            if lift < 0.0:
                v_piston = -v_piston * 0.05
                lift = 0.0
            if lift > max_lift:
                v_piston = -v_piston * 0.05
                lift = max_lift
            work_piston = (lift - lift_old) * f_v

        elif valve == BURST_DISC:
            lift = max_lift if t != 0.0 else 0.0

        elif valve == HAMMER:
            lift = 4.0 * hammer_peak / hammer_period * (t - t * t / hammer_period)
            close_from = 1e300
            if hammer_peak > max_lift:
                # Valve hits full lift before the hammer's energy is used up:
                # it is held open, then closes under reservoir pressure.
                root = math.sqrt(hammer_peak ** 2 - hammer_peak * max_lift)
                t_full = (hammer_peak - root) * hammer_period / (2.0 * hammer_peak)
                spare_energy = F_hammer * d_hammer - max_lift * p_res * A_seat
                t_hold = math.sqrt(8.0 * m_hammer / 20.0 * spare_energy / (A_seat * p_res) ** 2)
                close_from = t_full + t_hold
            if t > close_from:
                dtc = t - close_from
                lift = max_lift - A_seat * p_res * 0.5 / m_hammer * dtc * dtc
            lift = min(lift, max_lift)
            lift = max(lift, 0.0)

        else:  # GENERIC: open linearly, hold, close linearly
            if t < t_open:
                lift = t * max_lift / t_open
            elif t < t_open + t_dwell:
                lift = max_lift
            elif t < 2.0 * t_open + t_dwell:
                lift = (1.0 - (t - t_open - t_dwell) / t_open) * max_lift
            else:
                lift = 0.0
            lift = max(lift, 0.0)
            lift = min(lift, max_lift)

        # --- 3. Main valve flow and blow-by ---------------------------------
        area = lift / max_lift * A_flow * n_valves
        if area > 0.65 * A_bore:
            flags[W_CHOKE_POTENTIAL] = True
            area = 0.65 * A_bore
        if area > 0.95 * A_bore:
            flags[W_CHOKE] = True
            area = 0.95 * A_bore

        mdot_in = orifice_mass_flow(area, p_res, T_res, p_b, T_b, gas, custom)
        m_trial = m_b + mdot_in * dt
        if m_trial / V_b * R * T_b > p_res:
            # Don't overshoot: the barrel can at most reach reservoir pressure
            m_trial = p_res / (R * T_b) * V_b
            mdot_in = (m_trial - m_b) / dt

        # Blow-by past the projectile, using this step's updated velocity
        mach_b = v / math.sqrt(gamma_b * R * T_b)
        mach_air = v / sound_air
        p_upstream = p_b * isentropic_pressure_ratio(gamma_b, mach_b)
        p_downstream = p_atm / isentropic_pressure_ratio(gamma_air, mach_air)
        mdot_out = orifice_mass_flow(0.05 * (A_bore - A_proj), p_upstream, T_b,
                                     p_downstream, T_res, gas, custom)
        m_trial = m_b - mdot_out * dt
        if m_trial / V_b * R * T_b < p_atm and p_b > p_atm:
            # Don't let leakage drop the barrel below atmospheric pressure
            m_trial = p_atm / (R * T_b) * V_b
            mdot_out = (m_b - m_trial) / dt

        # --- 4. Pilot chamber flows (piston valves) --------------------------
        if valve == CHAMBER_SEAL or valve == BARREL_SEAL:
            bleed_area = min(A_vent / 20.0, 8e-8)
            pil_in = orifice_mass_flow(bleed_area, p_res, T_res, p_pil, T_pil, gas, custom)
            pil_out = orifice_mass_flow(A_vent, p_pil, T_pil, p_atm, T_res, gas, custom)
            if (pil_in - pil_out) * dt + m_pil < 0.0:
                pil_out = pil_in + m_pil / dt

        # --- 5. Update gas volumes ---------------------------------------------
        # Reservoir (isothermal)
        m_res -= (mdot_in + n_valves * pil_in) * dt
        p_res = m_res / V_res * R * T_res

        # Barrel
        m_old = m_b
        m_b += (mdot_in - mdot_out) * dt
        if m_b <= 0.0:
            m_b = 1e-20
        V_b = x * A_bore + V_dead
        cv = specific_heat_cv(gas, T_b, custom) * 1000.0
        T_new = (T_res * mdot_in * dt
                 + (T_b - work_proj / cv / m_old) * m_old
                 - T_b * mdot_out * dt) / m_b
        T_b = max(T_new, 1.0)
        p_b = m_b / V_b * R * T_b

        # Pilot chamber
        if valve == CHAMBER_SEAL or valve == BARREL_SEAL:
            m_old = m_pil
            m_pil += (pil_in - pil_out) * dt
            if m_pil <= 0.0:
                m_pil = 1e-20
            V_pil = V_pilot0 - lift * A_piston
            cv = specific_heat_cv(gas, T_pil, custom) * 1000.0
            T_new = (T_res * pil_in * dt
                     + (work_piston / cv / m_old / 2.0 + T_pil) * m_old
                     - T_pil * pil_out * dt) / m_pil
            if T_new >= 0.0:
                T_pil = T_new
            p_pil = m_pil / V_pil * R * T_pil

        # --- 6. Record ---------------------------------------------------------
        out[0, n] = t
        out[1, n] = a
        out[2, n] = v
        out[3, n] = x
        out[4, n] = p_res
        out[5, n] = p_b
        out[6, n] = T_b
        out[7, n] = lift
        n += 1

        # --- 7. Advance time and check for the end of the shot ----------------
        t += dt
        if (t > STALL_CHECK_AFTER and v <= 0.0) or t > MAX_TIME or x > L:
            break

    if x < L:
        flags[W_NOT_CLEARED] = True
    if a < 0.0:
        flags[W_TOO_LONG] = True
    if may_liquefy(gas, p_b, T_b):
        flags[W_LIQUEFY] = True
    return out, n, flags
