# File formats

## Project files (`.ggdt`)

The rewrite saves designs as JSON (`src/ggdt/io/project.py`). All values are SI,
whatever units are on screen: metres, kilograms, seconds, kelvin, and pascals
**gauge** (above atmospheric). That keeps a file's meaning independent of
display settings.

```json
{
  "format": "ggdt-project",
  "version": 1,
  "units": "SI; pressures are gauge, temperatures in kelvin",
  "settings": { "units": { "metric_length": true, "...": "..." }, "altitude": 0.0, "...": "..." },
  "gun": { "reservoir_pressure": 700000.0, "barrel_length": 1.0, "...": "..." }
}
```

Unknown keys are ignored and missing ones take their defaults, so older files
keep opening as fields are added. A file with a higher `version` than the
program understands is refused with a message to update.

The last session is saved automatically on exit (`last-session.ggdt` in the
user's application-data folder) and reopened on start, replacing the original's
`restore.gdt`.

## Original GGDT files (`.gdt`), read only

Reconstructed from the original's save and load routines (`FUN_004372d0`,
`FUN_00436750`); reader in `src/ggdt/io/gdt.py`. Plain text in the Windows-1252
encoding, one value per line, as written by Visual Basic's `Print #`.

| Lines | Content |
|---|---|
| 1 | Program version, e.g. `4.6` |
| 2–27 | 26 configuration values (below) |
| 28 | Comments |
| 29–55 | 27 design values (below), as the user typed them |
| 56–60 | Custom gas: c_p a, c_p b, γ a, γ b, molecular weight |
| 61–80 | `0.00` placeholders |

Design values are stored in the units the configuration selected, and pressures
are gauge. Numbers are read like the original's `Val()`: a comma or a point as
the decimal mark, the leading number only.

### Configuration values

The slot meanings below are **inferred** from how the program uses each setting;
they have not yet been checked against a real file. Non-zero means "on"
(checkboxes store 1, option buttons −1).

| Slot | Setting |
|---|---|
| 1 | Temperature in °C (else °F) |
| 2 | Pressure in bar (else psi) |
| 3 | Lengths in cm (else in) |
| 4, 5, 6 | Valve flow as Kv, Cv, efficiency % |
| 7 | Piston and hammer mass in g, force in N (else oz, lbf) |
| 8, 9, 10 | Projectile mass in g, oz, grains |
| 11 | Reservoir volume defined by its length |
| 12–16 | User-defined valve flow, piston diameter, piston mass, pilot volume, dead volume |
| 17 | Altitude (m) |
| 0, 18–25 | Unused by the reader |

### Design values, in order

Gas (index), reservoir temperature, pressure, outer diameter, inner diameter,
length, volume; valve type (index), number of valves, flow coefficient, seat
diameter, open time (ms), dwell time (ms), dead volume, piston diameter, piston
mass, vent diameter, pilot volume; barrel bore, barrel length; projectile
friction (pressure), mass, diameter, start position; hammer force, travel, mass.

Gas indices: 0 air, 1 CO₂, 2 hydrogen, 3 helium, 4 nitrogen, 5 steam, 6 custom.
Valve indices: 0 chamber seal, 1 barrel seal, 2 burst disc, 3 hammer, 4 generic.

## Shot data export (CSV)

File › Export shot data writes the full time history (every 10 µs step) with
these columns, in the units on screen: time, projectile acceleration (g),
velocity, position, reservoir pressure (gauge), barrel pressure (gauge), barrel
temperature, valve position (fraction open).
