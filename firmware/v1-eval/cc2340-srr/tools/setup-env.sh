#!/usr/bin/env bash
# Install host tools for the CC2340R5 SRR bring-up. Everything lands under
# ~/ti (override with TI_HOME). Verified 2026-10-05 on Ubuntu 22.04.
#
#   - SimpleLink Low Power F3 SDK (git clone of TI's GitHub mirror, tag
#     TI_SDK_TAG, ~600 MB) and its cc23x0r5 libraries built with GCC
#   - SysConfig standalone CLI (TI installer, unattended)
#   - Arm GNU toolchain: reused if arm-none-eabi-gcc is already available
#     (PATH or the Silicon Labs slt store), otherwise downloaded to
#     ~/ti/arm-gnu-toolchain
#   - cmake (pip --user) if missing - needed once to build the SDK libraries
#   - pylink-square (pip --user) for the RTT console
#
# SEGGER J-Link software is assumed present (/opt/SEGGER/JLink, V7.9x or
# newer knows "CC2340R5"); flash.sh and console.sh use it.
#
# Usage:
#   ./tools/setup-env.sh              # everything
#   SKIP_SDK=1 ./tools/setup-env.sh   # tools only
set -euo pipefail
HERE="$(cd "$(dirname "$0")/.." && pwd)"
# shellcheck source=env.sh
source "${HERE}/tools/env.sh"
mkdir -p "${TI_HOME}/dl"
log() { printf 'setup-env: %s\n' "$*" >&2; }

# ---------------------------------------------------------------- python bits
python3 -c 'import pylink' 2>/dev/null || { log "pip install pylink-square"; python3 -m pip install --user pylink-square; }
python3 -c 'import serial' 2>/dev/null || { log "pip install pyserial"; python3 -m pip install --user pyserial; }
if [ ! -x "${CMAKE_BIN}" ] && ! command -v cmake >/dev/null 2>&1; then
	log "pip install cmake (needed to build the SDK libraries)"
	python3 -m pip install --user cmake
	CMAKE_BIN="${HOME}/.local/bin/cmake"
fi
[ -x "${CMAKE_BIN}" ] || CMAKE_BIN="$(command -v cmake)"

# ---------------------------------------------------------------- toolchain
if [ -z "${GCC_ARMCOMPILER:-}" ] || [ ! -x "${GCC_ARMCOMPILER}/bin/arm-none-eabi-gcc" ]; then
	GCC_ARMCOMPILER="${TI_HOME}/arm-gnu-toolchain"
	if [ ! -x "${GCC_ARMCOMPILER}/bin/arm-none-eabi-gcc" ]; then
		ver="13.3.rel1"
		url="https://developer.arm.com/-/media/Files/downloads/gnu/${ver}/binrel/arm-gnu-toolchain-${ver}-x86_64-arm-none-eabi.tar.xz"
		log "downloading Arm GNU toolchain ${ver}"
		curl -L --fail -o "${TI_HOME}/dl/gcc.tar.xz" "${url}"
		mkdir -p "${GCC_ARMCOMPILER}"
		tar -xJf "${TI_HOME}/dl/gcc.tar.xz" -C "${GCC_ARMCOMPILER}" --strip-components=1
		rm -f "${TI_HOME}/dl/gcc.tar.xz"
	fi
fi
log "gcc: $("${GCC_ARMCOMPILER}/bin/arm-none-eabi-gcc" --version | head -1)"

# ---------------------------------------------------------------- SysConfig
if [ ! -x "${SYSCONFIG_TOOL}" ]; then
	run="sysconfig-${SYSCONFIG_VERSION}_${SYSCONFIG_BUILD}-setup.run"
	url="https://dr-download.ti.com/software-development/ide-configuration-compiler-or-debugger/MD-nsUM6f7Vvb/${SYSCONFIG_VERSION}.${SYSCONFIG_BUILD}/${run}"
	log "downloading SysConfig ${SYSCONFIG_VERSION} (~170 MB)"
	curl -L --fail -o "${TI_HOME}/dl/${run}" "${url}"
	chmod +x "${TI_HOME}/dl/${run}"
	"${TI_HOME}/dl/${run}" --mode unattended --prefix "${SYSCONFIG_DIR}"
	rm -f "${TI_HOME}/dl/${run}"
fi
log "sysconfig: ${SYSCONFIG_TOOL}"

# ---------------------------------------------------------------- SDK
if [ "${SKIP_SDK:-0}" = "1" ]; then
	log "SKIP_SDK=1 - not touching the SDK"
else
	if [ ! -f "${TI_SDK_DIR}/imports.mak" ]; then
		log "cloning SimpleLink Low Power F3 SDK ${TI_SDK_TAG}"
		git clone --depth 1 --branch "${TI_SDK_TAG}" \
			https://github.com/TexasInstruments/simplelink-lowpower-f3-sdk.git "${TI_SDK_DIR}"
	fi
	if [ ! -f "${TI_SDK_DIR}/source/ti/drivers/rcl/lib/gcc/m0p/rcl_cc23x0r5.a" ]; then
		# The SDK ships without prebuilt libraries. Only the cc23x0r5 targets are
		# built; the full `make` also builds cc23x1r10 which fails on the GitHub
		# distribution (missing lrf_overhead.h) and is not needed here.
		log "building SDK libraries for cc23x0r5 with GCC (a few minutes)"
		export GCC_ARMCOMPILER
		(cd "${TI_SDK_DIR}" && \
			"${CMAKE_BIN}" -G "Unix Makefiles" . -B build/gcc >/dev/null && \
			"${CMAKE_BIN}" --build build/gcc -j"$(nproc)" --target \
				driverlib_cc23x0r5 drivers_cc23x0r5 rcl_cc23x0r5 nortos_cc23x0r5 log_cc23x0r5 && \
			{ "${CMAKE_BIN}" --install build/gcc >/dev/null 2>&1 || true; })
		[ -f "${TI_SDK_DIR}/source/ti/drivers/rcl/lib/gcc/m0p/rcl_cc23x0r5.a" ] || \
			{ log "SDK library build failed"; exit 1; }
	fi
	log "sdk: ${TI_SDK_DIR}"
fi

# ---------------------------------------------------------------- J-Link
if [ -x "${JLINK_DIR}/JLinkExe" ]; then
	log "jlink: $("${JLINK_DIR}/JLinkExe" -nogui 1 -CommandFile /dev/null </dev/null 2>&1 | grep -m1 'Commander V' || echo found)"
else
	log "WARNING: ${JLINK_DIR}/JLinkExe not found - install SEGGER J-Link software for flash.sh/console.sh"
fi

cat <<EOF

setup-env: done.
  TI_SDK_DIR=${TI_SDK_DIR}
  SYSCONFIG_TOOL=${SYSCONFIG_TOOL}
  GCC_ARMCOMPILER=${GCC_ARMCOMPILER}
Next: ./build.sh && ./flash.sh && ./console.sh
EOF
