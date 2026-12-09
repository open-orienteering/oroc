# Schematic and PCB as code (`schgen` + `pcbgen`)

Starting with `oroc_v2` (and continuing in `oroc_v3`), OROC's KiCad schematics
and PCBs are **generated from Python**. The `.kicad_sch` and `.kicad_pcb` files
committed in `hardware/v2/` and `hardware/v3/` are reproducible build outputs
checked by automated ERC, DRC, netlist assertions, and live JLCPCB/LCSC
catalogue verification.

## Why generate KiCad files from code?

- **Reviewable diffs:** Adding an OTA flash chip, changing a resistor divider,
  or swapping a modem is a clean Python diff in `parts.py` / `mcu_modem.py`
  instead of a thousand-line S-expression churn.
- **Automated correctness checks:** Every schematic generation verifies zero
  overlapping bodies/labels, zero wires through component bodies, 100 % pin
  coverage, KiCad ERC (0 errors), and explicit netlist assertions (`NET_GROUPS`,
  `NC_PINS`).
- **Repeatable JLCPCB fabrication outputs:** `fab.py` applies verified per-part
  EasyEDA CPL rotation offsets and centres, and `jlc_verify.py` checks every
  fitted LCSC part number against live JLCPCB stock, value, package, and
  orientation before ordering.
- **Hybrid GUI + code PCB editing:** Critical RF and USB tracks are routed by
  hand in KiCad's GUI, locked, and read back cleanly into version-controlled
  files; everything else is placed/routed reproducibly.

## Schematic generator (`tools/schgen/`)

| File | Role |
|---|---|
| `parts.py` | Single source of truth for BOM, LCSC part numbers, footprints, DNP flags, and cluster assignment |
| `power_usb.py` | Sheet 1 — Battery input & disconnect (`A`), Buck (`B`), LDOs (`C`), USB-C (`D`), USB-UART bridge (`E`) |
| `mcu_modem.py` | Sheet 2 — CC2340R5 + OTA flash (`F`), Cellular modem (`G`), Level shifters (`H`), SIM (`I`), Sensors & buzzer (`J`) |
| `root.py` / `sheet.py` / `libs.py` | Root sheet, grid placement helpers (2.54 mm grid on A3), local symbol library loader |
| `checks.py` | Collision/grid checks, `kicad-cli` ERC, netlist assertions, PDF & PNG export |
| `generate.py` | Entry point: writes `.kicad_sch`, upgrades to installed KiCad 10 format, runs checks |

```bash
cd hardware/v2   # or hardware/v3
python3 tools/schgen/generate.py --check
```

## PCB generator (`tools/pcbgen/`)

| File | Role |
|---|---|
| `board.py` | Board outline, mounting holes, `JLC04161H-7628` 4-layer stackup, netclasses (`RF`, `USB`, `Power`, `PowerHi`), custom DRC rules (`.kicad_dru`), GND pours, antenna keepouts |
| `placement.py` | Component coordinates, rotations, and sides — editable in code or updated via `readback.py` |
| `labels.py` / `pad_options.py` | Silkscreen refdes placements and per-pad teardrop/clearance settings |
| `power_copper.py` | Generated wide battery copper (3 mm cell link, 2 mm `BAT+` pour) anchored to pad positions |
| `stitch.py` | Automatic GND stitching vias on SMD pads and thermal ground pads |
| `routes/locked.kicad_tracks` | Hand-routed & locked copper (50 Ω RF microstrip, 90 Ω USB differential pairs) read back from KiCad |
| `routes/auto.kicad_tracks` | Cached Freerouting output (re-used automatically unless inputs change) |
| `autoroute.py` | Specctra DSN export, keepout/layer-cost tuning, staged Freerouting, SES import |
| `readback.py` | Pulls manual KiCad GUI edits (moves, silkscreen, locked tracks) back into `placement.py`, `labels.py`, `routes/locked.kicad_tracks` |
| `checks.py` | `kicad-cli` DRC, schematic-to-PCB parity, unrouted checks, outline/hole/RF/USB gates |
| `fab.py` / `jlc_verify.py` | JLCPCB Gerbers, drill, BOM, CPL (with EasyEDA rotation offsets), and live LCSC verification |

### The iteration loop

```bash
cd hardware/v2   # or hardware/v3

# 1. Generate board from code (uses cached autoroute if inputs unchanged)
python3 tools/pcbgen/generate.py --route --check

# 2. Open in KiCad, adjust placement or hand-route RF/USB tracks, lock them, save
kicad oroc_v2.kicad_pro

# 3. Read GUI edits back into source files
python3 tools/pcbgen/readback.py

# 4. Verify and export JLCPCB fab outputs
python3 tools/pcbgen/generate.py --route --check --fab
python3 tools/pcbgen/jlc_verify.py
```

### EasyEDA libraries, 3D STEP models & enclosure fit check

Project-local symbols (`*.kicad_sym`) and footprints (`*.pretty/`) are imported
via `tools/import_easyeda.py` and committed directly in the repository. Heavy
per-part 3D STEP/WRL models (`*.3dshapes/`) are omitted from git; for `v2` they
can be restored locally with `python3 tools/import_easyeda.py`.

For **`v3`**, the project libraries were corrected by hand against component
datasheets after the initial import (`J3` power pads, `U5` paste, `BT1` peg
hole, `J5` 3D model, `U7` pins 82/85), so `tools/import_easyeda.py` refuses to
run without `--force`. The complete assembled PCB 3D STEP model
(`hardware/v3/3d/oroc_v3.step`), the official Kradex `ZP120.80.45` enclosure
STEP (`hardware/v3/tools/enclosure/models/ZP120_80_45.step`), and the automated
B-rep clearance & interference checker (`hardware/v3/tools/enclosure/fit_check.py`)
are committed directly in the repository:

```bash
cd hardware/v3
python3 tools/enclosure/fit_check.py --board oroc_v3.kicad_pcb --out /tmp/fit
```
