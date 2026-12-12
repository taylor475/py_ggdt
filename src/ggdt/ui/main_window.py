"""The main window: design inputs, results, and the shot chart.

The design recalculates as you type. The text in the input fields is the source
of truth, as in the original: switching units converts what is shown.
"""

import csv
import math
from dataclasses import replace
from pathlib import Path

import numpy as np
import pyqtgraph as pg
from PySide6.QtCore import QStandardPaths, Qt, QTimer
from PySide6.QtGui import QAction, QKeySequence
from PySide6.QtWidgets import (
    QComboBox,
    QFileDialog,
    QFormLayout,
    QGridLayout,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMainWindow,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QScrollArea,
    QSplitter,
    QVBoxLayout,
    QWidget,
)

from ggdt import __version__
from ggdt.core.gases import CUSTOM, GAS_NAMES
from ggdt.core.simulation import VALVE_NAMES, ShotResult, simulate
from ggdt.io.gdt import GdtFormatError, read_gdt
from ggdt.io.project import FILE_SUFFIX, ProjectFormatError, load_project, save_project
from ggdt.model import (
    GunSpec,
    Settings,
    apply_automation,
    atmosphere,
    circle_area,
    to_design,
    validate,
)
from ggdt.ui.fields import FIELDS, GROUPS, RESERVOIR, VALVE
from ggdt.ui.plotting import line_colors, themed_plot
from ggdt.units import from_si, to_si, unit_label

RECALC_DELAY_MS = 250

# Colours chosen to read on both light and dark themes
CALCULATED_STYLE = "QLineEdit { background: palette(window); font-style: italic; }"
INVALID_STYLE = "QLineEdit { border: 2px solid #e53935; }"
ERROR_COLOR, WARNING_COLOR, OK_COLOR = "#e53935", "#fb8c00", "#43a047"

X_AXES = ("Time", "Projectile position")
Y_AXES = ("Projectile position", "Projectile velocity", "Projectile acceleration",
          "Barrel temperature", "Barrel pressure", "Reservoir pressure",
          "Reservoir and barrel pressure", "Valve position (normalised)")


def _fmt(value: float) -> str:
    if value == 0:
        return "0"
    return f"{value:.6g}"


def session_path() -> Path:
    folder = Path(QStandardPaths.writableLocation(QStandardPaths.StandardLocation.AppDataLocation))
    folder.mkdir(parents=True, exist_ok=True)
    return folder / f"last-session{FILE_SUFFIX}"


class MainWindow(QMainWindow):
    def __init__(self):
        super().__init__()
        self.settings = Settings()
        self.spec = apply_automation(GunSpec(), self.settings)  # as last calculated
        self.shot: ShotResult | None = None
        self.path: Path | None = None
        self.dirty = False
        self._loading = False

        self._timer = QTimer(self, singleShot=True, interval=RECALC_DELAY_MS)
        self._timer.timeout.connect(self.recalculate)

        self._build_ui()
        self._build_menus()
        self._restore_session()
        self.resize(1300, 820)

    # --- construction ---------------------------------------------------------

    def _build_ui(self):
        self.edits: dict[str, QLineEdit] = {}
        self.unit_labels: dict[str, QLabel] = {}
        self.rows: dict[str, tuple[QLabel, QWidget]] = {}

        inputs = QWidget()
        inputs_layout = QVBoxLayout(inputs)
        forms = {}
        for group in GROUPS:
            box = QGroupBox(group)
            form = QFormLayout(box)
            forms[group] = form
            inputs_layout.addWidget(box)
        inputs_layout.addStretch(1)

        # Gas selector at the top of the reservoir group
        self.gas_combo = QComboBox()
        self.gas_combo.addItems(GAS_NAMES)
        self.gas_combo.currentIndexChanged.connect(self._on_gas_changed)
        self.custom_gas_button = QPushButton("Edit…")
        self.custom_gas_button.clicked.connect(self.edit_custom_gas)
        gas_row = QHBoxLayout()
        gas_row.addWidget(self.gas_combo, 1)
        gas_row.addWidget(self.custom_gas_button)
        gas_widget = QWidget()
        gas_widget.setLayout(gas_row)
        gas_row.setContentsMargins(0, 0, 0, 0)
        forms[RESERVOIR].addRow("Gas", gas_widget)

        self.valve_combo = QComboBox()
        self.valve_combo.addItems(VALVE_NAMES)
        self.valve_combo.currentIndexChanged.connect(self._on_valve_changed)
        forms[VALVE].addRow("Valve type", self.valve_combo)

        for f in FIELDS:
            edit = QLineEdit()
            edit.setAlignment(Qt.AlignmentFlag.AlignRight)
            edit.setToolTip(f.tooltip)
            edit.textEdited.connect(self._on_edited)
            unit = QLabel()
            unit.setMinimumWidth(40)
            cell = QWidget()
            row = QHBoxLayout(cell)
            row.setContentsMargins(0, 0, 0, 0)
            row.addWidget(edit, 1)
            row.addWidget(unit)
            label = QLabel(f.label)
            label.setToolTip(f.tooltip)
            forms[f.group].addRow(label, cell)
            self.edits[f.attr] = edit
            self.unit_labels[f.attr] = unit
            self.rows[f.attr] = (label, cell)

        scroll = QScrollArea()
        scroll.setWidget(inputs)
        scroll.setWidgetResizable(True)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        scroll.setMinimumWidth(inputs.sizeHint().width() + 24)

        # Comments
        self.comments = QPlainTextEdit()
        self.comments.setPlaceholderText("Comments")
        self.comments.setMaximumHeight(60)
        self.comments.textChanged.connect(self._on_comments_changed)

        # Results
        results_box = QGroupBox("Results")
        grid = QGridLayout(results_box)
        self.result_values = {}
        for i, name in enumerate(("Muzzle velocity", "Muzzle energy", "Travel time",
                                  "Pressure drop")):
            grid.addWidget(QLabel(name), 0, 2 * i)
            value = QLabel("–")
            value.setStyleSheet("font-weight: bold;")
            grid.addWidget(value, 1, 2 * i)
            self.result_values[name] = value
        self.messages = QPlainTextEdit(readOnly=True)
        self.messages.setMaximumHeight(90)
        grid.addWidget(QLabel("Errors and warnings"), 2, 0, 1, 8)
        grid.addWidget(self.messages, 3, 0, 1, 8)

        # Chart
        self.plot = themed_plot(self)
        self.plot.addLegend()
        self.x_combo = QComboBox()
        self.x_combo.addItems(X_AXES)
        self.y_combo = QComboBox()
        self.y_combo.addItems(Y_AXES)
        self.y_combo.setCurrentIndex(1)
        self.x_combo.currentIndexChanged.connect(self.update_plot)
        self.y_combo.currentIndexChanged.connect(self.update_plot)
        axes = QHBoxLayout()
        axes.addWidget(QLabel("X axis"))
        axes.addWidget(self.x_combo)
        axes.addSpacing(16)
        axes.addWidget(QLabel("Y axis"))
        axes.addWidget(self.y_combo)
        axes.addStretch(1)

        right = QWidget()
        right_layout = QVBoxLayout(right)
        right_layout.addLayout(axes)
        right_layout.addWidget(self.plot, 1)
        right_layout.addWidget(results_box)
        right_layout.addWidget(self.comments)

        splitter = QSplitter()
        splitter.addWidget(scroll)
        splitter.addWidget(right)
        splitter.setStretchFactor(1, 1)
        self.setCentralWidget(splitter)

    def _build_menus(self):
        def action(menu, text, slot, shortcut=None):
            a = QAction(text, self)
            a.triggered.connect(slot)
            if shortcut:
                a.setShortcut(shortcut)
            menu.addAction(a)
            return a

        file_menu = self.menuBar().addMenu("&File")
        action(file_menu, "&New", self.new_design, QKeySequence.StandardKey.New)
        action(file_menu, "&Open…", self.open_file, QKeySequence.StandardKey.Open)
        action(file_menu, "&Save", self.save, QKeySequence.StandardKey.Save)
        action(file_menu, "Save &as…", self.save_as, QKeySequence.StandardKey.SaveAs)
        file_menu.addSeparator()
        action(file_menu, "&Export shot data (CSV)…", self.export_csv)
        file_menu.addSeparator()
        action(file_menu, "Se&ttings…", self.edit_settings)
        file_menu.addSeparator()
        action(file_menu, "E&xit", self.close, QKeySequence.StandardKey.Quit)

        tools = self.menuBar().addMenu("&Tools")
        action(tools, "&Optimizer…", self.open_optimizer)
        action(tools, "&Ballistic calculator…", self.open_ballistics)
        action(tools, "Gun &scaler…", self.open_scaler)
        action(tools, "&Valve flow calculator…", self.open_valve_flow)
        action(tools, "&Custom gas…", self.edit_custom_gas)

        help_menu = self.menuBar().addMenu("&Help")
        action(help_menu, "&About", self.about)

    # --- reading and writing the form -------------------------------------------

    def _is_visible(self, f) -> bool:
        return f.valves is None or self.spec.valve_type in f.valves

    def write_form(self, spec: GunSpec):
        """Show every value of spec in the current units."""
        self._loading = True
        units = self.settings.units
        seat_area = circle_area(spec.valve_seat_diameter)
        self.gas_combo.setCurrentIndex(spec.gas)
        self.valve_combo.setCurrentIndex(spec.valve_type)
        self.comments.setPlainText(spec.comments)
        for f in FIELDS:
            value = getattr(spec, f.attr)
            self.edits[f.attr].setText(_fmt(from_si(f.kind, value, units, seat_area)))
            self.unit_labels[f.attr].setText(unit_label(f.kind, units))
        self._loading = False
        self._update_field_states()

    def _write_calculated(self, spec: GunSpec):
        units = self.settings.units
        seat_area = circle_area(spec.valve_seat_diameter)
        for f in FIELDS:
            if f.calculated(self.settings):
                value = from_si(f.kind, getattr(spec, f.attr), units, seat_area)
                self.edits[f.attr].setText(_fmt(value))

    def read_form(self) -> GunSpec:
        """Build a spec from the entered values; invalid entries keep their last value."""
        spec = replace(self.spec)
        spec.gas = self.gas_combo.currentIndex()
        spec.valve_type = self.valve_combo.currentIndex()
        spec.comments = self.comments.toPlainText()
        units = self.settings.units
        seat_text = self.edits["valve_seat_diameter"].text()
        try:
            seat = to_si("length", float(seat_text.replace(",", ".")), units)
        except ValueError:
            seat = spec.valve_seat_diameter
        seat_area = circle_area(seat)
        for f in FIELDS:
            edit = self.edits[f.attr]
            if f.calculated(self.settings):
                continue
            try:
                value = float(edit.text().replace(",", "."))
                if not math.isfinite(value):
                    raise ValueError
            except ValueError:
                edit.setStyleSheet(INVALID_STYLE)
                continue
            edit.setStyleSheet("")
            edit.setToolTip(f.tooltip)
            setattr(spec, f.attr, to_si(f.kind, value, units, seat_area))
        return spec

    def _update_field_states(self):
        for f in FIELDS:
            label, cell = self.rows[f.attr]
            visible = self._is_visible(f)
            label.setVisible(visible)
            cell.setVisible(visible)
            calculated = f.calculated(self.settings)
            edit = self.edits[f.attr]
            edit.setReadOnly(calculated)
            edit.setStyleSheet(CALCULATED_STYLE if calculated else "")
            edit.setToolTip((f.tooltip + "\n" if f.tooltip else "")
                            + ("Calculated automatically (see File › Settings)." if calculated else ""))
        self.custom_gas_button.setEnabled(self.gas_combo.currentIndex() == CUSTOM)

    # --- recalculation -------------------------------------------------------------

    def _on_edited(self, _text=None):
        if self._loading:
            return
        self.dirty = True
        self._timer.start()

    def _on_comments_changed(self):
        if not self._loading:
            self.dirty = True
            self.spec.comments = self.comments.toPlainText()

    def _on_gas_changed(self, index):
        if self._loading:
            return
        self.custom_gas_button.setEnabled(index == CUSTOM)
        self._on_edited()

    def _on_valve_changed(self, index):
        if self._loading:
            return
        self.spec.valve_type = index
        self._update_field_states()
        self._on_edited()

    def recalculate(self):
        self.spec = apply_automation(self.read_form(), self.settings)
        self._write_calculated(self.spec)
        checks = validate(self.spec, self.settings)
        messages = [f"Error: {m}" for m in checks.errors]
        messages += [f"Warning: {m}" for m in checks.warnings]
        if checks.errors:
            self.shot = None
        else:
            self.shot = simulate(to_design(self.spec, self.settings))
            messages += [f"Warning: {m}" for m in self.shot.warnings]
        self.messages.setPlainText("\n".join(messages) if messages
                                   else "No warnings. No errors.")
        self.messages.setStyleSheet(
            f"color: {ERROR_COLOR if checks.errors else WARNING_COLOR if messages else OK_COLOR};")
        self._update_results()
        self.update_plot()

    def _update_results(self):
        units = self.settings.units
        if self.shot is None:
            for value in self.result_values.values():
                value.setText("–")
            return
        shot = self.shot
        v = shot.muzzle_velocity
        energy = 0.5 * self.spec.projectile_mass * v * v
        self.result_values["Muzzle velocity"].setText(
            f"{from_si('velocity', v, units):.1f} {unit_label('velocity', units)}")
        self.result_values["Muzzle energy"].setText(
            f"{from_si('energy', energy, units):.1f} {unit_label('energy', units)}")
        self.result_values["Travel time"].setText(f"{shot.shot_time * 1000:.2f} ms")
        self.result_values["Pressure drop"].setText(
            f"{from_si('pressure', shot.reservoir_pressure_drop, units):.2f} "
            f"{unit_label('pressure', units)}")

    def _series(self, name: str):
        """A plotted quantity in display units, with its axis label."""
        units = self.settings.units
        shot = self.shot
        p_atm, _ = atmosphere(self.settings.altitude)
        p_unit = unit_label("pressure", units) + " (gauge)"
        if name == "Time":
            return shot.time * 1000, "Time (ms)"
        if name == "Projectile position":
            return (from_si("length", shot.projectile_position, units),
                    f"Projectile position ({unit_label('length', units)})")
        if name == "Projectile velocity":
            return (from_si("velocity", shot.projectile_velocity, units),
                    f"Velocity ({unit_label('velocity', units)})")
        if name == "Projectile acceleration":
            return from_si("acceleration", shot.projectile_acceleration, units), "Acceleration (g)"
        if name == "Barrel temperature":
            return (from_si("temperature", shot.barrel_temperature, units),
                    f"Barrel temperature ({unit_label('temperature', units)})")
        if name == "Barrel pressure":
            return from_si("pressure", shot.barrel_pressure - p_atm, units), f"Pressure ({p_unit})"
        if name == "Reservoir pressure":
            return (from_si("pressure", shot.reservoir_pressure - p_atm, units),
                    f"Pressure ({p_unit})")
        if name == "Valve position (normalised)":
            max_lift = self.spec.valve_seat_diameter / 4.0  # full lift: curtain area = seat area
            return shot.valve_lift / max_lift, "Valve position (fraction open)"
        raise ValueError(name)

    def update_plot(self):
        self.plot.clear()
        if self.shot is None:
            return
        x, x_label = self._series(self.x_combo.currentText())
        y_name = self.y_combo.currentText()
        if y_name == "Reservoir and barrel pressure":
            y1, y_label = self._series("Reservoir pressure")
            y2, _ = self._series("Barrel pressure")
            c1, c2 = line_colors(self)
            self.plot.plot(x, y1, pen=pg.mkPen(c1, width=2), name="Reservoir")
            self.plot.plot(x, y2, pen=pg.mkPen(c2, width=2), name="Barrel")
        else:
            y, y_label = self._series(y_name)
            self.plot.plot(x, y, pen=pg.mkPen(line_colors(self)[0], width=2))
        self.plot.setLabel("bottom", x_label)
        self.plot.setLabel("left", y_label)

    # --- applying changes from tools -----------------------------------------------

    def set_spec(self, spec: GunSpec):
        self.spec = apply_automation(spec, self.settings)
        self.write_form(self.spec)
        self.dirty = True
        self.recalculate()

    def set_settings(self, settings: Settings):
        spec = apply_automation(self.read_form(), self.settings)
        self.settings = settings
        self.set_spec(spec)

    # --- files ------------------------------------------------------------------------

    def _confirm_discard(self) -> bool:
        if not self.dirty:
            return True
        answer = QMessageBox.question(
            self, "Unsaved changes", "Save changes to the current design first?",
            QMessageBox.StandardButton.Save | QMessageBox.StandardButton.Discard
            | QMessageBox.StandardButton.Cancel)
        if answer == QMessageBox.StandardButton.Save:
            return self.save()
        return answer == QMessageBox.StandardButton.Discard

    def _set_path(self, path: Path | None):
        self.path = path
        name = path.name if path else "Untitled"
        self.setWindowTitle(f"{name} – GGDT {__version__}")

    def new_design(self):
        if self._confirm_discard():
            self._set_path(None)
            self.set_spec(GunSpec())
            self.dirty = False

    def open_file(self):
        if not self._confirm_discard():
            return
        name, _ = QFileDialog.getOpenFileName(
            self, "Open design", "",
            f"GGDT designs (*{FILE_SUFFIX} *.gdt);;GGDT projects (*{FILE_SUFFIX});;"
            "Original GGDT files (*.gdt);;All files (*)")
        if name:
            self.load(Path(name))

    def load(self, path: Path):
        try:
            if path.suffix.lower() == ".gdt":
                spec, settings = read_gdt(path)
                self._set_path(None)  # saved as a new-format project, not over the original
                note = ("Imported from an original GGDT file. Use Save as to keep it in the "
                        "new format.")
            else:
                spec, settings = load_project(path)
                self._set_path(path)
                note = None
        except (OSError, GdtFormatError, ProjectFormatError) as e:
            QMessageBox.warning(self, "Could not open the file", str(e))
            return
        self.settings = settings
        self.set_spec(spec)
        self.dirty = note is not None
        if note:
            self.statusBar().showMessage(note, 10000)

    def save(self) -> bool:
        if self.path is None:
            return self.save_as()
        return self._save_to(self.path)

    def save_as(self) -> bool:
        name, _ = QFileDialog.getSaveFileName(
            self, "Save design", str(self.path or ""), f"GGDT projects (*{FILE_SUFFIX})")
        if not name:
            return False
        path = Path(name)
        if path.suffix.lower() != FILE_SUFFIX:
            path = path.with_suffix(FILE_SUFFIX)
        self._set_path(path)
        return self._save_to(path)

    def _save_to(self, path: Path) -> bool:
        try:
            save_project(path, self.read_form(), self.settings)
        except OSError as e:
            QMessageBox.warning(self, "Could not save", str(e))
            return False
        self.dirty = False
        self.statusBar().showMessage(f"Saved {path}", 5000)
        return True

    def export_csv(self):
        if self.shot is None:
            QMessageBox.information(self, "Nothing to export", "Run a valid design first.")
            return
        name, _ = QFileDialog.getSaveFileName(self, "Export shot data", "", "CSV files (*.csv)")
        if not name:
            return
        columns = ("Time", "Projectile acceleration", "Projectile velocity",
                   "Projectile position", "Reservoir pressure", "Barrel pressure",
                   "Barrel temperature", "Valve position (normalised)")
        series = [self._series(c) for c in columns]
        try:
            with open(name, "w", newline="", encoding="utf-8") as fh:
                writer = csv.writer(fh)
                writer.writerow([label for _, label in series])
                writer.writerows(np.column_stack([values for values, _ in series]))
        except OSError as e:
            QMessageBox.warning(self, "Could not export", str(e))

    # --- session -------------------------------------------------------------------------

    def _restore_session(self):
        path = session_path()
        self._set_path(None)
        if path.exists():
            try:
                spec, settings = load_project(path)
                self.settings = settings
                self.set_spec(spec)
                self.dirty = False
                return
            except (OSError, ProjectFormatError):
                pass
        self.set_spec(GunSpec())
        self.dirty = False

    def closeEvent(self, event):
        if not self._confirm_discard():
            event.ignore()
            return
        try:
            save_project(session_path(), self.read_form(), self.settings)
        except OSError:
            pass
        event.accept()

    # --- dialogs -----------------------------------------------------------------------------

    def edit_settings(self):
        from ggdt.ui.dialogs import SettingsDialog
        dialog = SettingsDialog(self.settings, self)
        if dialog.exec():
            self.set_settings(dialog.result_settings())

    def edit_custom_gas(self):
        from ggdt.ui.dialogs import CustomGasDialog
        dialog = CustomGasDialog(self.spec.custom_gas, self)
        if dialog.exec():
            spec = self.read_form()
            spec.custom_gas = dialog.values()
            self.set_spec(spec)

    def open_optimizer(self):
        from ggdt.ui.dialogs import OptimizerDialog
        OptimizerDialog(self).exec()

    def open_ballistics(self):
        from ggdt.ui.dialogs import BallisticsDialog
        BallisticsDialog(self).exec()

    def open_valve_flow(self):
        from ggdt.ui.dialogs import ValveFlowDialog
        ValveFlowDialog(self).exec()

    def open_scaler(self):
        from ggdt.ui.dialogs import ScalerDialog
        ScalerDialog(self).exec()

    def about(self):
        QMessageBox.about(
            self, "About GGDT",
            f"<b>GGDT {__version__}</b><br>Gun design tool for pneumatic guns.<br><br>"
            "A cross-platform rewrite of GGDT 4.6, with its physics reconstructed, "
            "corrected and documented.")
