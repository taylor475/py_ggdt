"""Interface smoke tests, run without a display (Qt's offscreen platform)."""

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PySide6.QtWidgets import QApplication

from ggdt.core.simulation import BURST_DISC, HAMMER
from ggdt.ui import main_window as mw
from ggdt.units import UnitSettings


@pytest.fixture(scope="module")
def app():
    return QApplication.instance() or QApplication([])


@pytest.fixture
def window(app, tmp_path, monkeypatch):
    monkeypatch.setattr(mw, "session_path", lambda: tmp_path / "session.ggdt")
    w = mw.MainWindow()
    w.recalculate()
    yield w
    w.dirty = False
    w.close()


def test_window_shows_results(window):
    assert window.shot is not None
    assert "m/s" in window.result_values["Muzzle velocity"].text()
    assert window.messages.toPlainText()


def test_every_plot_option_draws(window):
    for x in range(window.x_combo.count()):
        window.x_combo.setCurrentIndex(x)
        for y in range(window.y_combo.count()):
            window.y_combo.setCurrentIndex(y)
            assert window.plot.listDataItems()


def test_switching_units_keeps_the_design(window):
    before = window.spec
    settings = window.settings
    imperial = UnitSettings(metric_temperature=False, metric_pressure=False, metric_length=False,
                            metric_piston_mass=False, projectile_mass_unit="grain",
                            valve_flow_mode="cv")
    window.set_settings(type(settings)(units=imperial))
    after = window.spec
    for name in ("reservoir_pressure", "barrel_length", "projectile_mass", "bore_diameter",
                 "reservoir_temperature"):
        assert getattr(after, name) == pytest.approx(getattr(before, name), rel=1e-5)
    assert window.unit_labels["barrel_length"].text() == "in"


def test_valve_type_shows_its_fields(window):
    window.valve_combo.setCurrentIndex(HAMMER)
    assert not window.rows["hammer_force"][1].isHidden()
    assert window.rows["piston_diameter"][1].isHidden()
    window.valve_combo.setCurrentIndex(BURST_DISC)
    assert window.rows["hammer_force"][1].isHidden()


def test_editing_a_field_changes_the_result(window):
    v0 = window.shot.muzzle_velocity
    window.edits["reservoir_pressure"].setText("20")
    window.recalculate()
    assert window.shot.muzzle_velocity > v0


def test_invalid_entry_is_marked_and_ignored(window):
    window.edits["barrel_length"].setText("abc")
    window.recalculate()
    assert window.edits["barrel_length"].styleSheet() == mw.INVALID_STYLE
    assert window.shot is not None


def test_optimizer_dialog(window):
    from ggdt.ui.dialogs import OptimizerDialog
    dialog = OptimizerDialog(window)
    for mode in range(3):
        dialog.mode_buttons[mode].setChecked(True)
        dialog.run()
        assert dialog.optimization is not None
    dialog.apply()
    # Values pass through the input fields, which show 6 significant figures
    assert window.spec.barrel_length == pytest.approx(dialog.optimization.barrel_length, rel=1e-5)


def test_ballistics_dialog(window):
    from ggdt.ui.dialogs import BallisticsDialog
    dialog = BallisticsDialog(window)
    dialog.max_range.setChecked(True)
    dialog.calculate()
    assert dialog.out["Range"].text() != "–"


def test_scaler_dialog(window):
    from ggdt.scaler import ScaleItem
    from ggdt.ui.dialogs import ScalerDialog
    length = window.spec.barrel_length
    dialog = ScalerDialog(window)
    dialog.factor.setText("2")
    dialog.items[ScaleItem.BARREL_LENGTH].setChecked(True)
    dialog.apply()
    assert window.spec.barrel_length == pytest.approx(2 * length)


def test_settings_dialog_round_trip(window):
    from ggdt.ui.dialogs import SettingsDialog
    dialog = SettingsDialog(window.settings)
    assert dialog.result_settings() == window.settings


def test_save_and_reopen(window, tmp_path):
    path = tmp_path / "gun.ggdt"
    window.edits["barrel_length"].setText("123")
    window.recalculate()
    window._set_path(path)
    assert window.save()
    window.edits["barrel_length"].setText("50")
    window.recalculate()
    window.dirty = False
    window.load(path)
    assert window.spec.barrel_length == pytest.approx(1.23)


def test_every_dialog_renders(window):
    from ggdt.ui.dialogs import (
        BallisticsDialog,
        CustomGasDialog,
        OptimizerDialog,
        ScalerDialog,
        SettingsDialog,
        ValveFlowDialog,
    )
    for dialog in (SettingsDialog(window.settings, window), CustomGasDialog(window.spec.custom_gas),
                   OptimizerDialog(window), BallisticsDialog(window), ScalerDialog(window),
                   ValveFlowDialog(window)):
        assert not dialog.grab().isNull()
    assert not window.grab().isNull()


def test_valve_flow_dialog(window):
    from PySide6.QtWidgets import QTableWidgetItem

    from ggdt.ui.dialogs import ValveFlowDialog
    v = window.shot.muzzle_velocity          # the design's own velocity at its pressure
    flow = window.spec.valve_flow_area
    dialog = ValveFlowDialog(window)
    dialog.table.setItem(0, 0, QTableWidgetItem(window.edits["reservoir_pressure"].text()))
    dialog.table.setItem(0, 1, QTableWidgetItem(f"{v:.6g}"))
    dialog.calculate()
    assert dialog.calibration.average_flow_area == pytest.approx(flow, rel=1e-3)
    dialog.apply()
    assert window.settings.user_valve_flow
    assert window.spec.valve_flow_area == pytest.approx(flow, rel=1e-3)
