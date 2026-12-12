"""Gas properties and compressible-flow relations.

Property data comes from the original GGDT 4.6 program, with two corrections
(see docs/physics/simulation-model.md, section 10):

- Helium uses gamma = 5/3 (the original used 1.384).
- Steam uses a correctly converted c_p, and gamma = c_p / (c_p - R)
  (the original's c_p was about 1000x too large and its gamma was 1.7).

All functions are compiled with Numba so the simulation loop can call them.
Temperatures are in kelvin, pressures in pascals, c_p in kJ/(kg*K).
"""

import math

import numpy as np
from numba import njit

# Gas identifiers, in the order of the original program's gas list.
AIR, CO2, HYDROGEN, HELIUM, NITROGEN, STEAM, CUSTOM = range(7)

GAS_NAMES = ("Air", "Carbon dioxide (CO2)", "Hydrogen (H2)", "Helium (He)",
             "Nitrogen (N2)", "Steam (H2O)", "Custom gas")

UNIVERSAL_R = 8314.0  # J/(kmol*K), as used by the original

# Molar masses (kg/kmol); the custom gas supplies its own.
MOLAR_MASS = np.array([28.966, 44.01, 2.016, 4.002, 28.013, 18.015, 0.0])

# Piecewise-linear property fits: value = A + S * (T - T0), with
#   T <  350 K: A_LO, S_LO, T0 = 250 K
#   T >= 350 K: A_HI, S_HI, T0 = 350 K
# Rows: air, CO2, hydrogen, (helium, steam: handled separately), nitrogen.
GAMMA_A_LO = np.array([1.401, 1.314, 1.416, 0.0, 1.400, 0.0, 0.0])
GAMMA_S_LO = np.array([-0.003, -0.046, -0.016, 0.0, -0.001, 0.0, 0.0]) / 100.0
GAMMA_A_HI = np.array([1.398, 1.268, 1.400, 0.0, 1.399, 0.0, 0.0])
GAMMA_S_HI = np.array([-0.062, -0.087, -0.020, 0.0, -0.058, 0.0, 0.0]) / 650.0

CP_A_LO = np.array([1.003, 0.791, 14.051, 0.0, 1.039, 0.0, 0.0])
CP_S_LO = np.array([0.005, 0.104, 0.376, 0.0, 0.002, 0.0, 0.0]) / 100.0
CP_A_HI = np.array([1.008, 0.895, 14.427, 0.0, 1.041, 0.0, 0.0])
CP_S_HI = np.array([0.134, 0.339, 0.556, 0.0, 0.126, 0.0, 0.0]) / 650.0

HELIUM_CP = 5.193           # kJ/(kg*K)
HELIUM_GAMMA = 5.0 / 3.0    # monatomic ideal gas

CAL_TO_J = 4.184

# Custom gas parameters, packed in a float array:
#   [cp0, cp1, gamma0, gamma1, molar_mass]  with  cp = cp0 + cp1*T,  gamma = gamma0 + gamma1*T
CUSTOM_CP0, CUSTOM_CP1, CUSTOM_G0, CUSTOM_G1, CUSTOM_M = range(5)
NO_CUSTOM_GAS = np.zeros(5)

# Liquefaction check data: critical temperature, triple-point temperature,
# critical pressure, triple-point pressure.  Air uses nitrogen's values.
LIQUEFACTION = np.array([
    [126.25, 63.15, 3_399_000.0, 12_500.0],    # air
    [304.15, 216.55, 7_380_000.0, 519_000.0],  # CO2
    [31.15, 13.95, 1_315_000.0, 7_210.0],      # hydrogen
    [5.15, 2.17, 227_500.0, 5_170.0],          # helium
    [126.25, 63.15, 3_399_000.0, 12_500.0],    # nitrogen
    [647.0, 273.16, 22_060_000.0, 607.95],     # steam
    [2000.0, 1.0, 1e8, 1.0],                   # custom (never warns in practice)
])


@njit(cache=True)
def gas_constant(gas, custom):
    """Specific gas constant R in J/(kg*K)."""
    if gas == CUSTOM:
        return UNIVERSAL_R / custom[CUSTOM_M]
    return UNIVERSAL_R / MOLAR_MASS[gas]


@njit(cache=True)
def _steam_cp(T):
    # Ideal-gas c_p of water vapour, cal/(mol*K) -> kJ/(kg*K).
    cp_molar = 6.97 + 0.003464 * T - 4.83e-7 * T * T
    return cp_molar * CAL_TO_J / MOLAR_MASS[STEAM]


@njit(cache=True)
def specific_heat_cp(gas, T, custom):
    """c_p in kJ/(kg*K) at temperature T (K)."""
    if gas == HELIUM:
        return HELIUM_CP
    if gas == STEAM:
        return _steam_cp(T)
    if gas == CUSTOM:
        return custom[CUSTOM_CP0] + custom[CUSTOM_CP1] * T
    if T < 350.0:
        return CP_A_LO[gas] + CP_S_LO[gas] * (T - 250.0)
    return CP_A_HI[gas] + CP_S_HI[gas] * (T - 350.0)


@njit(cache=True)
def heat_capacity_ratio(gas, T, custom):
    """Ratio of specific heats, gamma, at temperature T (K)."""
    if gas == HELIUM:
        return HELIUM_GAMMA
    if gas == STEAM:
        cp = _steam_cp(T)
        return cp / (cp - gas_constant(STEAM, custom) / 1000.0)
    if gas == CUSTOM:
        return custom[CUSTOM_G0] + custom[CUSTOM_G1] * T
    if T < 350.0:
        return GAMMA_A_LO[gas] + GAMMA_S_LO[gas] * (T - 250.0)
    return GAMMA_A_HI[gas] + GAMMA_S_HI[gas] * (T - 350.0)


@njit(cache=True)
def specific_heat_cv(gas, T, custom):
    """c_v in kJ/(kg*K) at temperature T (K)."""
    return specific_heat_cp(gas, T, custom) / heat_capacity_ratio(gas, T, custom)


@njit(cache=True)
def isentropic_pressure_ratio(gamma, mach):
    """Static-to-stagnation pressure ratio p/p0 for isentropic flow."""
    return (1.0 + 0.5 * (gamma - 1.0) * mach * mach) ** (-gamma / (gamma - 1.0))


@njit(cache=True)
def normal_shock_total_pressure_ratio(gamma, mach):
    """Stagnation pressure ratio p02/p01 across a normal shock (mach > 1)."""
    g = gamma
    m2 = mach * mach
    numerator = ((g + 1.0) / 2.0) ** ((g + 1.0) / (g - 1.0)) * mach ** (2.0 * g / (g - 1.0))
    denominator = ((1.0 + 0.5 * (g - 1.0) * m2) ** (g / (g - 1.0))
                   * (g * m2 - 0.5 * (g - 1.0)) ** (1.0 / (g - 1.0)))
    return numerator / denominator


@njit(cache=True)
def orifice_mass_flow(area, p1, T1, p2, T2, gas, custom):
    """Mass flow (kg/s) through an orifice from side 1 to side 2.

    Positive when gas flows from 1 to 2, negative when it flows back.
    Isentropic nozzle flow, choked at Mach 1, with the original program's
    empirical correction factor 1 + 0.462 * (M - 1)^2.
    """
    if area <= 0.0 or p1 == p2:
        return 0.0
    if p1 > p2:
        sign, p_up, T_up, p_dn = 1.0, p1, T1, p2
    else:
        sign, p_up, T_up, p_dn = -1.0, p2, T2, p1
    if p_dn <= 0.0:
        mach = 1.0
    else:
        gamma = heat_capacity_ratio(gas, T_up, custom)
        ratio = (p_up / p_dn) ** ((gamma - 1.0) / gamma) - 1.0
        mach = math.sqrt(2.0 / (gamma - 1.0) * ratio)
        mach = min(mach, 1.0)
    gamma = heat_capacity_ratio(gas, T_up, custom)
    R = gas_constant(gas, custom)
    flux = (area * p_up * mach * math.sqrt(gamma / (R * T_up))
            / (1.0 + 0.5 * (gamma - 1.0) * mach * mach) ** ((gamma + 1.0) / (2.0 * (gamma - 1.0))))
    correction = 1.0 + 0.462 * (mach - 1.0) ** 2
    return sign * flux * correction


@njit(cache=True)
def may_liquefy(gas, p, T):
    """True if gas at pressure p (Pa) and temperature T (K) may have liquefied.

    Uses a saturation curve linear in p^2 between the triple and critical points.
    """
    t_crit = LIQUEFACTION[gas, 0]
    t_triple = LIQUEFACTION[gas, 1]
    p_crit = LIQUEFACTION[gas, 2]
    p_triple = LIQUEFACTION[gas, 3]
    if T > t_crit:
        return False
    slope = (t_crit - t_triple) / (p_crit ** 2 - p_triple ** 2)
    t_sat = t_crit - slope * p_crit ** 2 + slope * p * p
    return T < t_sat
