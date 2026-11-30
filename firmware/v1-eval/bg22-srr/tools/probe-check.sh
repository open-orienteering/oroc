#!/usr/bin/env bash
# Go/no-go check: can we talk to the BG22 on oroc J6 via the nRF9151 DK (or any
# other SWD probe) using pyOCD / JLinkExe?
#
# Wiring:
#   Board self-powered, SW1 ON (BG22 VCC). nRF9160 held in reset (J3 pin 10 to
#   pin 9) or erased.
#   TC2030-CTX: DK P19 (Debug out) -> J6.  P19 pin 3 (SELECT) MUST be at GND,
#   otherwise the OB keeps talking to the DK's own nRF9151.
#
# The check has three stages:
#   1. probe visible
#   2. generic DP-level identification (works even if the chip is locked):
#        - DP TARGETID 0x24 low 12 bits == 0x289  -> Nordic -> WRONG ROUTE
#        - optional detach test: with oroc unplugged the DP must vanish
#   3. EFR32-specific: read CPUID + DEVINFO.PART through the BG22 target
#
# Usage:
#   source ~/silabs/env.sh
#   ./tools/probe-check.sh              # includes interactive detach test
#   ./tools/probe-check.sh --no-detach  # skip the unplug/replug step
#
# Exit codes: 0 = BG22 identified, 1 = wrong target / locked / refused, 2 = no probe/tools

set -euo pipefail

TARGET="${PYOCD_TARGET:-efr32bg22c224f512gm32}"
SPEED="${SPEED:-2000}"          # kHz (JLinkExe -speed)
PYOCD_FREQ="$((SPEED * 1000))"  # Hz (pyocd -f)
DEVINFO_PART_ADDR="0x0FE081FC"  # EFR32 Series 2 DEVINFO.PART
DETACH=1
[ "${1:-}" = "--no-detach" ] && DETACH=0

RED=$'\033[31m';GRN=$'\033[32m';YEL=$'\033[33m';RST=$'\033[0m'
ok()   { printf '%sOK%s    %s\n' "$GRN" "$RST" "$*"; }
warn() { printf '%sWARN%s  %s\n' "$YEL" "$RST" "$*"; }
fail() { printf '%sFAIL%s  %s\n' "$RED" "$RST" "$*"; }
info() { printf '      %s\n' "$*"; }

echo "=== BG22 probe check ==="
echo "target name: ${TARGET}"
echo

# ---------------------------------------------------------------------------
# 1. Is a debug probe visible?
# ---------------------------------------------------------------------------
echo "--- pyocd list ---"
if ! command -v pyocd >/dev/null 2>&1; then
	fail "pyocd not on PATH — source ~/silabs/env.sh or run ./tools/setup-env.sh"
	exit 2
fi
LIST_OUT="$(pyocd list 2>&1 || true)"
printf '%s\n' "${LIST_OUT}"
if ! printf '%s' "${LIST_OUT}" | grep -qiE 'j-link|cmsis-dap|picoprobe|daplink|stlink'; then
	fail "no debug probe detected"
	exit 2
fi
ok "debug probe detected"
if printf '%s' "${LIST_OUT}" | grep -qi 'Nordic'; then
	warn "Nordic J-Link OB: external target only when P19 pin 3 (SELECT) is grounded"
fi

# ---------------------------------------------------------------------------
# helpers
# ---------------------------------------------------------------------------
HERE="$(cd "$(dirname "$0")/.." && pwd)"
DP_PROBE="${HERE}/host/dp_probe.py"

# Low-level DP/AP identification, no target init (works on locked chips).
# Prints the dp_probe.py report; returns 0 if a DP answered.
dp_probe() {
	timeout 30 python3 "${DP_PROBE}" --freq "${PYOCD_FREQ}" </dev/null 2>&1
}

# Target-specific memory read via the BG22 pack; prints the 32-bit value or nothing.
read_mem_bg22() {  # $1 = address
	local out addr
	addr="$(printf '%08x' "$(( $1 ))")"
	out="$(timeout 25 pyocd cmd -t "${TARGET}" -f "${PYOCD_FREQ}" -c "read32 $1" </dev/null 2>&1 || true)"
	LAST_PYOCD_OUT="${out}"
	printf '%s\n' "${out}" | grep -iE "^${addr}:" | awk '{print $2}' | head -1
}

# ---------------------------------------------------------------------------
# 2. DP-level identification
# ---------------------------------------------------------------------------
echo
echo "--- DP-level identification (host/dp_probe.py, no target init) ---"
set +e
DP_OUT="$(dp_probe)"
DP_RC=$?
set -e
printf '%s\n' "${DP_OUT}" | sed 's/^/      /'

if [ "${DP_RC}" -ne 0 ]; then
	fail "no SWD debug port answers"
	info "  VTref/reset state is reported by the OB; check:"
	info "  - SW1 ON? (BG22 VCC is switched; measure U7 pin 15 / C19 for ~3 V)"
	info "  - TC2030 fully seated on J6 (legs in the holes), cable in P19"
	info "  - nRF9160 in reset (J3 pin 10 -> pin 9) so bgRESET/UART are released"
	info "  Note: a Silabs secure-debug LOCK still answers on the DP, so 'no DP' is"
	info "        power / wiring / EM4, not a lock."
	exit 1
fi

if printf '%s' "${DP_OUT}" | grep -q 'NORDIC target'; then
	fail "the OB is talking to an nRF (most likely the DK's own nRF9151)"
	info "  P19 pin 3 (SELECT) is not grounded through this cable. Wire P19 pin 3 -> pin 5 (GND)."
	exit 1
fi
ok "a non-Nordic DP answers"

if [ "${DETACH}" -eq 1 ]; then
	echo
	printf 'Detach test: unplug the TC2030 from oroc J6 (leave DK end in), then press Enter... '
	read -r _
	if dp_probe >/dev/null; then
		fail "a DP still answers with oroc unplugged -> OB is on the DK's own SiP"
		exit 1
	fi
	ok "no DP without oroc -> OB is in external mode"
	printf 'Plug the TC2030 back onto J6, then press Enter... '
	read -r _
	if ! dp_probe >/dev/null; then
		fail "DP gone after re-plugging; reseat the TC2030 and re-run"
		exit 1
	fi
	ok "DP is back -> this DP is on oroc"
fi

# ---------------------------------------------------------------------------
# 3. Secure Element lock status via DCI (works even when locked)
# ---------------------------------------------------------------------------
echo
echo "--- Secure Element status via DCI (host/dci.py) ---"
DCI_OUT="$(timeout 40 python3 "${HERE}/host/dci.py" --freq "${PYOCD_FREQ}" status </dev/null 2>&1 | grep -vE '^INFO' || true)"
printf '%s\n' "${DCI_OUT}" | sed 's/^/      /'
LOCKED=0
if printf '%s' "${DCI_OUT}" | grep -q 'DEBUG_LOCK(hw)=1'; then
	LOCKED=1
	if printf '%s' "${DCI_OUT}" | grep -q 'DEVICE_ERASE_ENABLED=1'; then
		fail "BG22 is debug-locked (RF-star factory state) but can be unlocked"
		info "  run:  python3 host/dci.py erase-device    (wipes factory firmware, unlocks debug)"
		info "  then power-cycle SW1 and re-run this check"
	else
		fail "BG22 is debug-locked and device-erase is disabled: cannot be unlocked"
	fi
	exit 1
elif printf '%s' "${DCI_OUT}" | grep -q 'response code : 0x0000'; then
	ok "SE reachable, debug unlocked"
else
	warn "could not read SE status (not fatal if the core is reachable below)"
fi

# ---------------------------------------------------------------------------
# 4. Core access: JLinkExe with the EFR32 device (works on the Nordic OB once
#    unlocked); pyOCD pack as fallback for CMSIS-DAP probes.
# ---------------------------------------------------------------------------
echo
echo "--- core access ---"
RESULT=1
if command -v JLinkExe >/dev/null 2>&1; then
	CMDFILE="$(mktemp -t bg22-jlink-cmd.XXXXXX)"
	JLINK_OUT="$(mktemp -t bg22-jlink.XXXXXX)"
	trap 'rm -f "${CMDFILE}" "${JLINK_OUT}"' EXIT
	printf 'connect\nmem32 0xE000ED00 1\nmem32 0x0 4\nexit\n' >"${CMDFILE}"
	timeout 30 JLinkExe -nogui 1 -device EFR32BG22C224F512GM32 -if SWD -speed "${SPEED}" \
		-autoconnect 1 -CommandFile "${CMDFILE}" >"${JLINK_OUT}" 2>&1 || true
	CPUID="$(grep -oE 'E000ED00 = [0-9A-Fa-f]{8}' "${JLINK_OUT}" | awk '{print $3}' | head -1 || true)"
	if [ -n "${CPUID}" ]; then
		ok "JLinkExe -device EFR32BG22C224F512GM32: CPUID = 0x${CPUID} ($(grep -oE 'Found Cortex-M33 r[0-9]p[0-9]' "${JLINK_OUT}" | head -1))"
		info "  flash[0..3] = $(grep -oE '^00000000 = .*' "${JLINK_OUT}" | head -1 | cut -d= -f2)"
		RESULT=0
	else
		fail "JLinkExe could not access the core"
		grep -iE 'error|fail|could not' "${JLINK_OUT}" | head -5 | sed 's/^/      /'
	fi
else
	warn "JLinkExe not on PATH"
fi
if [ "${RESULT}" -ne 0 ]; then
	echo "--- pyOCD pack fallback (${TARGET}) ---"
	LAST_PYOCD_OUT=""
	CPUID="$(read_mem_bg22 0xE000ED00)"
	if [ -n "${CPUID}" ]; then
		ok "pyOCD: CPUID = 0x${CPUID}"
		RESULT=0
	else
		printf '%s\n' "${LAST_PYOCD_OUT}" | tail -n 4 | sed 's/^/      /'
		fail "pyOCD could not read CPUID (expected with the Nordic OB: its DLL refuses DP writes from pyOCD)"
	fi
fi

# ---------------------------------------------------------------------------
echo
echo "=== verdict ==="
if [ "${RESULT:-1}" -eq 0 ]; then
	ok "BG22 reachable and unlocked — proceed: ./build.sh && ./flash.sh && ./console.sh"
	exit 0
fi
fail "BG22 not (yet) reachable — see notes above"
exit 1
