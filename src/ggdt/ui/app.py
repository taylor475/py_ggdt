"""Application entry point."""

import os
import sys
from pathlib import Path


def _numba_cache_dir() -> str:
    """A writable folder for Numba's compiled-code cache.

    In an installed or bundled app the package folder may be read-only, so the
    cache lives in the user's own application-data folder.
    """
    if sys.platform == "win32":
        base = Path(os.environ.get("LOCALAPPDATA", Path.home() / "AppData" / "Local"))
    elif sys.platform == "darwin":
        base = Path.home() / "Library" / "Caches"
    else:
        base = Path(os.environ.get("XDG_CACHE_HOME", Path.home() / ".cache"))
    return str(base / "GGDT" / "numba-cache")


def main() -> int:
    # Must be set before Numba is first imported.
    os.environ.setdefault("NUMBA_CACHE_DIR", _numba_cache_dir())

    from PySide6.QtWidgets import QApplication

    from ggdt.ui.main_window import MainWindow

    app = QApplication(sys.argv)
    app.setApplicationName("GGDT")
    app.setOrganizationName("GGDT")
    window = MainWindow()
    window.show()
    if len(sys.argv) > 1:
        window.load(Path(sys.argv[1]))
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())
