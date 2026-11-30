#!/usr/bin/env bash
# Guided bench checklist for BG22 SRR bring-up.
# Runs automated steps where possible; prints manual RF steps for the operator.
#
# Usage:
#   ./tools/bench-test.sh           # full checklist
#   ./tools/bench-test.sh --auto    # only automated checks (no RF punch wait)

set -euo pipefail

HERE="$(cd "$(dirname "$0")/.." && pwd)"
AUTO=0
[ "${1:-}" = "--auto" ] && AUTO=1

pass=0
fail=0
skip=0

step() { printf '\n==> %s\n' "$*"; }
ok()   { printf '  [OK] %s\n' "$*"; pass=$((pass + 1)); }
bad()  { printf '  [FAIL] %s\n' "$*"; fail=$((fail + 1)); }
note() { printf '  [..] %s\n' "$*"; skip=$((skip + 1)); }

cd "${HERE}"

step "1. Host protocol / CRC self-test"
if ./build.sh; then
	ok "build.sh host tests"
else
	bad "build.sh host tests"
fi

if python3 host/srr_frame.py --selftest; then
	ok "srr_frame.py --selftest"
else
	bad "srr_frame.py --selftest"
fi

step "2. Probe check (needs DK + cable on J6 + SW1 ON)"
if ./tools/probe-check.sh; then
	ok "probe-check identified BG22 path"
else
	rc=$?
	if [ "${rc}" -eq 2 ]; then
		note "no probe connected — skip remaining on-target steps"
		printf '\nSummary: pass=%d fail=%d skip=%d\n' "$pass" "$fail" "$skip"
		exit 0
	fi
	bad "probe-check failed (rc=${rc})"
	note "Fix wiring / nrf-neutralise / consider Pi Debug Probe before RF tests"
	printf '\nSummary: pass=%d fail=%d skip=%d\n' "$pass" "$fail" "$skip"
	exit 1
fi

step "3. Firmware image"
if [ -f build/srr_bg22.hex ] || [ -f build/srr_bg22.s37 ]; then
	ok "firmware image present"
else
	note "no hex yet — run ./tools/setup-env.sh then ./build.sh"
	note "(slc generates the RAIL config from config/rail/radio_settings.radioconf)"
	if [ "${AUTO}" -eq 1 ]; then
		printf '\nSummary: pass=%d fail=%d skip=%d\n' "$pass" "$fail" "$skip"
		exit 0
	fi
fi

if [ -f build/srr_bg22.hex ] || [ -f build/srr_bg22.s37 ]; then
	step "4. Flash diagnostic build (ACK off, CRC ignore, raw on)"
	if SRR_ENABLE_ACK=0 SRR_IGNORE_CRC_ERRORS=1 SRR_DUMP_RAW=1 ./build.sh \
		&& ./flash.sh; then
		ok "flashed diagnostic image"
	else
		bad "flash failed"
	fi
fi

if [ "${AUTO}" -eq 1 ]; then
	note "AUTO mode: skipping interactive RF punch / ACK / TX tests"
	printf '\nSummary: pass=%d fail=%d skip=%d\n' "$pass" "$fail" "$skip"
	exit 0
fi

step "5. MANUAL — RX with ACK off"
note "Run: ./console.sh"
note "Punch SIAC at beacon or BSF8-SRR. Expect RAW lines with 73 69 6F 6B (siok)."
note "Expect ~6 retries (blue/red alternating) because ACK is off."
note "Record hw_crc / sw_crc. Press Enter when done."
read -r _

step "6. MANUAL — enable HW CRC filtering"
note "Rebuild: SRR_IGNORE_CRC_ERRORS=0 ./build.sh && ./flash.sh"
note "Confirm same punches still decode. Enter when done."
read -r _

step "7. MANUAL — enable ACK"
note "Rebuild: SRR_ENABLE_ACK=1 SRR_IGNORE_CRC_ERRORS=0 ./build.sh && ./flash.sh"
note "PASS if transmitter stops after one frame (no 6-try burst)."
read -r _

step "8. MANUAL — TX test (optional)"
note "Rebuild: SRR_TX_TEST=1 ./build.sh && ./flash.sh"
note "Watch ESP32/CC2500 receiver (DUMP_RAW_PACKETS) or SI SRR dongle."
read -r _

printf '\nSummary: pass=%d fail=%d skip/manual=%d\n' "$pass" "$fail" "$skip"
note "Save RAW hex dumps for srr-protocol open questions if useful."
