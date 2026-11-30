# SPDX-License-Identifier: Apache-2.0
# Shared by build.sh / flash.sh — source after setting script directory.
#
# Usage (from another bash script):
#   NRF_SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
#   # shellcheck source=/dev/null
#   source "${NRF_SCRIPT_DIR}/setup-ncs-env.sh"

if [ -z "${NRF_SCRIPT_DIR:-}" ]; then
	echo "setup-ncs-env.sh: set NRF_SCRIPT_DIR to this directory (code/nrf) before sourcing." >&2
	return 1 2>/dev/null || exit 1
fi

detect_ncs_root() {
	if [ -n "${NCS_ROOT:-}" ] && [ -f "${NCS_ROOT}/zephyr/zephyr-env.sh" ]; then
		NCS_ROOT="$(cd "${NCS_ROOT}" && pwd)"
		export NCS_ROOT
		return 0
	fi
	local cand
	for cand in "${HOME}/ncs/current" "${HOME}/ncs/latest"; do
		if [ -f "${cand}/zephyr/zephyr-env.sh" ]; then
			NCS_ROOT="$(cd "${cand}" && pwd)"
			export NCS_ROOT
			return 0
		fi
	done
	while IFS= read -r cand; do
		if [ -f "${cand}/zephyr/zephyr-env.sh" ]; then
			NCS_ROOT="$(cd "${cand}" && pwd)"
			export NCS_ROOT
			return 0
		fi
	done < <(ls -d "${HOME}"/ncs/v* 2>/dev/null | sort -Vr)
	return 1
}

if ! detect_ncs_root; then
	echo "Could not find nRF Connect SDK (zephyr/zephyr-env.sh). Set NCS_ROOT or use ~/ncs/v*." >&2
	return 1 2>/dev/null || exit 1
fi

# shellcheck source=/dev/null
source "${NRF_SCRIPT_DIR}/env-nrf.sh"
# shellcheck source=/dev/null
source "${NCS_ROOT}/zephyr/zephyr-env.sh"

if ! command -v west >/dev/null 2>&1; then
	echo "west not found. See env-nrf.sh (LD_LIBRARY_PATH + toolchain bin)." >&2
	return 1 2>/dev/null || exit 1
fi
