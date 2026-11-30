#!/usr/bin/env bash
# Flash BG22 firmware to U7 via SWD (J6).
#
# Verified path (2026-09-21): nRF9151 DK J-Link OB + JLinkExe with
#   -device EFR32BG22C224F512GM32. The OB accepts the Silabs part once the
#   module's factory debug lock has been removed (host/dci.py erase-device).
#   pyOCD's J-Link backend cannot write DP registers through this OB (DLL error
#   -2), so pyOCD is only used for non-J-Link probes (CMSIS-DAP / Pi Debug Probe).
#
# Usage:
#   ./build.sh && ./flash.sh
#   ./flash.sh --erase                 # chip erase only
#   ./flash.sh path/to/image.hex       # explicit image (.hex/.s37/.bin@0)
#   ./flash.sh --pyocd image.hex       # force pyOCD (CMSIS-DAP probes)
#
# Env:
#   JLINK_DEVICE=EFR32BG22C224F512GM32
#   PYOCD_TARGET=efr32bg22c224f512gm32
#   SPEED=2000                         # kHz

set -euo pipefail

HERE="$(cd "$(dirname "$0")" && pwd)"
JLINK_DEVICE="${JLINK_DEVICE:-EFR32BG22C224F512GM32}"
TARGET="${PYOCD_TARGET:-efr32bg22c224f512gm32}"
SPEED="${SPEED:-2000}"          # kHz (JLinkExe -speed)
PYOCD_FREQ="$((SPEED * 1000))"  # Hz (pyocd -f)
ERASE_ONLY=0
FORCE_PYOCD=0
IMAGE=""

while [ $# -gt 0 ]; do
	case "$1" in
		--erase) ERASE_ONLY=1; shift ;;
		--pyocd) FORCE_PYOCD=1; shift ;;
		-h|--help) sed -n '2,20p' "$0"; exit 0 ;;
		*) IMAGE="$1"; shift ;;
	esac
done

log() { printf 'flash: %s\n' "$*" >&2; }

if [ "${ERASE_ONLY}" -eq 0 ] && [ -z "${IMAGE}" ]; then
	for cand in "${HERE}/build/srr_bg22.hex" "${HERE}/build/srr_bg22.s37"; do
		[ -f "${cand}" ] && IMAGE="${cand}" && break
	done
	if [ -z "${IMAGE}" ]; then
		log "no image — run ./build.sh first (needs slc + rail_config)"
		[ -f "${HERE}/build/NO_FIRMWARE" ] && log "build marked NO_FIRMWARE (SDK/slc missing)"
		exit 1
	fi
fi

# Sanity: is the part still debug-locked? (AHB-AP disabled -> JLink cannot connect)
check_unlocked() {
	if [ -x "$(command -v python3)" ] && [ -f "${HERE}/host/dci.py" ]; then
		local st
		st="$(timeout 30 python3 "${HERE}/host/dci.py" --freq "${PYOCD_FREQ}" status </dev/null 2>/dev/null | grep 'debug lock' || true)"
		if printf '%s' "${st}" | grep -q 'DEBUG_LOCK(hw)=1'; then
			log "BG22 is debug-locked: ${st}"
			log "run: python3 host/dci.py erase-device   (then power-cycle SW1)"
			exit 1
		fi
	fi
}

flash_jlink() {
	CMDFILE="$(mktemp -t bg22-flash.XXXXXX)"
	trap 'rm -f "${CMDFILE}"' EXIT
	{
		echo "connect"
		if [ "${ERASE_ONLY}" -eq 1 ]; then
			echo "erase"
		else
			case "${IMAGE}" in
				*.bin) echo "loadbin ${IMAGE} 0x0" ;;
				*)     echo "loadfile ${IMAGE}" ;;
			esac
			echo "r"
			echo "g"
		fi
		echo "exit"
	} >"${CMDFILE}"
	log "JLinkExe -device ${JLINK_DEVICE} $( [ "${ERASE_ONLY}" -eq 1 ] && echo erase || echo "loadfile ${IMAGE}")"
	local out rc=0
	out="$(timeout 120 JLinkExe -nogui 1 -device "${JLINK_DEVICE}" -if SWD -speed "${SPEED}" \
		-autoconnect 1 -CommandFile "${CMDFILE}" 2>&1)" || rc=$?
	printf '%s\n' "${out}" | grep -E 'Erasing|Programming|Verifying|O\.K\.|Verify successful|Error|Failed|Cannot connect|Could not' || true
	if printf '%s' "${out}" | grep -qE 'Error|Failed|Cannot connect|Could not connect'; then
		log "JLinkExe reported an error (full output below)"
		printf '%s\n' "${out}" | tail -n 40 >&2
		return 1
	fi
	if [ "${ERASE_ONLY}" -eq 0 ] && ! printf '%s' "${out}" | grep -q 'O.K.'; then
		log "no O.K. from loadfile — check output"
		printf '%s\n' "${out}" | tail -n 40 >&2
		return 1
	fi
	return 0
}

flash_pyocd() {
	if [ "${ERASE_ONLY}" -eq 1 ]; then
		pyocd erase -t "${TARGET}" -f "${PYOCD_FREQ}" --chip
	else
		pyocd flash -t "${TARGET}" -f "${PYOCD_FREQ}" "${IMAGE}"
	fi
}

if [ "${FORCE_PYOCD}" -eq 0 ] && command -v JLinkExe >/dev/null 2>&1; then
	check_unlocked
	flash_jlink
	# Snapshot the ELF that matches what is now in flash (console.sh uses it for the RTT address)
	if [ "${ERASE_ONLY}" -eq 0 ] && [ "${IMAGE}" = "${HERE}/build/srr_bg22.hex" ] && [ -f "${HERE}/build/srr_bg22.out" ]; then
		cp "${HERE}/build/srr_bg22.out" "${HERE}/build/flashed.out"
	fi
	log "done (JLinkExe). Console: RESET=1 ./console.sh"
	exit 0
fi

if command -v pyocd >/dev/null 2>&1; then
	log "using pyOCD (${TARGET})"
	flash_pyocd
	exit 0
fi

log "neither JLinkExe nor pyocd found — run ./tools/setup-env.sh"
exit 1
