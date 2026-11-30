# CC2340R5 SRR radio bring-up (oroc_v1 / U3 RF-BM-2340B1)

Firmware and scripts to program the on-board **CC2340R5** (the second radio
module, not the nRF9160 and not the BG22) and listen for / acknowledge
SPORTident **SRR** punches.

Why this exists: the BG22 port (`../bg22-srr`) never synced on a real
station even though frequency, bit rate, sync word, length and CRC were
re-verified. TI ships a **"Proprietary 250 kbps MSK"** PHY in the SimpleLink
Low Power F3 SDK explicitly for **CC2500 legacy interop** (same 32-bit sync
format, optional "CC2500 compatible" whitening, 8-bit length, CRC-16 0x8005
seed 0xFFFF including the length byte). SRR *is* the CC2500 "250 kBaud MSK"
preset, so the CC2340R5 should receive it with that PHY and no modem tuning.

Protocol reference: [open-orienteering/srr-protocol](https://github.com/open-orienteering/srr-protocol)
(local checkout: `~/IdeaProjects/orientering/srr-protocol`).

## Quick start

```bash
cd code/cc2340-srr
./tools/setup-env.sh    # F3 SDK clone + GCC lib build, SysConfig CLI, toolchain, pylink (~1 GB, once)

# Cable: DK P18/P19 -> TC2030-CTX -> J5 (the CC2340 TagConnect), board on battery,
# nRF9160 held in reset (J3 pin 10 -> pin 9 jumper) exactly as for the BG22 work.
./build.sh              # SysConfig -> ti_radio_config.c, gcc, CCFG CRC patch -> build/srr_cc2340.hex
./flash.sh              # JLinkExe -device CC2340R5 via the DK's J-Link OB
RESET=1 ./console.sh    # RTT from boot
```

Punch a SIAC / BSF8-SRR station. In parallel, if the SI USB dongle is plugged
in, `python3 host/srr_dongle_tail.py` shows the same punches decoded by the
reference receiver (ground truth that the transmitter is live).

Default build = **RX diagnostic**: ACK off, raw dump on, stats every 2 s,
listening on **blue**. Once frames decode:

```bash
SRR_ENABLE_ACK=1 ./build.sh && ./flash.sh        # answer punches, station should stop retrying
SRR_TX_TEST=1 ./build.sh && ./flash.sh           # transmit synthetic 0xB7 punches, watch the dongle
```

## Wiring

| Item | Detail |
|------|--------|
| Target | U3 RF-BM-2340B1 (CC2340R5) → SWD on **J5** (TC2030): `SWDIO`, `SWDCLK`, `ccRESET`, GND, VTref |
| Cable | TC2030-CTX → nRF9151 DK **P19 Debug out** (SELECT grounded by the cable) or **P18 Debug in** |
| Power | Board self-powered; DK does not power the module |
| Shared nets | U3 DIO11–DIO14 = `nrfRX__ccTX`, `nrfTX__ccRX`, `nrfRTS__ccCTS`, `nrfCTS__ccRTS`; DIO23 = `ccFLASH`; DIO18–20 = `COEX0..2` (to BG22). Keep the nRF9160 in reset (J3 pin 10 → 9) so it does not drive the UART lines. |
| Console | RTT over SWD (no board pins used) |

The firmware claims **no GPIO**: the LaunchPad board file is used only for the
RF design (48 MHz XO, same reference design the RF-star module copies). LEDs/UART
of the LaunchPad are not instantiated so DIO14/DIO15 stay free.

## Files

| Path | Purpose |
|------|---------|
| `srr_cc2340.syscfg` | SysConfig script: RCL + custom PHY `msk_250_kbps`, sync `0xD391D391`, whitening off, 8-bit length, CCFG |
| `app/app_radio.c` | RCL generic RX (repeated, PLL kept on) → report; optional ACK TX; RSSI + event stats |
| `app/srr.c/.h` | SRR frame decode/encode, CRC-16/CMS (identical to the BG22 project) |
| `app/main.c` | NoRTOS main loop, RTT retarget of `printf` |
| `third_party/segger/` | SEGGER RTT (BSD licence, from the J-Link package) |
| `lpf3_cc23xx_nortos.lds` | TI's GCC linker script for CC23xx (includes the SysConfig genmap) |
| `Makefile` / `build.sh` | SysConfig → compile → link → `crc_tool patch-image` (CCFG CRCs) → `.hex` |
| `flash.sh` / `console.sh` | JLinkExe flashing (usbreset retry) / pylink RTT console |
| `host/rtt_console.py` | RTT reader that attaches before reset (shared with BG22) |
| `host/srr_dongle_tail.py` | Decode punches from the SI SRR USB dongle (`/dev/ttyUSB0`, 38400) |
| `tools/env.sh` | Tool locations (`TI_SDK_DIR`, `SYSCONFIG_TOOL`, `GCC_ARMCOMPILER`, ...) |
| `tools/setup-env.sh` | One-shot install of SDK, SysConfig, toolchain, SDK libs |

## Build knobs

Firmware (`-D` flags via env, defaults in `app/app_config.h`):

| Env | Default | Effect |
|-----|---------|--------|
| `SRR_ENABLE_ACK` | 0 | answer valid 0xB6/0xB7 punches with the 13-byte ACK on the same channel |
| `SRR_ACK_SWEEP_US` | `{2400}` | ACK TX start, µs after the punch's sync timestamp; a list such as `'{1650,1750,3200,4000}'` is used round-robin (one value per ACK) to probe the station's window. Measured window: 1800–3200 accepted, ≤1650 and ≥4000 ignored |
| `SRR_START_CHANNEL` | 1 | 0 = red 2461.49 MHz, 1 = blue 2471.49 MHz |
| `SRR_SCAN` / `SRR_SCAN_MS` | 0 / 6000 | alternate red/blue while listening |
| `SRR_DUMP_RAW` | 1 | print the raw RX entry bytes |
| `SRR_TX_TEST` / `SRR_TX_PERIOD_MS` / `SRR_TX_ALTERNATE` | 0 / 2000 / 1 | synthetic 0xB7 TX, alternating colours. TX-test builds never start RX (a repeated RX with `relHardStopTime` did not end on the bench), so the board is a pure beacon |
| `SRR_TX_SWEEP_HZ` / `SRR_TX_SWEEP_STEP_HZ` | `{0}` / 250000 | carrier-offset sweep for receiver-tuning diagnostics: frame k goes out at channel + list[k]; the card number encodes the offset, `card = SRR_TX_CARD + 1000·(offset/step + 100)` (e.g. step 50 kHz: 8606707 = 0, 8616707 = +500 kHz). E.g. `SRR_TX_SWEEP_HZ='{0,250000,-250000}'` |
| `SRR_TX_DBM` | 5 | TX power (CC2340R5: −20…+8 dBm) |
| `SRR_DIAG_STATS` / `SRR_DIAG_STATS_MS` | 1 / 2000 | periodic stat line |
| `SRR_BUSY_DBM` | −85 | RSSI threshold for the `busy=` counter |

PHY (patched into the `.syscfg`): `SRR_SYNC=0x...` (sync word),
`SRR_WHITENING=Disabled|PN9`. Changing these regenerates `build/syscfg/`.

### Stat line

```
[BLUE] stat RX rssi=-98 max=-61 busy=3/18234 rx_ok=3 crc_err=0 ign=0 full=0 cmd_done=0 rx=3 (tot rx=3 ok=3 nok=0 st=0x00)
```

`rssi` = instantaneous, `max`/`busy` = peak and number of polls above
`SRR_BUSY_DBM` since the last line (RF energy present at all?), `rx_ok`/`crc_err`
= packet engine results since the last line (`crc_err` > 0 with `rx_ok` = 0
means sync + length work but CRC/bit order differ), `cmd_done` = RX command
ends (0 while listening without ACK; one per packet in ACK mode, where the RX
command is `repeated=0`), `st` = last RX command end status. With
`SRR_ENABLE_ACK=1` each ACK also prints its timeline:
`ACK: sched=2400 pkt_ts+1129 us cb, +1177 us submit (rc=0 st=0x01), +2419 us tx start, +3292 us tx done`.

## Toolchain notes

- SDK: TI's GitHub mirror of SimpleLink Low Power F3 SDK `lpf3-9.21.00.36_LTS`
  (`~/ti/simplelink-lowpower-f3-sdk`). It ships without prebuilt libraries;
  `setup-env.sh` builds only the `*_cc23x0r5` targets with GCC (the full `make`
  also tries cc23x1r10 and fails on a missing header in the GitHub distribution).
- SysConfig 1.26.3 standalone CLI (`~/ti/sysconfig_1.26.3/sysconfig_cli.sh`),
  installed unattended from TI's direct-download URL.
- Compiler: any recent `arm-none-eabi-gcc` (tested 14.2 from the Silicon Labs
  slt store; TI validates 12.3). TI clang is not needed.
- `tools/common/crc_tool/crc_tool` patches the CCFG CRC fields in the ELF after
  linking; without it the ROM boot loader rejects the image.
- J-Link V9.24a knows `CC2340R5`; the Nordic DK's J-Link OB flashes it.

## Status

**Working (2026-10-05):** receives BSF8-SRR punches on blue with hardware CRC OK
and no errors; with `SRR_ENABLE_ACK=1` the station accepts the ACK on the
first frame (one frame per punch, no red retry). The ACK must start ~0.9–3 ms
*after* the punch ends — an immediate ACK is ignored — see
`tools/BENCH_STATUS.md` for the measurements and the RCL pitfalls
(never `RCL_Command_stop` a repeated RX; use `repeated=0` + `AbsTime` TX).
