#!/usr/bin/env bash
# Install host tools for the oroc_v2 FreeRTOS + TI Clang firmware.
# Everything lands under ~/ti (override with TI_HOME).
#
#   - SimpleLink Low Power F3 SDK (git, tag TI_SDK_TAG) + cc23x0r5 libs for ticlang
#   - SysConfig standalone CLI
#   - TI Arm Clang 4.0.4.LTS (tiarmclang)
#   - cc2340-bsl (UART ROM bootloader host)
#   - pylink-square / pyserial / intelhex / bleak (BLE terminal)
#
# Usage:
#   ./tools/setup-env.sh
#   SKIP_SDK=1 ./tools/setup-env.sh
#   SKIP_TICLANG=1 ./tools/setup-env.sh
set -euo pipefail
HERE="$(cd "$(dirname "$0")/.." && pwd)"
# shellcheck source=env.sh
source "${HERE}/tools/env.sh"
mkdir -p "${TI_HOME}/dl"
log() { printf 'setup-env: %s\n' "$*" >&2; }

# ---------------------------------------------------------------- python bits
python3 -c 'import pylink' 2>/dev/null || { log "pip install pylink-square"; python3 -m pip install --user pylink-square; }
python3 -c 'import serial' 2>/dev/null || { log "pip install pyserial"; python3 -m pip install --user pyserial; }
python3 -c 'import intelhex' 2>/dev/null || { log "pip install intelhex"; python3 -m pip install --user intelhex; }
python3 -c 'import bleak' 2>/dev/null || { log "pip install bleak"; python3 -m pip install --user bleak; }
if [ ! -x "${CMAKE_BIN}" ] && ! command -v cmake >/dev/null 2>&1; then
	log "pip install cmake (needed to build the SDK libraries)"
	python3 -m pip install --user cmake
	CMAKE_BIN="${HOME}/.local/bin/cmake"
fi
[ -x "${CMAKE_BIN}" ] || CMAKE_BIN="$(command -v cmake)"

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

# ---------------------------------------------------------------- TI Arm Clang
if [ "${SKIP_TICLANG:-0}" != "1" ]; then
	if [ ! -x "${TICLANG_ARMCOMPILER}/bin/tiarmclang" ]; then
		run="ti_cgt_armllvm_${TICLANG_VERSION}_linux-x64_installer.bin"
		url="https://dr-download.ti.com/software-development/ide-configuration-compiler-or-debugger/MD-ayxs93eZNN/${TICLANG_VERSION}/${run}"
		if [ ! -f "${TI_HOME}/dl/${run}" ]; then
			log "downloading TI Arm Clang ${TICLANG_VERSION} (~230 MB)"
			curl -L --fail -o "${TI_HOME}/dl/${run}" "${url}"
		fi
		chmod +x "${TI_HOME}/dl/${run}"
		# Installer creates ${prefix}/ti-cgt-armllvm_${VER}/ — prefix must be TI_HOME.
		log "installing TI Arm Clang under ${TI_HOME}"
		"${TI_HOME}/dl/${run}" --mode unattended --prefix "${TI_HOME}"
		TICLANG_ARMCOMPILER="${TI_HOME}/ti-cgt-armllvm_${TICLANG_VERSION}"
		export TICLANG_ARMCOMPILER
	fi
	log "tiarmclang: $("${TICLANG_ARMCOMPILER}/bin/tiarmclang" --version | head -1)"
fi

# ---------------------------------------------------------------- cc2340-bsl
if [ ! -f "${CC2340_BSL}" ]; then
	log "cloning cc2340-bsl"
	git clone --depth 1 https://github.com/Shuyang-z/cc2340-bsl.git "${TI_HOME}/cc2340-bsl"
fi
log "cc2340-bsl: ${CC2340_BSL}"

# ---------------------------------------------------------------- SDK + ticlang libs
if [ "${SKIP_SDK:-0}" = "1" ]; then
	log "SKIP_SDK=1 - not touching the SDK"
else
	if [ ! -f "${TI_SDK_DIR}/imports.mak" ]; then
		log "cloning SimpleLink Low Power F3 SDK ${TI_SDK_TAG}"
		git clone --depth 1 --branch "${TI_SDK_TAG}" \
			https://github.com/TexasInstruments/simplelink-lowpower-f3-sdk.git "${TI_SDK_DIR}"
	fi
	if [ ! -f "${TI_SDK_DIR}/source/ti/drivers/rcl/lib/ticlang/m0p/rcl_cc23x0r5.a" ]; then
		log "building SDK libraries for cc23x0r5 with ticlang (a few minutes)"
		export TICLANG_ARMCOMPILER
		# Keep GCC empty so this build tree is ticlang-only.
		export GCC_ARMCOMPILER=
		export IAR_ARMCOMPILER=
		# CMake ≥3.27 errors on INTERFACE include paths under the source tree
		# in drivers/secure (mbedtls/tfm). CC2340R5 does not need that target —
		# comment it out for the configure step (idempotent).
		if grep -q '^add_subdirectory(source/ti/drivers/secure)' "${TI_SDK_DIR}/CMakeLists.txt"; then
			sed -i 's|^add_subdirectory(source/ti/drivers/secure)|# add_subdirectory(source/ti/drivers/secure)  # skipped: not needed for CC2340R5|' \
				"${TI_SDK_DIR}/CMakeLists.txt"
		fi
		rm -rf "${TI_SDK_DIR}/build/ticlang"
		(cd "${TI_SDK_DIR}" && \
			"${CMAKE_BIN}" -G "Unix Makefiles" . -B build/ticlang && \
			"${CMAKE_BIN}" --build build/ticlang -j"$(nproc)" --target \
				driverlib_cc23x0r5 drivers_cc23x0r5 rcl_cc23x0r5 log_cc23x0r5)
		# cmake --install wants every target (incl. nortos); copy the ones we built.
		B="${TI_SDK_DIR}/build/ticlang"
		mkdir -p "${TI_SDK_DIR}/source/ti/drivers/rcl/lib/ticlang/m0p" \
		         "${TI_SDK_DIR}/source/ti/drivers/lib/ticlang/m0p" \
		         "${TI_SDK_DIR}/source/ti/devices/cc23x0r5/driverlib/lib/ticlang" \
		         "${TI_SDK_DIR}/source/ti/log/lib/ticlang/m0p"
		cp -f "${B}/source/ti/drivers/rcl/lib/ticlang/m0p/rcl_cc23x0r5/rcl_cc23x0r5.a" \
			"${TI_SDK_DIR}/source/ti/drivers/rcl/lib/ticlang/m0p/"
		cp -f "${B}/source/ti/drivers/lib/ticlang/m0p/drivers_cc23x0r5/drivers_cc23x0r5.a" \
			"${TI_SDK_DIR}/source/ti/drivers/lib/ticlang/m0p/"
		cp -f "${B}/source/ti/devices/cc23x0r5/lib/ticlang/m0p/driverlib/driverlib.a" \
			"${TI_SDK_DIR}/source/ti/devices/cc23x0r5/driverlib/lib/ticlang/"
		cp -f "${B}/source/ti/log/lib/ticlang/m0p/log_cc23x0r5/log_cc23x0r5.a" \
			"${TI_SDK_DIR}/source/ti/log/lib/ticlang/m0p/"
		[ -f "${TI_SDK_DIR}/source/ti/drivers/rcl/lib/ticlang/m0p/rcl_cc23x0r5.a" ] || \
			{ log "SDK ticlang library build failed"; exit 1; }
	fi
	log "sdk: ${TI_SDK_DIR}"
fi

# ---------------------------------------------------------------- J-Link
if [ -x "${JLINK_DIR}/JLinkExe" ]; then
	log "jlink: found ${JLINK_DIR}/JLinkExe"
else
	log "WARNING: ${JLINK_DIR}/JLinkExe not found - needed for JLINK=1 ./flash.sh and RTT console"
fi

cat <<EOF

setup-env: done.
  TI_SDK_DIR=${TI_SDK_DIR}
  SYSCONFIG_TOOL=${SYSCONFIG_TOOL}
  TICLANG_ARMCOMPILER=${TICLANG_ARMCOMPILER}
  CC2340_BSL=${CC2340_BSL}
Next: ./build.sh && ./flash.sh && ./console.sh
EOF
