#!/usr/bin/env bash
# Attach to the BG22 console.
#
# Default: SEGGER RTT through the J-Link DLL (host/rtt_console.py, pylink).
# Fallback: JLinkGDBServer + telnet port 19021 (like code/nrf/log.sh).
# Alternative: UART on TP3/TP4 (PA05/PA06) with a 3.3 V USB-UART:
#   ./console.sh --uart /dev/ttyUSB0
# Reset the target after attaching (see boot banner):
#   RESET=1 ./console.sh
#
# Env:
#   JLINK_DEVICE=EFR32BG22C224F512GM32
#   SPEED=2000       # kHz
#   BAUD=115200
#   RTT_PORT=19021

set -euo pipefail

JLINK_DEVICE="${JLINK_DEVICE:-EFR32BG22C224F512GM32}"
SPEED="${SPEED:-2000}"
BAUD="${BAUD:-115200}"
RTT_PORT="${RTT_PORT:-19021}"
MODE=rtt
PORT=""

while [ $# -gt 0 ]; do
	case "$1" in
		--uart) MODE=uart; PORT="${2:-}"; shift; [ $# -gt 0 ] && shift ;;
		--rtt)  MODE=rtt; shift ;;
		-h|--help) sed -n '2,14p' "$0"; exit 0 ;;
		*) PORT="$1"; MODE=uart; shift ;;
	esac
done

if [ "${MODE}" = "uart" ]; then
	[ -z "${PORT}" ] && PORT="$(ls /dev/ttyUSB* /dev/ttyACM* 2>/dev/null | head -1 || true)"
	if [ -z "${PORT}" ]; then
		echo "console: no serial port — pass --uart /dev/ttyUSBx" >&2
		echo "  Wiring: USB-UART RX <- TP4 (bgTX/PA05), TX -> TP3 (bgRX/PA06), GND common" >&2
		exit 1
	fi
	echo "console: UART ${PORT} @ ${BAUD}" >&2
	command -v picocom >/dev/null 2>&1 && exec picocom -b "${BAUD}" --imap lfcrlf "${PORT}"
	command -v minicom >/dev/null 2>&1 && exec minicom -D "${PORT}" -b "${BAUD}"
	exec python3 -c "import serial,sys; s=serial.Serial('${PORT}',${BAUD},timeout=0.2)
while True:
    d=s.read(256)
    if d: sys.stdout.buffer.write(d); sys.stdout.buffer.flush()"
fi

# Preferred: pylink-based reader (attaches RTT before an optional reset, so
# boot output is not lost). Falls back to JLinkGDBServer + telnet.
HERE="$(cd "$(dirname "$0")" && pwd)"
ELF="$(ls "${HERE}"/build/flashed.out "${HERE}"/build/srr_bg22.out 2>/dev/null | head -1 || true)"
if python3 -c 'import pylink' 2>/dev/null; then
	echo "console: RTT via pylink (${JLINK_DEVICE} @ ${SPEED} kHz)${RESET:+, reset}" >&2
	exec python3 "${HERE}/host/rtt_console.py" --device "${JLINK_DEVICE}" --speed "${SPEED}" \
		${ELF:+--elf "${ELF}"} ${RESET:+--reset}
fi

GDB_BIN="$(command -v JLinkGDBServerCLExe || command -v JLinkGDBServer || true)"
if [ -z "${GDB_BIN}" ]; then
	echo "console: JLinkGDBServer not on PATH (SEGGER J-Link software)" >&2
	exit 1
fi
if ! command -v nc >/dev/null 2>&1; then
	echo "console: 'nc' (netcat) missing — apt install netcat-openbsd" >&2
	exit 1
fi

GDB_LOG="$(mktemp -t bg22-gdb.XXXXXX)"
GDB_PID=""
cleanup() {
	[ -n "${GDB_PID}" ] && { kill "${GDB_PID}" 2>/dev/null || true; wait "${GDB_PID}" 2>/dev/null || true; }
	rm -f "${GDB_LOG}"
}
trap cleanup EXIT INT TERM

echo "console: JLinkGDBServer for ${JLINK_DEVICE} @ ${SPEED} kHz, RTT on :${RTT_PORT}" >&2
"${GDB_BIN}" -device "${JLINK_DEVICE}" -if SWD -speed "${SPEED}" -port 0 -nohalt -noir \
	>"${GDB_LOG}" 2>&1 &
GDB_PID=$!

for _ in $(seq 1 20); do
	(echo > /dev/tcp/127.0.0.1/"${RTT_PORT}") 2>/dev/null && break
	sleep 0.3
done
if ! (echo > /dev/tcp/127.0.0.1/"${RTT_PORT}") 2>/dev/null; then
	echo "console: RTT port not reachable; GDB server log:" >&2
	cat "${GDB_LOG}" >&2
	exit 1
fi
echo "console: streaming RTT (Ctrl-C to stop)" >&2
exec nc -d localhost "${RTT_PORT}"
