# `oroc_v2` — First Working Field Prototype

**Status:** Built & bench-verified (Oct–Nov 2026) · **Hardware:** [`hardware/v2/`](../hardware/v2/) · **Firmware:** [`firmware/v2/`](../firmware/v2/)

`oroc_v2` is the first standalone, single-MCU OROC board. It takes the proven
`CC2340R5` SRR radio from `v1`, pairs it with a `SIM7080G` LTE-M / NB-IoT
modem, fixes every `v1` power and peripheral bug, adds USB-C console/flashing
and current-measurement headers, and keeps the exact `v1` 105.5 × 55.5 mm
outline and 6 mounting holes so it drops into the same enclosure.

![Assembled oroc v2 PCB with CR123A battery, SIM7080G modem, RF-BM-2340B1, and LTE antenna pigtail](images/v2-photo.jpg)

![oroc v2 on the bench connected to an nRF52840-DK via Tag-Connect TC2030-CTX, USB-C, and a Taoglas FXP14 cellular antenna](images/v2-bench.jpg)

## Architecture highlights

- **Single MCU + radio:** RF-star `RF-BM-2340B1` (`TI CC2340R5`, 512 kB flash,
  36 kB RAM) running FreeRTOS, handling SRR 250 kbps MSK RX/ACK, BLE 5
  terminal, sensors, buzzer, and modem AT control.
- **Cellular modem:** `SIMCom SIM7080G` (LTE Cat-M1 / NB-IoT) on `+3V8` with
  `100 µF` + `100 nF` + `33 pF` bulk/RF decoupling, `EMIF03-SIM02M8` SIM EMI
  filter, and a 50 Ω microstrip RF path to U.FL (`J5`).
- **Level shifting:** `TXB0106PWR` 6-channel auto-direction translator between
  3.3 V MCU and 1.8 V modem UART/RTS/CTS/DTR/STATUS.
- **Power tree:**
  - `2× CR123A` (`BT1`) through back-to-back `AO3401A` MOSFETs (`Q1`/`Q2`)
    that block reversed cells and disconnect the battery when USB `VBUS` is
    present (`D1` `B5819W` feeds `VBAT`).
  - `TPS62902RPJR` buck (`U1`, VSET mode: `40.2 kΩ` / `61.9 kΩ`) → **`+3V8`**,
    broken by `J2` (`I_MEAS` 2-pin shunt header) for accurate ammeter
    measurements.
  - `XC6206P332MR` LDO (`U2`, 1 µA Iq) → **`+3.3V`**, gated to the MCU via
    `SW3` (`MCU PWR`).
  - `10 MΩ / 4.7 MΩ` VBAT voltage divider with `100 nF` ADC reservoir cap
    (`C21`) into `DIO5` (~0.4 µA load).
- **Dual-mode USB-C:** Single USB-C receptacle (`J3`) → `USBLC6-2SC6` ESD →
  `FSUSB42UMX` USB 2.0 mux (`U4`) controlled by `SW2`:
  - **Position C (MCU):** routes USB to `CP2102N` (`U5`, VBUS-powered only,
    0 µA battery drain) with ESP32-style DTR/RTS auto-reset (`Q5`/`Q6`).
  - **Position A (Modem):** routes USB + `USB_VBUS` directly to the `SIM7080G`
    for direct AT / modem firmware access (`USB_VBUS` is disconnected in MCU
    mode so the modem can sleep).
- **Sensors & feedback:** `LIS2DE12` I2C accelerometer (`0x18`), `DRV5032FA`
  1.3 µA Hall switch (`DIO11`), and `MLT-8530` magnetic buzzer on `+3V8`
  driven low-side by `Q8` (`2N7002`) + `D2` (`1N4148W`).
- **Debuggability:** 17 unpopulated 2.54 mm test pin positions (`TP1`–`TP17`)
  plus Tag-Connect `TC2030` SWD (`J4`).

### KiCad views & schematics

| 3D Render | PCB Layout (4-layer JLC04161H-7628) |
|---|---|
| ![oroc v2 KiCad 3D render](images/v2-3d.png) | ![oroc v2 KiCad PCB layout](images/v2-pcb.png) |

| Sheet 1 — Power & USB | Sheet 2 — MCU, Modem & Sensors |
|---|---|
| ![oroc v2 schematic power and USB](images/v2-schematic-power.png) | ![oroc v2 schematic MCU and modem](images/v2-schematic-mcu.png) |

*(Vector PDF: [`hardware/v2/schematic.pdf`](../hardware/v2/schematic.pdf) · Fabrication outputs: [`hardware/v2/fab/`](../hardware/v2/fab/).)*

## CC2340R5 (`U6`) pin map

| Module pin | DIO | Function | Net | Notes |
|---|---|---|---|---|
| 7 | `DIO12` | UART0 RXD | `UART_RX` | Modem TXD via `U8` B1 (`TP5`) |
| 8 | `DIO13` | UART0 TXD | `UART_TX` | Modem RXD via `U8` B2 (`TP11`) |
| 5 | `DIO8` | UART0 RTS | `UART_RTS` | Modem RTS via `U8` B3 |
| 20 | `DIO21` | UART0 CTS | `UART_CTS` | Modem CTS via `U8` B4 |
| 19 | `DIO20` | UART0 TXD (USB) | `CC_USB_TX` | ROM bootloader TX → `CP2102N` RXD via `R13` (10 kΩ) |
| 28 | `DIO22` | UART0 RXD (USB) | `CC_USB_RX` | ROM bootloader RX ← `CP2102N` TXD via `R12` (**rework to 1 kΩ**) |
| 23 | `DIO24` | GPIO out | `MODEM_DTR` | Via `U8` B5 |
| 18 | `DIO19` | GPIO in | `MODEM_STATUS` | Via `U8` B6 |
| 17 | `DIO18` | GPIO out | `MODEM_PWRKEY` | High → `Q7` pulls PWRKEY low (`TP15`) |
| 25 / 24 | `DIO0` / `DIO25` | I2C0 SDA / SCL | `I2C_SDA` / `I2C_SCL` | `LIS2DE12` (`R22`/`R23` 4.7 kΩ) |
| 26 / 27 | `DIO1` / `DIO2` | GPIO in | `ACCEL_INT1` / `2` | Shake wake interrupts |
| 6 | `DIO11` | GPIO in (wake) | `HALL_OUT` | `DRV5032FA` push-pull (`TP6`) |
| 9 | `DIO14` | PWM / LGPT | `BUZZER` | `R25` 1 kΩ → `Q8` gate |
| 21 | `DIO5` | ADC A2 | `VOLTMETER` | `VBAT` via `R18` 10 MΩ / `R19` 4.7 MΩ + `C21` 100 nF |
| 22 | `DIO23` | GPIO | `ccFLASH` | Bootloader backdoor (active low), `Q6` collector |
| 3 | `DIO9` | GPIO in | `USB_SEL` | Reads `SW2` (1 = MCU/bridge, 0 = modem) |
| 4 | `DIO10` | GPIO in | `VBUS_DET` | `VBUS` via `R10` 68 kΩ / `R11` 100 kΩ |
| 14 | `RESET` | Reset | `ccRESET` | `J4` + `R16` 10 kΩ PU + `Q5` collector |
| 15 / 16 | `SWDIO` / `SWDCK` | SWD | `SWDIO` / `SWDCK` | `J4` Tag-Connect TC2030 |

## Bench verification milestones (Nov 2026)

Full chronological bring-up logs live in [`firmware/v2/tools/BENCH.md`](../firmware/v2/tools/BENCH.md). Summary of verified results on board #2:

- **SWD & initial flash:** `nRF52840-DK` PCA10056 v3 (`P19 Debug out`) → `TC2030-CTX` → `J4` flashes in 2.5 s; RTT console interactive from boot.
- **Peripherals (`selftest PASS`):** `LIS2DE12` (`WHO_AM_I = 0x33`), `DRV5032FA` magnet gestures, `MLT-8530` buzzer sweep, `VBAT` ADC matching TP1 (`4.80 V` vs. `4807 mV` reported, nominal 4.7/14.7 divider accurate to < 0.1 mV).
- **Live SRR punches & ACKs:** Decoded live punches from BSF8-SRR station `64` with SI-Card 5 (`452242`) and four SIACs (`8007045`, etc.); fixed 16-bit control-number offset and SI-Card 5 series decoding from live raw dumps; ACK accepted and duplicate frames deduplicated.
- **Live LTE Cat-M1 attach & UDP internet round-trip:** Using a Taoglas FXP14 adhesive antenna on `J5` and an Onomondo SIM indoors, `modem test` attached to Telia SE (`EUTRAN-BAND3`, RSRP −98 dBm, SNR 15, IP `100.85.244.29`) in ~45 s from cold boot. Real UDP DNS queries (`modem dns`) via `AT+CAOPEN/CASEND/CARECV` completed in **~450–500 ms** once the PDP context was active.
- **BLE terminal (`oroc`):** Coexists with the proprietary SRR PHY in 36 kB SRAM (~4.2 kB FreeRTOS heap free while connected, 0 failed allocations). Tested end-to-end with `host/ble_term.py` and phone BLE apps, including switching seamlessly between BLE IDLE → SRR RX → BLE IDLE (after fixing `config.fsOff = 1` so `RCL_Command_stop()` finishes synchronously).

## Known errata on `v2` (fixed in `v3`)

1. **`R12` must be ≤ 1 kΩ, not 10 kΩ (USB ROM bootloader):**
   The CC2340R5 ROM bootloader configures its UART RX pin (`DIO22`) as input
   *with an internal pull-up* (~20–30 kΩ) while counting edges for autobaud.
   Through `v2`'s 10 kΩ `R12`, the `CP2102N` cannot pull `DIO22` below the low
   threshold (~1.1 V vs. 0.3·VDD), so `./flash.sh` enters the bootloader but
   never receives the `0x55 0x55` sync ACK (the application UART uses no pull,
   so the USB console works normally). Defeating the pull-up via J-Link proved
   the complete 500 kbaud `cc2340-bsl` flash flow works in 3.6 s.
   - **Workaround on `v2`:** Rework `R12` (0402) from `10 kΩ` to `1 kΩ`, or
     flash over Tag-Connect SWD (`JLINK=1 ./flash.sh`).
   - **Fixed in `v3`:** `R12 = 1 kΩ`.
2. **Floating `MODEM_STATUS` when modem is off:**
   With the modem powered down, `VDD_EXT` is 0 V and `U8` (`TXB0106`) floats
   its B-side outputs. Handled in `v2` firmware via dual-pull probing in
   `modem_status()`; eliminated in hardware in `v3` with a discrete
   open-collector detector (`Q10` + `R37` pull-up).
3. **No on-chip room for dual-slot OTA:**
   BLE + application occupies ~200–230 kB of the 512 kB internal flash. `v3`
   adds a 2 MB `P25Q16H` SPI NOR flash for OTA image staging.
4. **Fresh RF-star modules need one SWD flash first:**
   Factory modules ship with RF-star's firmware and no ROM bootloader backdoor
   pin enabled in CCFG; the first flash of any new module goes over `J4` (SWD),
   after which USB flashing works.
5. **Debug probe warning:**
   Never connect a Nordic DK's `P18 Debug in` port to `J4` — it ties DK VDD to
   `MCU_VCC` and caused board #1's `CP2102N` casualty. Always use `P19 Debug
   out` (where `TC2030-CTX` grounds `SELECT`) or a standalone J-Link.
