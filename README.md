# GGDT (Python rewrite)

A cross-platform rewrite of GGDT, a Visual Basic 6 design tool for interior
ballistics (gas dynamics), exterior ballistics, and design optimization.
The original source code was lost; this version is reconstructed from the
behavior of the original program and checked against its outputs.

Runs on Windows, macOS and Linux.

## Features

- Interior ballistics simulation of the whole shot: reservoir, valve (chamber
  seal, barrel seal, burst disc, hammer or generic), barrel and projectile, for
  air, CO₂, hydrogen, helium, nitrogen, steam or a custom gas. About half a
  millisecond per shot, recalculated as you type.
- Optimizer: size the chamber, the barrel, or the split of a fixed overall
  length for best velocity.
- Ballistic calculator: range, apogee and flight time, with a max-range search.
- Gun scaler.
- Valve flow calculator: calibrates the valve flow from measured pressures and
  velocities.
- Metric or imperial units, chosen per quantity.
- Opens original GGDT `.gdt` files; saves projects as JSON (`.ggdt`).

The physics follows the original program, reconstructed from its executable,
with its bugs corrected. Every model, formula and correction is documented in
[`docs/`](docs/).

## Running from source

```bash
python -m venv .venv
# Windows: .venv\Scripts\activate    macOS/Linux: source .venv/bin/activate
pip install -e ".[dev]"
ggdt            # or: python -m ggdt
pytest          # run the tests
```

The first start takes a few seconds while Numba compiles the simulation; the
compiled code is cached for later runs.

## Project layout

| Path | Contents |
|---|---|
| `src/ggdt/core/` | Physics: gases, interior ballistics, trajectory |
| `src/ggdt/optimizer/` | Design optimizer |
| `src/ggdt/model.py` | The design as entered, automatic values, validation |
| `src/ggdt/units.py` | Display units and conversions |
| `src/ggdt/scaler.py` | Gun scaler |
| `src/ggdt/io/` | Project files and the original `.gdt` reader |
| `src/ggdt/ui/` | Desktop interface (PySide6 + pyqtgraph) |
| `docs/` | Reconstructed physics, tools and file formats |
| `tests/` | Tests against known physics and for every component |
