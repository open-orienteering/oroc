# Hardware revisions (`v1` → `v2` → `v3`)

OROC has evolved through three hardware revisions, each driven directly by what
the previous board taught us on the bench.

| | `oroc_v1` (Eval) | `oroc_v2` (Prototype) | `oroc_v3` (Production / Ordered) |
|---|---|---|---|
| **Status** | Built & tested (Jan–Oct 2026) | **Built & verified** (Oct–Nov 2026) | **Ordered at JLCPCB** (Dec 2026; awaiting delivery) |
| **Role** | De-risk 2.4 GHz SRR radio & cellular SiP | First standalone single-MCU working unit | Production-oriented, IP67-enclosure-matched spin |
| **Main MCU** | Nordic `nRF9160` (SiP) | TI `CC2340R5` (`RF-BM-2340B1`) | TI `CC2340R5` (`RF-BM-2340B1`) |
| **2.4 GHz SRR Radio** | **Both** `RF-BM-BG22A3` (BG22) & `RF-BM-2340B1` (CC2340) | `CC2340R5` (same MCU) | `CC2340R5` (same MCU) |
| **Cellular Modem** | `nRF9160` (LTE-M / NB-IoT) | SIMCom `SIM7080G` (LTE-M / NB-IoT) | SIMCom `A7683E` (LTE Cat-1 bis, B1/3/5/7/8/20/28) |
| **GNSS** | `nRF9160` + `AW5005EDNR` LNA + SAW | Removed (not needed for fixed controls) | Removed |
| **External OTA Flash** | None | None | **2 MB `P25Q16H`** SPI NOR (<1 µA deep sleep) |
| **Power Buck** | `TPS62902` (3.3 V; FB erratum) | `TPS62902` (3.8 V, VSET mode) | `TPS62902` (3.90 V, ext. FB, Basic resistors, `JP1` bridge) |
| **3.3 V LDO** | None (buck directly to 3.3 V) | `XC6206P332MR` (1 µA Iq) | `XC6206P332MR` (main, 1 µA) + `MCP1703` (16 V VBUS-only) |
| **Modem Power Gating** | None | Always on `+3V8` (PWRKEY off) | **High-side `AO3401A` soft-start (~18 ms)** + **`Q13`/`R27` active discharge** |
| **Level Shifter (1.8↔3.3 V)** | None (all 3.3 V / nRF VIO) | `TXB0106PWR` (6-ch auto-dir IC) | **100% Basic discrete** (dividers + 2× `MMBT3904`) |
| **USB Interface** | None (SWD Tag-Connect only) | USB-C + `FSUSB42UMX` mux + `SW2` + `CP2102N` (MCU or modem) | USB-C + `CH340K` @ 3.3 V (MCU-only; modem USB + `BOOT_CFG` on TPs) |
| **ROM Bootloader USB Flash** | N/A | Blocked by `R12 = 10 kΩ` (needs 1 kΩ rework) | **Fixed** (`R12 = R13 = 100 Ω`, `R16 = 100 kΩ`, `R17 = 10 kΩ`) |
| **Accelerometer** | `LIS2DE12` (SPI) | `LIS2DE12` (I2C) | `LIS2DH12TR` (I2C @ `0x19` + `R44`/`R45` 100 Ω per TI `I2C_01`) |
| **Hall Switch** | `DRV5033AJ` (~2.7 mA!) | `DRV5032FA` (1.3 µA, 20 Hz) | `DRV5032FA` (1.3 µA, 20 Hz) |
| **Buzzer** | `MLT-8530` (broken driver) | `MLT-8530` on `+3V8`, `2N7002` + `1N4148W` | `MLT-8530` on `+3V8`, **`AO3400A` + `C30` 1 µF AC-coupled gate** |
| **Board Size / Enclosure** | 105.5 × 55.5 mm (6 holes, recess) | 105.5 × 55.5 mm (6 holes, recess) | **90.0 × 69.0 mm** (4× Ø3.5 mm for IP67 Kradex `ZP120.80.45SUb` + 2× Ø4.5 mm cable-tie holes) |
| **PCB Design Method** | Hand-drawn KiCad | **Code-generated** (`schgen` + `pcbgen`) | **Code-generated** (`schgen` + `pcbgen`) + 3D CAD fit check |
| **JLCPCB PCBA Tier** | Standard | Standard (44 BOM lines, 2 THT, ENIG) | **Standard PCBA** (39 BOM lines, 1 THT `BT1`, ≤ 100 mm, **OSP** $8 PCB) |

## Visual evolution

| `oroc_v1` (Eval — assembled) | `oroc_v2` (Working prototype — assembled) | `oroc_v3` (Ordered — KiCad 3D render) |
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

**`oroc_v3`** (finalised and ordered at JLCPCB in December 2026) keeps the
proven `CC2340R5` core while re-engineering the board around an off-the-shelf
IP67 enclosure (**Kradex `ZP120.80.45SUb TM ASA`**) and fixing every hardware
hazard found in the pre-production design audit:

- Switches cellular modem from `SIM7080G` (LTE-M/NB-IoT) to **`SIMCom A7683E`**
  (LTE Cat-1 bis) for broader European carrier support and lower BOM cost,
  behind a **soft-start high-side load switch** (~18 ms gate ramp, ~0 µA shelf
  draw), **active rail discharge** (`Q13`/`R27` for SIMCom's 2 s < 100 mV
  requirement), and `4× 47 µF` Basic bulk capacitors.
- Adds a **2 MB `P25Q16H` SPI NOR flash** for MCUboot OTA staging over BLE or
  LTE.
- Fixes USB-C flashing (`R12 = R13 = 100 Ω`, `R16 = 100 kΩ`, `R17 = 10 kΩ`)
  with a single MCU-only `CH340K` @ 3.3 V fed by a 16 V-rated VBUS-only
  `MCP1703` LDO (`U12`).
- Replaces `TXB0106` with **100% Basic discrete shifters** (zero floating
  status, zero off-state current), upgrades the buzzer driver to an **AC-coupled
  `AO3400A`** (`C30 = 1 µF`) so a stuck pin or factory firmware cannot burn the
  coil, and adds `R44`/`R45` 100 Ω I2C series resistors per TI erratum `I2C_01`.
- Resizes the board to **90.0 × 69.0 mm** (under JLCPCB's 100 × 100 mm $8 OSP
  4-layer tier, with 3D-verified clearance inside the Kradex enclosure), keeps
  `BT1` assembled by JLCPCB, and adds a cuttable `JP1` copper bridge across `J2`
  so boards work out of the box.

## Revision deep dives

- [`docs/rev-v1.md`](rev-v1.md) — `oroc_v1` evaluation board
- [`docs/rev-v2.md`](rev-v2.md) — `oroc_v2` verified prototype
- [`docs/rev-v3.md`](rev-v3.md) — `oroc_v3` ordered production spin & 3D enclosure fit
