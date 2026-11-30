#!/usr/bin/env bash
# Attach to the oroc_v2 console.
#
# Default: USB serial (CP2102N) at 115200.
#   ./console.sh
#   PORT=/dev/ttyUSB0 ./console.sh
#
# One-shot command over USB (non-interactive, prints the reply):
#   ./console.sh -c "vbat"
#   ./console.sh -c "modem test" -t 90     # -t = seconds to wait
#   ./console.sh -c "selftest" --raw       # keep the periodic RX stat lines
#
# RTT via J-Link (Tag-Connect / v1 board):
#   RTT=1 ./console.sh
#   RTT=1 RESET=1 ./console.sh
#
set -euo pipefail
HERE="$(cd "$(dirname "$0")" && pwd)"
cd "${HERE}"

usage() {
	cat <<'EOF'
usage: ./console.sh                      interactive USB console (picocom/screen)
       ./console.sh -c "<cmd>" [-t s] [--raw]
                                         one-shot: send <cmd>, print the reply,
                                         exit. -t = seconds to collect output
                                         (default ~1; use 90 for modem test),
                                         --raw keeps the periodic 'RX rssi' lines
       RTT=1 [RESET=1] ./console.sh      console over J-Link RTT instead of USB
       ./console.sh -h                   this text

env:   PORT=/dev/ttyUSB0  BAUD=115200  JLINK_DEVICE  SPEED (RTT kHz)

On the device: 'help' lists commands, 'help <cmd>' or '<cmd> -h' explains one.
Quick tour:
  info                      mode / config / battery
  vbat                      battery voltage
  acc | acc watch 10        accelerometer sample / 10 s live stream
  hall | hall watch 20      magnet switch level / log transitions
  beep sweep                buzzer resonance sweep
  rx on | rx stat | rx off  SRR receiver (punch -> beep + 'punches')
  modem on | modem at AT+CSQ | modem scan [eu] [watch] | modem dns | modem test | modem off
  cfg show | cfg set apn onomondo | cfg save   (cfg is wiped by flashing)
EOF
}
case "${1:-}" in -h|--help|help) usage; exit 0;; esac

# shellcheck source=tools/env.sh
source tools/env.sh

if [ "${1:-}" = "-c" ]; then
	shift
	exec python3 "${HERE}/host/usb_cmd.py" ${PORT:+-p "${PORT}"} ${BAUD:+-b "${BAUD}"} "$@"
fi

if [ "${RTT:-0}" = "1" ]; then
	SPEED="${SPEED:-2000}"
	if ! python3 -c 'import pylink' 2>/dev/null; then
		echo "console: pip install --user pylink-square" >&2
		exit 1
	fi
	ELF="$(ls "${HERE}"/build/flashed.out "${HERE}"/build/oroc_fw.out 2>/dev/null | head -1 || true)"
	echo "console: RTT (${JLINK_DEVICE} @ ${SPEED} kHz)${RESET:+, reset}" >&2
	exec python3 "${HERE}/host/rtt_console.py" --device "${JLINK_DEVICE}" --speed "${SPEED}" \
		${ELF:+--elf "${ELF}"} ${RESET:+--reset} "$@"
fi

PORT="${PORT:-}"
if [ -z "${PORT}" ]; then
	for p in /dev/ttyUSB0 /dev/ttyUSB1 /dev/ttyACM0; do
		if [ -e "$p" ]; then PORT="$p"; break; fi
	done
fi
[ -n "${PORT}" ] || { echo "console: no serial port (set PORT= or RTT=1)" >&2; exit 1; }
BAUD="${BAUD:-115200}"
echo "console: ${PORT} @ ${BAUD} (Ctrl-A X to exit picocom, or use screen)" >&2
if command -v picocom >/dev/null 2>&1; then
	exec picocom -b "${BAUD}" --imap lfcrlf "${PORT}"
elif command -v screen >/dev/null 2>&1; then
	exec screen "${PORT}" "${BAUD}"
else
	python3 - <<PY
import serial, sys
ser = serial.Serial("${PORT}", ${BAUD}, timeout=0.1)
print("console: raw python — Ctrl-C to quit", file=sys.stderr)
try:
    while True:
        d = ser.read(256)
        if d:
            sys.stdout.buffer.write(d)
            sys.stdout.flush()
except KeyboardInterrupt:
    pass
PY
fi
