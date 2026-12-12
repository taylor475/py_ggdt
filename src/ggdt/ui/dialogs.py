"""Dialogs: settings, custom gas, optimizer, ballistic calculator, gun scaler."""

from dataclasses import replace

import pyqtgraph as pg
from PySide6.QtCore import Qt
from PySide6.QtGui import QGuiApplication
from PySide6.QtWidgets import (
    QButtonGroup,
    QCheckBox,
    QDialog,
    QDialogButtonBox,
    QDoubleSpinBox,
    QFormLayout,
    QGridLayout,
    QGroupBox,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QRadioButton,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
)

from ggdt.core.trajectory import fly, max_range
from ggdt.model import (
    Settings,
    apply_automation,
    atmosphere,
    chamber_area,
    circle_area,
    to_design,
    validate,
)
from ggdt.optimizer.optimize import (
    DEFAULT_VELOCITY_FRACTION,
    OptimizationError,
    optimize_fixed_barrel,
    optimize_fixed_chamber,
    optimize_fixed_length,
)
from ggdt.optimizer.valve_flow import Measurement, fit_valve_flow
from ggdt.scaler import ScaleItem, scale
from ggdt.ui.plotting import line_colors, themed_plot
from ggdt.units import UnitSettings, from_si, to_si, unit_label


def _number_edit(value: float = 0.0) -> QLineEdit:
    edit = QLineEdit(f"{value:.6g}")
    edit.setAlignment(Qt.AlignmentFlag.AlignRight)
    return edit


def _read(edit: QLineEdit, name: str) -> float:
    try:
        return float(edit.text().replace(",", "."))
    except ValueError:
        raise ValueError(f"{name} is not a number.") from None


class _Busy:
    """Show a wait cursor while a calculation runs."""

    def __enter__(self):
        QGuiApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)

    def __exit__(self, *exc):
        QGuiApplication.restoreOverrideCursor()


# --- Settings -------------------------------------------------------------------------

class SettingsDialog(QDialog):
    def __init__(self, settings: Settings, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Settings")
        self._settings = settings
        u = settings.units
        layout = QVBoxLayout(self)

        units_box = QGroupBox("Units")
        units_form = QFormLayout(units_box)
        self.metric_buttons = {}
        for attr, label, metric, imperial in (
                ("metric_temperature", "Temperature", "°C", "°F"),
                ("metric_pressure", "Pressure", "bar", "psi"),
                ("metric_length", "Lengths, volumes, velocity, energy", "cm, cc, m/s, J",
                 "in, in³, ft/s, ft·lbf"),
                ("metric_piston_mass", "Piston and hammer", "g, N", "oz, lbf")):
            group = QButtonGroup(self)
            a, b = QRadioButton(metric), QRadioButton(imperial)
            group.addButton(a)
            group.addButton(b)
            (a if getattr(u, attr) else b).setChecked(True)
            row = QHBoxLayout()
            row.addWidget(a)
            row.addWidget(b)
            row.addStretch(1)
            units_form.addRow(label, row)
            self.metric_buttons[attr] = a

        self.mass_buttons = {}
        row = QHBoxLayout()
        group = QButtonGroup(self)
        for key, text in (("g", "grams"), ("oz", "ounces"), ("grain", "grains")):
            button = QRadioButton(text)
            group.addButton(button)
            button.setChecked(u.projectile_mass_unit == key)
            row.addWidget(button)
            self.mass_buttons[key] = button
        row.addStretch(1)
        units_form.addRow("Projectile mass", row)

        self.flow_buttons = {}
        row = QHBoxLayout()
        group = QButtonGroup(self)
        for key, text in (("efficiency", "% of seat area"), ("cv", "Cv"), ("kv", "Kv")):
            button = QRadioButton(text)
            group.addButton(button)
            button.setChecked(u.valve_flow_mode == key)
            row.addWidget(button)
            self.flow_buttons[key] = button
        row.addStretch(1)
        units_form.addRow("Valve flow", row)
        layout.addWidget(units_box)

        auto_box = QGroupBox("Values you enter (unticked: calculated automatically)")
        auto_layout = QVBoxLayout(auto_box)
        self.checks = {}
        for attr, text in (("volume_from_length", "Reservoir: enter the length (volume is calculated)"),
                           ("user_valve_flow", "Valve flow"),
                           ("user_piston_diameter", "Piston and pilot vent diameter"),
                           ("user_piston_mass", "Piston mass"),
                           ("user_pilot_volume", "Pilot volume"),
                           ("user_dead_volume", "Dead volume")):
            box = QCheckBox(text)
            box.setChecked(getattr(settings, attr))
            auto_layout.addWidget(box)
            self.checks[attr] = box
        layout.addWidget(auto_box)

        env_box = QGroupBox("Environment")
        env_form = QFormLayout(env_box)
        self.altitude = _number_edit(from_si("altitude", settings.altitude, u))
        env_form.addRow(f"Altitude ({unit_label('altitude', u)})", self.altitude)
        layout.addWidget(env_box)

        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok
                                   | QDialogButtonBox.StandardButton.Cancel)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

    def accept(self):
        try:
            _read(self.altitude, "Altitude")
        except ValueError as e:
            QMessageBox.warning(self, "Settings", str(e))
            return
        super().accept()

    def result_settings(self) -> Settings:
        units = UnitSettings(
            **{attr: button.isChecked() for attr, button in self.metric_buttons.items()},
            projectile_mass_unit=next(k for k, b in self.mass_buttons.items() if b.isChecked()),
            valve_flow_mode=next(k for k, b in self.flow_buttons.items() if b.isChecked()),
        )
        # The altitude was entered in the old length units
        altitude = to_si("altitude", _read(self.altitude, "Altitude"), self._settings.units)
        return Settings(units=units, altitude=altitude,
                        **{attr: box.isChecked() for attr, box in self.checks.items()})


# --- Custom gas -----------------------------------------------------------------------

class CustomGasDialog(QDialog):
    def __init__(self, values: list[float], parent=None):
        super().__init__(parent)
        self.setWindowTitle("Custom gas properties")
        layout = QVBoxLayout(self)
        layout.addWidget(QLabel("Specific heat and specific heat ratio are linear in "
                                "temperature T (kelvin)."))
        form = QFormLayout()
        cp0, cp1, g0, g1, molar = values
        self.molar = _number_edit(molar)
        self.cp0, self.cp1 = _number_edit(cp0), _number_edit(cp1)
        self.g0, self.g1 = _number_edit(g0), _number_edit(g1)
        form.addRow("Molecular weight (g/mol)", self.molar)
        form.addRow("cp = a + b·T (kJ/kg/K):   a", self.cp0)
        form.addRow("b", self.cp1)
        form.addRow("γ = a + b·T:   a", self.g0)
        form.addRow("b", self.g1)
        layout.addLayout(form)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok
                                   | QDialogButtonBox.StandardButton.Cancel)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

    def accept(self):
        try:
            self._values = [_read(self.cp0, "cp a"), _read(self.cp1, "cp b"),
                            _read(self.g0, "γ a"), _read(self.g1, "γ b"),
                            _read(self.molar, "Molecular weight")]
        except ValueError as e:
            QMessageBox.warning(self, "Custom gas", str(e))
            return
        super().accept()

    def values(self) -> list[float]:
        return self._values


# --- Optimizer --------------------------------------------------------------------------

MODES = (
    ("Fixed barrel",
     ("The barrel stays as it is. Finds the smallest chamber that reaches the chosen share "
      "of the highest velocity this barrel can achieve (velocity only rises with chamber "
      "size, levelling off).")),
    ("Fixed chamber",
     ("The chamber stays as it is. Finds the barrel length that gives the highest muzzle "
      "velocity.")),
    ("Fixed length",
     ("The overall length (chamber + barrel) stays as it is. Finds the split between "
      "chamber and barrel that gives the highest muzzle velocity.")),
)


class OptimizerDialog(QDialog):
    def __init__(self, main):
        super().__init__(main)
        self.main = main
        self.optimization = None
        self.setWindowTitle("Gun optimizer")
        layout = QVBoxLayout(self)

        mode_box = QGroupBox("Optimization method")
        mode_layout = QVBoxLayout(mode_box)
        self.mode_buttons = []
        for i, (name, _) in enumerate(MODES):
            button = QRadioButton(name)
            button.setChecked(i == 0)
            button.toggled.connect(self._update_mode)
            mode_layout.addWidget(button)
            self.mode_buttons.append(button)
        self.explanation = QLabel(wordWrap=True)
        self.explanation.setMinimumHeight(48)
        mode_layout.addWidget(self.explanation)
        fraction_row = QHBoxLayout()
        self.fraction_label = QLabel("Share of achievable velocity")
        self.fraction = QDoubleSpinBox(suffix=" %", decimals=1, minimum=50.0, maximum=99.9,
                                       value=DEFAULT_VELOCITY_FRACTION * 100, singleStep=1.0)
        fraction_row.addWidget(self.fraction_label)
        fraction_row.addWidget(self.fraction)
        fraction_row.addStretch(1)
        mode_layout.addLayout(fraction_row)
        layout.addWidget(mode_box)

        results_box = QGroupBox("Result")
        grid = QGridLayout(results_box)
        self.out = {}
        for i, name in enumerate(("Chamber length", "Chamber volume", "Barrel length",
                                  "Barrel volume", "Barrel/chamber length ratio",
                                  "Barrel/chamber volume ratio", "Muzzle velocity",
                                  "Simulated shots")):
            grid.addWidget(QLabel(name), i, 0)
            value = QLabel("–")
            value.setAlignment(Qt.AlignmentFlag.AlignRight)
            grid.addWidget(value, i, 1)
            self.out[name] = value
        layout.addWidget(results_box)

        buttons = QHBoxLayout()
        self.run_button = QPushButton("Optimize")
        self.run_button.setDefault(True)
        self.run_button.clicked.connect(self.run)
        self.apply_button = QPushButton("Apply to design")
        self.apply_button.setEnabled(False)
        self.apply_button.clicked.connect(self.apply)
        close = QPushButton("Close")
        close.clicked.connect(self.reject)
        buttons.addWidget(self.run_button)
        buttons.addWidget(self.apply_button)
        buttons.addStretch(1)
        buttons.addWidget(close)
        layout.addLayout(buttons)
        self._update_mode()

    def _mode(self) -> int:
        return next(i for i, b in enumerate(self.mode_buttons) if b.isChecked())

    def _update_mode(self):
        mode = self._mode()
        self.explanation.setText(MODES[mode][1])
        self.fraction.setVisible(mode == 0)
        self.fraction_label.setVisible(mode == 0)

    def run(self):
        main = self.main
        main.recalculate()
        spec, settings = main.spec, main.settings
        checks = validate(spec, settings)
        if checks.errors:
            QMessageBox.warning(self, "Optimizer", "Fix the design errors first:\n\n"
                                + "\n".join(checks.errors))
            return
        area = chamber_area(spec)
        if area <= 0:
            QMessageBox.warning(self, "Optimizer",
                                "The reservoir's outer diameter must be larger than its inner "
                                "diameter.")
            return
        design = to_design(spec, settings)
        try:
            with _Busy():
                mode = self._mode()
                if mode == 0:
                    r = optimize_fixed_barrel(design, area, self.fraction.value() / 100)
                elif mode == 1:
                    r = optimize_fixed_chamber(design, area)
                else:
                    r = optimize_fixed_length(design, area)
        except OptimizationError as e:
            QMessageBox.warning(self, "Optimizer", str(e))
            return
        self.optimization = r
        u = settings.units
        length, volume, velocity = (unit_label(k, u) for k in ("length", "volume", "velocity"))
        self.out["Chamber length"].setText(f"{from_si('length', r.chamber_length, u):.2f} {length}")
        self.out["Chamber volume"].setText(f"{from_si('volume', r.chamber_volume, u):.1f} {volume}")
        self.out["Barrel length"].setText(f"{from_si('length', r.barrel_length, u):.2f} {length}")
        self.out["Barrel volume"].setText(f"{from_si('volume', r.barrel_volume, u):.1f} {volume}")
        self.out["Barrel/chamber length ratio"].setText(f"{r.length_ratio:.2f}")
        self.out["Barrel/chamber volume ratio"].setText(f"{r.volume_ratio:.2f}")
        text = f"{from_si('velocity', r.muzzle_velocity, u):.1f} {velocity}"
        if r.velocity_limit:
            text += f"  (limit {from_si('velocity', r.velocity_limit, u):.1f})"
        self.out["Muzzle velocity"].setText(text)
        self.out["Simulated shots"].setText(str(r.evaluations))
        self.apply_button.setEnabled(True)

    def apply(self):
        r = self.optimization
        spec = replace(self.main.spec, barrel_length=r.barrel_length)
        if self.main.settings.volume_from_length:
            spec.reservoir_length = r.chamber_length
        else:
            spec.reservoir_volume = r.chamber_volume
        self.main.set_spec(spec)
        self.apply_button.setEnabled(False)


# --- Ballistic calculator -----------------------------------------------------------------

class BallisticsDialog(QDialog):
    def __init__(self, main):
        super().__init__(main)
        self.main = main
        self.setWindowTitle("Ballistic calculator")
        self.resize(760, 520)
        layout = QHBoxLayout(self)

        left = QVBoxLayout()
        form = QFormLayout()
        u = main.settings.units
        v = main.shot.muzzle_velocity if main.shot is not None else 0.0
        self.velocity = _number_edit(from_si("velocity", v, u))
        form.addRow(f"Muzzle velocity ({unit_label('velocity', u)})", self.velocity)
        self.cd = _number_edit(0.5)
        self.cd.setToolTip("Drag coefficient. About 0.47 for a sphere, 0.3 for a dart.")
        form.addRow("Drag coefficient (Cd)", self.cd)
        self.elevation = _number_edit(45.0)
        form.addRow("Elevation (°)", self.elevation)
        self.max_range = QCheckBox("Find the elevation for maximum range")
        self.max_range.toggled.connect(lambda on: self.elevation.setEnabled(not on))
        form.addRow(self.max_range)
        left.addLayout(form)
        calc = QPushButton("Calculate trajectory")
        calc.setDefault(True)
        calc.clicked.connect(self.calculate)
        left.addWidget(calc)

        out_box = QGroupBox("Result")
        out_form = QFormLayout(out_box)
        self.out = {}
        for name in ("Range", "Apogee", "Time to apogee", "Time to impact"):
            label = QLabel("–")
            out_form.addRow(name, label)
            self.out[name] = label
        left.addWidget(out_box)
        left.addStretch(1)
        close = QPushButton("Close")
        close.clicked.connect(self.reject)
        left.addWidget(close)
        layout.addLayout(left)

        self.plot = themed_plot(self)
        layout.addWidget(self.plot, 1)

    def calculate(self):
        main = self.main
        u = main.settings.units
        try:
            v = to_si("velocity", _read(self.velocity, "Muzzle velocity"), u)
            cd = _read(self.cd, "Drag coefficient")
            elevation = _read(self.elevation, "Elevation")
        except ValueError as e:
            QMessageBox.warning(self, "Ballistic calculator", str(e))
            return
        if v <= 0 or cd < 0 or not 0 < elevation < 90:
            QMessageBox.warning(self, "Ballistic calculator",
                                "Velocity must be positive, Cd not negative, and the "
                                "elevation between 0 and 90°.")
            return
        spec = main.spec
        _, rho = atmosphere(main.settings.altitude)
        args = (spec.projectile_mass, spec.projectile_diameter, cd, rho)
        with _Busy():
            t = max_range(v, *args) if self.max_range.isChecked() else fly(v, elevation, *args)
        if self.max_range.isChecked():
            self.elevation.setText(f"{t.elevation:.1f}")
        d = unit_label("distance", u)
        self.out["Range"].setText(f"{from_si('distance', t.range, u):.1f} {d}")
        self.out["Apogee"].setText(f"{from_si('distance', t.apogee, u):.1f} {d}")
        self.out["Time to apogee"].setText(f"{t.time_to_apogee:.2f} s")
        self.out["Time to impact"].setText(f"{t.time_of_flight:.2f} s")
        self.plot.clear()
        self.plot.plot(from_si("distance", t.x, u), from_si("distance", t.y, u),
                       pen=pg.mkPen(line_colors(self)[0], width=2))
        self.plot.setLabel("bottom", f"Distance ({d})")
        self.plot.setLabel("left", f"Height ({d})")


# --- Gun scaler -------------------------------------------------------------------------------

class ScalerDialog(QDialog):
    def __init__(self, main):
        super().__init__(main)
        self.main = main
        self.setWindowTitle("Gun scaler")
        layout = QVBoxLayout(self)
        form = QFormLayout()
        self.factor = _number_edit(1.0)
        form.addRow("Scale factor", self.factor)
        layout.addLayout(form)
        layout.addWidget(QLabel("Items to scale (dependent values follow along):"))
        self.items = {}
        for item in ScaleItem:
            box = QCheckBox(item.value)
            layout.addWidget(box)
            self.items[item] = box
        buttons = QDialogButtonBox()
        scale_button = buttons.addButton("Scale gun", QDialogButtonBox.ButtonRole.AcceptRole)
        buttons.addButton(QDialogButtonBox.StandardButton.Cancel)
        scale_button.clicked.connect(self.apply)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

    def apply(self):
        try:
            k = _read(self.factor, "Scale factor")
            if k <= 0:
                raise ValueError("The scale factor must be greater than zero.")
        except ValueError as e:
            QMessageBox.warning(self, "Gun scaler", str(e))
            return
        chosen = {item for item, box in self.items.items() if box.isChecked()}
        main = self.main
        spec = apply_automation(main.read_form(), main.settings)
        main.set_spec(scale(spec, main.settings, k, chosen))
        self.accept()


# --- Valve flow calculator ----------------------------------------------------------------

class ValveFlowDialog(QDialog):
    """Find the valve flow that reproduces measured shots (the original's Cv/Kv/Eff calculator)."""

    ROWS = 10

    def __init__(self, main):
        super().__init__(main)
        self.main = main
        self.calibration = None
        self.setWindowTitle("Valve flow calculator")
        self.resize(560, 520)
        u = main.settings.units
        layout = QVBoxLayout(self)
        layout.addWidget(QLabel(
            "Enter reservoir pressures and the muzzle velocities you measured at them. "
            "For each, the calculator finds the valve flow that makes the simulation match, "
            "with the rest of the design as it is.", wordWrap=True))

        self.table = QTableWidget(self.ROWS, 3)
        self.table.setHorizontalHeaderLabels([
            f"Pressure ({unit_label('gauge_pressure', u)})",
            f"Measured velocity ({unit_label('velocity', u)})",
            f"Valve flow ({unit_label('valve_flow', u)})"])
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        for row in range(self.ROWS):
            result = QTableWidgetItem("")
            result.setFlags(Qt.ItemFlag.ItemIsEnabled)
            self.table.setItem(row, 2, result)
        layout.addWidget(self.table)

        average_row = QHBoxLayout()
        average_row.addWidget(QLabel("Average valve flow"))
        self.average = QLabel("–")
        self.average.setStyleSheet("font-weight: bold;")
        average_row.addWidget(self.average)
        average_row.addStretch(1)
        layout.addLayout(average_row)

        buttons = QHBoxLayout()
        calc = QPushButton("Calculate")
        calc.setDefault(True)
        calc.clicked.connect(self.calculate)
        self.apply_button = QPushButton("Use average in design")
        self.apply_button.setEnabled(False)
        self.apply_button.setToolTip("Sets the valve flow to the average and switches it to "
                                     "a value you enter (Settings).")
        self.apply_button.clicked.connect(self.apply)
        close = QPushButton("Close")
        close.clicked.connect(self.reject)
        buttons.addWidget(calc)
        buttons.addWidget(self.apply_button)
        buttons.addStretch(1)
        buttons.addWidget(close)
        layout.addLayout(buttons)

    def _cell(self, row, col) -> str:
        item = self.table.item(row, col)
        return item.text().strip() if item else ""

    def _seat_area(self) -> float:
        return circle_area(self.main.spec.valve_seat_diameter)

    def measurements(self) -> list:
        """The filled-in rows, as (row, Measurement). Raises ValueError on bad entries."""
        u = self.main.settings.units
        rows = []
        for row in range(self.ROWS):
            p_text, v_text = self._cell(row, 0), self._cell(row, 1)
            if not p_text and not v_text:
                continue
            try:
                p = to_si("gauge_pressure", float(p_text.replace(",", ".")), u)
                v = to_si("velocity", float(v_text.replace(",", ".")), u)
            except ValueError:
                raise ValueError(f"Row {row + 1} needs a number for both pressure and "
                                 "velocity.") from None
            rows.append((row, Measurement(p, v)))
        return rows

    def calculate(self):
        try:
            rows = self.measurements()
        except ValueError as e:
            QMessageBox.warning(self, "Valve flow calculator", str(e))
            return
        if not rows:
            QMessageBox.information(self, "Valve flow calculator",
                                    "Enter at least one pressure and velocity.")
            return
        main = self.main
        main.recalculate()
        with _Busy():
            self.calibration = fit_valve_flow(main.spec, main.settings, [m for _, m in rows])
        u, seat = main.settings.units, self._seat_area()
        for row in range(self.ROWS):
            self.table.item(row, 2).setText("")
            self.table.item(row, 2).setToolTip("")
        for (row, _), fit in zip(rows, self.calibration.fits, strict=True):
            item = self.table.item(row, 2)
            if fit.flow_area is None:
                item.setText("no match")
                item.setToolTip(fit.note)
            else:
                item.setText(f"{from_si('valve_flow', fit.flow_area, u, seat):.3g}")
        average = self.calibration.average_flow_area
        if average is None:
            self.average.setText("–")
            self.apply_button.setEnabled(False)
        else:
            self.average.setText(f"{from_si('valve_flow', average, u, seat):.3g} "
                                 f"{unit_label('valve_flow', u)}")
            self.apply_button.setEnabled(True)

    def apply(self):
        main = self.main
        spec = replace(main.read_form(), valve_flow_area=self.calibration.average_flow_area)
        main.settings = replace(main.settings, user_valve_flow=True)
        main.set_spec(spec)
        self.apply_button.setEnabled(False)
