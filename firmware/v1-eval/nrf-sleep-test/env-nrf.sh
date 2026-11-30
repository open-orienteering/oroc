# SPDX-License-Identifier: Apache-2.0
# Source this file before using west / Zephyr with Nordic's bundled toolchain on Linux.
#
#   export NCS_ROOT=~/ncs/v3.2.1   # optional if under ~/ncs/v*
#   export ZEPHYR_SDK_INSTALL_DIR=...  # optional; else ~/ncs/toolchains/*/opt/zephyr-sdk
#   source /path/to/code/nrf/env-nrf.sh
#   source "$NCS_ROOT/zephyr/zephyr-env.sh"
#   west --version
#
# The bundled Python 3.12 lives under the toolchain root; without LD_LIBRARY_PATH,
# /usr/bin/env python3.12 fails with "libpython3.12.so.1.0: cannot open shared object file".
#
# ~/.nrfutil/ is nrfutil user data (cache, etc.), not the executable. The CLI from
# Toolchain Manager is under <toolchain>/nrfutil/bin plus plugins in nrfutil/home/bin.

# nrfutil-device searches ~/.nrfutil/lib/nrfutil-device/plugin-probe-worker (and
# nrfutil/home/bin/). Toolchain Manager only installs the worker under
# nrfutil/home/lib/nrfutil-device/ — link it into ~/.nrfutil so flash works.
env_nrf__ensure_probe_worker_symlink() {
	local tc_root="${1:?}"
	local src="${tc_root}/nrfutil/home/lib/nrfutil-device/plugin-probe-worker"
	local dst_dir="${HOME}/.nrfutil/lib/nrfutil-device"
	local dst="${dst_dir}/plugin-probe-worker"

	[ -x "${src}" ] || return 0

	mkdir -p "${dst_dir}"

	if [ -e "${dst}" ] && [ ! -L "${dst}" ]; then
		return 0
	fi

	if [ -L "${dst}" ]; then
		if [ "$(readlink -f "${dst}" 2>/dev/null)" = "$(readlink -f "${src}" 2>/dev/null)" ]; then
			return 0
		fi
		rm -f "${dst}"
	fi

	if [ ! -e "${dst}" ]; then
		ln -s "${src}" "${dst}" 2>/dev/null || true
	fi

	# Also satisfy lookup beside nrfutil-device in home/bin/ when that dir is writable.
	local bin_link="${tc_root}/nrfutil/home/bin/plugin-probe-worker"
	if [ -w "${tc_root}/nrfutil/home/bin" ] 2>/dev/null && [ ! -e "${bin_link}" ]; then
		ln -sf "../lib/nrfutil-device/plugin-probe-worker" "${bin_link}" 2>/dev/null || true
	fi
}

env_nrf__detect_zephyr_sdk() {
	if [ -n "${ZEPHYR_SDK_INSTALL_DIR:-}" ]; then
		return 0
	fi
	local d
	# Newest toolchain dir first (mtime), then any match
	while IFS= read -r d; do
		[ -d "${d}" ] || continue
		ZEPHYR_SDK_INSTALL_DIR="$(cd "${d}" && pwd)"
		export ZEPHYR_SDK_INSTALL_DIR
		return 0
	done < <(ls -dt "${HOME}"/ncs/toolchains/*/opt/zephyr-sdk 2>/dev/null)
	return 1
}

env_nrf__setup() {
	env_nrf__detect_zephyr_sdk || true
	if [ -z "${ZEPHYR_SDK_INSTALL_DIR:-}" ]; then
		echo "env-nrf.sh: set ZEPHYR_SDK_INSTALL_DIR or install NCS under ~/ncs/toolchains/<id>/opt/zephyr-sdk" >&2
		return 1
	fi
	if [ ! -d "${ZEPHYR_SDK_INSTALL_DIR}" ]; then
		echo "env-nrf.sh: ZEPHYR_SDK_INSTALL_DIR is not a directory: ${ZEPHYR_SDK_INSTALL_DIR}" >&2
		return 1
	fi

	# .../toolchains/<id>/opt/zephyr-sdk -> toolchain root is parent of "opt"
	local tc_root
	tc_root="$(cd "$(dirname "${ZEPHYR_SDK_INSTALL_DIR}")/.." && pwd)"
	local libdir="${tc_root}/usr/local/lib"
	local bindir="${tc_root}/usr/local/bin"
	# Nordic Toolchain Manager ships nrfutil here (not in usr/local/bin).
	# Main CLI is nrfutil/bin/nrfutil; subcommands (e.g. device) live in nrfutil/home/bin/.
	local nrfutil_bin="${tc_root}/nrfutil/bin"
	local nrfutil_home_bin="${tc_root}/nrfutil/home/bin"

	if [ -f "${libdir}/libpython3.12.so.1.0" ] || [ -f "${libdir}/libpython3.12.so" ]; then
		export LD_LIBRARY_PATH="${libdir}${LD_LIBRARY_PATH:+:${LD_LIBRARY_PATH}}"
	fi
	if [ -d "${bindir}" ]; then
		export PATH="${bindir}:${PATH}"
	fi
	if [ -x "${nrfutil_bin}/nrfutil" ]; then
		if [ -d "${nrfutil_home_bin}" ]; then
			export PATH="${nrfutil_bin}:${nrfutil_home_bin}:${PATH}"
		else
			export PATH="${nrfutil_bin}:${PATH}"
		fi
		env_nrf__ensure_probe_worker_symlink "${tc_root}"
	fi
}

env_nrf__setup
