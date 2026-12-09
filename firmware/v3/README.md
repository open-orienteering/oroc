# oroc_v3 firmware

Low-power SRR receiver / hardware-validation firmware for the **oroc_v3** board
(CC2340R5 RF-BM-2340B1 + A7683E + LIS2DH12 + DRV5032 + buzzer).

- **RTOS:** FreeRTOS (bundled in SimpleLink LPF3 SDK)
- **Toolchain:** TI Arm Clang 4.0.4 LTS (`tiarmclang`)
- **Radio:** TI RCL proprietary 250 kbps MSK (CC2500 / SRR interop) — same PHY
  and ACK timing as [`../cc2340-srr`](../cc2340-srr) (proven on v1)
- **Console:** USB-UART (CH340K) + SEGGER RTT + **BLE terminal** (same console
  over the air, TI Data Stream service, "oroc")
- **Protocol:** [open-orienteering/srr-protocol](https://github.com/open-orienteering/srr-protocol)

## Quick start

```bash
cd code/fw
./tools/setup-env.sh     # once: ticlang, SysConfig, SDK ticlang libs, cc2340-bsl
./build.sh
./flash.sh               # USB-SBL       — or: JLINK=1 ./flash.sh (SWD)
./console.sh             # USB serial    — or: RTT=1 RESET=1 ./console.sh
./console.sh -c "vbat"   # one-shot command, prints the reply and exits
./host/ble_term.py       # same console over BLE (needs bleak; setup-env installs it)
```

**Flashing on battery power:** `JLINK=1 ./flash.sh` works with cells in and no
USB; the probe only senses VTref from J4 and the board is already powered.
(USB-SBL flashing needs the CH340K, hence USB.) **Console over J-Link:**
`RTT=1 ./console.sh` is the J-Link "serial monitor" (SEGGER RTT, interactive,
`RESET=1` to capture the boot banner) — no USB cable or UART needed, and it
keeps working while the UART is handed to the modem.

USB flashing needs our CCFG on the module — fresh RF-star modules get it with
one `JLINK=1 ./flash.sh` over J4. **Do that first flash with no cells and no
SIM fitted, and start it right after applying power**: the factory firmware of
the module may drive `MODEM_EN` (DIO15) and the buzzer pin (DIO14) high and
pull `MODEM_PWRKEY` (DIO18) up; see `docs/ordering.md`, "First power-up".
(v3 has R12 = 100R; v2 boards were built with 10k, which
stopped the ROM bootloader from hearing the host.) Every flash, either path,
mass-erases the chip including the NVS config sector: re-run `cfg set …` /
`cfg save` afterwards.

A reset from outside (reset pin, debugger) with the modem running is followed
by a PWRKEY shutdown of the modem at boot (a few seconds before the prompt).
A fatal error (stack overflow, HardFault) opens the modem switch and resets
the MCU after about half a second (`APP_DEFS='-DOROC_HALT_ON_FATAL'` halts
instead, for a debugger). Every boot discharges the modem supply (0.7 s).

Then type `help` / `selftest`. First power-up and the bench checks for v3 are in
[`../../docs/ordering.md`](../../docs/ordering.md); [`tools/BENCH.md`](tools/BENCH.md) is the v2 bring-up log
(SW2, SW3, SIM7080G) and does not apply to this board.

v1 CC2340 bring-up (J-Link + RTT): `./tools/verify_v1.sh`

## Behaviour

| Mode | How to enter | Notes |
|------|----------------|-------|
| IDLE | boot (default), `rx off`, RX hours elapsed, magnet long-hold | MCU standby allowed; wake on shake / Hall / VBUS |
| RX | shake, `rx on [h]`, magnet long-hold, `boot_rx=1` | Continuous SRR listen + ACK; ~5–8 mA |
| MODEM | `modem test` / `modem send` | UART remuxed to A7683E; SRR RX stopped (returns to IDLE) |

Shake = N accelerometer interrupts within T seconds (defaults 3 / 2 s, `acc thr`).

## Console commands

`help` lists everything; `help <cmd>` or `<cmd> -h` explains one command with
its sub-forms (`./console.sh -h` for the host side). Groups:

| Area | Commands |
|------|----------|
| status | `info`, `vbat`, `pins`, `mem` (heap + per-task stack headroom), `punches` |
| sensors | `acc` / `acc watch [s]` / `acc thr <mg>`, `hall` / `hall watch [s]`, `beep`, `beep sweep`, `selftest` |
| SRR radio | `rx on [hours]`, `rx off`, `rx stat`, `chan red\|blue`, `ack on\|off`, `txtest on\|off` |
| power | `power idle\|rx\|modem`, `power standby on\|off`, `sleep` |
| modem | `modem on\|off\|test\|send\|dns\|scan [eu] [watch [s]]\|at …` |
| BLE | `ble` (status), `ble on\|off` |
| config | `cfg show\|set\|save\|reset` (NVS, erased by every flash) |
| gestures | `gestures` — what the magnet and a shake do |

Testing the IMU: `acc` prints one reading (mg per axis), `acc watch 5` streams
for 5 s while you move the board, `selftest` checks the I2C ID. The hall
switch likewise with `hall watch`.

### Magnet gestures

| Gesture | Effect | Sound |
|---------|--------|-------|
| short (< 1.5 s) | print a status line (battery, mode) | one 2200 Hz chirp |
| hold (≥ 1.5 s) | toggle RX mode | RX on: 1800/2400/3000 Hz rising; RX off: 3000/1800 Hz falling |

So a short wave chirps when the magnet is released (< 1.5 s); holding it
(≥ 1.5 s) plays the rising or falling melody when RX mode flips. Shake
(N accelerometer interrupts within T s) also enters RX.

## BLE terminal

The unit advertises as **`oroc`** whenever it is in IDLE (not SRR-RX, not
modem) mode, with TI's Data Stream service (`F000C0C0-0451-4000-B000-…`,
Data In `…C0C1` write, Data Out `…C0C2` notify). Anything written to Data In
is a console line; all console output (also what the USB/RTT console prints)
is streamed back as notifications. Three ways in:

- **Phone:** nRF Connect (connect → Data Stream → enable notify on C0C2 →
  write text to C0C1), or any "BLE UART" terminal app that lets you set the
  service/characteristic UUIDs (Serial Bluetooth Terminal → custom profile).
- **PC:** `./host/ble_term.py` (bleak). `./host/ble_term.py` scans and goes
  interactive; `./host/ble_term.py -c "acc watch 3" -t 5` one-shot;
  `--addr 40:F3:B0:0A:CB:02` skips the scan.
- **Status/control from the wired console:** `ble` (state, address, MTU),
  `ble off` / `ble on`.

Radio sharing: the CC2340 has one radio and no DMM, so **BLE and the SRR
receiver are exclusive**. `rx on` (also by magnet or shake) drops the BLE
link and stops advertising; `rx off` or RX expiry brings advertising back
within ~1 s. A `rx on` typed over BLE therefore ends that BLE session — by
design. `selftest`/`txtest` pause BLE in the same way.

RAM is the constraint (36 kB): the BLE stack + connection costs ~1.3 kB of
heap, ~4 kB stays free while connected (`mem`). Lines are chunked to MTU-3.

## Layout

```
app/           main, console, radio_srr, srr, peripherals, power, config, modem
app/rf/        rf_srr_config.c/h — the SRR PHY (SysConfig output frozen as source,
               because SysConfig refuses a custom PHY next to the BLE stack)
app/ble/       ble_term.c (console <-> Data Stream bridge), osal_icall_ble.c
               (BLE stack OSAL task table), app_main.h shim
oroc_fw.syscfg FreeRTOS + BLE (peripheral, no bonding) + GPIO/UART/I2C/ADC/PWM/NVS
               + CCFG (bootloader, LF RCOSC — the module has no 32 kHz crystal)
tools/         env.sh, setup-env.sh, BENCH.md
host/          rtt_console.py, ble_term.py, sbl_enter.py, srr_frame.py,
               srr_dongle_tail.py, usb_cmd.py
```

Build knobs (`make APP_DEFS=...`): `-DOROC_NO_SRR=1` skips the SRR radio
init, `-DOROC_NO_BLE_INIT=1` leaves the BLE stack unstarted — both for
isolating radio problems, not for use.

## Pin map

See [`../../docs/v3-pinmap.md`](../../docs/v3-pinmap.md). CCFG: serial bootloader
index **2** (DIO22 RX / DIO20 TX), backdoor **DIO23** active low.

## Phase 2 (not in this tree yet)

BLE configuration service (the terminal is the first step), server protocol,
OTA, duty-cycled RX.

## Hardware changes found during v2 bring-up (both are in v3)

Kept as the record of why v3 has R12 = 100R and the SPI flash U13.

1. **R12 10k → 1k** (CP2102N TXD → DIO22 `CC_USB_RX`). The CC2340 ROM
   bootloader puts a pull-up on its RX pin; through 10k the bridge cannot pull
   the pin low and `./flash.sh` never gets the sync ACK. 1k verified
   sufficient (full cc2340-bsl flow passes with the pull-up defeated). R13 can
   stay 10k. Details: `tools/BENCH.md` (2026-11-06).
   v2 boards: rework R12 by hand.
2. **Add a 1–2 MB SPI NOR flash** (e.g. W25Q16/W25Q32, SOIC-8 or USON, ~€0.3)
   on a spare SPI0 pin set, powered from +3V3 with a hold/CS pull-up, for OTA
   image staging. The CC2340R5 has 512 kB flash and 36 kB RAM; an app with the
   BLE stack is ~200–230 kB, so the MCUboot dual-slot layout needed for OTA
   (over BLE OAD or over LTE via the SIM7080G file system) does not fit
   on-chip. External staging makes both OTA paths work and keeps on-chip
   flash for one image + NVS. Check the pin budget: SPI0 POCI/PICO/CLK/CS
   candidates vs. the modem UART/RTS/CTS and bootloader pins (DIO11/12/13/24
   are the ROM bootloader's SPI set for `serialIoCfgIndex` 2 and must idle
   high / not be driven during boot).
