# System architecture

This page describes the working OROC architecture established in `oroc_v2` and
refined for `oroc_v3`. (For the historical `v1` evaluation layout with
`nRF9160` + `BG22` + `CC2340R5`, see [`rev-v1.md`](rev-v1.md).)

## Block diagram

```
                      ┌──────────────────────────────────────────────────┐
 2× CR123A (6 V) ────►│ Back-to-back AO3401A   TPS62902 Buck (3.8/3.9 V) │──► J2 (I_MEAS) ──► +3V8
 USB-C VBUS (5 V) ───►│ VBUS disconnect + D1   XC6206 LDO (3.3 V, 1 µA)  │──► +3.3V
                      └──────────────────────────────────────────────────┘
                                       │                       │
                    ┌──────────────────┘                       ▼
                    │                           ┌─────────────────────────────┐
                    │  USB-C ──► ESD ──► Bridge │     Cellular LTE Modem      │
                    │  (CP2102N in v2;   UART0  │  v2: SIM7080G (LTE-M/NB)    │
                    │   CH340K in v3)    muxed  │  v3: A7683E (LTE Cat-1 bis) │◄── Nano SIM (ESD)
                    │        │            ◄────►│  + Q11 load switch (v3)     │◄── U.FL Antenna
                    │        │ (auto-reset)     └─────────────────────────────┘
                    │        ▼                          ▲  1.8 V ↔ 3.3 V
                    │  ┌─────────────────────────┐      │  v2: TXB0106
                    │  │      TI CC2340R5        │◄─────┘  v3: Discrete Basic
                    │  │     (RF-BM-2340B1)      │
                    │  │                         │◄───► LIS2DE12 / LIS2DH12TR (I2C accel)
                    │  │  • 250 kbps MSK SRR RX  │◄──── DRV5032FA (Hall switch, 1.3 µA)
                    │  │  • SRR ACK TX (2.4 ms)  │────► MLT-8530 (magnetic buzzer on +3V8)
                    │  │  • BLE 5 Terminal       │◄──── VBAT divider (10M / 4.7M → ADC)
                    │  │  • FreeRTOS             │◄───► P25Q16H 2 MB SPI NOR flash (v3 OTA)
                    │  └─────────────────────────┘
                    │        ▲
                    │        └── Tag-Connect TC2030 (SWD, initial CCFG flash + RTT)
```

## 2.4 GHz radio: one SoC for both SRR and BLE

The heart of OROC is the **RF-star `RF-BM-2340B1`** module built around TI's
**CC2340R5** (48 MHz Cortex-M0+, 512 kB flash, 36 kB RAM, integrated 2.4 GHz
radio + PCB meander antenna).

- **SRR mode (RX + ACK):** Uses TI's SimpleLink LPF3 RCL **"Proprietary 250
  kbps MSK"** PHY, which TI includes specifically for legacy CC2500
  interoperability. Configured with sync word `0xD391D391`, 8-bit length, no
  whitening, and hardware CRC-16/CMS (`0x8005`, seed `0xFFFF`), it receives
  frames from SPORTident BSF8-SRR stations and SIAC cards on both red
  (`2461.49 MHz`) and blue (`2471.49 MHz`) channels with zero errors. When a
  valid `0xB6` or `0xB7` punch arrives, the firmware schedules a 13-byte ACK
  frame via `RCL_Schedule_AbsTime` at **+2400 µs** after sync — squarely inside
  the measured 0.9–3.0 ms acceptance window — silencing further retries on the
  first transmission.
- **BLE mode (wireless console):** Because the CC2340R5 has a single radio and
  no Dynamic Multi-Protocol Manager (DMM), BLE and SRR are **mutually
  exclusive**. Whenever the board is in `IDLE` (not actively listening for SRR
  punches or talking to the modem), it advertises as **`oroc`** using TI's Data
  Stream GATT service (`F000C0C0-0451-4000-B000-…`). Entering `RX` stops BLE
  advertising; returning to `IDLE` resumes advertising within ~1 s.
- **No 32.768 kHz crystal:** The `RF-BM-2340B1` module omits an external LF
  crystal, so both the CCFG and BLE stack are configured for the internal
  `LF RCOSC` (`SRC_CLK_IS_LFOSC`).

## Power tree

Primary lithium cells (2× CR123A in series, ~6.0 V fresh down to ~4.0 V end of
life) feed the board through a low-quiescent-current power path:

1. **Reverse-polarity & USB-disconnect switch:** Back-to-back `AO3401A`
   P-MOSFETs (`Q1`/`Q2`) protect against reversed cells and completely isolate
   the battery pack whenever 5 V `VBUS` is plugged into USB-C (Schottky `D1`
   — `B5819W` in `v2`, ultra-low-leakage ROHM `RB168MM-40TR` in `v3` — supplies
   `VBAT` from `VBUS` instead). Both revisions use `R1 = 1 MΩ` (~6 µA on
   battery); `v3` upgrades the USB detector `Q3` to an `MMBT3904` with a
   `4.7 kΩ + 1 kΩ / 1 kΩ` divider (switching around 3.96 V at 25 °C) so the
   battery reconnects cleanly before the buck drops out on USB unplug.
2. **Modem buck rail (`+3V8`):** A **TI `TPS62902RPJR`** high-efficiency buck
   converter (3–17 V in, 2 A out, auto PFM/PWM) steps `VBAT` down to **3.8 V**
   (`v2`, VSET mode) or **3.90 V** (`v3`, external feedback using Basic
   resistors, giving 0.5 V margin above the `A7683E` 3.4 V UVLO). A 2-pin
   jumper header `J2` (`I_MEAS`) breaks this rail for bench current
   measurement (`v3` adds a cuttable copper bridge `JP1` across `J2` so boards
   work out of the box without a shunt).
3. **3.3 V logic rail (`+3.3V`):** An **`XC6206P332MR`** LDO (1 µA quiescent
   current) drops `+3V8` to 3.3 V for the MCU, accelerometer, Hall switch, and
   (`v3`) external SPI NOR flash.
4. **USB-only domain (`+3V3_USB`):** Powered strictly from `VBUS` (`U12`
   `MCP1703T-3302E/CB` in `v3`, 16 V rated to survive USB hot-plug ringing) so
   the USB-UART bridge draws **0 µA** from the batteries when unplugged.
5. **Modem rail gating (`v3`):** A high-side `AO3401A` soft-start load switch
   (`Q11`/`Q12`, `C22`/`C29` 2× 1 µF → ~18 ms gate ramp, ~1 A inrush)
   disconnects `VBAT_MODEM` between events so modem standby leakage drops to
   ~0 µA, paired with an active discharge path (`Q13` `2N7002` + `R27` 100 Ω on
   `DIO7`) that pulls `VBAT_MODEM` below 100 mV for 2.5 s after power-off per
   SIMCom's power-cycling requirement.

### Power budget overview

| State | Typical draw (at J2) | Notes |
|---|---|---|
| `IDLE` (standby, modem off) | **~15–40 µA** (`v2`), **lower in `v3`** | MCU standby (<1 µA) + Hall (1.3 µA) + Accel (~2 µA) + LDO (1 µA) + Buck Iq |
| `RX` (continuous SRR listen) | **~5–8 mA** | Radio RX active continuously; 2× CR123A (~1500 mAh @ 6 V → ~2100 mAh @ 3.8 V equiv.) yields >10 days continuous RX |
| `MODEM` (LTE TX bursts) | **Up to 0.7–2 A peaks** | Buffered by bulk capacitance (`100 µF` in `v2`, `4× 47 µF` in `v3`) on `+3V8` / `VBAT_MODEM` |

## Sealed-enclosure user interaction

Because the finished unit lives inside a sealed waterproof box, field control
relies on two micropower sensors and an audible magnetic buzzer (`MLT-8530`,
driven directly from `+3V8` so its ~90 mA pulses do not load the 3.3 V LDO):

| Input | Trigger | Action & audio feedback |
|---|---|---|
| **Hall switch** (`DRV5032FA`) | Short magnet wave (< 1.5 s) | Prints status (battery, mode); single 2200 Hz chirp |
| **Hall switch** (`DRV5032FA`) | Long magnet hold (≥ 1.5 s) | Toggles `RX` mode: rising melody (`1800→2400→3000 Hz`) for RX ON, falling (`3000→1800 Hz`) for RX OFF |
| **Accelerometer** (`LIS2DE12` / `LIS2DH12TR`) | Shake (default: 3 interrupts ≥ 250 mg within 2 s) | Wakes from `IDLE` directly into `RX` mode for `rx_hours` (default 8 h) |
| **BLE terminal** (`oroc`) | Connect from phone or `host/ble_term.py` while `IDLE` | Full interactive CLI: `info`, `vbat`, `selftest`, `modem test`, `cfg set/save`, `rx on` |

## Firmware architecture

The `v2`/`v3` firmware (`firmware/v2/`, `firmware/v3/`) runs on **FreeRTOS**
compiled with **TI Arm Clang (`tiarmclang`)** against the SimpleLink LPF3 SDK:

- **Single UART0 runtime pin-mux:** The CC2340R5 has one UART (`UART0`). At
  runtime the firmware dynamically remuxes `UART0` pins between the USB-UART
  bridge (`DIO20`/`DIO22`, matching ROM serial bootloader `serialIoCfgIndex=2`)
  and the cellular modem (`DIO12`/`DIO13`) without closing the driver handle.
  Meanwhile, SEGGER RTT over SWD remains active at all times — even while the
  UART is owned by the modem.
- **Radio coexistence inside 36 kB SRAM:** SysConfig does not permit a custom
  proprietary PHY alongside the BLE5-Stack, so the generated SRR PHY is frozen
  as source (`app/rf/rf_srr_config.c/.h`) while SysConfig manages FreeRTOS,
  BLE, drivers, and CCFG. Carefully trimmed stacks and custom stdio keep ~4 kB
  of FreeRTOS heap free while a BLE client is connected.
- **Persistent NVS config & punch deduplication:** Settings (APN, server
  host/port, channel, ACK enable, shake threshold, `rx_hours`) persist in NVS
  flash across resets. Incoming punches are deduplicated in `punch_store.c` in
  case a station retransmits after a missed ACK.
- **OTA readiness (`v3`):** Because BLE + application occupies ~200–230 kB of
  the CC2340R5's 512 kB internal flash, dual-slot MCUboot cannot fit on-chip.
  `v3` adds a **2 MB `P25Q16H` SPI NOR flash** (`ext_flash.c`, put into <1 µA
  deep power-down when idle) on SPI0 pins chosen specifically to avoid the ROM
  bootloader's SPI pin set.
