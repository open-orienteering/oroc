#!/usr/bin/env bash
# Flash + RTT smoke-test on the v1 CC2340 (J5 / J-Link).
# Expects: J-Link probe, powered v1 board, optionally a SIAC/station for punch ACK.
set -euo pipefail
HERE="$(cd "$(dirname "$0")/.." && pwd)"
cd "${HERE}"
source tools/env.sh

WAIT_S="${WAIT_S:-120}"
echo "verify_v1: waiting up to ${WAIT_S}s for J-Link USB (1366:*)..."
deadline=$((SECONDS + WAIT_S))
while (( SECONDS < deadline )); do
	if lsusb 2>/dev/null | grep -qE 'ID 1366:'; then
		echo "verify_v1: J-Link present"
		break
	fi
	sleep 1
done
lsusb | grep -E 'ID 1366:' || { echo "verify_v1: no J-Link — plug Tag-Connect/J-Link and re-run" >&2; exit 2; }

APP_DEFS="${APP_DEFS:--DOROC_FORCE_RX=1}" ./build.sh
JLINK=1 ./flash.sh
# Capture ~15s of RTT boot + idle, looking for banner / RX
timeout 20s env RTT=1 RESET=1 ./console.sh > /tmp/oroc_rtt_verify.log 2>&1 || true
echo "----- RTT capture -----"
cat /tmp/oroc_rtt_verify.log
if grep -qE 'oroc_v2 firmware|FreeRTOS|radio: SRR|RX on|console ready' /tmp/oroc_rtt_verify.log; then
	echo "verify_v1: PASS — FreeRTOS + RTT console up"
	exit 0
fi
echo "verify_v1: FAIL — no boot banner on RTT" >&2
exit 1
