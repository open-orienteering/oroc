#!/usr/bin/env bash
# Erase the on-board nRF9160 (U1) so its GPIOs float and cannot fight the BG22
# (shared nets: bgRESET, bgFLASH/PC03, UART + RTS/CTS).
#
# Wiring for this script ONLY:
#   10-pin ribbon 1:1 from DK P19 (Debug out) to oroc J3, board powered.
#   Correct orientation is the one where J-Link/pyOCD sees an AP map
#   (AHB-AP 0x84770001, CTRL-AP 0x12880000 ...). Rotated 180 deg = nothing.
#
# Strategy:
#   1. pyOCD (preferred): read FICR.INFO.PART to confirm nRF9160 (0x9160; the
#      DK's own SiP reads 0x9151). If the core is unreachable (APPROTECT or
#      asleep) a locked nRF9160 and a locked nRF9151 are indistinguishable over
#      SWD (same DP TARGETID family), so the script runs a DETACH TEST: with
#      oroc unplugged the probe must see no target. Only then it does a CTRL-AP
#      ERASEALL (Nordic nWP-027), which works regardless of core state.
#   2. JLinkExe (fallback when pyOCD is missing, or with --jlink).
#
# Usage:
#   ./tools/nrf-neutralise.sh            # auto
#   ./tools/nrf-neutralise.sh --yes      # don't ask for the final confirmation
#   ./tools/nrf-neutralise.sh --ctrlap   # skip FICR read, detach test + ERASEALL
#   ./tools/nrf-neutralise.sh --jlink    # legacy JLinkExe path
#   SKIP_DETACH_TEST=1 ...               # dangerous: skip the detach test
#
# After this, move the cable to J6 for BG22 work.

set -euo pipefail

DEVICE="${DEVICE:-nRF9160_xxAA}"
PYOCD_NRF_TARGET="${PYOCD_NRF_TARGET:-nrf91}"
SPEED="${SPEED:-4000}"          # kHz (JLinkExe -speed)
PYOCD_FREQ="$((SPEED * 1000))"  # Hz (pyocd -f)
EXPECTED_CHIP_PART="${EXPECTED_CHIP_PART:-0x9160}"

YES=0
FORCE_CTRLAP=0
USE_JLINK=0
for a in "$@"; do
	case "$a" in
		--yes|-y) YES=1 ;;
		--ctrlap) FORCE_CTRLAP=1 ;;
		--jlink) USE_JLINK=1 ;;
		-h|--help) sed -n '2,24p' "$0"; exit 0 ;;
		*) echo "unknown option: $a" >&2; exit 2 ;;
	esac
done

log() { printf 'nrf-neutralise: %s\n' "$*" >&2; }

confirm_or_die() {
	if [ "${YES}" -eq 1 ]; then
		return 0
	fi
	printf 'nrf-neutralise: %s [y/N] ' "$1" >&2
	read -r ans
	case "${ans}" in
		y|Y|yes|YES) return 0 ;;
		*) log "aborted"; exit 1 ;;
	esac
}

part_matches() {
	# $1 = hex string (with or without 0x); returns 0 if == EXPECTED_CHIP_PART
	local v="$1"
	v="${v#0x}"
	v="${v#0X}"
	[ -n "${v}" ] || return 1
	[ "$((0x${v}))" -eq "$((EXPECTED_CHIP_PART))" ]
}

# ---------------------------------------------------------------------------
# Detach test: the only reliable way to prove the OB is routed to the external
# board and not to the DK's own SiP. With oroc unplugged, the probe must see
# NO target. If it still sees one, P19 pin 3 (SELECT) is not grounded.
# ---------------------------------------------------------------------------
bus_has_target() {
	local out
	set +e
	out="$(timeout 30 pyocd cmd -t "${PYOCD_NRF_TARGET}" -f "${PYOCD_FREQ}" \
		-O auto_unlock=false -c 'readdp 0x24' 2>&1)"
	set -e
	printf '%s\n' "${out}" | grep -qiE 'DP register 0x24 = 0x[0-9a-f]{8}'
}

detach_test() {
	if [ "${SKIP_DETACH_TEST:-0}" = "1" ]; then
		log "SKIP_DETACH_TEST=1 -- skipping (you accept the risk of erasing the DK's SiP)"
		return 0
	fi
	log "DETACH TEST: unplug the ribbon from oroc J3 (leave the DK end in P19),"
	printf 'nrf-neutralise: then press Enter... ' >&2
	read -r _
	if bus_has_target; then
		log "A target is STILL visible with oroc disconnected."
		log "=> The J-Link OB is talking to the DK's own nRF9151, not to oroc."
		log "   Fix: use P19 (Debug out), and make sure P19 pin 3 (SELECT) is"
		log "   tied to GND through the cable (add a wire P19 pin 3 -> GND if needed)."
		log "   Check with a multimeter, DK unpowered: continuity P19 pin 3 <-> oroc GND."
		log "Refusing to erase."
		exit 1
	fi
	log "good: no target visible without oroc -> OB is in external mode"
	log "Plug the ribbon back into oroc J3 (same orientation as before),"
	printf 'nrf-neutralise: then press Enter... ' >&2
	read -r _
	if ! bus_has_target; then
		log "no target visible with oroc connected either -- check orientation/power"
		exit 1
	fi
	log "target visible only when oroc is connected -> this is the oroc nRF9160"
}

# ---------------------------------------------------------------------------
# pyOCD path
# ---------------------------------------------------------------------------
pyocd_path() {
	local out part

	if [ "${FORCE_CTRLAP}" -eq 0 ]; then
		log "pyOCD: reading FICR.INFO.PART (0x00FF0140) as ${PYOCD_NRF_TARGET}"
		set +e
		out="$(timeout 40 pyocd cmd -t "${PYOCD_NRF_TARGET}" -f "${PYOCD_FREQ}" \
			-O auto_unlock=false \
			-c 'read32 0x00FF0140' 2>&1)"
		set -e
		printf '%s\n' "${out}" | tail -n 15 >&2

		# pyocd prints e.g. "00ff0140:  00009160    |...|"
		part="$(printf '%s\n' "${out}" | grep -iE '^0*ff0140:' | awk '{print $2}' | head -n1 || true)"
		if [ -n "${part}" ]; then
			if part_matches "${part}"; then
				log "FICR.INFO.PART=0x${part} -> nRF9160 confirmed, core reachable"
				confirm_or_die "Erase the nRF9160 on oroc now?"
				log "erasing via pyOCD mass erase (CTRL-AP ERASEALL)"
				pyocd erase -t "${PYOCD_NRF_TARGET}" -f "${PYOCD_FREQ}" --mass
				return 0
			fi
			log "FICR.INFO.PART=0x${part}, expected ${EXPECTED_CHIP_PART} -- WRONG CHIP, aborting"
			log "(0x9151 = the DK's own nRF9151: P19 SELECT not routed to external target)"
			exit 1
		fi

		# Distinguish "no core access" from tooling / probe problems.
		if printf '%s' "${out}" | grep -qiE 'No available debug probes|Given speed|usage:|No such option|unrecognized'; then
			log "pyOCD did not reach the target at all (probe/option problem) -- not erasing"
			exit 1
		fi

		log "core not reachable (APPROTECT enabled or chip asleep) -- FICR unreadable"
		log "A locked nRF9160 and a locked DK nRF9151 look identical over SWD"
		log "(same DP TARGETID family 0x009). Identity must be proven physically."
		detach_test
	else
		detach_test
	fi

	log "CTRL-AP ERASEALL via pyOCD (auto_unlock=true)"
	pyocd erase -t "${PYOCD_NRF_TARGET}" -f "${PYOCD_FREQ}" --mass -O auto_unlock=true

	# Verify: after ERASEALL the core must be reachable and FICR readable.
	set +e
	out="$(timeout 40 pyocd cmd -t "${PYOCD_NRF_TARGET}" -f "${PYOCD_FREQ}" \
		-c 'read32 0x00FF0140' -c 'read32 0x00FF8000' 2>&1)"
	set -e
	part="$(printf '%s\n' "${out}" | grep -iE '^0*ff0140:' | awk '{print $2}' | head -n1 || true)"
	if [ -n "${part}" ]; then
		log "post-erase FICR.INFO.PART=0x${part}"
		if ! part_matches "${part}"; then
			log "WARNING: erased chip is not the expected part!"
		fi
		local approt
		approt="$(printf '%s\n' "${out}" | grep -iE '^0*ff8000:' | awk '{print $2}' | head -n1 || true)"
		[ -n "${approt}" ] && log "UICR.APPROTECT=0x${approt} (ffffffff = erased/open)"
	else
		log "WARNING: FICR still unreadable after erase -- check output above"
		printf '%s\n' "${out}" | tail -n 15 >&2
		return 1
	fi
	return 0
}

# ---------------------------------------------------------------------------
# JLinkExe path (legacy)
# ---------------------------------------------------------------------------
jlink_path() {
	local cmdfile out part_hex erasefile
	log "JLinkExe: verifying target is nRF9160 (FICR.INFO.PART @ 0x00FF0140)"

	cmdfile="$(mktemp -t oroc-nrf-id.XXXXXX)"
	cat >"${cmdfile}" <<'EOF'
connect
mem32 0x00FF0140 1
exit
EOF
	out="$(timeout 15 JLinkExe -device "${DEVICE}" -if SWD -speed "${SPEED}" \
		-autoconnect 1 -CommandFile "${cmdfile}" 2>&1 || true)"
	rm -f "${cmdfile}"

	part_hex="$(printf '%s\n' "${out}" | { grep -oE '00FF0140 = [0-9A-Fa-f]+' || true; } | head -n1 | awk '{print $3}')"
	if [ -z "${part_hex}" ]; then
		log "could not read FICR.INFO.PART via J-Link"
		printf '%s\n' "$(printf '%s' "${out}" | tail -n 25)" >&2
		log "Core unreachable. Install pyOCD (tools/setup-env.sh) and re-run without --jlink"
		log "to use the CTRL-AP ERASEALL path, which does not need core access."
		exit 1
	fi
	if ! part_matches "${part_hex}"; then
		log "FICR.INFO.PART=0x${part_hex}, expected ${EXPECTED_CHIP_PART} -- aborting"
		exit 1
	fi
	log "target FICR.INFO.PART=0x${part_hex} -- erasing"

	erasefile="$(mktemp -t oroc-nrf-erase.XXXXXX)"
	cat >"${erasefile}" <<'EOF'
connect
erase
r
exit
EOF
	JLinkExe -device "${DEVICE}" -if SWD -speed "${SPEED}" -autoconnect 1 \
		-CommandFile "${erasefile}"
	rm -f "${erasefile}"
}

# ---------------------------------------------------------------------------
if [ "${USE_JLINK}" -eq 0 ] && command -v pyocd >/dev/null 2>&1; then
	pyocd_path
elif command -v JLinkExe >/dev/null 2>&1; then
	[ "${USE_JLINK}" -eq 0 ] && log "pyocd not on PATH (source ~/silabs/env.sh?) -- using JLinkExe"
	jlink_path
else
	log "neither pyocd nor JLinkExe found"
	exit 1
fi

log "done. nRF9160 flash is blank; its GPIOs are inputs after reset."
log "Move the TC2030-CTX to J6, turn SW1 ON, run tools/probe-check.sh."
