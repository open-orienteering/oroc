#!/usr/bin/env bash
# Resolve tool locations for the CC2340R5 SRR project. Sourced by build.sh,
# flash.sh, console.sh and tools/setup-env.sh. Every variable can be
# pre-set in the environment to override the defaults below.

TI_HOME="${TI_HOME:-${HOME}/ti}"
TI_SDK_DIR="${TI_SDK_DIR:-${TI_HOME}/simplelink-lowpower-f3-sdk}"
TI_SDK_TAG="${TI_SDK_TAG:-lpf3-9.21.00.36_LTS}"

SYSCONFIG_VERSION="${SYSCONFIG_VERSION:-1.26.3}"
SYSCONFIG_BUILD="${SYSCONFIG_BUILD:-4558}"
SYSCONFIG_DIR="${SYSCONFIG_DIR:-${TI_HOME}/sysconfig_${SYSCONFIG_VERSION}}"
SYSCONFIG_TOOL="${SYSCONFIG_TOOL:-${SYSCONFIG_DIR}/sysconfig_cli.sh}"

# Arm GNU toolchain root (directory containing bin/arm-none-eabi-gcc).
if [ -z "${GCC_ARMCOMPILER:-}" ]; then
	if [ -x "${TI_HOME}/arm-gnu-toolchain/bin/arm-none-eabi-gcc" ]; then
		GCC_ARMCOMPILER="${TI_HOME}/arm-gnu-toolchain"
	elif command -v arm-none-eabi-gcc >/dev/null 2>&1; then
		GCC_ARMCOMPILER="$(cd "$(dirname "$(command -v arm-none-eabi-gcc)")/.." && pwd)"
	else
		# Simplicity SDK (slt) ships one; reuse it if present.
		for d in "${HOME}"/.silabs/slt/installs/conan/p/gcc-*/p; do
			if [ -x "${d}/bin/arm-none-eabi-gcc" ]; then
				GCC_ARMCOMPILER="${d}"
				break
			fi
		done
	fi
fi

CMAKE_BIN="${CMAKE_BIN:-$(command -v cmake || echo "${HOME}/.local/bin/cmake")}"
JLINK_DIR="${JLINK_DIR:-/opt/SEGGER/JLink}"
JLINK_DEVICE="${JLINK_DEVICE:-CC2340R5}"

export TI_HOME TI_SDK_DIR TI_SDK_TAG SYSCONFIG_VERSION SYSCONFIG_BUILD SYSCONFIG_DIR \
       SYSCONFIG_TOOL GCC_ARMCOMPILER CMAKE_BIN JLINK_DIR JLINK_DEVICE

env_check() {
	local ok=0
	[ -f "${TI_SDK_DIR}/imports.mak" ] || { echo "missing SDK: ${TI_SDK_DIR} (run tools/setup-env.sh)" >&2; ok=1; }
	[ -x "${SYSCONFIG_TOOL}" ] || { echo "missing SysConfig: ${SYSCONFIG_TOOL} (run tools/setup-env.sh)" >&2; ok=1; }
	[ -x "${GCC_ARMCOMPILER}/bin/arm-none-eabi-gcc" ] || { echo "missing arm-none-eabi-gcc (run tools/setup-env.sh)" >&2; ok=1; }
	[ -f "${TI_SDK_DIR}/source/ti/drivers/rcl/lib/gcc/m0p/rcl_cc23x0r5.a" ] || \
		{ echo "SDK libraries not built for gcc (run tools/setup-env.sh)" >&2; ok=1; }
	return ${ok}
}
