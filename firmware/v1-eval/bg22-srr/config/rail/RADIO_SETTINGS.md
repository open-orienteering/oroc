# SRR radio settings for EFR32BG22

The PHY is defined in [`radio_settings.radioconf`](radio_settings.radioconf) and
compiled by **slc-cli's radio configurator** during `build.sh` into
`build/slc/autogen/rail_config.c`. No Simplicity Studio needed. The
configurator log ends up in `build/slc/autogen/radioconf_generation_log.json`.

Target: EFR32BG22C224F512GM32 (RF-star RF-BM-BG22A3, 38.4 MHz crystal),
Base profile, `part_family="lynx"`.

| Parameter | Value | CC2500 register origin |
|-----------|-------|------------------------|
| Modulation | MSK, 250 kbit/s, deviation 62.5 kHz, no shaping | `MDMCFG2=0x73`, `MDMCFG4/3` |
| Red channel (index 0) | 2 461 490 914 Hz | `FREQ=0x5D44EC`, `CHANNR=0x92` |
| Blue channel (index 1) | 2 471 488 474 Hz | `CHANNR=0xBA` |
| Preamble | `10` x 16 = 32 bits (`0xAA` x 4) | `MDMCFG1 NUM_PREAMBLE=010` |
| Sync word | 32 bits `0xD391D391` | `SYNC=0xD391`, `SYNC_MODE=011` sends it twice |
| Length | 8-bit header = payload length excl. CRC, max 41 | `PKTCTRL0=0x05`, `PKTLEN=0x29` |
| CRC | CRC_16 (x16+x15+x2+1 = 0x8005), seed 0xFFFF, MSB first, over length+payload | `PKTCTRL0 CRC_EN` |
| Whitening / FEC / Manchester | off | |
| Crystal tolerance | rx 40 ppm / tx 20 ppm (sets RX bandwidth ~378 kHz) | dongle used 541 kHz |

Verified by the configurator log (2026-09-21): preamble `1010...`, sync
`11010011100100011101001110010001` (= D3 91 D3 91), baudrate 250000, both
channels result code 0.

## Data layout seen by the application

- RX: `[LEN][payload…]`, CRC stripped, `RAIL_RxPacketDetails_t.crcPassed` tells the result.
- TX: write `[LEN][payload…]`, the packet engine appends the CRC.

## Tuning knobs if reception is marginal

- `rx_xtal_error_ppm`: raise to 60–80 to widen the RX filter (cheaper CC2500
  transmitters drift; the open-source ESP32 receiver needed 812 kHz).
- `preamble_length`: lower to 16 if the SIAC's preamble is partly eaten by AGC.
