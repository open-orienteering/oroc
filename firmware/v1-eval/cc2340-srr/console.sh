#!/usr/bin/env bash
# Attach to the CC2340R5 console (SEGGER RTT through the J-Link DLL, pylink).
#
#   ./console.sh             # attach and stream
#   RESET=1 ./console.sh     # reset target after attaching (shows boot banner)
#
# Env: JLINK_DEVICE=CC2340R5  SPEED=2000 (kHz)
set -euo pipefail
HERE="$(cd "$(dirname "$0")" && pwd)"
cd "${HERE}"
# shellcheck source=tools/env.sh
source tools/env.sh
SPEED="${SPEED:-2000}"

if ! python3 -c 'import pylink' 2>/dev/null; then
	echo "console: python module 'pylink' missing - pip install --user pylink-square" >&2
	exit 1
fi
ELF="$(ls "${HERE}"/build/flashed.out "${HERE}"/build/srr_cc2340.out 2>/dev/null | head -1 || true)"
echo "console: RTT via pylink (${JLINK_DEVICE} @ ${SPEED} kHz)${RESET:+, reset}" >&2
exec python3 "${HERE}/host/rtt_console.py" --device "${JLINK_DEVICE}" --speed "${SPEED}" \
	${ELF:+--elf "${ELF}"} ${RESET:+--reset} "$@"
