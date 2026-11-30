#!/usr/bin/env bash
# Tail Segger RTT output from the nRF9160 over SWD.
#
# Uses JLinkGDBServer + telnet to localhost:19021 (RTT terminal port).
# This is more reliable than JLinkRTTLogger on this setup — JLinkRTTLogger
# sometimes fails to locate the RTT control block.
#
# Requires:
#   - DK (or any J-Link) connected via USB + SWD to the target
#   - Firmware built with CONFIG_USE_SEGGER_RTT=y + CONFIG_LOG_BACKEND_RTT=y
#   - JLinkGDBServer (or JLinkGDBServerCLExe) on PATH
#   - nc (netcat) for the telnet client
#
# Env overrides:
#   DEVICE=nRF9160_xxAA  # J-Link device name
#   SPEED=4000           # SWD clock (kHz)
#
# Logs stream to stdout. Ctrl-C to stop.

set -euo pipefail

DEVICE="${DEVICE:-nRF9160_xxAA}"
SPEED="${SPEED:-4000}"
RTT_PORT="${RTT_PORT:-19021}"

GDB_LOG="$(mktemp -t oroc-gdb.XXXXXX)"
GDB_PID=""

cleanup() {
	if [ -n "${GDB_PID}" ]; then
		kill "${GDB_PID}" 2>/dev/null || true
		wait "${GDB_PID}" 2>/dev/null || true
	fi
	rm -f "${GDB_LOG}"
}
trap cleanup EXIT INT TERM

GDB_BIN="$(command -v JLinkGDBServerCLExe || command -v JLinkGDBServer)"
if [ -z "${GDB_BIN}" ]; then
	echo "log.sh: JLinkGDBServer not on PATH. Install Segger J-Link software." >&2
	exit 1
fi

if ! command -v nc >/dev/null 2>&1; then
	echo "log.sh: 'nc' (netcat) not on PATH. Install (e.g. apt install netcat-openbsd)." >&2
	exit 1
fi

echo "log.sh: starting JLinkGDBServer for ${DEVICE} @ ${SPEED} kHz" >&2

"${GDB_BIN}" \
	-device "${DEVICE}" \
	-if SWD \
	-speed "${SPEED}" \
	-port 0 \
	-nohalt \
	-noir \
	>"${GDB_LOG}" 2>&1 &
GDB_PID=$!

# Wait briefly for the server to start its RTT telnet port
for _ in 1 2 3 4 5 6 7 8 9 10; do
	if (echo > /dev/tcp/127.0.0.1/"${RTT_PORT}") 2>/dev/null; then
		break
	fi
	sleep 0.3
done

if ! (echo > /dev/tcp/127.0.0.1/"${RTT_PORT}") 2>/dev/null; then
	echo "log.sh: RTT telnet port ${RTT_PORT} not reachable. JLinkGDBServer log:" >&2
	cat "${GDB_LOG}" >&2
	exit 1
fi

echo "log.sh: connected; streaming RTT (Ctrl-C to stop)" >&2

exec nc -d localhost "${RTT_PORT}"
