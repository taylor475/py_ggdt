"""Chart helpers that follow the application's light or dark theme."""

import pyqtgraph as pg
from PySide6.QtGui import QPalette


def themed_plot(widget) -> pg.PlotWidget:
    """A chart whose background and axes match the window's palette."""
    palette = widget.palette()
    background = palette.color(QPalette.ColorRole.Base)
    text = palette.color(QPalette.ColorRole.Text)
    plot = pg.PlotWidget(background=background)
    for name in ("left", "bottom"):
        axis = plot.getAxis(name)
        axis.setPen(text)
        axis.setTextPen(text)
    plot.showGrid(x=True, y=True, alpha=0.25)
    return plot


def is_dark(widget) -> bool:
    return widget.palette().color(QPalette.ColorRole.Base).lightness() < 128


def line_colors(widget) -> tuple[str, str]:
    """Two series colours readable on the current background."""
    return ("#64b5f6", "#ef5350") if is_dark(widget) else ("#1f77b4", "#d62728")
