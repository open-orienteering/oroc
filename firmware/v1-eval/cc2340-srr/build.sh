#!/usr/bin/env bash
# Build the CC2340R5 SRR firmware.
#
#   ./build.sh                         # RX diagnostic (default)
#   SRR_ENABLE_ACK=1 ./build.sh        # answer punches with the 13-byte ACK
#   SRR_TX_TEST=1 ./build.sh           # emit a synthetic 0xB7 punch every 2 s
#   SRR_START_CHANNEL=0 ./build.sh     # start on red (default 1 = blue)
#   SRR_SCAN=1 ./build.sh              # alternate red/blue every SRR_SCAN_MS
#   SRR_SYNC=0x930B51DE ./build.sh     # override sync word (default D391D391)
#   SRR_WHITENING=PN9 ./build.sh       # PHY whitening: Disabled (default) | PN9
#   CLEAN=1 ./build.sh                 # wipe build/ first
#
# Output: build/srr_cc2340.out (ELF, CCFG CRC patched) and build/srr_cc2340.hex
set -euo pipefail
cd "$(dirname "$0")"
# shellcheck source=tools/env.sh
source tools/env.sh
env_check

RADIO_SYSCFG=srr_cc2340.syscfg

# --- PHY knobs that live in the .syscfg (sed in place, idempotent) ---------
set_syscfg() {  # key value
	local key="$1" val="$2"
	sed -i -E "s|^(phyInst\.${key}\s*=\s*).*;|\1${val};|" "${RADIO_SYSCFG}"
}
[ -n "${SRR_SYNC:-}" ]      && set_syscfg syncWord  "${SRR_SYNC}"
[ -n "${SRR_WHITENING:-}" ] && set_syscfg whitening "\"${SRR_WHITENING}\""

# --- firmware knobs -> -D flags ---------------------------------------------
APP_DEFS=""
for k in SRR_ENABLE_ACK SRR_DUMP_RAW SRR_TX_TEST SRR_TX_PERIOD_MS SRR_TX_ALTERNATE \
         SRR_TX_DBM SRR_START_CHANNEL SRR_SCAN SRR_SCAN_MS SRR_BUSY_DBM \
         SRR_TX_CARD SRR_TX_MODE SRR_DIAG_STATS SRR_DIAG_STATS_MS \
         SRR_ACK_SWEEP_US SRR_TX_SWEEP_HZ SRR_TX_SWEEP_STEP_HZ; do
	v="${!k:-}"
	# single-quoted so brace lists like SRR_ACK_SWEEP_US='{1800,2200}' survive the shell
	[ -n "${v}" ] && APP_DEFS+=" -D${k}='${v}'"
done

if [ "${CLEAN:-0}" = "1" ]; then
	rm -rf build
fi
# The .syscfg feeds the radio config; make tracks it, but force regeneration
# if a PHY knob was touched so stale generated files are never linked.
if [ -n "${SRR_SYNC:-}${SRR_WHITENING:-}" ]; then
	rm -rf build/syscfg
fi

echo "SDK=${TI_SDK_DIR}"
echo "GCC=${GCC_ARMCOMPILER}"
echo "PHY: sync=$(grep -oE 'syncWord\s*=\s*[^;]+' "${RADIO_SYSCFG}" | sed 's/.*= *//')" \
     "whitening=$(grep -oE 'whitening\s*=\s*[^;]+' "${RADIO_SYSCFG}" | sed 's/.*= *//')"
echo "APP_DEFS:${APP_DEFS:- (defaults)}"

make -j"$(nproc)" TI_SDK_DIR="${TI_SDK_DIR}" SYSCONFIG_TOOL="${SYSCONFIG_TOOL}" \
     GCC_ARMCOMPILER="${GCC_ARMCOMPILER}" APP_DEFS="${APP_DEFS}" "$@"

echo
echo "built: build/srr_cc2340.out  build/srr_cc2340.hex"
echo "next:  ./flash.sh   then   ./console.sh"
