#!/usr/bin/env bash
# Flash CC2340R5 firmware to U3 via SWD (J5, TC2030) using JLinkExe.
#
# Probe: nRF9151 DK J-Link OB (P18 "Debug out" -> TC2030-CTX -> J5), the same
# path as the BG22 project. The DK's VTref is its own 3.3 V, the board must be
# powered by its battery. After a killed RTT session the OB sometimes wedges
# ("Failed to init DAP"): the script retries once after `usbreset 1366:1069`.
#
# Usage:
#   ./build.sh && ./flash.sh
#   ./flash.sh --erase                 # chip erase only
#   ./flash.sh path/to/image.hex       # explicit image
#   ./flash.sh --reset-only            # just reset the target
#
# Env: JLINK_DEVICE=CC2340R5  SPEED=2000 (kHz)
set -euo pipefail
HERE="$(cd "$(dirname "$0")" && pwd)"
cd "${HERE}"
# shellcheck source=tools/env.sh
source tools/env.sh

SPEED="${SPEED:-2000}"
MODE=flash
IMAGE=""
while [ $# -gt 0 ]; do
	case "$1" in
		--erase) MODE=erase; shift ;;
		--reset-only) MODE=reset; shift ;;
		-h|--help) sed -n '2,16p' "$0"; exit 0 ;;
		*) IMAGE="$1"; shift ;;
	esac
done
log() { printf 'flash: %s\n' "$*" >&2; }

if [ "${MODE}" = flash ] && [ -z "${IMAGE}" ]; then
	IMAGE="${HERE}/build/srr_cc2340.hex"
	[ -f "${IMAGE}" ] || { log "no image - run ./build.sh first"; exit 1; }
fi

CMD="$(mktemp /tmp/jl_cc2340.XXXXXX.cmd)"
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

log "device=${JLINK_DEVICE} mode=${MODE} image=${IMAGE:-n/a}"
OUT="$(run_jlink || true)"
echo "${OUT}" | tr '\r' '\n' | grep -E "Connecting|Cortex-M0|Downloading|Programming|Flash download|Verifying|Erasing|Error|error|FAILED|Failed" | head -30

if echo "${OUT}" | grep -qiE "Failed to init DAP|Could not connect|Cannot connect|InitTarget\(\) returned with error|Failed to open DLL"; then
	if command -v usbreset >/dev/null 2>&1; then
		log "DAP init failed - resetting the J-Link OB (usbreset 1366:1069) and retrying"
		usbreset 1366:1069 >/dev/null 2>&1 || true
		sleep 3
		OUT="$(run_jlink || true)"
		echo "${OUT}" | grep -E "Connecting|Downloading|Verifying|O.K.|Erasing|Reset|Error|error|FAILED|Failed" | head -20
	fi
fi

if [ "${MODE}" = flash ]; then
	# "O.K." alone is not enough: J-Link has been seen erasing bank 0 without
	# programming it (device then sits in the ROM bootloader, PC=0x0F00xxxx).
	if echo "${OUT}" | grep -q "Flash download: Bank 0 @ 0x00000000"; then
		log "flashed ${IMAGE}"
		cp -f "${HERE}/build/srr_cc2340.out" "${HERE}/build/flashed.out" 2>/dev/null || true
	else
		log "FLASH FAILED - full J-Link output:"
		echo "${OUT}" >&2
		exit 1
	fi
fi
