# `oroc_v3` — Cost- & OTA-Optimized Revision (Work in Progress)

**Status:** In design (schematic complete & verified; PCB routing & final DRC in progress) · **Hardware:** [`hardware/v3/`](../hardware/v3/) · **Firmware:** [`firmware/v3/`](../firmware/v3/)

`oroc_v3` takes everything proven on `oroc_v2` and re-engineers the board for
**low-cost JLCPCB Economic PCBA**, **broader LTE Cat-1 bis coverage**, **near-zero
shelf drain**, and **over-the-air (OTA) firmware updates** inside a sealed
enclosure.

![oroc v3 KiCad 3D render (work in progress)](images/v3-3d.png)

## What changes from `v2` to `v3`

### 1. Modem: `SIM7080G` → `SIMCom A7683E` (LTE Cat-1 bis) + load switch

- **Wider cellular compatibility & lower cost:** `A7683E` (`C20617360`) is an
  LTE Cat-1 bis module covering European bands **B1 / B3 / B5 / B7 / B8 / B20 /
  B28**, avoiding carrier-specific LTE-M / NB-IoT roaming quirks and lowering
  modem BOM cost.
- **Zero-leakage modem power gating:** A high-side P-MOSFET load switch (`Q11`
  `AO3401A` driven by `Q12` `2N7002`, controlled by `MODEM_EN` on `DIO15`) with
  an RC soft-start (`C22` 100 nF + `R39` 10 kΩ, ~3 ms ramp) disconnects
  `VBAT_MODEM` completely whenever the modem is not in use — dropping modem
  shelf leakage to **~0 µA**.
- **Robust TX burst supply:** The buck rail is raised slightly from 3.80 V to
  **3.90 V** (external FB using Basic resistors `1 MΩ + 100 kΩ` / `200 kΩ`,
  providing 0.5 V headroom above the `A7683E`'s 3.4 V UVLO), backed by **4× 47
  µF 10 V 1206 Basic** bulk capacitors (`C10A`–`C10D`, 188 µF nominal) to
  absorb 700 mA LTE TX bursts.

### 2. 2 MB external SPI NOR flash (`P25Q16H`) for OTA updates

- Because the BLE5-Stack + application fills ~200–230 kB of the CC2340R5's
  512 kB internal flash, a dual-slot MCUboot layout does not fit on-chip.
- `v3` adds **`U13` (`P25Q16H`, 2 MB, SOP-8, < 1 µA deep power-down)** on
  `SPI0` (`CS = DIO6`, `SCLK = DIO8`, `MOSI = DIO19`, `MISO = DIO21`) — chosen
  explicitly to avoid the ROM bootloader's SPI pin set (`DIO11/12/13/24`) for
  `serialIoCfgIndex = 2`.
- Firmware (`firmware/v3/app/ext_flash.c`) probes JEDEC ID (`0x85 0x60 0x15`)
  at boot and immediately places the chip into deep power-down until needed for
  OTA staging over BLE or LTE.

### 3. Simplified USB-C + `R12 = 1 kΩ` bootloader fix

- **`R12` fixed (`10 kΩ` → `1 kΩ`):** USB-C ROM bootloader flashing works out
  of the box after the initial SWD CCFG write.
- **MCU-only USB-C:** Drops `FSUSB42UMX`, `SW2`, and `CP2102N` in favour of a
  crystal-less **`CH340K`** (`U5`, ESOP-10) powered at 3.3 V by a dedicated
  USB-only `XC6206P332MR` LDO (`U12`, 0 µA on battery). Modem USB recovery
  (`M_USB_DP`/`M_USB_DM`) and `M_RESET` remain accessible on unpopulated test
  pads (`TP18`, `TP19`, `TP8`).

### 4. 100 % Basic discrete 1.8 V ↔ 3.3 V level shifters

Replaces the extended-BOM `TXB0106PWR` IC with 100 % JLCPCB Basic parts ($0
feeder fee, 0 µA off-state current, and no floating `MODEM_STATUS` bug):

| Signal | Direction | Circuit |
|---|---|---|
| `UART_TX` → `M_RXD` | 3.3 V → 1.72 V | `R30` 4.7 kΩ / `R31` 5.1 kΩ divider |
| `MODEM_DTR` → `M_DTR` | 3.3 V → 1.65 V | `R32` 100 kΩ / `R33` 100 kΩ divider |
| `M_TXD` → `UART_RX` | 1.8 V → 3.3 V | Non-inverting common-base `Q9` (`MMBT3904`) + `R34` 10 kΩ / `R35` 4.7 kΩ |
| `VDD_EXT` → `MODEM_STATUS_N` | 1.8 V → 3.3 V | Open-collector `Q10` (`MMBT3904`) + `R37` 100 kΩ pull-up (active low: `0` = modem on) |

### 5. Engineered for JLCPCB Economic PCBA and ≤ 100 mm tier

Every layout and BOM choice in `v3` targets dramatic per-unit cost reduction:

- **100.0 × 55.5 mm rectangular outline:** Trims the two 5 mm right-edge corner
  ears of `v1`/`v2` so the board stays **≤ 100 × 100 mm** — unlocking JLCPCB's
  **$7 flat 4-layer PCB price** instead of $29.70. The 4 left/middle 2.5 mm
  mounting holes stay at the exact `v1` enclosure coordinates, and `U6`'s PCB
  antenna overhangs past `x = 175 mm` into the same enclosure cavity.
- **26 → 12 paid Extended SMT lines:** Every passive, transistor, diode, and
  TVS array is JLCPCB Basic or Preferred Extended ($0 feeder loading). `U3` and
  `U9` share the same Preferred `SRV05-4` ESD array for both USB and SIM lines;
  `U10` switches from `LIS2DE12` to the in-stock, pin- and register-compatible
  `LIS2DH12TR` (`WHO_AM_I = 0x33`, ~2 µA).
- **Zero factory THT assembly:** `BT1` (battery holder) and `J2` (`I_MEAS`
  header) are marked DNP on the JLCPCB BOM and hand-soldered after delivery,
  eliminating THT hand-soldering fees.
- **Lead-Free HASL finish** (Economic PCBA eligible) and `SW3` removed (direct
  `+3.3V` to MCU).
- **Lower battery switch quiescent draw:** `R1` increased `1 MΩ → 10 MΩ`
  (**0.6 µA** at 6 V) and `R2` `100 kΩ → 1 MΩ`.

### Schematics (verified)

| Sheet 1 — Power & USB | Sheet 2 — MCU, Modem & Sensors |
|---|---|
| ![oroc v3 schematic power and USB](images/v3-schematic-power.png) | ![oroc v3 schematic MCU and modem](images/v3-schematic-mcu.png) |

*(Vector PDF: [`hardware/v3/schematic.pdf`](../hardware/v3/schematic.pdf).)*

## Remaining work before `v3` fabrication

- [ ] Finish hand-routing the USB-C differential pair (`USB1_D±`) and RF
      microstrip (`U7` → `R21` → `J5`), lock tracks, and run final Freerouting
      + DRC (target: 0 errors, 0 unconnected).
- [ ] Run `jlc_verify.py` against live LCSC stock and CPL orientation checks.
- [ ] Generate and verify `hardware/v3/fab/` Gerbers, BOM, and CPL.
- [ ] Order first `v3` prototype batch and complete bench bring-up of `A7683E`,
      `Q11` soft-start switch, discrete level shifters, `CH340K` bootloader
      flashing, and `P25Q16H` OTA staging.
