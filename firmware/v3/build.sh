#!/usr/bin/env bash
# Build the oroc_v3 FreeRTOS firmware.
#
#   ./build.sh
#   CLEAN=1 ./build.sh
#   APP_DEFS='-DOROC_FORCE_RX=1' ./build.sh
#
# Output: build/oroc_fw.out (CCFG CRC patched) and build/oroc_fw.hex
set -euo pipefail
cd "$(dirname "$0")"
# shellcheck source=tools/env.sh
source tools/env.sh
env_check

if [ "${CLEAN:-0}" = "1" ]; then
	rm -rf build
fi

echo "SDK=${TI_SDK_DIR}"
echo "TICLANG=${TICLANG_ARMCOMPILER}"
echo "APP_DEFS:${APP_DEFS:- (none)}"

make -j"$(nproc)" \
	TI_SDK_DIR="${TI_SDK_DIR}" \
	SYSCONFIG_TOOL="${SYSCONFIG_TOOL}" \
	TICLANG_ARMCOMPILER="${TICLANG_ARMCOMPILER}" \
	APP_DEFS="${APP_DEFS:-}" \
	"$@"

echo
echo "built: build/oroc_fw.out  build/oroc_fw.hex"
echo "next:  ./flash.sh   then   ./console.sh"
