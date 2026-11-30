#!/usr/bin/env bash
# Install host tools for the BG22 SRR bring-up. Everything lands under
# ~/silabs (override with SILABS_HOME) and ~/.silabs (SLT's own store).
#
# What gets installed (all verified 2026-09-21 on Ubuntu 22.04):
#   - pyOCD (pip --user) + Silabs EFR32BG22 CMSIS-Pack   -> DP/DCI tools (host/*.py)
#   - pylink-square (pip, pulled in by pyOCD)             -> RTT console
#   - Silicon Labs Tool (slt-cli)                         -> installs the rest:
#       slc-cli 6.x (+ Java 21, Python 3.10), gcc-arm-none-eabi 14.2,
#       cmake, ninja, Simplicity Commander
#   - Simplicity SDK (git clone, tag SDK_TAG, ~1 GB with LFS)
#
# SEGGER J-Link software is assumed present (/opt/SEGGER/JLink); it is what
# flash.sh uses.
#
# Usage:
#   ./tools/setup-env.sh              # everything
#   SKIP_SDK=1 ./tools/setup-env.sh   # tools only
#   source ~/silabs/env.sh

set -euo pipefail

HERE="$(cd "$(dirname "$0")/.." && pwd)"
SILABS_HOME="${SILABS_HOME:-${HOME}/silabs}"
SDK_TAG="${SDK_TAG:-v2025.6.2}"
SLT_VERSION="${SLT_VERSION:-1.2.1}"
PYOCD_TARGET="${PYOCD_TARGET:-EFR32BG22C224F512GM32}"

mkdir -p "${SILABS_HOME}/bin" "${SILABS_HOME}/src" "${SILABS_HOME}/slt"
log() { printf 'setup-env: %s\n' "$*" >&2; }

# ---------------------------------------------------------------- pyOCD
install_pyocd() {
	if ! command -v pyocd >/dev/null 2>&1; then
		log "installing pyocd (pip --user)"
		python3 -m pip install --user 'pyocd>=0.36'
		export PATH="${HOME}/.local/bin:${PATH}"
	fi
	log "pyocd $(pyocd --version); installing CMSIS-Pack for ${PYOCD_TARGET}"
	pyocd pack update >/dev/null 2>&1 || true
	pyocd pack install "${PYOCD_TARGET}" || log "WARNING: pack install failed (network?)"
	python3 -c 'import pylink' 2>/dev/null || python3 -m pip install --user pylink-square
}

# ---------------------------------------------------------------- SLT + tools
install_slt() {
	local slt="${SILABS_HOME}/slt/slt"
	if [ ! -x "${slt}" ]; then
		local url="https://www.silabs.com/documents/public/software/slt-cli-${SLT_VERSION}-linux-x64.zip"
		log "downloading SLT-CLI ${SLT_VERSION}"
		curl -L --fail -o "${SILABS_HOME}/slt/slt.zip" "${url}"
		(cd "${SILABS_HOME}/slt" && unzip -o -q slt.zip && rm -f slt.zip)
	fi
	"${slt}" update --self >/dev/null 2>&1 || true
	log "$("${slt}" --version 2>&1 | tail -1)"

	cat >"${SILABS_HOME}/pkg.slt" <<'EOF'
version = "0"
[dependency]
slc-cli = "~"
gcc-arm-none-eabi = "~"
cmake = "~"
ninja = "~"
commander = "~"
EOF
	log "slt install (slc-cli, gcc, cmake, ninja, commander) — a few hundred MB"
	(cd "${SILABS_HOME}" && "${slt}" install)
}

# ---------------------------------------------------------------- SDK
install_sdk() {
	local sdk="${SILABS_HOME}/src/simplicity_sdk"
	if [ "${SKIP_SDK:-0}" = "1" ]; then
		log "SKIP_SDK=1 — not cloning Simplicity SDK"
		return 0
	fi
	if [ -d "${sdk}/.git" ]; then
		log "Simplicity SDK present at ${sdk} ($(git -C "${sdk}" describe --tags 2>/dev/null || echo '?'))"
	else
		log "cloning Simplicity SDK ${SDK_TAG} (~1 GB incl. LFS)"
		git clone --depth 1 --branch "${SDK_TAG}" https://github.com/SiliconLabs/simplicity_sdk.git "${sdk}"
	fi
	echo "${sdk}" >"${SILABS_HOME}/sdk.path"

	local slc
	slc="$(ls -d "${HOME}"/.silabs/slt/installs/archive/slc-cli-*/slc_cli/slc 2>/dev/null | sort -V | tail -1 || true)"
	if [ -n "${slc}" ]; then
		"${slc}" signature trust --sdk "${sdk}" >/dev/null 2>&1 || true
		local gcc
		gcc="$(find "${HOME}/.silabs/slt/installs/conan/p" -path '*/bin/arm-none-eabi-gcc' -type f | head -1 || true)"
		[ -n "${gcc}" ] && "${slc}" configuration --sdk "${sdk}" --gcc-toolchain "$(dirname "$(dirname "${gcc}")")" >/dev/null 2>&1 || true
	fi
}

# ---------------------------------------------------------------- env.sh
write_env() {
	local slc_dir gcc_dir cmd_dir
	slc_dir="$(ls -d "${HOME}"/.silabs/slt/installs/archive/slc-cli-*/slc_cli 2>/dev/null | sort -V | tail -1 || true)"
	gcc_dir="$(dirname "$(find "${HOME}/.silabs/slt/installs/conan/p" -path '*/bin/arm-none-eabi-gcc' -type f | head -1 || echo /nonexistent/bin/x)")"
	cmd_dir="$(ls -d "${HOME}"/.silabs/slt/installs/archive/commander 2>/dev/null | head -1 || true)"
	cat >"${SILABS_HOME}/env.sh" <<EOF
# Source this file:  source ${SILABS_HOME}/env.sh
export SILABS_HOME="${SILABS_HOME}"
export SILABS_SDK="\$(cat "${SILABS_HOME}/sdk.path" 2>/dev/null || echo "${SILABS_HOME}/src/simplicity_sdk")"
export PYOCD_TARGET="${PYOCD_TARGET}"
export PATH="${HOME}/.local/bin:${SILABS_HOME}/slt${slc_dir:+:${slc_dir}}${gcc_dir:+:${gcc_dir}}${cmd_dir:+:${cmd_dir}}:/opt/SEGGER/JLink:\${PATH}"
EOF
	log "wrote ${SILABS_HOME}/env.sh"
}

main() {
	log "SILABS_HOME=${SILABS_HOME}"
	install_pyocd
	install_slt
	install_sdk
	write_env
	log "done. Next:  source ${SILABS_HOME}/env.sh && ${HERE}/tools/probe-check.sh && ${HERE}/build.sh"
}

main "$@"
