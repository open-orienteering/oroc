# Bench status

## 2026-09-21 — firmware running on the BG22

| Step | Result |
|------|--------|
| Host CRC/protocol tests | PASS |
| nRF9160 neutralised | held in reset (J3 pin 10 -> pin 9) |
| SWD routing DK P19 -> TC2030-CTX -> J6 | OK (detach test; CTX grounds SELECT) |
| BG22 identified | DPIDR 0x6BA02477, SE fw v1.2.12, Commander: BG22C224F512GM32 rev A2 |
| Factory debug lock | removed with `host/dci.py erase-device` |
| Toolchain | SLT: slc-cli 6.0.25, gcc 14.2, commander 1.25; Simplicity SDK v2025.6.2 |
| Radio configurator | red/blue result 0; sync D3 91 D3 91, 250 kbaud MSK |
| `build.sh` | 57 kB image, RAM fits (32 kB) |
| `flash.sh` (JLinkExe via Nordic OB) | PASS, verified |
| Boot / RAIL init / RX start | PASS (RTT banner, `SRR radio: ch=RED`) |
| RX idle on red, CRC ignored, 25 s | no false packets |
| TX test (`SRR_TX_TEST=1`) | 25 B frame every 2 s, all `TX_PACKET_SENT` |

## 2026-10-05 — air-interface tests against real SRR hardware: NO interop yet

Ground truth: SI SRR USB dongle (`host/srr_dongle_tail.py`) decodes every punch
of the BSF8-SRR station (card 8007045, station 61), so the transmitter is fine.

| Test | Result |
|------|--------|
| BG22 RX, MSK/TRECS, auto BW 863 k, red+blue, CRC ignored | no sync, no frames |
| BG22 RX, MSK/LEGACY, 540 k, MAP0 and MAP1 | no sync |
| BG22 RX scan (`SRR_SCAN=1`): fsk250 ±1 MHz, fsk250 540 k, fsk125 812 k, msk 1.2 MHz, msk/TRECS, fsk62 300 k — blue and red, ~25 dongle-confirmed punches, dongle unplugged for the last run (6 frames/punch) | **0 sync, 0 correlated timing detects** on every variant |
| BG22 TX test -> SI dongle: MSK MAP0/MAP1 × diff enc DISABLED/RR0/RE0, radio CRC and software CRC | dongle decodes **nothing** (BG22 `sent#` climbing) |
| RSSI polling (`max`/`busy` in stat line) | 2.4 GHz band is Wi-Fi/BT-busy (red −45 dBm); punch frames at ~1 m are ≤ −50 dBm and do not stand out |

Interpretation: frequency table (FREQ 0x5D44EC + CHANNR 146/186), bit rate, sync
word bit order, length byte and CRC-16/CMS were re-verified; what is left is the
**modulation itself**. The CC2500 datasheet: MSK "phase shift with constant
transition time" over `DEVIATN` fraction of the symbol (SRR: 2/8), only
`DEVIATION_M=7` is standard-shaped MSK, and CC2500 MSK "inverts sync word and
data compared to signal generators". TI's own E2E answer on CC1200<->CC1101 MSK:
interop only with transition setting 6 or 7. The SRR air format was never
SDR-verified (derived from CC2500 registers), so the actual on-air coding of
the stepped-phase signal is the open question.

Bench notes:
* Nordic DK J-Link OB wedges after a killed RTT session ("Failed to init DAP",
  `InitTarget() returned -1`); `usbreset 1366:1069` fixes it (console.sh does this
  automatically now). VTref=3.3 V on the DK is the DK's own supply, not the board.
* The board also really stops answering SWD after ~6–15 min on a fresh CR123 and
  "eats batteries" — something draws far more than the BG22's ~9 mA. Unresolved.

(2026-10-07) Board currently flashed with the **BLE RX test build**
(`SRR_BLE_TEST=1`, CTUNE 83); `config/rail/radio_settings.radioconf` is the v2
PHY with the `blue_grid` diagnostic channels.

## 2026-10-06/07 — HackRF: TX verified, receiver chain verified (BLE), SRR RX PHY broken

Setup: HackRF (`host/sdr_capture.sh`, `host/sdr_analyze.py`), CC2340 (U3, same
PCB) as a known-good SRR transmitter — its PHY is accepted by the station
(see `code/cc2340-srr/tools/BENCH_STATUS.md`) — and the BG22 as RX.

| Test | Result |
|------|--------|
| Station punches on HackRF | 250 kBaud MSK h=0.50, 1 = lower tone (MAP1), `D391D391`, CRC OK; carrier +23…25 kHz; 3 blue frames per punch at t, +235 ms, +354 ms |
| BG22 `SRR_TX_TEST=1` on HackRF | same modulation, same polarity, 25 B frames decode, CRC OK. Carrier −74.6 kHz at CTUNE 140 (default, no MFG token on the bare module), −45.7 kHz at 120, +38.4 kHz at 75 → ≈1.7 kHz/step, **CTUNE 83 ≈ station** |
| BG22 RX, CTUNE 83, LEGACY 540 k, station punches | 0 sync |
| BG22 RX vs CC2340 TX (+5 → −20 dBm, 0 / ±100 k / ±250 k … ±2 MHz), LEGACY/TRECS, 540 k/1.2 M, FSK2 models, MAP0/MAP1, v1 radioconf | 0 sync. RSSI follows the signal (−11 dBm at +5 dBm TX), LEGACY gives one timing detect per *bit*, TRECS none |
| TRECS + auto bandwidth (v1 inputs) | radio configurator crashes (`EXPSYNCLEN`=290 > 8 bit) |
| v2 radioconf (Silabs lynx 2.4 GHz PHY inputs: 0 ppm + AFC, IF 1.37 MHz, explicit AGC/timing), blue, vs CC2340 ±2 MHz / 50 kHz sweep | 0 sync. Timing detects only in a narrow band at a **fixed offset from the tuned channel, never on-channel** (grid scan `SRR_SCAN=1`, 21 channels × 16 s, MAP1 and MAP0 identical) |
| `SRR_BLE_TEST=1` (RAIL built-in BLE 1M Viterbi, adv ch 37) | **123 packets / 25 s, CRC OK, −71…−102 dBm** |

Conclusion: chip, module, antenna, HFXO and RAIL init are fine (BLE), our TX
PHY is right (HackRF), but the *receive* side of the configurator-generated
Base-profile PHY demodulates at the wrong frequency: the analog LO/IF and the
digital down-mixer do not line up, so an on-channel signal never reaches the
demodulator while a signal a fixed offset away does. Cause not yet located
(generated `MODEM_DIGMIXCTRL`/`SYNTH_IFFREQ`/decimation chain vs. how RAIL
applies `phyInfo`). Register decoder for `rail_config.c`: the xG22 register
model lives in `efr32_multiphy_configurator/host_py_rm_studio_internal/full/efr32xg22/revA0/`.

Bench: the board stops answering SWD ~10 min after each power cycle (DAP init
fails, VTref fine) — power cycle, flash, run within that window. The CC2340 on
J5 stopped answering SWD during the night while still transmitting.

Dual-channel HackRF capture (`sdr_capture.sh both`, station only, 2 punches):
complete retry schedule blue 0 / red +34 / blue +237 / red +279 / blue +357 /
red +523 ms, identical for both punches to ±2 ms, transmission counter +1 per
frame across colours. The red channel carried a Wi‑Fi beacon every 102.4 ms
(2.7 ms, −35 dBFS) — a receiver on red will see this constantly. Written into
the srr-protocol repo (§6, open question 1).

## Next

0. Decisive PHY test (30 min bench): put Silabs' datasheet PHY
   `PHY_Datasheet_2450M_2GFSK_250Kbps_125K` inputs (unmodified, GFSK 250 k /
   125 k, 16-bit sync `0xF68D`) into a Base radioconf, build the CC2340 TX test
   with the same PHY (RCL generic FSK can do it), check whether the BG22
   receives *anything* generated by the Base profile on this SDK (2025.6.2).
   Then, with the SWD window, dump the live MODEM/SYNTH registers under the BLE
   PHY and under ours (radio clock domain must be on; plain `mem32 0xA8014000`
   read zeros) and diff `DIGMIXCTRL`, `SYNTH_IFFREQ`, `CF`, `SRCCHF`.
1. HackRF capture of a punch: `host/sdr_capture.sh blue 10` then
   `host/sdr_analyze.py` (ready, self-tested on synthetic textbook / stepped /
   OQPSK frames). It reports modulation shape, preamble type and which coding
   hypothesis yields `D391D391`+`siok`+CRC OK — that maps 1:1 onto the radioconf
   knobs. Alternative without SDR: ESP32+CC2500 reference receiver with
   `DUMP_RAW_PACKETS` and CRC auto-flush off, pointed at the BG22 `SRR_TX_TEST=1`
   build.
2. CC2340R5 (RF-BM-234081, U3) as alternative: same GFSK-class PHY as the BG22
   (RCL "generic FSK": 2-GFSK, programmable deviation/shaping, 32-bit sync, length
   byte). It would hit the same question, so do the capture first; the TI port
   is then a matter of entering the *known* coding, not of more guessing.
3. If the capture shows something no GFSK/MSK PHY can express (e.g. QPSK-like
   0/180° steps), SRR needs a CC25xx-class radio on the next PCB revision.

## Original plan (still valid once frames are received)

1. `RESET=1 ./console.sh`, punch a SIAC at a beacon control / punch a BSF8-SRR.
   Expect `RAW ...: 73 69 6F 6B ...` lines and `PASSIVE`/`ACTIVE` decodes,
   ~6 retries per punch (blue/red alternating -> only the red ones are seen).
2. `SRR_IGNORE_CRC_ERRORS=0 ./build.sh && ./flash.sh`: same frames must still
   arrive with `hw_crc=OK`. If they vanish, the CRC config differs -> compare
   `sw_crc` in the diagnostic log against the CC2500 CRC.
3. `SRR_ENABLE_ACK=1 SRR_IGNORE_CRC_ERRORS=0 ./build.sh && ./flash.sh`: a punch
   should now appear once (transmitter stops retrying) with ` ACKED`.
4. Optional: `SRR_TX_TEST=1 ./build.sh && ./flash.sh` and watch the ESP32/CC2500
   receiver (`DUMP_RAW_PACKETS`) or the SI dongle for card 8506707.
5. If RX is marginal: raise `rx_xtal_error_ppm` in the radioconf (see
   RADIO_SETTINGS.md) and `./build.sh --regen`.
