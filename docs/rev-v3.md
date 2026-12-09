# `oroc_v3` — Production & Enclosure-Matched Revision

**Status:** Finalised & ordered at JLCPCB (9 December 2026; awaiting delivery for bench bring-up) · **Hardware:** [`hardware/v3/`](../hardware/v3/) · **Firmware:** [`firmware/v3/`](../firmware/v3/) · **Ordering & bench checks:** [`docs/ordering.md`](ordering.md)

`oroc_v3` takes everything proven on `oroc_v2` and re-engineers the board around
an off-the-shelf IP67 enclosure (**Kradex `ZP120.80.45SUb TM ASA`**), **broader
LTE Cat-1 bis coverage**, **near-zero modem shelf drain**, **over-the-air (OTA)
firmware staging**, and a thorough multi-pass hardware & firmware design audit.

| Top 3D render (green OSP) | Bottom 3D render |
|---|---|
| ![oroc v3 top 3D render](images/v3-3d.png) | ![oroc v3 bottom 3D render](images/v3-3d-bottom.png) |

## What changes from `v2` to `v3`

### 1. Modem: `SIM7080G` → `SIMCom A7683E` (LTE Cat-1 bis) + soft-start switch & active discharge

- **Wider cellular compatibility & lower cost:** `A7683E` (`C20617360`) is an
  LTE Cat-1 bis module covering European bands **B1 / B3 / B5 / B7 / B8 / B20 /
  B28**, avoiding carrier-specific LTE-M / NB-IoT roaming quirks and cutting
  modem cost ($8.02 vs. $19.06).
- **Zero-leakage power gating with controlled inrush:** A high-side P-MOSFET
  load switch (`Q11` `AO3401A` driven by `Q12` `2N7002`, controlled by
  `MODEM_EN` on `DIO15`) with `C22` + `C29` (2× 1 µF gate-to-source) and `R39`
  gives an **~18 ms gate ramp** (~1 A inrush by simulation) and disconnects
  `VBAT_MODEM` completely when idle (~0 µA shelf drain).
- **Active rail discharge:** `Q13` (`2N7002`) + `R27` (`100 Ω`) on `DIO7`
  (`MODEM_DISCH`, `R43` 100 kΩ PD) turn on 450 ms after `MODEM_EN` falls and
  hold `VBAT_MODEM` below 100 mV for 2.5 s (SIMCom requires ≥ 2 s below 100 mV
  before re-applying power).
- **Robust TX burst supply & RF path:** The buck (`U1` `TPS62902`) is set to
  **3.90 V** (external FB with Basic resistors `1 MΩ + 100 kΩ` / `200 kΩ`,
  0.5 V headroom above `A7683E`'s 3.4 V UVLO) backed by **4× 47 µF 10 V 1206**
  bulk capacitors (`C10`, `C26`, `C27`, `C28`, 188 µF nominal) plus `C11`
  100 nF and `C12` 33 pF at pins 34/35. `C15` (`33 pF`) provides DC blocking on
  the 50 Ω RF line to `J5`, and SIMCom Hardware Design V1.04 Fig. 33 keep-outs
  A & B are enforced as `F.Cu` rule areas.
- **Modem recovery test pads:** `TP18`/`TP19` (`M_USB_DP`/`DM`), `TP8`
  (`M_RESET`), `TP20` (`USB_VBUS`), `TP21` (`BOOT_CFG`), and `TP22`
  (`DEBUG_TXD`) expose full module firmware recovery without extra connectors.

### 2. 2 MB external SPI NOR flash (`P25Q16H`) for OTA updates

- Because the BLE5-Stack + application fills ~200–230 kB of the CC2340R5's
  512 kB internal flash, dual-slot MCUboot does not fit on-chip.
- `v3` adds **`U13` (`P25Q16H-SSH-IR`, 2 MB, SOP-8, < 1 µA deep power-down)**
  on `SPI0` (`CS = DIO6`, `SCLK = DIO8`, `MOSI = DIO19`, `MISO = DIO21`) —
  chosen to avoid the ROM bootloader's SPI pin set (`DIO11/12/13/24`) for
  `serialIoCfgIndex = 2`.
- Firmware (`firmware/v3/app/ext_flash.c`) probes JEDEC ID (`0x85 0x60 0x15`)
  at boot and immediately places the chip into deep power-down until needed for
  OTA staging.

### 3. Power path, USB-C bridge & bootloader fixes

- **Low-leakage power-path & USB detector:** `D1` is upgraded to an
  ultra-low-leakage ROHM **`RB168MM-40TR`** (10 nA @ 6 V 25 °C / 1 µA @ 75 °C).
  `Q3` is an `MMBT3904` with `R24` 1 kΩ + `R3` 4.7 kΩ / `R4` 1 kΩ divider
  (switching ~3.96 V @ 25 °C, ~4.55 V @ −20 °C, ~3.48 V @ 60 °C) so the battery
  reconnects cleanly before buck dropout on USB unplug. `C1` is 22 µF 25 V 0805
  placed 1.9 mm from `U1`.
- **MCU-only USB-C + bootloader fix:** Drops `FSUSB42UMX`, `SW2`, `SW3`, and
  `CP2102N` in favour of **`CH340K`** (`U5`, ESOP-10) powered at 3.3 V by a
  16 V-rated VBUS-only LDO **`U12` (`MCP1703T-3302E/CB`)** with `C24` + `C6`
  (1 µF + 1 µF) output capacitance (0 µA on battery). **`R12 = R13 = 100 Ω`**,
  **`R16 = 100 kΩ`**, and **`R17 = 10 kΩ`** ensure reliable USB-C ROM
  bootloader flashing and prevent spurious backdoor entry when the port is open.
- **Ready-to-run rail bridge:** **`JP1`** is a 0.6 mm cuttable copper bridge in
  parallel with unfitted `J2` (`I_MEAS`), so boards run straight out of the box
  without needing a jumper shunt; cut `JP1` and fit `J2` only for bench current
  measurements.

### 4. Discrete Basic level shifters, AC-coupled buzzer & TI `I2C_01` fix

- **100 % Basic 1.8 V ↔ 3.3 V level shifters** (replacing `TXB0106PWR`):

| Signal | Direction | Circuit |
|---|---|---|
| `UART_TX` → `M_RXD` | 3.3 V → 1.72 V | `R30` 4.7 kΩ / `R31` 5.1 kΩ divider (park LOW when modem off) |
| `MODEM_DTR` → `M_DTR` | 3.3 V → 1.65 V | `R32` 10 kΩ / `R33` 10 kΩ divider |
| `M_TXD` → `UART_RX` | 1.8 V → 3.3 V | Non-inverting common-base `Q9` (`MMBT3904`) + `R34` 10 kΩ / `R35` 4.7 kΩ |
| `VDD_EXT` → `MODEM_STATUS_N` | 1.8 V → 3.3 V | Open-collector `Q10` (`MMBT3904`) + `R37` 100 kΩ pull-up (active low: `0` = modem on) |

- **AC-coupled buzzer driver:** `Q8` upgraded to **`AO3400A`** (48 mΩ) driven
  through **`C30` (1 µF)** with `R26` 1 MΩ pull-down. Only edges reach the
  gate, so a stuck-high pin (factory RF-star firmware or a firmware crash)
  cannot leave 0.24 A DC through `BZ1`'s 95 mA coil.
- **Accelerometer & TI erratum `I2C_01`:** `U10` uses **`LIS2DH12TR`** (`SA0`
  tied to `+3.3V` → I2C address **`0x19`**, `WHO_AM_I = 0x33`), with
  **`R44`/`R45` (100 Ω)** series resistors in `SCL`/`SDA` per TI SWRZ134
  `I2C_01`. Both `U3` (USB) and `U9` (SIM) share Preferred `SRV05-4` ESD arrays.

### 5. Board geometry & JLCPCB manufacturing

- **90.0 × 69.0 mm rectangular outline** (under JLCPCB's 100 × 100 mm tier →
  **$8.00** for 5× 4-layer **OSP** PCBs), sized for the **Kradex
  `ZP120.80.45SUb TM ASA`** IP67 enclosure with 4× Ø3.5 mm mounting holes on
  75.0 × 60.0 mm boss pitch and 2× Ø4.5 mm cable-tie holes flanking `BT1`.
- **Standard PCBA** (`U6`, `U7`, `U10` are Standard-only at JLCPCB): 39 BOM
  lines, 97 top-side parts including through-hole `BT1` assembled by JLCPCB.
- Verified with `0` schematic ERC errors, `0` unwaived DRC errors, `0` unrouted
  nets, live `jlc_verify.py` check, and 3D B-rep enclosure interference check.

## Power tree

```
2× CR123A (BT1) / J1 ─► Q1+Q2 AO3401A (R1=1M) ─► VBAT ─► U1 TPS62902 (3.90 V) ─► +3V8_BUCK ─► JP1 || J2 ─► +3V8
USB-C VBUS ─► D1 RB168MM-40 ───────────────────────────► VBAT                                              ├─► Q11 AO3401A (DIO15) ─► VBAT_MODEM ─► U7 A7683E + 4×47µF (Q13+R27 disch)
                                                                                                           ├─► BZ1 MLT-8530 / D2 / Q8 AO3400A (C30 AC-coupled)
USB-C VBUS ─► U12 MCP1703 3.3 V (VBUS only) ──► +3V3_USB ─► U5 CH340K                                      └─► U2 XC6206 3.3 V (1 µA) ─► +3.3V ─► U6, U13, U10, U11, J4
```

## CC2340R5 (`U6` `RF-BM-2340B1`) pin map

| Module pin | DIO | Function | Net | Notes |
|---|---|---|---|---|
| 3 | DIO9 | GPIO in | `MODEM_STATUS_N` | Active-low `Q10` open-collector from `VDD_EXT` (`R37` 100k PU); `TP16` |
| 4 | DIO10 | GPIO in | `VBUS_DET` | `VBUS` via `R10` 68k / `R11` 100k |
| 5 | DIO8 | SPI0 SCLK | `FLASH_SCLK` | `U13` `P25Q16H` pin 6 |
| 6 | DIO11 | GPIO in (wake) | `HALL_OUT` | `DRV5032FA` push-pull (1.3 µA); `TP6` |
| 7 | DIO12 | UART0 RXD | `UART_RX` | Modem `TXD` via `Q9` common-base `MMBT3904`; `TP5` |
| 8 | DIO13 | UART0 TXD | `UART_TX` | Modem `RXD` via `R30`/`R31` 4.7k/5.1k divider (park LOW when off); `TP11` |
| 9 | DIO14 | PWM (LGPT3) | `BUZZER` | `C30` 1 µF AC-coupled → `Q8` (`AO3400A`), `R26` 1M PD (rest low between tones) |
| 10 | DIO15 | GPIO out | `MODEM_EN` | High → `Q11`/`Q12` soft-start (~18 ms ramp); `R40` 100k PD; `TP14` |
| 14 | RESET | Reset | `ccRESET` | `J4` + `R16` 100k PU + `Q5` collector |
| 15 / 16 | SWDIO / SWDCK | Debug | `SWDIO` / `SWDCK` | `J4` Tag-Connect TC2030 |
| 17 | DIO18 | GPIO out | `MODEM_PWRKEY` | High → `Q7` pulls `PWRKEY` low; `R20` 100k PD; `TP15` |
| 18 | DIO19 | SPI0 MOSI | `FLASH_MOSI` | `U13` `P25Q16H` pin 5 (`SI`) |
| 19 | DIO20 | UART0 TXD (USB) | `CC_USB_TX` | ROM bootloader TX → `CH340K` RXD via `R13` 100 Ω |
| 20 | DIO21 | SPI0 MISO | `FLASH_MISO` | `U13` `P25Q16H` pin 2 (`SO`) |
| 21 | DIO5 | ADC A2 | Battery ADC | `VBAT` via `R18` 10M / `R19` 4.7M, `C21` 100 nF |
| 22 | DIO23 | GPIO | `ccFLASH` | Bootloader backdoor (active low); `R17` 10k PU + `Q6` collector |
| 23 | DIO24 | GPIO out | `MODEM_DTR` | Modem `DTR` via `R32`/`R33` 10k/10k divider |
| 24 | DIO25 | I2C0 SCL | `MCU_SCL` → `R44` 100 Ω → `I2C_SCL` | `LIS2DH12TR` (`0x19`), `R23` 4.7k PU; `TP12` |
| 25 | DIO0 | I2C0 SDA | `MCU_SDA` → `R45` 100 Ω → `I2C_SDA` | `LIS2DH12TR`, `R22` 4.7k PU; `TP13` |
| 26 | DIO1 | GPIO in | `ACCEL_INT1` | `LIS2DH12TR` INT1 (rising edge, MCU pull-down) |
| 27 | DIO2 | GPIO in | `ACCEL_INT2` | `LIS2DH12TR` INT2 (MCU pull-down) |
| 28 | DIO22 | UART0 RXD (USB) | `CC_USB_RX` | ROM bootloader RX ← `CH340K` TXD via `R12` 100 Ω |
| 29 | DIO6 | GPIO CS | `FLASH_CS` | `U13` `P25Q16H` pin 1 (`CS#`), `R29` 100k PU |
| 30 | DIO7 | GPIO out | `MODEM_DISCH` | `Q13`/`R27` 100 Ω active discharge of `VBAT_MODEM` (`R43` 100k PD) |

## Schematics (verified)

| Sheet 1 — Power & USB | Sheet 2 — MCU, Modem & Sensors |
|---|---|
| ![oroc v3 schematic power and USB](images/v3-schematic-power.png) | ![oroc v3 schematic MCU and modem](images/v3-schematic-mcu.png) |

*(Vector PDF: [`hardware/v3/schematic.pdf`](../hardware/v3/schematic.pdf).)*

## 3D models & IP67 enclosure fit (`Kradex ZP120.80.45SUb TM ASA`)

The 90.0 × 69.0 mm board was checked directly in 3D CAD against the official
Kradex `ZP120.80.45` STEP model using [`hardware/v3/tools/enclosure/fit_check.py`](../hardware/v3/tools/enclosure/fit_check.py):
**0 interferences across 112 body pairs, all clearances positive** (full report
in [`docs/images/v3-enclosure-fit/report.txt`](images/v3-enclosure-fit/report.txt)).

- **Assembled PCB 3D STEP model:** [`hardware/v3/3d/oroc_v3.step`](../hardware/v3/3d/oroc_v3.step)
- **Kradex enclosure 3D STEP model & drawings:** [`hardware/v3/tools/enclosure/models/`](../hardware/v3/tools/enclosure/models/)

| Lid off — clearances at PCB level | Perspective — lid transparent |
|---|---|
| ![oroc v3 in Kradex enclosure, top view](images/v3-enclosure-fit/01_top_lid_off.png) | ![oroc v3 in Kradex enclosure, transparent lid](images/v3-enclosure-fit/02_perspective_lid_transparent.png) |

| Section — USB-C (`J3`) to side wall | Section — `U6` 2.4 GHz antenna overhang |
|---|---|
| ![USB-C wall clearance section](images/v3-enclosure-fit/03_section_usbc_wall.png) | ![U6 antenna overhang section](images/v3-enclosure-fit/04_section_antenna_overhang.png) |

| Top view — `U6` antenna bay | Section — CR123A cells & lid clearance |
|---|---|
| ![Top view of antenna bay](images/v3-enclosure-fit/05_top_antenna_bay.png) | ![Battery and lid clearance section](images/v3-enclosure-fit/06_section_battery_lid.png) |

Key measured clearances from the 3D B-rep check:

- **Board to enclosure walls:** 1.96 mm side walls, 1.46 mm corner posts, 1.15 mm minimum at R3 corner fillets (0.80 mm worst-case with ±0.25 mm play).
- **Vertical headroom:** 30.42 mm above the PCB; **11.9 mm** above the CR123A cells to the lid ceiling.
- **PCB bosses:** 4× on 75.0 × 60.0 mm pitch (Ø3.18 mm blind pilot → use Ø3.5 mm thread-forming plastic screws, e.g. ST3.5 × 6.5).
- **`U6` antenna bay:** overhangs PCB right edge by 5.13 mm into the 44.5 mm wide open end bay (6.37 mm to end wall, 1.59 mm above the floor spare boss).
- **USB-C (`J3`) & SIM (`J6`):** `J3` protrudes 0.49 mm past the PCB edge (1.51 mm to the 3.9 mm enclosure wall); SIM mouth is 3.9 mm from the wall — insert SIM and flash before sealing (or use BLE / OTA once deployed).

## Bring-up checklist

- [x] Finalise schematic, PCB routing, and DRC (`0` ERC errors, `0` DRC errors, `0` unrouted).
- [x] Verify live LCSC stock, package, and EasyEDA CPL rotations (`jlc_verify.py`).
- [x] Verify 3D B-rep fit in Kradex `ZP120.80.45SUb` enclosure (`0` interferences).
- [x] Generate & commit `hardware/v3/fab/` (Gerbers, BOM, CPL) and place first JLCPCB batch order.
- [x] Clean firmware build (`firmware/v3/`: `0` errors, `0` warnings).
- [ ] Complete first-board bench bring-up checklist in [`docs/ordering.md`](ordering.md) upon delivery (`A7683E`, `Q11`/`Q13` power-cycle waveforms, discrete level shifters, `CH340K` USB bootloader, `P25Q16H` SPI flash, enclosed RF range).
