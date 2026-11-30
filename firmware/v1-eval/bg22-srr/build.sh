#!/usr/bin/env bash
# Build BG22 SRR firmware with Simplicity SDK + SLC-CLI (installed by tools/setup-env.sh).
#
#   ./build.sh                                  # diagnostic defaults (ACK off, CRC ignored, raw dump)
#   SRR_ENABLE_ACK=1 SRR_IGNORE_CRC_ERRORS=0 ./build.sh
#   SRR_TX_TEST=1 ./build.sh
#   SRR_START_CHANNEL=1 ./build.sh              # start on blue
#   ./build.sh --regen                          # force slc generate (after slcp/radioconf edits)
#
# Output: build/srr_bg22.hex  (+ build/slc/... project)
#
# Always also compiles and runs the host self-test (host/srr_host_test.c).

set -euo pipefail

HERE="$(cd "$(dirname "$0")" && pwd)"
BUILD_DIR="${BUILD_DIR:-${HERE}/build}"
SLC_OUT="${BUILD_DIR}/slc"
PART="${PART:-EFR32BG22C224F512GM32}"
SILABS_HOME="${SILABS_HOME:-${HOME}/silabs}"
SDK="${SILABS_SDK:-${SILABS_HOME}/src/simplicity_sdk}"

SRR_ENABLE_ACK="${SRR_ENABLE_ACK:-0}"
SRR_IGNORE_CRC_ERRORS="${SRR_IGNORE_CRC_ERRORS:-1}"
SRR_DUMP_RAW="${SRR_DUMP_RAW:-1}"
SRR_TX_TEST="${SRR_TX_TEST:-0}"
SRR_START_CHANNEL="${SRR_START_CHANNEL:-0}"
SRR_SCAN="${SRR_SCAN:-0}"
SRR_TX_PERIOD_MS="${SRR_TX_PERIOD_MS:-2000}"
SRR_TX_ALTERNATE="${SRR_TX_ALTERNATE:-1}"

REGEN=0
[ "${1:-}" = "--regen" ] && REGEN=1

# PHY experiment knobs: patch the radioconf in place (it documents the variant in use)
RADIOCONF="${HERE}/config/rail/radio_settings.radioconf"
set_input() {   # set_input KEY VALUE  (VALUE empty = remove the input line); touches <input> lines only,
	local key="$1" val="$2"                                   # never the per-channel <override>s
	if [ -z "${val}" ]; then
		sed -i "/<input><key>${key}<\/key>/d" "${RADIOCONF}"
	elif grep -q "<input><key>${key}</key>" "${RADIOCONF}"; then
		sed -i "s|<input><key>${key}</key><value>[^<]*</value>|<input><key>${key}</key><value>${val}</value>|" "${RADIOCONF}"
	else
		sed -i "s|\(<input><key>deviation</key>.*\)|\1\n        <input><key>${key}</key><value>${val}</value></input>|" "${RADIOCONF}"
	fi
}
get_input() { grep -oE "<input><key>$1</key><value>[^<]*" "${RADIOCONF}" | head -1 | sed 's/.*<value>//'; }

if [ -n "${SRR_DEMOD:-}" ]; then      # BG22: TRECS_VITERBI | TRECS_SLICER | LEGACY | COHERENT
	case "${SRR_DEMOD}" in
		TRECS_VITERBI|TRECS_SLICER|LEGACY|COHERENT) ;;
		*) echo "build: SRR_DEMOD=${SRR_DEMOD} is not a BG22 demod (TRECS_VITERBI|TRECS_SLICER|LEGACY|COHERENT)" >&2; exit 2 ;;
	esac
	set_input demod_select "${SRR_DEMOD}"
fi
[ -n "${SRR_MAP:-}" ]    && set_input fsk_symbol_map "${SRR_MAP}"        # MAP0 (1=high freq) | MAP1 (inverted)
[ -n "${SRR_RX_PPM:-}" ] && set_input rx_xtal_error_ppm "${SRR_RX_PPM}"  # rx crystal tolerance -> auto RX bandwidth
[ -n "${SRR_MOD:-}" ]    && set_input modulation_type "${SRR_MOD}"       # MSK | FSK2
[ -n "${SRR_DEV:-}" ]    && set_input deviation "${SRR_DEV}"             # Hz (FSK2 only; MSK is fixed bitrate/4)
[ -n "${SRR_PRE:-}" ]    && set_input preamble_length "${SRR_PRE}"       # bits the RX must see before sync
[ -n "${SRR_DIFF:-}" ]   && set_input diff_encoding_mode "${SRR_DIFF}"   # DISABLED | RR0 | RE0 | RR1 | RE1 (CC2500 "data coding may differ")
if [ -n "${SRR_BW+x}" ]; then        # RX filter Hz; SRR_BW= (empty) removes the override -> configurator auto
	set_input bandwidth_hz "${SRR_BW}"
fi
# CRC: software (radio CRC engine off, CRC carried as 2 extra payload bytes) or radio engine
SRR_SW_CRC="${SRR_SW_CRC:-1}"
if [ "${SRR_SW_CRC}" = "1" ]; then
	set_input payload_crc_en false; set_input header_calc_crc false; set_input var_length_adjust 2
else
	set_input payload_crc_en true;  set_input header_calc_crc true;  set_input var_length_adjust 0
fi

log() { printf 'build: %s\n' "$*" >&2; }

# Tool discovery (SLT installs under ~/.silabs/slt/installs)
SLC_BIN="$(command -v slc || true)"
if [ -z "${SLC_BIN}" ]; then
	SLC_BIN="$(ls -d "${HOME}"/.silabs/slt/installs/archive/slc-cli-*/slc_cli/slc 2>/dev/null | sort -V | tail -1 || true)"
fi
GCC_BIN="$(command -v arm-none-eabi-gcc || true)"
if [ -z "${GCC_BIN}" ] || [ -L "${GCC_BIN}" ]; then
	G="$(find "${HOME}/.silabs/slt/installs/conan/p" -path '*/bin/arm-none-eabi-gcc' -type f 2>/dev/null | head -1 || true)"
	[ -n "${G}" ] && GCC_BIN="${G}"
fi

log "ACK=${SRR_ENABLE_ACK} sw_crc=${SRR_SW_CRC} ignore_crc=${SRR_IGNORE_CRC_ERRORS} raw=${SRR_DUMP_RAW} tx_test=${SRR_TX_TEST} tx_period=${SRR_TX_PERIOD_MS}ms tx_alt=${SRR_TX_ALTERNATE} ch=${SRR_START_CHANNEL} scan=${SRR_SCAN}"
log "PHY: mod=$(get_input modulation_type) dev=$(get_input deviation) demod=$(get_input demod_select) map=$(get_input fsk_symbol_map) diff=$(get_input diff_encoding_mode) bw=$(get_input bandwidth_hz || echo auto) rx_ppm=$(get_input rx_xtal_error_ppm) pre=$(get_input preamble_length)"

mkdir -p "${BUILD_DIR}"

# ---------------------------------------------------------------- host tests
log "host self-test"
cc -std=c11 -Wall -Wextra -O2 -I"${HERE}/app" "${HERE}/app/srr.c" "${HERE}/host/srr_host_test.c" \
	-o "${BUILD_DIR}/srr_host_test"
"${BUILD_DIR}/srr_host_test"

# ---------------------------------------------------------------- firmware
if [ -z "${SLC_BIN}" ] || [ ! -d "${SDK}" ] || [ -z "${GCC_BIN}" ]; then
	log "slc / SDK / arm-none-eabi-gcc not found — firmware skipped"
	log "  slc=${SLC_BIN:-none} sdk=${SDK} gcc=${GCC_BIN:-none}"
	log "  run ./tools/setup-env.sh (SLT installs slc-cli + gcc; SDK is cloned to ${SDK})"
	echo NO_FIRMWARE >"${BUILD_DIR}/NO_FIRMWARE"
	exit 0
fi
rm -f "${BUILD_DIR}/NO_FIRMWARE"

GCC_DIR="$(cd "$(dirname "${GCC_BIN}")/.." && pwd)"

need_regen=0
[ "${REGEN}" -eq 1 ] && need_regen=1
[ -f "${SLC_OUT}/srr_bg22.Makefile" ] || need_regen=1
for f in "${HERE}/srr_bg22.slcp" "${HERE}/config/rail/radio_settings.radioconf"; do
	if [ -f "${SLC_OUT}/srr_bg22.Makefile" ] && [ "${f}" -nt "${SLC_OUT}/srr_bg22.Makefile" ]; then
		need_regen=1
	fi
done

if [ "${need_regen}" -eq 1 ]; then
	log "slc generate (${PART})"
	rm -rf "${SLC_OUT}"
	"${SLC_BIN}" generate "${HERE}/srr_bg22.slcp" -np -d "${SLC_OUT}" \
		--sdk "${SDK}" --with "${PART}" --toolchain gcc --output-type makefile \
		2>&1 | grep -vE '^Generation:|^Total generation|ext-site-packages' || true
	[ -f "${SLC_OUT}/srr_bg22.Makefile" ] || { log "slc generate failed"; exit 1; }
	# Radio configurator result
	python3 - "${SLC_OUT}/autogen/radioconf_generation_log.json" <<'EOF'
import json, sys
d = json.load(open(sys.argv[1]))
for c in d:
    print(f"build: radioconf {c['channel_name']}: result={c['result_code']} {c['error_message'] or ''}", file=sys.stderr)
    for l in c['logs']:
        m = ' '.join(l['message']) if isinstance(l['message'], list) else str(l['message'])
        if l['type'] != 'INFO' or any(k in m for k in ('andwidth', 'BW', 'IF ', 'OSR', 'deviation')):
            print(f"build:   {l['type']}: {' '.join(l['message']) if isinstance(l['message'], list) else l['message']}", file=sys.stderr)
    if str(c['result_code']) != '0':
        sys.exit(1)
# Key computed PHY values (first channel; identical for red/blue)
want = ('Actual Bandwidth', 'IF Frequency', 'Target oversampling rate', 'Timing Detection Threshold',
        'Number of Symbols in Timing Window', 'Number of Timing Windows to Detect', 'Sync Word Binary Pattern')
found = {}
def walk(o):
    if isinstance(o, dict):
        if o.get('name') in want: found[o['name']] = o.get('value')
        for v in o.values(): walk(v)
    elif isinstance(o, list):
        for v in o: walk(v)
walk(d[0].get('cfg_logs', []))
print("build: PHY computed: " + ", ".join(f"{k}={found[k]}" for k in want if k in found), file=sys.stderr)
EOF
else
	# app sources are copied (-np) — refresh them so edits are picked up
	cp -a "${HERE}/app/." "${SLC_OUT}/app/"
fi

# HFXO load-capacitor trim. U7 is a bare chip without a manufacturing CTUNE
# token, so the SDK default (140) applies; the HackRF measured the carrier
# ~-28 ppm low with it (2026-10-06). Lower CTUNE = less capacitance = higher
# frequency. SRR_HFXO_CTUNE=<0-255> overrides the generated config header.
if [ -n "${SRR_HFXO_CTUNE:-}" ]; then
	OSC_CFG="${SLC_OUT}/config/sl_clock_manager_oscillator_config.h"
	sed -i -E "s/^(#define SL_CLOCK_MANAGER_HFXO_CTUNE[[:space:]]+)[0-9]+/\1${SRR_HFXO_CTUNE}/" "${OSC_CFG}"
	log "HFXO CTUNE=${SRR_HFXO_CTUNE} ($(grep -c "HFXO_CTUNE    ${SRR_HFXO_CTUNE}$" "${OSC_CFG}") line(s) patched)"
fi

# Build options -> header in the generated project (Makefile C_DEFS cannot be
# extended from the command line without clobbering the SDK defines).
cat >"${SLC_OUT}/app/app_build_config.h" <<EOF2
/* generated by build.sh — do not edit */
#ifndef APP_BUILD_CONFIG_H
#define APP_BUILD_CONFIG_H
#define SRR_ENABLE_ACK        ${SRR_ENABLE_ACK}
#define SRR_IGNORE_CRC_ERRORS ${SRR_IGNORE_CRC_ERRORS}
#define SRR_DUMP_RAW          ${SRR_DUMP_RAW}
#define SRR_TX_TEST           ${SRR_TX_TEST}
#define SRR_START_CHANNEL     ${SRR_START_CHANNEL}
#define SRR_SW_CRC            ${SRR_SW_CRC}
#define SRR_SCAN              ${SRR_SCAN}
#define SRR_TX_PERIOD_MS      ${SRR_TX_PERIOD_MS}
#define SRR_TX_ALTERNATE      ${SRR_TX_ALTERNATE}
#define SRR_DIAG_STATS_MS     ${SRR_DIAG_STATS_MS:-2000}
#define SRR_SCAN_MS           ${SRR_SCAN_MS:-6000}
#define SRR_BLE_TEST          ${SRR_BLE_TEST:-0}
#endif
EOF2

log "make"
make -C "${SLC_OUT}" -f srr_bg22.Makefile -j"$(nproc)" \
	ARM_GCC_DIR="${GCC_DIR}" \
	>"${BUILD_DIR}/make.log" 2>&1 || { tail -n 40 "${BUILD_DIR}/make.log" >&2; log "make failed (see ${BUILD_DIR}/make.log)"; exit 1; }

HEX="$(find "${SLC_OUT}/build" -name 'srr_bg22.hex' | head -1 || true)"
[ -n "${HEX}" ] || { log "no hex produced"; exit 1; }
cp "${HEX}" "${BUILD_DIR}/srr_bg22.hex"
cp "${HEX%.hex}.out" "${BUILD_DIR}/srr_bg22.out" 2>/dev/null || cp "${HEX%.hex}.axf" "${BUILD_DIR}/srr_bg22.out" 2>/dev/null || true
"${GCC_DIR}/bin/arm-none-eabi-size" "${HEX%.hex}".axf 2>/dev/null || "${GCC_DIR}/bin/arm-none-eabi-size" "${HEX%.hex}".out 2>/dev/null || true
log "wrote ${BUILD_DIR}/srr_bg22.hex"
