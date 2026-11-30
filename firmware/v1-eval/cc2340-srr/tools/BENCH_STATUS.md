# CC2340R5 SRR bench status

## 2026-10-05 — project created, firmware builds, not yet flashed

Motivation: BG22 (`../bg22-srr`) showed zero syncs over ~45 confirmed punches
on 8 PHY variants; the SI dongle decoded every punch. Suspected cause is the
CC2500's stepped-phase MSK vs. textbook MSK/2-FSK in the BG22 modem. TI's
F3 SDK ships a CC2500-interop "Proprietary 250 kbps MSK" PHY for CC2340R5.

Done:
- Toolchain: F3 SDK `lpf3-9.21.00.36_LTS` cloned from GitHub, cc23x0r5 libs
  built with GCC 14.2 (cmake via pip), SysConfig 1.26.3 CLI installed
  unattended, J-Link V9.24a lists `CC2340R5`.
- SysConfig PHY `msk_250_kbps` generates with sync `0xD391D391`, whitening
  Disabled, 8-bit length. Generated register table confirms the packet engine
  defaults already match SRR: `NUMLENBITS=8`, `NUMCRCBITS=16`,
  `POLY1H=0x8005`, `CRCINITH=0xFFFF`, `CRCINCHDR=1` (CRC over len+payload),
  `WHITEINIT=0`. Only "Disabled"/"PN9" whitening are offered on this device;
  SRR does not whiten, so fine.
- Firmware (`build/srr_cc2340.hex`, 42 KB): RCL generic RX repeated on blue,
  RTT console, per-2 s stats (`rx_ok`, `crc_err`, RSSI peak/busy), raw dump,
  optional ACK and TX test.

## 2026-10-05 (evening) — RX works, ACK works

Setup: nRF9151 DK J-Link OB → TC2030 → **J5**, `./flash.sh`, `RESET=1 ./console.sh`,
BSF8-SRR station 595113 at ~1 m, two cards (314386, 8007045), blue channel.

### Reception (first attempt)
- Every punch received with hardware CRC OK, RSSI −41…−54 dBm, **zero CRC
  errors** over ~60 frames. Raw bytes decode identically with the reference
  `decode_srr.py` (PASSIVE / station / card / time match wall clock).
- Without ACK the station sends its 3 blue retries (payload byte 11 steps +2
  per blue frame: red frames in between are not seen on blue).
- Conclusion for the BG22: its failure was modem/modulation, not framing.

### RCL finding: do not stop a repeated RX from software
`RCL_Command_stop(rx, RCL_StopType_Hard)` on a `repeated=1` generic RX never
ended the command (status stayed 0x03 Active); a TX submitted after it sat in
Queued forever, and re-submitting RX gave 0x8B (AlreadySubmitted). Working
pattern: in ACK mode `config.repeated = 0` (RX ends by itself after one
packet, `lastCmdDone` ~75 µs after end of packet), submit the TX from the RX
callback, re-arm RX from the main loop. Scan/TX-test slots use
`relHardStopTime` instead of software stops. ACK TX is scheduled with
`RCL_Schedule_AbsTime` relative to the packet timestamp.

### ACK timing — the station has a window, and "ASAP" is too early
ACK frame is byte-identical to the dongle's (`[link][7F 15 00 0D 3F 23][seq][73 60]`).
Sent ASAP (TX command start +1320 µs after sync, first bit on air ~0.43 ms
after the punch ends) it was ignored on every frame. A per-ACK sweep of the TX
start time (`SRR_ACK_SWEEP_US`) gave, using the retry counter to tell
"accepted" (next punch's counter = +1, no red retry) from "retried" (+2):

| TX cmd start after sync (µs) | ACK first bit after end of punch | Station |
|---|---|---|
| 1320 (ASAP), 1550, 1650 | 0.43–0.76 ms | ignored |
| 1750 | ~0.86 ms | marginal (2/4) |
| 1800, 2050, 2300, 2400, 2600, 3200 | 0.9–2.3 ms | **accepted, 100 %** |
| 4000, 5000, 6500 | ≥3.1 ms | ignored |

(punch = 33 B after sync ≈ 1056 µs; TX cmd start → first preamble bit ≈ 170 µs;
ACK air time ≈ 0.7 ms.) The window is therefore ≈ 0.9–3 ms after the end of
the punch, not "≈1 ms" as guessed in `srr-protocol/docs/protocol.md` §6; the
ESP32/CC2500 reference lands inside it only because of its ~0.8 ms IDLE→TX
calibration before `STX`. Default is now `SRR_ACK_SWEEP_US {2400}`.

### Confirmation run (fixed 2400 µs)
8 punches → 8 frames, 8 ACKs, `tx sent=8 fail=0`, counter FA FB FC FD FE FF 01 02
(+1 per punch, so the red retry is suppressed as well). Logs: `/tmp/cc_ack5..7.log`.

### 2026-10-06/07 — TX test as reference source for the BG22

`SRR_TX_TEST=1` now runs without RX (the periodic RX slot never ended, so the
TX never got its gap) and gained `SRR_TX_SWEEP_HZ`; used as a −20…+5 dBm
MSK beacon with 0…±2 MHz carrier offsets for the BG22 receiver diagnostics
(`code/bg22-srr/tools/BENCH_STATUS.md`). TX side verified on the HackRF
earlier via the station-accepted ACKs. Bench: the CC2340 on J5 stopped
answering SWD while still transmitting (last successful flash 00:00; board
power-cycled twice since). Needs a look (3.3 V on the module, reset line,
TC2030 contact) before the next session.

Open / next:
1. TX-side sanity against the SI dongle (`SRR_TX_TEST=1`) when it is connected.
2. Red channel and `SRR_SCAN=1` ACK test; SIAC (`0xB7`) ACK test.
3. Feed the timing result back to `srr-protocol` (open question 13).
4. Hand the decoded punch to the nRF9151 (UART/SPI link) — next design step.
