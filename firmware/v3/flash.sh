#!/usr/bin/env bash
# Flash oroc_v3 firmware.
#
# Default: ROM serial bootloader over the CH340K USB-UART (cc2340-bsl).
# Requires USB connected and our CCFG already on the device (pin trigger
# DIO23 = ccFLASH, driven by the DTR/RTS auto-reset pair; host/sbl_enter.py
# does the sequence). Fresh modules: JLINK=1 once (see docs/ordering.md,
# "First power-up": no cells, no SIM, flash at once).
#
# History (v2 as built): the ROM bootloader puts a pull-up on its RX pin
# (DIO22) and the bridge could not pull it low through a 10k series R12.
# v3 has R12 = 100R. See tools/BENCH.md.
#
# Both paths erase the whole flash (cc2340-bsl -e is a mass erase and the
# J-Link CC2340R5 loader mass-erases on any download), i.e. the NVS config
# sector at 0x7E000 is lost: re-run `cfg set ...` + `cfg save` afterwards.
#
#   ./flash.sh
#   ./flash.sh path/to/image.hex
#   JLINK=1 ./flash.sh              # SWD via Tag-Connect J4 (TC2030)
#   JLINK=1 ./flash.sh --erase
#   ./flash.sh --reset-only         # reset the MCU through the CH340K lines, no flashing
#   HOLD_MS=600 ./flash.sh          # keep ccFLASH low longer after the reset (default 300 ms)
#
set -euo pipefail
HERE="$(cd "$(dirname "$0")" && pwd)"
cd "${HERE}"
# shellcheck source=tools/env.sh
source tools/env.sh

SPEED="${SPEED:-2000}"
MODE=flash
IMAGE=""
USE_JLINK="${JLINK:-0}"

while [ $# -gt 0 ]; do
	case "$1" in
		--erase) MODE=erase; shift ;;
		--reset-only) MODE=reset; shift ;;
		--jlink) USE_JLINK=1; shift ;;
		-h|--help) sed -n '2,23p' "$0"; exit 0 ;;
		*) IMAGE="$1"; shift ;;
	esac
done
log() { printf 'flash: %s\n' "$*" >&2; }

if [ "${MODE}" = flash ] && [ -z "${IMAGE}" ]; then
	IMAGE="${HERE}/build/oroc_fw.hex"
	[ -f "${IMAGE}" ] || { log "no image - run ./build.sh first"; exit 1; }
fi

# ---------------- J-Link path (v1 board / Tag-Connect) ----------------
if [ "${USE_JLINK}" = "1" ]; then
	CMD="$(mktemp /tmp/jl_oroc.XXXXXX.cmd)"
	trap 'rm -f "${CMD}"' EXIT
	{
		echo "si SWD"
		echo "speed ${SPEED}"
		echo "connect"
		case "${MODE}" in
			erase) echo "erase" ;;
			flash) echo "r"; echo "h"; echo "loadfile ${IMAGE}" ;;
			reset) ;;
		esac
		echo "r"
		echo "g"
		echo "exit"
	} > "${CMD}"

	run_jlink() {
		"${JLINK_DIR}/JLinkExe" -nogui 1 -device "${JLINK_DEVICE}" -if SWD -speed "${SPEED}" \
			-autoconnect 1 -CommandFile "${CMD}" 2>&1
	}
	log "J-Link device=${JLINK_DEVICE} mode=${MODE} image=${IMAGE:-n/a}"
	OUT="$(run_jlink || true)"
	echo "${OUT}" | tr '\r' '\n' | grep -E "Connecting|Cortex-M0|Downloading|Programming|Flash download|Verifying|Erasing|Error|error|FAILED|Failed" | head -30
	if echo "${OUT}" | grep -qiE "Failed to init DAP|Could not connect|Cannot connect|InitTarget\(\) returned with error"; then
		if command -v usbreset >/dev/null 2>&1; then
			log "DAP init failed - usbreset 1366:1069 and retry"
			usbreset 1366:1069 >/dev/null 2>&1 || true
			sleep 3
			OUT="$(run_jlink || true)"
		fi
	fi
	if [ "${MODE}" = flash ]; then
		if echo "${OUT}" | grep -q "Flash download: Bank 0 @ 0x00000000"; then
			log "flashed ${IMAGE}"
			cp -f "${HERE}/build/oroc_fw.out" "${HERE}/build/flashed.out" 2>/dev/null || true
		else
			log "FLASH FAILED"
			echo "${OUT}" >&2
			exit 1
		fi
	fi
	exit 0
fi

# ---------------- USB serial bootloader (cc2340-bsl) ----------------
if [ ! -f "${CC2340_BSL}" ]; then
	log "cc2340-bsl not found at ${CC2340_BSL} — run tools/setup-env.sh or use JLINK=1"
	exit 1
fi
PORT="${PORT:-}"
if [ -z "${PORT}" ]; then
	for p in /dev/ttyUSB0 /dev/ttyUSB1 /dev/ttyACM0; do
		if [ -e "$p" ]; then PORT="$p"; break; fi
	done
fi
[ -n "${PORT}" ] || { log "no serial port — plug USB-C or set PORT="; exit 1; }

BAUD="${BAUD:-230400}"
if [ "${MODE}" = reset ]; then
	python3 "${HERE}/host/sbl_enter.py" "${PORT}" --reset
	exit 0
fi
if [ "${MODE}" = erase ]; then
	log "--erase over USB-SBL is not supported (it would wipe the CCFG bootloader trigger); use JLINK=1 ./flash.sh --erase"
	exit 1
fi
log "USB-SBL port=${PORT} baud=${BAUD} image=${IMAGE}"
# Enter the ROM bootloader: reset with ccFLASH (DIO23) low, both lines flipped
# in one USB request (see host/sbl_enter.py). Needs our CCFG on the device
# (pin trigger DIO23, SBL on DIO20/22) — a fresh RF-star module has to be
# flashed once over SWD (JLINK=1) first.
python3 "${HERE}/host/sbl_enter.py" "${PORT}" ${HOLD_MS:+--hold-ms "${HOLD_MS}"}
# -e erase, -w write, -v verify (cc2340-bsl does not toggle DTR/RTS itself).
if ! python3 "${CC2340_BSL}" -p "${PORT}" -b "${BAUD}" -f -e -w -v "${IMAGE}"; then
	# Leave the board running the app, not parked in the silent ROM bootloader.
	python3 "${HERE}/host/sbl_enter.py" "${PORT}" --reset || true
	log "FLASH FAILED. No sync ACK means the bootloader did not hear us:"
	log "  - our CCFG not on the device yet (fresh module) -> JLINK=1 ./flash.sh"
	log "  - reset released too slowly for the hold time    -> HOLD_MS=600 ./flash.sh   (test: python3 host/sbl_enter.py ${PORT} --hold-ms 600 --check)"
	log "  - wrong PORT, or a charge-only USB cable"
	exit 1
fi
log "flashed ${IMAGE} via ${PORT}"
cp -f "${HERE}/build/oroc_fw.out" "${HERE}/build/flashed.out" 2>/dev/null || true
