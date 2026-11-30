#!/usr/bin/env bash
# Flash merged.hex from ./build using JLinkExe directly.
#
#   ./build.sh && ./flash.sh
#
# Uses JLinkExe instead of nrfutil because nrfutil's recover has a bug on this
# chip — it falsely reports "Application core access port is protected" and
# never actually issues the CTRL-AP ERASEALL command, so recover loops forever.
# JLinkExe talks to the chip via the same J-Link probe but doesn't have this
# issue, and JLinkExe's "erase" command works as expected (just erases internal
# flash; AP-Protect handling is automatic for nRF91).
#
# Env overrides:
#   DEVICE=nRF9160_xxAA              # J-Link device name
#   SPEED=4000                       # SWD clock (kHz)
#   EXPECTED_CHIP_PART=0x9160        # FICR.INFO.PART value; abort if mismatch
#   FLASH_SKIP_CHIP_CHECK=1          # skip chip identification check
#
# The chip identity check reads FICR.INFO.PART (0x00FF0140) and ensures the
# value matches EXPECTED_CHIP_PART (0x9160 = nRF9160, 0x9151 = nRF9151, ...).
# This protects against accidentally flashing the DK's on-board chip when SWD
# routing isn't what you expect.

set -euo pipefail
HERE="$(cd "$(dirname "$0")" && pwd)"
NRF_SCRIPT_DIR="${HERE}"

DEVICE="${DEVICE:-nRF9160_xxAA}"
SPEED="${SPEED:-4000}"
EXPECTED_CHIP_PART="${EXPECTED_CHIP_PART:-0x9160}"

BUILD_DIR="${HERE}/build"
MERGED_HEX="${BUILD_DIR}/merged.hex"

if [ ! -f "${MERGED_HEX}" ]; then
	echo "flash.sh: missing ${MERGED_HEX} — run ./build.sh first." >&2
	exit 1
fi

if ! command -v JLinkExe >/dev/null 2>&1; then
	echo "flash.sh: JLinkExe not on PATH. Install Segger J-Link software." >&2
	exit 1
fi

# Read FICR.INFO.PART to verify we're talking to the expected chip.
check_target_chip() {
	if [ -n "${FLASH_SKIP_CHIP_CHECK:-}" ]; then
		return 0
	fi

	local cmdfile out part_hex part_dec expected_dec
	cmdfile="$(mktemp -t oroc-id.XXXXXX)"
	cat >"${cmdfile}" <<'EOF'
connect
mem32 0x00FF0140 1
exit
EOF
	out="$(timeout 10 JLinkExe -device "${DEVICE}" -if SWD -speed "${SPEED}" \
		-autoconnect 1 -CommandFile "${cmdfile}" 2>&1 || true)"
	rm -f "${cmdfile}"

	part_hex="$(printf '%s\n' "${out}" | { grep -oE '00FF0140 = [0-9A-Fa-f]+' || true; } | head -n1 | awk '{print $3}')"

	if [ -z "${part_hex}" ]; then
		echo "flash.sh: could not read FICR.INFO.PART from target." >&2
		echo "  JLinkExe output (last 20 lines):" >&2
		printf '    %s\n' "$(printf '%s' "${out}" | tail -n 20)" >&2
		echo "  Refusing to flash — could not confirm target identity." >&2
		echo "  Override: FLASH_SKIP_CHIP_CHECK=1 ./flash.sh" >&2
		exit 1
	fi

	# Normalise to decimal for portable comparison.
	part_dec="$((0x${part_hex}))"
	expected_dec="$((EXPECTED_CHIP_PART))"

	if [ "${part_dec}" -ne "${expected_dec}" ]; then
		printf 'flash.sh: target FICR.INFO.PART = 0x%X, expected 0x%X.\n' \
			"${part_dec}" "${expected_dec}" >&2
		echo "  Probably talking to the wrong chip (e.g. DK's on-board nRF9151)." >&2
		echo "  Check Debug OUT routing / SELECT pin / cable orientation." >&2
		echo "  Override: EXPECTED_CHIP_PART=any FLASH_SKIP_CHIP_CHECK=1 ./flash.sh" >&2
		exit 1
	fi

	printf 'flash.sh: target FICR.INFO.PART = 0x%X (ok)\n' "${part_dec}" >&2
}

check_target_chip

CMDFILE="$(mktemp -t oroc-flash.XXXXXX)"
trap 'rm -f "${CMDFILE}"' EXIT

cat >"${CMDFILE}" <<EOF
connect
erase
loadfile ${MERGED_HEX}
r
g
exit
EOF

echo "flash.sh: flashing ${MERGED_HEX} via JLinkExe -device ${DEVICE}" >&2

JLinkExe -device "${DEVICE}" -if SWD -speed "${SPEED}" -autoconnect 1 \
	-CommandFile "${CMDFILE}"
