# OROC — Open Radio Online Control

[![License: MIT](https://img.shields.io/badge/License-MIT-blue.svg)](LICENSE)
[![Status: v2 Bench-Verified · v3 Ordered](https://img.shields.io/badge/Hardware-v2%20Working%20%C2%B7%20v3%20Ordered-brightgreen.svg)](docs/hardware-revisions.md)

An open-source, battery-powered **radio online control** for orienteering.
OROC listens for 2.4 GHz **SPORTident SRR** punches from SIAC cards and
BSF8-SRR stations, acknowledges them on air, and forwards them over cellular
LTE to a live results server — at a fraction of the cost of commercial radio
control modems.

Part of [Open Orienteering](https://github.com/open-orienteering). Built on the
air-interface specification documented in
[open-orienteering/srr-protocol](https://github.com/open-orienteering/srr-protocol).

![Assembled oroc v2 hardware with CR123A cell, SIM7080G modem, RF-BM-2340B1 module, and U.FL antenna pigtail](docs/images/v2-photo.jpg)

## In one paragraph

OROC puts a **TI CC2340R5** wireless MCU and a cellular **LTE modem** onto a
compact 4-layer PCB powered by two **CR123A** primary lithium cells. The
CC2340R5's native 250 kbps MSK radio receives and acknowledges SPORTident SRR
frames directly — no separate CC2500 chip, no matching network, and no second
microcontroller. Between events the board sleeps at tens of microamps inside a
sealed enclosure; shaking the box or holding a magnet against it wakes it into
receive mode with audible buzzer feedback, and a built-in **BLE terminal** lets
you inspect status, test the modem, and change configuration from a phone
without opening the case.

## Hardware revisions

| Revision | Status | MCU / SRR Radio | Cellular Modem | Highlights | Details |
|---|---|---|---|---|---|
| **`v1` (eval)** | Built & tested | nRF9160 + EFR32BG22 + CC2340R5 | nRF9160 (LTE-M/NB-IoT + GNSS) | Dual-radio evaluation board. Proved CC2340R5 receives and ACKs SRR natively; retired BG22 & nRF9160. | [`docs/rev-v1.md`](docs/rev-v1.md) |
| **`v2`** | **Built & verified** | CC2340R5 (`RF-BM-2340B1`) | SIMCom `SIM7080G` (LTE-M / NB-IoT) | First standalone single-MCU prototype. SRR RX/ACK, LTE attach & UDP round-trip, BLE console, sensors, and buzzer all verified on hardware. | [`docs/rev-v2.md`](docs/rev-v2.md) |
| **`v3`** | **Ordered (awaiting delivery)** | CC2340R5 (`RF-BM-2340B1`) + 2 MB SPI NOR flash | SIMCom `A7683E` (LTE Cat-1 bis) | Production-oriented spin: 90 × 69 mm for IP67 Kradex `ZP120.80.45SUb` enclosure (≤ 100 mm tier, OSP), soft-start modem load switch + active discharge, OTA staging flash, `R12`/`R13 = 100 Ω` USB bootloader fix, AC-coupled buzzer, TI `I2C_01` resistors. | [`docs/rev-v3.md`](docs/rev-v3.md) |

See [`docs/hardware-revisions.md`](docs/hardware-revisions.md) for the full
side-by-side comparison and engineering lessons from each spin.

## Current status

**Working and verified on `oroc_v2` hardware (Nov 2026):**
- Receiving and acknowledging live punches from BSF8-SRR stations and SIAC
  cards (hardware CRC OK, zero errors, station accepts ACK on frame 1).
- Live cellular LTE Cat-M1 attach indoors (Telia SE via Onomondo SIM, Taoglas
  FXP14 antenna) and UDP round-trip to the internet (~450–500 ms RTT).
- FreeRTOS firmware with simultaneous SRR PHY and BLE 5 peripheral stack
  (`oroc` BLE UART terminal over TI Data Stream).
- Accelerometer shake-to-wake (`LIS2DE12`), Hall-switch magnet gestures
  (`DRV5032FA`), audible buzzer melodies (`MLT-8530`), and VBAT ADC sensing.
- Code-generated KiCad 10 schematics and hybrid-routed PCBs (`schgen` +
  `pcbgen`), passing automated DRC, netlist assertions, and live LCSC/JLCPCB
  catalogue verification.

**In progress / next:**
- Bench bring-up of the ordered `oroc_v3` batch (Cat-1 bis `A7683E` modem,
  soft-start load switch & active discharge, 2 MB OTA flash, `CH340K` USB
  bootloader, and Kradex `ZP120.80.45SUb` enclosure RF range test).
- Server upload protocol (ROC-compatible / live results forwarding) and punch
  queueing across cellular dropouts.
- Over-the-air firmware updates (MCUboot via the `v3` external SPI flash, over
  BLE or LTE).
- Duty-cycled RX power tuning and multi-hour forest field tests.

## Repository layout

| Path | Contents |
|---|---|
| [`docs/vision.md`](docs/vision.md) | Why OROC exists, target BOM cost, field UX, and long-term goals |
| [`docs/architecture.md`](docs/architecture.md) | System block diagram, power tree, radio sharing, gestures, and firmware design |
| [`docs/hardware-revisions.md`](docs/hardware-revisions.md) | Side-by-side comparison and design evolution from `v1` to `v2` to `v3` |
| [`docs/rev-v1.md`](docs/rev-v1.md) | `oroc_v1` evaluation board: schematics, photos, and radio bring-up results |
| [`docs/rev-v2.md`](docs/rev-v2.md) | `oroc_v2` working prototype: pin map, bench logs, LTE/BLE bring-up, errata |
| [`docs/rev-v3.md`](docs/rev-v3.md) | `oroc_v3` ordered production spin: Cat-1 bis, OTA flash, Kradex IP67 enclosure fit, 3D models |
| [`docs/pcb-as-code.md`](docs/pcb-as-code.md) | How schematics and PCBs are generated from Python (`schgen` & `pcbgen`) |
| [`docs/ordering.md`](docs/ordering.md) | Step-by-step JLCPCB PCB + PCBA ordering guide |
| [`hardware/`](hardware/) | KiCad 10 projects, PDF schematics, fab outputs (Gerbers/BOM/CPL), and generators for `v1`, `v2`, `v3` |
| [`firmware/`](firmware/) | FreeRTOS firmware for `v2` and `v3`, plus `v1` evaluation firmwares (`cc2340-srr`, `bg22-srr`, `nrf`) |

## Quick start

### Explore the hardware

All schematics are exported as PDFs (`hardware/v*/schematic.pdf`) and PNGs
(`docs/images/`). To open a KiCad project locally (KiCad 10):

```bash
# Optional: restore EasyEDA 3D STEP/WRL models (omitted from git to keep the repo lean)
cd hardware/v2
python3 tools/import_easyeda.py

kicad oroc_v2.kicad_pro
```

To regenerate and verify the `v2` schematic from code:

```bash
cd hardware/v2
python3 tools/schgen/generate.py --check
```

### Build and flash `v2` firmware

```bash
cd firmware/v2
./tools/setup-env.sh     # once: TI Arm Clang, SysConfig CLI, LPF3 SDK libs, cc2340-bsl
./build.sh
JLINK=1 ./flash.sh       # initial flash over Tag-Connect J4 (writes CCFG)
./console.sh             # interactive USB-UART console (or RTT=1 ./console.sh)
./host/ble_term.py       # same console over BLE ("oroc")
```

See [`firmware/README.md`](firmware/README.md) and
[`firmware/v2/README.md`](firmware/v2/README.md) for the full command list and
bench validation checklist.

## Fair play and trademarks

Do not run any unauthorised SRR receiver or transmitter at events you are not
organising. Because an acknowledging SRR receiver silences a station's retries,
a rogue receiver near a control can interfere with the organiser's official
radio link. See [srr-protocol's legal notes](https://github.com/open-orienteering/srr-protocol/blob/main/docs/legal.md).

SPORTident, SIAC, and AIR+ are trademarks of SPORTident GmbH. This project is
independent and is not affiliated with or endorsed by SPORTident.

## License

[MIT](LICENSE) for firmware, scripts, hardware designs, documentation, and
photos.
