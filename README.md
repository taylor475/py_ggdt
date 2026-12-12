# GGDT (Python rewrite)

A cross-platform rewrite of GGDT, a Visual Basic 6 design tool for interior
ballistics (gas dynamics), exterior ballistics, and design optimization.
The original source code was lost; this version is reconstructed from the
behavior of the original program and checked against its outputs.

Runs on Windows, macOS and Linux.

## Status

Early development. The physics is being reconstructed and documented in
[`docs/physics/`](docs/physics/) before the user interface is built.

## Running from source

```bash
python -m venv .venv
# Windows: .venv\Scripts\activate    macOS/Linux: source .venv/bin/activate
pip install -e ".[dev]"
pytest
```

## Project layout

| Path | Contents |
|---|---|
| `src/ggdt/core/` | Physics: gas dynamics, interior and exterior ballistics |
| `src/ggdt/optimizer/` | Design optimizer |
| `src/ggdt/io/` | Project file format and legacy file import |
| `src/ggdt/ui/` | Desktop interface (PySide6 + pyqtgraph) |
| `docs/physics/` | Written description of each physics model |
| `tests/reference/` | Results recorded from the original program, used to verify the rewrite |
