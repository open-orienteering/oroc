#!/usr/bin/env bash
# Resolve tool locations for the oroc_v2 FreeRTOS + TI Clang firmware.
# Sourced by build.sh, flash.sh, console.sh and tools/setup-env.sh.

TI_HOME="${TI_HOME:-${HOME}/ti}"
TI_SDK_DIR="${TI_SDK_DIR:-${TI_HOME}/simplelink-lowpower-f3-sdk}"
TI_SDK_TAG="${TI_SDK_TAG:-lpf3-9.21.00.36_LTS}"

SYSCONFIG_VERSION="${SYSCONFIG_VERSION:-1.26.3}"
SYSCONFIG_BUILD="${SYSCONFIG_BUILD:-4558}"
SYSCONFIG_DIR="${SYSCONFIG_DIR:-${TI_HOME}/sysconfig_${SYSCONFIG_VERSION}}"
SYSCONFIG_TOOL="${SYSCONFIG_TOOL:-${SYSCONFIG_DIR}/sysconfig_cli.sh}"

TICLANG_VERSION="${TICLANG_VERSION:-4.0.4.LTS}"
# Installer --prefix=${TI_HOME} creates ${TI_HOME}/ti-cgt-armllvm_${VER}/.
# A nested path is accepted if the user pointed --prefix at the version dir.
if [ -z "${TICLANG_ARMCOMPILER:-}" ]; then
	if [ -x "${TI_HOME}/ti-cgt-armllvm_${TICLANG_VERSION}/bin/tiarmclang" ]; then
		TICLANG_ARMCOMPILER="${TI_HOME}/ti-cgt-armllvm_${TICLANG_VERSION}"
	elif [ -x "${TI_HOME}/ti-cgt-armllvm_${TICLANG_VERSION}/ti-cgt-armllvm_${TICLANG_VERSION}/bin/tiarmclang" ]; then
		TICLANG_ARMCOMPILER="${TI_HOME}/ti-cgt-armllvm_${TICLANG_VERSION}/ti-cgt-armllvm_${TICLANG_VERSION}"
	else
		TICLANG_ARMCOMPILER="${TI_HOME}/ti-cgt-armllvm_${TICLANG_VERSION}"
	fi
fi

CC2340_BSL="${CC2340_BSL:-${TI_HOME}/cc2340-bsl/cc2340-bsl.py}"

CMAKE_BIN="${CMAKE_BIN:-$(command -v cmake || echo "${HOME}/.local/bin/cmake")}"
JLINK_DIR="${JLINK_DIR:-/opt/SEGGER/JLink}"
JLINK_DEVICE="${JLINK_DEVICE:-CC2340R5}"

export TI_HOME TI_SDK_DIR TI_SDK_TAG SYSCONFIG_VERSION SYSCONFIG_BUILD SYSCONFIG_DIR \
       SYSCONFIG_TOOL TICLANG_VERSION TICLANG_ARMCOMPILER CC2340_BSL \
       CMAKE_BIN JLINK_DIR JLINK_DEVICE

env_check() {
	local ok=0
	[ -f "${TI_SDK_DIR}/imports.mak" ] || { echo "missing SDK: ${TI_SDK_DIR} (run tools/setup-env.sh)" >&2; ok=1; }
	[ -x "${SYSCONFIG_TOOL}" ] || { echo "missing SysConfig: ${SYSCONFIG_TOOL} (run tools/setup-env.sh)" >&2; ok=1; }
	[ -x "${TICLANG_ARMCOMPILER}/bin/tiarmclang" ] || { echo "missing tiarmclang: ${TICLANG_ARMCOMPILER} (run tools/setup-env.sh)" >&2; ok=1; }
	[ -f "${TI_SDK_DIR}/source/ti/drivers/rcl/lib/ticlang/m0p/rcl_cc23x0r5.a" ] || \
		{ echo "SDK ticlang libraries not built (run tools/setup-env.sh)" >&2; ok=1; }
	[ -f "${TI_SDK_DIR}/source/third_party/freertos/include/FreeRTOS.h" ] || \
		{ echo "FreeRTOS sources missing in SDK" >&2; ok=1; }
	return ${ok}
}
