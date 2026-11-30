# oroc_v2 hardware validation checklist

Firmware: `code/fw` (FreeRTOS + TI Clang). Measure current at **J2** (pull the
shunt, put an ammeter across `+3V8_BUCK` / `+3V8`). Do **not** leave a µA-range
meter in series during modem tests (2 A bursts).

## 0. Before the board arrives (v1 CC2340 on J5)

```bash
cd code/fw
./tools/setup-env.sh
./tools/verify_v1.sh          # builds with OROC_FORCE_RX, J-Link flash, RTT boot check
# or manually:
APP_DEFS='-DOROC_FORCE_RX=1' ./build.sh
JLINK=1 ./flash.sh
RTT=1 RESET=1 ./console.sh
```

Expect the boot banner, `help`, and with a BSF8-SRR:

```
> rx on 1
> ack on
```

Punches print `[BLUE] PASSIVE | …` and the station stops retrying when ACK works.
Peripheral selftest lines for accel/hall/modem will FAIL on v1 (not wired) — OK.

## 1. First power-up (v2)

1. Fit the **J2 shunt** (or ammeter). Fit CR123A cells or USB-C.
2. SW3 **ON** (MCU_VCC). SW2 = **MCU** (bridge).
3. USB-C → host. CP2102N enumerates (`/dev/ttyUSB*`).
4. `./build.sh && ./flash.sh` then `./console.sh`.

## 2. Selftest

```
> selftest
```

| Check | Expect |
|-------|--------|
| accel | PASS (WHO_AM_I 0x33) |
| hall | informational (wave a magnet) |
| vbat | ~5–6 V on 2×CR123A, or PASS with VBUS |
| buzzer | audible chirp |
| radio | PASS (stat line with rssi) |

## 3. Buzzer resonance

```
> beep sweep
```

Note the loudest frequency; optional `cfg set` later. Default patterns use 2700 Hz.

## 4. Current at J2

```
> power idle
```

Wait for standby (few seconds, no USB traffic). Expect **~15–40 µA** board total
(MCU <1 µA; accel + Hall + LDO + buck Iq + R1 dominate).

```
> power rx
```

Expect **~5–8 mA** (radio RX continuously).

Modem: use a meter that can take 2 A peaks; `modem test` is not a µA measurement.

## 5. Shake → RX

```
> acc thr 250 3 2
```

Shake the board; expect `app: shake → RX` and RX-on melody. After `rx_hours`
(default 8) it returns to IDLE. `hall` long-hold toggles RX; short-hold = status.

## 6. SRR punch + ACK

```
> chan blue
> ack on
> rx on 1
```

Punch a SIAC / BSF8-SRR. Expect decode lines and one frame per punch (ACK accepted).
Ground truth: `python3 host/srr_dongle_tail.py` on the SI USB dongle.

## 7. Modem

SIM inserted, U.FL antenna, SW2 can stay MCU (modem UART is on the CC via U8).

```
> cfg set apn <your-apn>
> cfg set host <ip>
> cfg set port 9000
> cfg save
> modem test          # attach script
> modem send          # UDP JSON of latest punch (or placeholder)
```

## 8. Persist settings

```
> cfg show
> cfg set rx_hours 12
> cfg set boot_rx 1
> cfg save
```

Reset; device should boot into RX if `boot_rx=1`.

## Bring-up log (v2 board #1, 2026-11-02)

Verified with J-Link via Tag-Connect on J4: FreeRTOS boots, RTT console is
interactive (`RTT=1 ./console.sh`, type commands), LIS2DE12 answers on I2C,
SRR RX runs (stat lines), PWM/ADC open, `selftest` PASS.

Firmware bugs found on real hardware and fixed:

- `printf` went to TI CIO (`HOSTwrite` → `BKPT`) → HardFault at the first
  print without CCS. `uart_mux.c` now overrides `HOSTwrite`.
- `ADC_init/PWM_init/I2C_init/NVS_init` were never called (`*_open` fails).
- UART0 pin mux is PFUNC2 on DIO20/22 but PFUNC3 on DIO12/13, and
  `UART2_open()` always re-muxes DIO20/22 — the USB/modem re-mux is applied
  after the open now.
- `battery_mv()` overflowed 32 bits (`mV × 14 700 000`).

Open hardware questions (need a meter):

- **CC→PC UART is silent.** DIO20 toggles (confirmed via GPIO DIN while the
  UART sends idle/break) and PC→CC on DIO22 works, but the CP2102N receives
  nothing at any baud. Measure U5 pin 20 (R13 pin 1) at idle: expect ~3.3 V.
  The RF-star factory firmware's `DEVICE START` *was* received earlier, so
  suspect CP2102N RXD damage/leakage or R13.
- **VBAT divider.** A2 reads 2.59 V → 8.1 V with 10M/4.7M, which is
  impossible; R18/R19 swapped (then VBAT ≈ 3.8 V)? Measure TP1 and fix
  `OROC_VBAT_R_*` in `board.h`. `vbat raw` dumps every ADC channel
  (ch15 = VDDS/3 ≈ 1.10 V confirms the converter scale).
- **DTR/RTS auto-reset.** Q5 (reset) conducts for ~DTR-high & ~RTS-low,
  Q6 (ccFLASH) for the opposite (netlist confirmed on board #2; note the
  RF-star app prints `DEVICE START` only 2.2 s after reset). There is no RC
  on ccRESET, but `host/sbl_enter.py` flips both lines in one `TIOCMSET`
  (single CP210x SET_MHS transfer), which is fast enough; `flash.sh` uses it.
  A fresh RF-star module has **no pin trigger in its CCFG** (verified: holding
  ccFLASH low through reset still boots the factory app), so the first flash
  of every module is SWD; USB flashing works only after our CCFG is in.
- **Board #1 casualties.** The CP2102N lost RX (~17:50), then TX (R12 = 0 V
  both ends), then smoked on the next USB plug-in; the nRF-DK's interface MCU
  stopped enumerating after the 19:25 unplug. Common factor: the TC2030 on
  the DK's P18 "Debug in", which ties DK VDD to `MCU_VCC` and parallels the
  nRF's SWD with ours. Use P19 "Debug out" (or a standalone J-Link) only.
- **Board #2** (USB power, J2 shunt): CP2102N and factory UART path OK,
  `DEVICE START` on every reset; awaiting an SWD probe for its first flash.
- **Board #2 modem branch via USB (SW2 = A).** Power the modem by hand with
  TP15 (`MODEM_PWRKEY`, Q7 gate) touched to TP4 (+3.3 V) for ~1.5 s. It
  enumerates as `1e0e:9205 SimTech SIM7080`: four `option` ports (interface
  1.2 = AT, here `/dev/ttyUSB3`) plus a CDC-ECM adapter. Verified: firmware
  `1951B17SIM7080`, `AT+CBC` 3792 mV (buck fine on USB-only power), Onomondo
  SIM `+CPIN: READY`, `AT+COPS=?` saw Tele2 SE and Telenor SE even with no
  antenna on J5. APN `onomondo` stored (`CGDCONT 1`, `CNCFG 0`).
  Host gotchas: NetworkManager auto-activates the ECM adapter and makes it
  the default route (internet goes dark) — add
  `unmanaged-devices=mac:00:a0:c6:f8:93:f0` under `[keyfile]` in
  `/etc/NetworkManager/conf.d/`. The `option` driver rejects DTR/RTS ioctls
  on these ports, so pyserial's default open fails (`BrokenPipeError`); open
  with raw `termios` (or `dsrdtr=True, rtscts=True`).

## Bring-up log (v2 board #2, 2026-11-06) — nRF52840-DK as probe

- **Probe.** nRF52840-DK PCA10056 **v3.x** (`1366:1061`, firmware
  `J-Link OB-nRF5340-NordicSemi`, i.e. the same nRF5340 interface MCU as the
  nRF5340-DK). On v3 the external target is selected by **P19 pin 3
  (`SWD0_SELECT`) pulled to GND**, which the TC2030-CTX does (pins 3/5/9 →
  J4 pad 5). Pin 1 is only a supply if SB47/SB19 are shorted (factory: open).
  Switches: SW6 DEFAULT, SW8 ON, SW9 VDD, SW10 OFF, USB in J2, nothing in
  P18/P20/P21/J3. The probe reports VTref 3.3 V even with nothing attached
  (its own reference), so VTref says nothing about routing.
- **Order used, no issues:** DK on USB → ribbon into P19 → oroc USB-C (no
  cells, J2 shunt, SW3 on, SW2 = C) → verify CP2102N + `DEVICE START` →
  Tag-Connect onto J4 → `JLinkExe` connect: `Found SW-DP 0x6BA02477`,
  CFG-AP DEVICEID `0x1BB8402F`, Cortex-M0+ on the first attempt via P19.
  So the old nRF5340-DK's debug-out path was the fault, not J4/the cable.
- `JLINK=1 ./flash.sh` 2.5 s; RTT boot banner OK; **USB console OK in both
  directions** with our firmware (`info`, `vbat`, `selftest PASS`) — this was
  the last unverified item.
- **Firmware bugs found/fixed:** (1) `MODEM_STATUS` floats when the modem is
  off (TXB0106 Hi-Z with VDD_EXT = 0, DIO19 had no pull) and read 1, so
  `modem_power_on()` never pulsed PWRKEY; `modem_status()` now probes with
  both internal pulls and `modem_init()` defaults to pull-down.
  (2) `modem_attach_script()` reported PASS without registration or PDP;
  now requires `+CEREG: 0,1|5` and polls `+CNACT: 0,1,"ip"`.
- **MCU ↔ modem UART via U8 verified:** `modem test` → PWRKEY pulse → STATUS
  high after 1.2 s → `AT`/`ATE0`/`+CPIN: READY`/CNMP/CMNB/CGDCONT OK at
  1.8 V through the level shifter. Not registered (no antenna on J5), honest
  FAIL. APN `onomondo` saved to NVS (`cfg set apn onomondo`, `cfg save`).
- **VBAT calibration resolved.** On USB-only power (VBUS → D1 → VBAT) board
  #2 reported `vbat=3479 mV` with the board-#1 ratio; **TP1 measured 4.80 V**,
  and A2 = 1535 mV matches the nominal 4.7/14.7 divider to < 0.1 mV. The
  board-#1 "0.44" ratio was wrong (that board's divider was damaged);
  `OROC_VBAT_CAL_*` are now 0 (nominal R18/R19 in `battery_mv()`), reading
  `vbat=4807 mV`. (A stale `battery.o` hid the change at first: the Makefile
  had no header dependencies; now `-MMD -MP` + `-include`.)
- **USB flashing blocked by R12 (10 k).** `./flash.sh` (ROM serial
  bootloader) does enter the bootloader — `host/sbl_enter.py` works, the app
  stays silent, J-Link shows PC in ROM (`0x0F0024xx`) spinning in the
  interface-detect loop — but never ACKs the `0x55 0x55` sync at any baud.
  Cause, proven with the J-Link: the ROM configures its UART RX (DIO22) as
  **input with pull-up** (`IOC22 = 0x60034002`) and counts GPIO edges for
  autobaud; the CP2102N TXD through the 10 k series R12 cannot pull the pin
  below the threshold (`DIN22` stays 1 during a host break; the edge counter
  at `0x200004A0` stays 0). The app's UART2 driver configures RX with no
  pull (`IOC22 = 0x60040002`), which is why the console works. Clearing the
  pull-up bit via J-Link (`w4 0x40003158 0x60030002`) makes the break
  visible and the sync ACKs immediately; the ROM re-applies the pull-up once
  UART is selected, so a second patch after sync was needed, after which
  **the complete cc2340-bsl flow worked at 500 kbaud: ping, chip id
  `0x3b2dda`, mass erase, CCFG + main flash write, both CRC32 verifies, reset
  → app boots, 3.6 s** — including the exact `flash.sh` hand-off (separate
  `sbl_enter.py` process, then pyserial open). **Rework: R12 10 k → 1 k**
  (0402, CP2102N TXD → DIO22). With the ROM pull-up ~20–30 k, 10 k leaves
  ~1.1 V low level vs. the 0.3·VDD threshold; 1 k gives ~0.15 V. R13 (DIO20
  → CP2102N RXD) can stay 10 k. Back-powering is unaffected: DIO22 is an
  input in every firmware state, and the MCU is always powered when VBUS is
  (D1). Until the rework, flashing needs the J-Link (`JLINK=1 ./flash.sh`);
  the USB console does not.
- **Flashing wipes the NVS config** (sector 0x7E000). Verified with `mem32`:
  the J-Link CC2340R5 loader mass-erases on *any* download (even a 16-byte
  `loadbin` elsewhere blanked the whole flash), and `cc2340-bsl -e` is a
  mass erase by definition. Config survives resets and power cycles, so
  after each flash: `./console.sh -c "cfg set apn onomondo"`,
  `./console.sh -c "cfg save"`.
- **Real punches decoded (BSF8-SRR code 64, SI-Card 5 452242 + four
  SIACs).** Two decode bugs fixed from the `rx raw on` dumps: (1) the 0xB6
  payload embeds the SI serial punch record (`D3 0D CN1 CN0 SI3..SI0 TD TH
  TL TSS MEM2..0` from byte 15), so CN is 16-bit at bytes 17–18, not byte
  19; (2) SI-Card 5 numbers are series·100000 + SI1:SI0 (`04 CC 12` →
  452242). TD bit 0 (PM) is now applied, so times print in 24 h. Verified
  live: `cn=64 card=452242 t=14:30:16`, `card=8007045 t=14:30:41`. The
  station repeats a punch when it misses our ACK (two frames rx#1/rx#2 at
  RSSI −82/−79); `punch_store` dedups them.
- **One-shot console commands** without an interactive terminal:
  `./console.sh -c "<cmd>" [-t secs] [--raw]` → `host/usb_cmd.py` (raw
  termios, DTR/RTS held in the IDLE state so the board is not reset).
- **First LTE attach (Taoglas FXP14 on J5, 2026-11-09):** `modem test`
  PASS — `+COPS: 0,0,"Telia",7`, `+CEREG: 0,5` (roaming, Onomondo),
  `+CPSI: LTE CAT-M1,Online,240-01,…,EUTRAN-BAND3,1300,…,-98,-73,15`
  (RSRP −98 dBm, SNR 15, `+CSQ: 20,99`), `+CNACT: 0,1,"100.85.244.29"`.
  Indoors, first attempt, within ~45 s of a cold modem start. The modem
  stays powered across MCU resets/flashes (PWRKEY toggle), so `modem on`
  is a no-op until a `modem off` / `modem test` (`AT+CPOWD=1`) ends it.
- **Console went dead after `modem on` / `modem at` — three bugs in
  `uart_mux.c`/`modem.c`, all fixed:**
  1. `uart_mux_set()` closed and reopened the UART2 handle while the console
     task was blocked in `UART2_readTimeout()`; now the handle stays open
     for good and only the DIO→UART0 pin mux moves. The switch hands the
     single reader slot over explicitly: `UART2_readCancel()` + wait for the
     console task to leave the driver (`s_console_in_read`), because
     `readCancel` clears `readInUse` before the cancelled task has actually
     returned and a second reader started in that window clobbers it.
  2. After the switch back, `apply_usb_pins()` put a **pull-up on DIO22**.
     With R12 = 10 k that is the ROM-bootloader failure all over again: the
     CP2102N low never reaches the start-bit threshold, so the console
     "hung" waiting for bytes (UART0 regs were healthy, `IOC22=0x60044002`).
     DIO22 is now configured NOPULL, as `UART2_open()` does.
  3. Long AT replies lost bytes (`AT+CBANDCFG?` came back garbled): the
     RX ring buffer was 32 B and `modem_at()` read one byte per
     `UART2_readTimeout()` call (DMA stop/start each time). Ring buffer
     → 256 B (`oroc_fw.syscfg`), reads chunked (PARTIAL mode).
  Also: the first `AT` after taking the UART is routinely unanswered
  (`+IPR: 0` autobaud); `modem_sync()` now pokes it quietly before any
  command, so `./console.sh -c "modem at AT+CPSI?"` works one-shot. The
  parked TX pins are driven idle-high instead of floating. `modem
  on|off|at` run in the app task like `modem test` (one UART owner).
- **First UDP round trip to the internet (2026-11-09):** new
  `modem dns [name] [server]` builds a real DNS A query, sends it over
  `AT+CAOPEN/CASEND` (UDP socket 0) and polls `AT+CARECV` (binary-safe
  reader, zeros in the payload are fine). `modem dns` → `example.com` via
  8.8.8.8: 29 B out, 61 B back in **~450–500 ms**, id matches, rcode 0,
  two A records; `modem dns orienteering.org 1.1.1.1`: 769 ms. The
  command reuses an already-active PDP context (`+CNACT: 0,1,…`) and
  leaves the modem on, so repeated tests take a few seconds instead of a
  cold attach (~45 s). That RTT is the realistic lower bound for a punch
  upload once the context is up; it is dominated by the Cat-M1 radio,
  not the resolver.

## BLE terminal bring-up (board #2, 2026-11-09)

Goal: the console over the air, so a phone can run `info`/`acc watch`/`rx on`
without a cable. Done with TI's BLE5-Stack (OneLib + StackWrapper,
BLEAppUtil framework, Data Stream profile) next to the proprietary SRR PHY.
Verified end to end from the PC adapter (`host/ble_term.py`, bleak):
connect → `help`/`info`/`mem` → disconnect → re-advertise, plus `rx on`
over BLE (drops the link, SRR RX runs), `rx off` from RTT (advertising back),
`selftest`, `txtest on/off`. `mem` while connected: ~4.2 kB heap free, 0
failed allocations.

Things that cost time, in case any of it comes back:

- **SysConfig refuses BLE + a custom proprietary PHY** ("Multiple Stack
  Configuration"). The generated SRR `ti_radio_config.c/h` is frozen as
  `app/rf/rf_srr_config.c/h` (symbols prefixed `SRR_`), the custom-PHY module
  is gone from the `.syscfg`. Regenerate by hand if the PHY ever changes.
- **The module has no 32.768 kHz crystal** (RF-BM-2340B1 datasheet §4), so
  CCFG `srcClkLF = LF RCOSC` and the stack is built with `SRC_CLK_IS_LFOSC`.
  With LFXT selected the stack still ran, but sleep timing would have been
  off; fix it before trusting any current numbers in RX/IDLE.
- **Livelock right after the first connection** (BLE_Stack task spinning in
  `osal_run_system`, all other tasks starved, no assert). Cause: the
  `osal_icall_ble.c` I copied came from the DMM `ble_hci_ser_mux` app, whose
  OSAL task table has no `HCI_ProcessEvent` entry. With the normal host
  library that shifts every task ID by one, and connection-time messages are
  queued to tasks that never drain them. Use the table from a plain
  peripheral example (`basic_ble`/`data_stream`): LL, HCI, L2CAP, GAP, SM,
  GATT, GATTServApp, dispatch.
- **Heap exhaustion while streaming output.** A connection costs ~1.3 kB of
  FreeRTOS heap (link DB, GATT, 4 × 69-byte PDUs); with ~2 kB free idle the
  notification buffers ran out mid-`info` and the malloc-failed hook killed
  the device. Fixes: the hook now only counts (`mem` shows "failed allocs";
  the stack tolerates NULL and `ble_term.c` retries); `printf`/`puts`/
  `putchar` are implemented in `uart_mux.c` on top of `vsnprintf`, which
  drops the TI RTS stdio tables (`_ftable`, `_CIOBUF_`, …, ~800 B of RAM);
  task stacks right-sized from `mem` headroom (app 640, console 512 words);
  heap 0x4E00 → 0x5200. SRAM 0x8f1a/0x9000 used, 230 B linker slack.
- **BLE never came back after `rx off`.** `RCL_Command_stop()` on the SRR RX
  command returned `Active` and the command stayed Active forever (graceful
  and hard stop alike), so the LL's advertiser sat queued behind it. The
  PBE did take the `OP_STOP` (API event consumed, MDM commanded) and then
  parked with an empty event mask and no `opDone`. Cause: `config.fsOff = 0`
  on the RX command. With the default `fsOff = 1` a hard stop completes
  synchronously (`0x39 HardStopApi`). The ACK is sent 2.4 ms after the
  punch and RCL schedules synth lock (~150 µs) itself, so `fsOff = 1` costs
  nothing; both SRR commands use it now. Diagnosed with pylink reading
  `LRFDDBELL` RIS0/IMASK0 and `LRFDPBE` EVT0/EVTMSK0/API while hung.
- `BLEAPPUTIL_ADV_END_AFTER_DISABLE` also fires when a central connects, a
  moment before `LINK_ESTABLISHED`; restarting advertising from that event
  fails with 0x18. `ble_term.c` re-applies its policy from a 200 ms timer.
- SysConfig `/ti/ble` wants `RNG.rngReturnBehavior = BLOCKING`, the bond
  manager must be off without SNV (`bondManager = false`), and
  `secure_drivers_cc23x0r5.a` does not exist in the git SDK: the crypto
  drivers (AES*, ECDH SW, RNG, CryptoKey) are compiled from source and
  `third_party/ecc/lib/ticlang/m0p/ecc.a` linked for `ECC_NISTP256_*`.

Still open: a connection-parameter update to something slower than the
central's default (saves current while a phone is attached); `mem` after a
long modem session with BLE connected; the `(heap N)` figures in the
`ble: connected`/`MTU` lines are left in on purpose until that is done.
