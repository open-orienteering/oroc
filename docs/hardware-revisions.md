# Hardware revisions (`v1` → `v2` → `v3`)

OROC has evolved through three hardware revisions, each driven directly by what
the previous board taught us on the bench.

| | `oroc_v1` (Eval) | `oroc_v2` (Prototype) | `oroc_v3` (Production / WIP) |
|---|---|---|---|
| **Status** | Built & tested (Jan–Oct 2026) | **Built & verified** (Oct–Nov 2026) | **In design** (schematic verified, PCB routing WIP) |
| **Role** | De-risk 2.4 GHz SRR radio & cellular SiP | First standalone single-MCU working unit | Cost- & OTA-optimized production spin |
| **Main MCU** | Nordic `nRF9160` (SiP) | TI `CC2340R5` (`RF-BM-2340B1`) | TI `CC2340R5` (`RF-BM-2340B1`) |
| **2.4 GHz SRR Radio** | **Both** `RF-BM-BG22A3` (BG22) & `RF-BM-2340B1` (CC2340) | `CC2340R5` (same MCU) | `CC2340R5` (same MCU) |
| **Cellular Modem** | `nRF9160` (LTE-M / NB-IoT) | SIMCom `SIM7080G` (LTE-M / NB-IoT) | SIMCom `A7683E` (LTE Cat-1 bis, B1/3/5/7/8/20/28) |
| **GNSS** | `nRF9160` + `AW5005EDNR` LNA + SAW | Removed (not needed for fixed controls) | Removed |
| **External OTA Flash** | None | None | **2 MB `P25Q16H`** SPI NOR (<1 µA deep sleep) |
| **Power Buck** | `TPS62902` (3.3 V; FB erratum) | `TPS62902` (3.8 V, VSET mode) | `TPS62902` (3.90 V, ext. FB, Basic resistors) |
| **3.3 V LDO** | None (buck directly to 3.3 V) | `XC6206P332MR` (1 µA Iq) | Dual `XC6206P332MR` (main + USB-only) |
| **Modem Power Gating** | None | Always on `+3V8` (PWRKEY off) | **High-side `AO3401A` soft-start load switch** (~0 µA off) |
| **Level Shifter (1.8↔3.3 V)** | None (all 3.3 V / nRF VIO) | `TXB0106PWR` (6-ch auto-dir IC) | **100% Basic discrete** (dividers + 2× `MMBT3904`) |
| **USB Interface** | None (SWD Tag-Connect only) | USB-C + `FSUSB42UMX` mux + `SW2` + `CP2102N` (MCU or modem) | USB-C + `CH340K` @ 3.3 V (MCU-only; modem USB on test pads) |
| **ROM Bootloader USB Flash** | N/A | Blocked by `R12 = 10 kΩ` (needs 1 kΩ rework) | **Fixed** (`R12 = 1 kΩ`) |
| **Accelerometer** | `LIS2DE12` (SPI) | `LIS2DE12` (I2C) | `LIS2DH12TR` (I2C, in-stock drop-in) |
| **Hall Switch** | `DRV5033AJ` (~2.7 mA!) | `DRV5032FA` (1.3 µA, 20 Hz) | `DRV5032FA` (1.3 µA, 20 Hz) |
| **Buzzer** | `MLT-8530` (broken driver) | `MLT-8530` on `+3V8`, `2N7002` + `1N4148W` | `MLT-8530` on `+3V8`, `2N7002` + `1N4148W` |
| **Board Size** | 105.5 × 55.5 mm (6 holes, recess) | 105.5 × 55.5 mm (6 holes, recess) | **100.0 × 55.5 mm** (4 v1 holes, ≤ 100 mm tier) |
| **PCB Design Method** | Hand-drawn KiCad | **Code-generated** (`schgen` + `pcbgen`) | **Code-generated** (`schgen` + `pcbgen`) |
| **JLCPCB PCBA Tier** | Standard | Standard (26 ext. SMT + 2 THT, ENIG) | **Economic PCBA** (12 ext. SMT, 0 THT, LF-HASL) |

## Visual evolution

| `oroc_v1` (Eval — assembled) | `oroc_v2` (Working prototype — assembled) | `oroc_v3` (Upcoming — KiCad 3D render) |
|---|---|---|
| ![oroc v1 photo](images/v1-photo.jpg) | ![oroc v2 photo](images/v2-photo.jpg) | ![oroc v3 3D render](images/v3-3d.png) |

## The story from `v1` to `v3`

### 1. Why `v1` existed — and what it settled

Before committing to a single radio chip, we needed proof that a modern 2.4 GHz
BLE SoC could receive and acknowledge SPORTident's CC2500-based 250 kbps MSK
packets without an external CC2500 transceiver. **`oroc_v1`** put **two**
candidates side by side on one board — a Silicon Labs `EFR32BG22` (`RF-BM-BG22A3`)
and a TI `CC2340R5` (`RF-BM-2340B1`) — next to a Nordic `nRF9160` cellular SiP.

The answer was decisive:
- The **BG22** transmitted valid SRR frames on a HackRF and received BLE
  cleanly, but never achieved RX sync on real SRR punches due to a
  configurator/demodulator LO/IF offset issue.
- The **CC2340R5** received real BSF8-SRR punches **on the first attempt** with
  hardware CRC OK and zero errors, using TI's built-in CC2500-interop
  `msk_250_kbps` PHY. Sweeping the ACK delay on `v1` also pinpointed the true
  station ACK window (**0.9–3.0 ms** after end of punch), which was fed back
  into `srr-protocol`.

Once the `CC2340R5` proved it could run both the SRR radio and BLE on its own
Cortex-M0+, the expensive `nRF9160` (and its GNSS LNA) was no longer needed as
a host MCU.

### 2. What `v2` proved — and what it exposed

**`oroc_v2`** collapsed the design to a single MCU (`CC2340R5`) paired with a
`SIM7080G` LTE-M/NB-IoT modem, fixed every `v1` hardware bug (buck mode,
buzzer driver, 2.7 mA → 1.3 µA Hall switch), added USB-C + CP2102N + battery
disconnect + `J2` current measurement, and moved the entire schematic and PCB
into reproducible Python generators (`tools/schgen/` + `tools/pcbgen/`).

`v2` proved the complete end-to-end concept on real hardware:
- Live BSF8-SRR and SIAC punches decoded and ACKed.
- Live indoor LTE Cat-M1 attach and ~450 ms UDP round-trips to the internet.
- Interactive BLE terminal (`oroc`) coexisting with the SRR PHY in 36 kB RAM.
- Working accelerometer shake wake, Hall magnet gestures, buzzer, and VBAT ADC.

It also revealed four things worth fixing before building a club fleet:
1. **`R12 = 10 kΩ` blocked USB ROM bootloader flashing** (the CC2340 ROM
   enables a ~20–30 kΩ internal pull-up on DIO22 RX; changing `R12` to `1 kΩ`
   fixes it cleanly).
2. **No room for on-chip dual-slot OTA** (BLE + app fills ~200–230 kB of the
   512 kB internal flash).
3. **`TXB0106` level shifter left `MODEM_STATUS` floating** when the modem was
   off, and added an extended-BOM IC.
4. **Manufacturing cost was dominated by avoidable fees:** 105.5 mm width
   crossed JLCPCB's 100 mm threshold ($29.70 vs. $7 flat 4-layer board fee),
   26 Extended SMT lines incurred $3 feeder fees each, and 2 THT components
   triggered hand-soldering charges.

### 3. How `v3` solves all four

**`oroc_v3`** (currently finishing PCB routing) keeps the proven `CC2340R5`
core and enclosure mounting holes while re-engineering the surrounding
subsystems for real-world deployment and low-cost JLCPCB Economic PCBA:

- Switches cellular modem from `SIM7080G` (LTE-M/NB-IoT) to **`SIMCom A7683E`**
  (LTE Cat-1 bis) for broader European carrier support and lower BOM cost,
  behind a **soft-start high-side load switch** (~0 µA shelf draw) and
  `4× 47 µF` Basic bulk capacitors.
- Adds a **2 MB `P25Q16H` SPI NOR flash** for MCUboot OTA staging over BLE or
  LTE.
- Fixes `R12 = 1 kΩ` and simplifies USB-C to a single MCU-only `CH340K` @ 3.3 V
  (dropping the USB mux, mode switch, and `CP2102N`).
- Replaces `TXB0106` with **100% Basic discrete shifters** (zero floating
  status, zero off-state current, $0 feeder fee).
- Trims board width from 105.5 mm to **100.0 × 55.5 mm**, cuts paid Extended
  SMT parts from 26 → **12**, and removes THT parts from the JLC BOM (battery
  holder and 2-pin shunt header hand-soldered after delivery).

## Revision deep dives

- [`docs/rev-v1.md`](rev-v1.md) — `oroc_v1` evaluation board
- [`docs/rev-v2.md`](rev-v2.md) — `oroc_v2` verified prototype
- [`docs/rev-v3.md`](rev-v3.md) — `oroc_v3` upcoming production spin (WIP)
