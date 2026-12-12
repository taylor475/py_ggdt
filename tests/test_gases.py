import math

import pytest

from ggdt.core import gases as g

NONE = g.NO_CUSTOM_GAS


def test_gas_constant_air():
    assert g.gas_constant(g.AIR, NONE) == pytest.approx(287.03, abs=0.01)


@pytest.mark.parametrize("gas, T, gamma, cp", [
    (g.AIR, 250.0, 1.401, 1.003),
    (g.AIR, 350.0, 1.398, 1.008),
    (g.AIR, 1000.0, 1.336, 1.142),
    (g.CO2, 300.0, 1.291, 0.843),
    (g.NITROGEN, 300.0, 1.3995, 1.040),
])
def test_property_tables(gas, T, gamma, cp):
    assert g.heat_capacity_ratio(gas, T, NONE) == pytest.approx(gamma, abs=1e-3)
    assert g.specific_heat_cp(gas, T, NONE) == pytest.approx(cp, abs=1e-3)


def test_helium_is_monatomic():
    # Corrected from the original's 1.384
    assert g.heat_capacity_ratio(g.HELIUM, 300.0, NONE) == pytest.approx(5 / 3)
    R = g.gas_constant(g.HELIUM, NONE) / 1000.0
    cp = g.specific_heat_cp(g.HELIUM, 300.0, NONE)
    assert cp / (cp - R) == pytest.approx(5 / 3, abs=1e-3)


def test_steam_properties_are_physical():
    # Corrected from the original's c_p ~ 440 kJ/(kg K) and gamma = 1.7
    assert g.specific_heat_cp(g.STEAM, 400.0, NONE) == pytest.approx(1.92, abs=0.03)
    assert g.heat_capacity_ratio(g.STEAM, 400.0, NONE) == pytest.approx(1.32, abs=0.01)


def test_custom_gas():
    custom = [1.0, 0.001, 1.4, -0.0001, 30.0]  # cp0, cp1, gamma0, gamma1, molar mass
    import numpy as np
    c = np.array(custom)
    assert g.gas_constant(g.CUSTOM, c) == pytest.approx(8314.0 / 30.0)
    assert g.specific_heat_cp(g.CUSTOM, 300.0, c) == pytest.approx(1.3)
    assert g.heat_capacity_ratio(g.CUSTOM, 300.0, c) == pytest.approx(1.37)


def test_isentropic_ratio_at_sonic_speed():
    assert g.isentropic_pressure_ratio(1.4, 1.0) == pytest.approx(0.528282, abs=1e-6)
    assert g.isentropic_pressure_ratio(1.4, 0.0) == 1.0


def test_normal_shock_total_pressure_ratio():
    # Standard normal-shock table values for gamma = 1.4
    assert g.normal_shock_total_pressure_ratio(1.4, 1.0) == pytest.approx(1.0)
    assert g.normal_shock_total_pressure_ratio(1.4, 2.0) == pytest.approx(0.72087, abs=1e-5)
    assert g.normal_shock_total_pressure_ratio(1.4, 3.0) == pytest.approx(0.32834, abs=1e-5)


def test_choked_flow_matches_textbook():
    area, p0, T0 = 1e-4, 1e6, 300.0
    gamma = g.heat_capacity_ratio(g.AIR, T0, NONE)
    R = g.gas_constant(g.AIR, NONE)
    expected = (area * p0 * math.sqrt(gamma / (R * T0))
                * (2 / (gamma + 1)) ** ((gamma + 1) / (2 * (gamma - 1))))
    assert g.orifice_mass_flow(area, p0, T0, 1e5, T0, g.AIR, NONE) == pytest.approx(expected)


def test_choked_flow_is_independent_of_downstream_pressure():
    a = g.orifice_mass_flow(1e-4, 1e6, 300.0, 1e5, 300.0, g.AIR, NONE)
    b = g.orifice_mass_flow(1e-4, 1e6, 300.0, 3e5, 300.0, g.AIR, NONE)
    assert a == pytest.approx(b)


def test_flow_uses_upstream_pressure():
    # Corrected from the original, which always used the reservoir pressure
    low = g.orifice_mass_flow(1e-4, 2e5, 300.0, 1e5, 300.0, g.AIR, NONE)
    high = g.orifice_mass_flow(1e-4, 4e5, 300.0, 2e5, 300.0, g.AIR, NONE)
    assert high == pytest.approx(2 * low)


def test_flow_direction_and_equilibrium():
    forward = g.orifice_mass_flow(1e-4, 3e5, 300.0, 1e5, 300.0, g.AIR, NONE)
    backward = g.orifice_mass_flow(1e-4, 1e5, 300.0, 3e5, 300.0, g.AIR, NONE)
    assert forward > 0
    assert backward == pytest.approx(-forward)
    assert g.orifice_mass_flow(1e-4, 2e5, 300.0, 2e5, 300.0, g.AIR, NONE) == 0.0


def test_subsonic_flow_is_less_than_choked():
    choked = g.orifice_mass_flow(1e-4, 1e6, 300.0, 1e5, 300.0, g.AIR, NONE)
    subsonic = g.orifice_mass_flow(1e-4, 1e6, 300.0, 9e5, 300.0, g.AIR, NONE)
    assert 0 < subsonic < choked


def test_liquefaction_check():
    assert g.may_liquefy(g.CO2, 5e6, 250.0)          # well inside the liquid region
    assert not g.may_liquefy(g.CO2, 1e5, 300.0)      # ordinary gas
    assert not g.may_liquefy(g.AIR, 1e6, 200.0)      # above air's critical temperature
