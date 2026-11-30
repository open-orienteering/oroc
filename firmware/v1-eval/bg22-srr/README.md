# BG22 SRR radio bring-up (oroc_v1 / U7 RF-BM-BG22A3)

Firmware and scripts to program the on-board **EFR32BG22** (not the nRF9160)
and listen for / acknowledge SPORTident **SRR** punches.

Protocol reference: [open-orienteering/srr-protocol](https://github.com/open-orienteering/srr-protocol)
(local checkout: `~/IdeaProjects/orientering/srr-protocol`).

## Quick start

```bash
cd code/bg22-srr
./tools/setup-env.sh          # pyOCD, SLT -> slc-cli/gcc/commander, Simplicity SDK clone (~1 GB)
source ~/silabs/env.sh

# Optional once: erase nRF9160 so it cannot fight BG22 GPIO/UART/reset
# (cable on J3 for this step only)
./tools/nrf-neutralise.sh

# Cable on J6, SW1 ON, board powered, DK P19 SELECT→GND (or use P18)
./tools/probe-check.sh

./build.sh          # host tests + slc generate (radio configurator) + make -> build/srr_bg22.hex
./flash.sh          # JLinkExe via the DK's J-Link OB
RESET=1 ./console.sh   # RTT from boot
```

Diagnostic defaults (see `app/app_config.h`): **ACK off**, **ignore CRC**, **raw dump on**.
Re-build with ACK once frames look good:

```bash
SRR_ENABLE_ACK=1 SRR_IGNORE_CRC_ERRORS=0 ./build.sh && ./flash.sh
```

## Wiring

| Item | Detail |
|------|--------|
| Target | U7 RF-BM-BG22A3 → SWD on **J6** (TC2030) |
| Cable | TC2030-CTX → nRF9151 DK |
| Preferred DK port | **P19 Debug out** with pin 3 **SELECT** jumpered to GND |
| Alternate | **P18 Debug in** (known to work for SWD; does **not** drive reset) |
| Power | Board self-powered; `SW1` **ON**; DK does not power the module |
| VIO | `SB15` already bridged so DK VIO follows target rail |
| Console | RTT over SWD (default), or UART TP3/TP4 (PA05/PA06) |

**Neutralise the nRF9160** before powering the BG22: it shares `bgRESET`,
`bgFLASH` (PC03), and UART/RTS/CTS with U7. Either run `tools/nrf-neutralise.sh`
(10-pin ribbon 1:1 from DK **P19** to **J3**; the orientation that shows an AP map
in the log is the right one) or hold `nRESET` low (wire J3 pin 10 to GND). The
Hall sensor U6 was removed on the test board, so a magnet will not assert reset.

`nrf-neutralise.sh` first tries to read `FICR.INFO.PART` to confirm it is the
nRF9160 (`0x9160`, not the DK's `0x9151`). If the core is unreachable
(APPROTECT on, or the old 200 ms-to-System-OFF firmware), it falls back to a
CTRL-AP `ERASEALL` via pyOCD, which does not need core access; it asks for
confirmation first (`--yes` to skip, `--ctrlap` to force, `--jlink` for the
legacy JLinkExe path).

## Tools

| Script | Purpose |
|--------|---------|
| `tools/setup-env.sh` | pyOCD + CMSIS-Pack, Arm GCC, Simplicity SDK clone |
| `tools/probe-check.sh` | Go/no-go SWD identity (catches DK vs BG22 misroute) |
| `tools/nrf-neutralise.sh` | Erase nRF9160 via JLinkExe |
| `build.sh` | Host CRC/protocol tests + `slc generate` (runs the radio configurator on the `.radioconf`) + `make` |
| `flash.sh` | `JLinkExe -device EFR32BG22C224F512GM32` (pyOCD fallback for CMSIS-DAP) |
| `console.sh` | RTT via pylink (`host/rtt_console.py`, `RESET=1` to see boot), GDB-server fallback, or UART |
| `host/dp_probe.py` | Raw DP/AP identification (works on locked chips) |
| `host/dci.py` | Secure Element over DCI: `status`, `serial`, `erase-device` (unlock) |
| `host/srr_frame.py` | CRC-16/CMS, ACK/frame helpers |
| `tools/bench-test.sh` | Step checklist for RF bring-up |

## Bring-up findings (2026-09-21)

- **The RF-star module ships debug-locked.** The DP answers but every AHB-AP read
  faults. `host/dci.py status` shows `DEBUG_LOCK=1 DEVICE_ERASE_ENABLED=1`, so
  `host/dci.py erase-device` (SE command 0x430F over the DCI on AP 1) wipes the
  factory firmware and unlocks debug. Done on this board; the module is now blank
  and open. New modules will need the same step once.
- **The nRF9151 DK J-Link OB programs the BG22.** After unlock, JLinkExe accepts
  `-device EFR32BG22C224F512GM32`, flashes and verifies (smoke test: RAM counter
  running). No Nordic-only refusal. pyOCD, however, cannot write DP registers
  through this OB (DLL error -2), so pyOCD is only the fallback for CMSIS-DAP
  probes.
- **Routing:** the TC2030-CTX grounds P19 pin 3 (SELECT), so the OB switches to
  the external target by itself on J6. A 10-pin ribbon on J3 did *not* switch
  it (that mistake erased the DK's own nRF9151; harmless, modem fw untouched).
- **Power:** a weak CR123 gave 3.3 V on VTref but not enough for the BG22 to
  respond. Check battery first when "no DP answers".
- nRF9160 is held in reset with a jumper J3 pin 10 -> pin 9 during BG22 work.
- **Firmware runs.** Diagnostic build (ACK off, CRC ignored, raw dump) boots,
  RAIL takes the generated SRR PHY, RX on red is quiet (no false syncs from
  Wi-Fi ch 11 in 25 s). TX-test build transmits a 25-byte synthetic SIAC frame
  every 2 s with `TX_PACKET_SENT` for every one. Not yet done: receiving a real
  punch and the ACK test (needs a SIAC / BSF8-SRR at the bench).
- RTT through the DK OB works, but `JLinkGDBServer` drops boot output that
  arrives before the telnet client connects; `host/rtt_console.py` (pylink)
  attaches first and can reset the target, so use `RESET=1 ./console.sh`.
- Simplicity Commander also works through the Nordic OB once the part is
  unlocked (`commander device info --device EFR32BG22C224F512GM32`).

## Radio PHY

`config/rail/radio_settings.radioconf` is a hand-written Base-profile PHY
(250 kbit/s MSK, dev 62.5 kHz, MAP1 = "1 is the lower tone" (SDR-verified against
the station), sync `0xD391D391`, 8-bit length, CRC-16 `0x8005` seed `0xFFFF`,
red/blue channels). The current file (v2) copies the receiver inputs of Silabs'
own lynx 2.4 GHz PHYs (0 ppm xtal + AFC always on, 1.37 MHz IF, explicit AGC and
timing-window settings); the original v1 is kept as
`tools/radio_settings_v1_handwritten.radioconf.txt`. `slc generate` runs Silabs'
radio configurator on it and emits `autogen/rail_config.c`; no Simplicity Studio
involved. Details and tuning knobs:
[`config/rail/RADIO_SETTINGS.md`](config/rail/RADIO_SETTINGS.md).

PHY experiments without editing XML — `build.sh` patches the radioconf in place:

| Env | Values | Effect |
|-----|--------|--------|
| `SRR_DEMOD` | `TRECS_VITERBI` (configurator default) `LEGACY` `TRECS_SLICER` `COHERENT` | demodulator (BG22 has no `BCR`) |
| `SRR_MAP` | `MAP1` (current, 1 = low tone) `MAP0` | symbol polarity |
| `SRR_BW` | Hz, e.g. `540000` (= SI dongle) `812500` (ESP32 receiver); `SRR_BW=` → auto (current) | RX channel filter. TRECS + auto BW on the v1 inputs crashed the configurator (`EXPSYNCLEN` > 8 bit) |
| `SRR_MOD` / `SRR_DEV` | `MSK` (current) or `FSK2` + deviation Hz | model the CC2500's stepped-phase MSK as plain 2-FSK |
| `SRR_PRE` | bits, `32` current | preamble the RX must see before sync |
| `SRR_RX_PPM` | ppm | crystal tolerance feeding the auto bandwidth |
| `SRR_DIFF` | `DISABLED` `RR0` `RE0` `RR1` `RE1` | differential encoding (CC2500 "data coding may differ") |
| `SRR_SW_CRC` | `1` (default) / `0` | CRC‑16/CMS done in software as 2 payload bytes vs. radio CRC engine |
| `SRR_HFXO_CTUNE` | 0–255 | HFXO load-cap trim; **83** puts this board's carrier on the station's (default 140 = −75 kHz) |
| `SRR_SCAN` / `SRR_SCAN_MS` | `1` / ms (6000) | dwell on each `blue_grid` channel (radioconf entries 2…22 = blue −2.5…+2.5 MHz in 250 kHz steps); stat lines are tagged `B-250k` etc. Receiver-tuning diagnostics against a known TX |
| `SRR_DIAG_STATS_MS` | ms (2000) | stat line period |
| `SRR_BLE_TEST` | `1` | ignore the SRR PHY and receive BLE advertising ch 37 with RAIL's built-in BLE 1M PHY — receiver sanity check with Silabs' golden configuration (prints `[BLE37] adv …`) |

The stat line printed every 2 s is the event ladder: `rssi` (instant) `max`/`busy`
(peak and count of >-85 dBm polls since last line — note Wi‑Fi lives at 2461 MHz),
`timing=detected/lost`, `pre=detected/lost`, `sync`, `frame_err`, `abort`, `ovf`, `rx`.
Noise alone gives ~40–60 timing detects/s with 0 sync; a decoded frame must raise `sync`.

## Test procedure

1. `probe-check.sh` → must identify BG22 (not nRF9151/9160).  
2. Flash with `SRR_ENABLE_ACK=0 SRR_IGNORE_CRC_ERRORS=1 SRR_DUMP_RAW=1`.  
3. Punch SIAC / BSF8-SRR → expect `siok` RAW lines; note `sw_crc` / `hw_crc`.  
4. Rebuild with CRC filtering on; frames should still appear.  
5. Rebuild with `SRR_ENABLE_ACK=1` → transmitter should stop after one try.  
6. Optional: `SRR_TX_TEST=1` and watch ESP32/CC2500 receiver or SI dongle.

### Looking at the air signal with a HackRF

The CC2500's "MSK" (phase stepped within `DEVIATN` fraction of a symbol, data
"inverted compared to signal generators") was the open question for interop with
GFSK/MSK-class radios. One capture settled it (2026-10-06: textbook MSK, h = 0.50,
data `1` = lower tone, station carrier +24 kHz):

```bash
host/sdr_capture.sh blue 10                 # tune 1 MHz below 2471.49 MHz, 8 MS/s, punch during it
python3 host/sdr_analyze.py /tmp/srr_blue.cs8 --plot /tmp/srr_blue.png

host/sdr_capture.sh both 10                 # red AND blue: LO 2465.49 MHz, 16 MS/s (red −4, blue +6 MHz)
python3 host/sdr_analyze.py /tmp/srr_both.cs8 --fs 16e6 --dual     # one timeline of both colours
```

`--dual` prints every frame on either colour in time order with gaps to the
previous frame (any colour / same colour), a one-line decode (type, link ID,
transmission counter = payload byte 10, record counter = byte 11, card) and a
per-punch schedule line — the way to measure the blue/red retry sequence of a
station or SIAC, and whether an ACK on one colour stops the other. Only
bursts with an SRR sync word are listed (`--all` shows the rest): red sits on
Wi‑Fi channel 11 and a nearby AP's beacon (2.7 ms every 102.4 ms) would
otherwise fill the table. Measured BSF8‑SRR schedule, two punches within
±2 ms: `blue 0 · red +34 · blue +237 · red +279 · blue +357 · red +523 ms`.
Capture and ACK-ing receiver at the same time shows the ACK too (13 B
frames). Gains:
`AMP=0 LNA=16 VGA=20` env defaults; a BSF8 at 1 m clips at `LNA=32 VGA=40`.

Per burst the analyser prints duration/level/CFO, the instantaneous-frequency
percentiles (textbook MSK ≈ 62 kHz flat; 2/8-stepped ≈ 250 kHz pulses), the
per-symbol phase-step histogram (±90° only = MSK-like; 0/180° too = QPSK-like
direct I/Q mapping), whether the preamble alternates or is a bare carrier, and
which coding hypothesis (plain, inverted, differential, …) turns the bit stream
into `D391D391` + `siok` frame with a good CRC-16/CMS. `--selftest` runs it on
synthetic textbook / stepped / OQPSK frames. The matching hypothesis maps
directly onto radioconf knobs (`SRR_MAP`, `SRR_DIFF`, `SRR_MOD`/`SRR_DEV`).

### Checking the transmitter with a SPORTident SRR USB dongle

The dongle is a CP210x (`10c4:800a`, `/dev/ttyUSB0`) speaking the SI serial
protocol; every punch it hears on air is forwarded as a `0xD3` record.

```bash
python3 host/srr_dongle_tail.py            # decodes punches: card, station, time, CRC
python3 host/srr_dongle_tail.py --raw      # plain hex if the dongle is in a mode it doesn't know
python3 host/srr_dongle_tail.py -b 4800    # legacy-protocol dongles
```

If nothing arrives while the control's activity LED blinks, the dongle is
most likely set to the other colour (dongles listen to red *or* blue – check
in SI-Config+) or in legacy/non-autosend mode. If punches do arrive, the
control is fine and the problem is on the BG22 side.

## Troubleshooting

| Symptom | Likely cause |
|---------|----------------|
| probe sees nRF91 FICR | Cable on J3/J1, or P19 SELECT not grounded |
| pyOCD attach fails | SW1 off, nRF driving `bgRESET`, secure debug lock |
| JLinkExe “unknown device” | Expected on Nordic OB — use pyOCD or a full J-Link / Pi Debug Probe |
| Frames with bad HW CRC | Radioconf CRC endian / poly mismatch — keep IGNORE on, fix Studio CRC |
| ACK does not silence TX | Payload vs length-byte FIFO format — see comment in `app_radio.c` |
| No RTT output | Firmware not running / wrong image / need UART fallback |
| `Failed to init DAP` / `InitTarget() returned -1` right after an RTT session | Nordic J-Link OB wedged — `usbreset 1366:1069` (console.sh does it automatically) |
| Same, but usbreset does not help | Board not powered / BG22 held in reset — VTref on the DK proves nothing (it is the DK's own 3.3 V) |

## Layout

```
code/bg22-srr/
  app/           app hooks, RAIL RX/ACK/TX-test (app_radio.c), SRR protocol (srr.c)
  config/rail/   radio_settings.radioconf + RADIO_SETTINGS.md
  host/          dp_probe.py, dci.py, rtt_console.py, srr_frame.py, srr_host_test.c
  tools/         setup-env, probe-check, nrf-neutralise, bench-test, BENCH_STATUS.md
  srr_bg22.slcp  SLC project (bare EFR32BG22C224F512GM32, RTT console)
  build/         slc-generated project + srr_bg22.hex (ignored by git)
```

## Phase 2

CC2340 (U3 / J5) is protocol-capable but needs XDS110 or a real J-Link and
heavier TI tooling — deferred until BG22 SRR is proven.
