# Firmware

| Directory | Target hardware | RTOS / Toolchain | Status |
|---|---|---|---|
| [`v2/`](v2/) | `oroc_v2` (`CC2340R5` + `SIM7080G`) | FreeRTOS + TI Arm Clang (`tiarmclang`) | **Working & bench-verified** — SRR RX/ACK, LTE Cat-M1 attach & UDP, BLE terminal, sensors, buzzer, NVS config |
| [`v3/`](v3/) | `oroc_v3` (`CC2340R5` + `A7683E` + `P25Q16H`) | FreeRTOS + TI Arm Clang (`tiarmclang`) | **Build-verified (pending `v3` delivery)** — `A7683E` soft-start load switch & 2.5 s discharge, `P25Q16H` SPI NOR flash, AC-coupled buzzer, factory-trimmed VBAT ADC, full-struct NVS CRC (`CFG_VERSION = 2`) |
| [`v1-eval/cc2340-srr/`](v1-eval/cc2340-srr/) | `oroc_v1` `U3` (`CC2340R5`) | NoRTOS + Arm GCC | First working CC2340R5 SRR RX + ACK proof of concept; ACK window sweep tool |
| [`v1-eval/bg22-srr/`](v1-eval/bg22-srr/) | `oroc_v1` `U7` (`EFR32BG22`) | Bare-metal RAIL + Arm GCC | BG22 bring-up firmware + HackRF SDR capture & SRR signal analyser (`host/sdr_analyze.py`) |
| [`v1-eval/nrf-sleep-test/`](v1-eval/nrf-sleep-test/) | `oroc_v1` `U1` (`nRF9160`) | Zephyr / nRF Connect SDK | Early low-power bring-up test that caught the floating GPS LNA enable on `v1` |

## Getting started (`v2`)

```bash
cd firmware/v2
./tools/setup-env.sh     # installs TI Clang, SysConfig CLI, SimpleLink LPF3 SDK libs, cc2340-bsl
./build.sh
JLINK=1 ./flash.sh       # first flash over Tag-Connect J4 (SWD) to install CCFG
./console.sh             # USB-UART console (or RTT=1 RESET=1 ./console.sh)
./host/ble_term.py       # wireless console over BLE ("oroc")
```

See [`v2/README.md`](v2/README.md) for the complete command reference and
[`v2/tools/BENCH.md`](v2/tools/BENCH.md) for the hardware bring-up logs and
validation checklist.
