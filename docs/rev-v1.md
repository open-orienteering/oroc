# `oroc_v1` — Evaluation Board

**Status:** Built & tested (Jan–Oct 2026) · **Hardware:** [`hardware/v1/`](../hardware/v1/) · **Firmware:** [`firmware/v1-eval/`](../firmware/v1-eval/)

`oroc_v1` (`oroc v1 eval`) was a deliberately over-provisioned evaluation PCB
built to answer one critical question before designing a standalone product:
**can a modern, low-cost 2.4 GHz BLE SoC receive and acknowledge SPORTident
SRR punches directly, without a legacy TI CC2500 transceiver?**

![Assembled oroc v1 evaluation board](images/v1-photo.jpg)

## Hardware overview

To avoid guessing between silicon vendors, `v1` placed **two** candidate
2.4 GHz radio modules on the same 105.5 × 55.5 mm 4-layer PCB alongside a
Nordic `nRF9160` cellular + GNSS SiP:

| Designator | Part | Role |
|---|---|---|
| `U1` | Nordic `nRF9160-SIxA` | LTE-M / NB-IoT + GNSS SiP (host MCU) |
| `U3` | RF-star `RF-BM-2340B1` (`TI CC2340R5`) | Candidate 2.4 GHz SRR radio #1 (SWD on `J5`) |
| `U7` | RF-star `RF-BM-BG22A3` (`EFR32BG22`) | Candidate 2.4 GHz SRR radio #2 (SWD on `J6`) |
| `U8` | TI `TPS62902RPJR` | 3.3 V buck converter from 2× CR123A (`BT2`) |
| `U2` / `FL1` | `AW5005EDNR` + `SAFFB1G58KA0F0A` | External GPS LNA + SAW filter (`J4` U.FL) |
| `J2` / `J4` | U.FL coaxial connectors | LTE and GPS antennas |
| `Card1` / `U4` | `SMN-303` + `EMIF03-SIM02M8` | Nano-SIM holder + EMI/ESD filter |
| `U5` | ST `LIS2DE12` | Accelerometer (SPI to `nRF9160`) |
| `U6` | TI `DRV5033AJ` | Hall-effect switch |
| `BUZZER1` | `MLT-8530` | Magnetic buzzer |
| `SW1`–`SW3` | SPST slide switches | Individual power switches for BG22, CC2340, and buck |
| `J1`, `J3`, `J5`, `J6` | Tag-Connect TC2030 / 2×5 SWD | Independent SWD debug ports for all three MCUs |

### KiCad views

| 3D Render | PCB Layout |
|---|---|
| ![oroc v1 KiCad 3D render](images/v1-3d.png) | ![oroc v1 KiCad PCB layout](images/v1-pcb.png) |

![oroc v1 schematic](images/v1-schematic.png)

*(Full vector schematic: [`hardware/v1/schematic.pdf`](../hardware/v1/schematic.pdf).)*

## Key bring-up results

### 1. `CC2340R5` (`U3`) — First-attempt SRR RX & ACK success

TI's SimpleLink Low Power F3 SDK includes a **"Proprietary 250 kbps MSK"** PHY
explicitly intended for legacy CC2500 interoperability. Configured with sync
word `0xD391D391`, 8-bit length, whitening off, and CRC-16/CMS (`0x8005`, seed
`0xFFFF`), `firmware/v1-eval/cc2340-srr/` achieved:

- **100 % packet decode on the first attempt** against a live BSF8-SRR station
  (RSSI −41 to −54 dBm, ~60 frames, **zero CRC errors**).
- **Exact ACK timing window characterisation:** sweeping `SRR_ACK_SWEEP_US`
  proved that sending an ACK immediately (~0.43 ms after punch end) is ignored
  by the station, while starting the ACK **0.9–2.3 ms** after the end of the
  punch (`2400 µs` after sync) is accepted 100 % of the time, suppressing all
  red/blue retries on frame 1. This measurement was contributed back to
  [open-orienteering/srr-protocol](https://github.com/open-orienteering/srr-protocol).
- **RCL pitfall uncovered:** calling `RCL_Command_stop()` on a `repeated=1`
  generic RX hangs the command in `Active`; using `repeated=0` +
  `RCL_Schedule_AbsTime` for the ACK TX works reliably.

### 2. `EFR32BG22` (`U7`) — Ruled out for SRR RX

Bringing up `firmware/v1-eval/bg22-srr/` revealed that RF-star ships BG22
modules debug-locked (unlocked via Secure Element DCI command `0x430F` in
`host/dci.py`). Using a **HackRF SDR** (`host/sdr_capture.sh` &
`host/sdr_analyze.py`):

- The BG22 transmitted valid, CRC-clean 250 kbps MSK SRR frames (once HFXO
  `CTUNE` was trimmed from 140 → 83 to match the station carrier).
- The BG22's receiver chain worked cleanly on BLE (`SRR_BLE_TEST=1` received
  123 advertisements in 25 s down to −102 dBm).
- However, every generated Base-profile SRR RX PHY demodulated at a fixed
  frequency offset from the tuned channel and achieved **zero syncs** on real
  punches.
- The dual-channel HackRF captures also documented the exact 6-frame BSF8-SRR
  retry schedule (`blue 0 · red +34 · blue +237 · red +279 · blue +357 · red +523 ms`)
  and confirmed Wi-Fi channel 11 beacon interference on the red SRR channel.

With `CC2340R5` working flawlessly out of the box, the BG22 was retired.

### 3. Retiring the `nRF9160`

Once `CC2340R5` proved it could handle SRR reception, ACK timing, BLE, and
application logic on its own Cortex-M0+, keeping an expensive `nRF9160` SiP
(plus its GNSS LNA and SAW filter) solely as a modem + host MCU made no sense.
`v2` moved to a single-MCU design (`CC2340R5`) driving a dedicated cellular
modem over UART.

## Hardware errata caught on `v1`

Every bug discovered on `v1` was carried forward as a fix in `v2`:

1. **Buck converter (`U8`, `TPS62902`):** `S-CONF` was tied to `GND` (external
   feedback mode) while the `FB` pin was left unconnected — an invalid
   configuration. Fixed in `v2` (`VSET` mode with `40.2 kΩ` / `61.9 kΩ` 1 %
   resistors).
2. **Hall switch (`U6`, `DRV5033AJ`):** Draws ~2.7 mA continuously — by far the
   largest standby drain on the board (and removed during bring-up). Replaced
   by the 20 Hz micropower `DRV5032FA` (1.3 µA) in `v2`.
3. **GPS LNA (`U2`, `AW5005EDNR`) floating ON in sleep:** In `nRF9160` System
   OFF, `MAGPIO0` floated high and enabled the LNA (~3 mA). GNSS was dropped
   completely in `v2`.
4. **Buzzer driver (`Q2` / `BUZZER1`):** Miswired on `v1`; redesigned on `+3V8`
   with a clean low-side `2N7002` + `1N4148W` flyback in `v2`.
5. **No USB interface:** Every console session and firmware flash required a
   Tag-Connect SWD cable and an external Nordic DK; `v2` added USB-C +
   USB-UART + auto-reset.
