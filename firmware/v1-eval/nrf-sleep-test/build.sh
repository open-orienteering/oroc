#!/usr/bin/env bash
# Build this app with nRF Connect SDK + Zephyr (west).
#
#   ./build.sh                                # default: nrf9160dk/nrf9160 (secure)
#   BOARD=nrf9160dk/nrf9160/ns ./build.sh     # non-secure with TF-M
#
# Optional: export NCS_ROOT / ZEPHYR_SDK_INSTALL_DIR if NCS is not under ~/ncs/
#
# Flash: ./flash.sh (see flash.sh for probes / multi-device)
#
# NCS_ROOT / ZEPHYR_SDK_INSTALL_DIR are optional if NCS lives under ~/ncs/ (auto-detected).

set -euo pipefail
HERE="$(cd "$(dirname "$0")" && pwd)"
NRF_SCRIPT_DIR="${HERE}"
# shellcheck source=/dev/null
source "${HERE}/setup-ncs-env.sh"

# Keep artifacts under this repo (west defaults to ./build under cwd, which was $NCS_ROOT).
# Default to the secure-only build target. The non-secure target (TF-M) requires
# a working sys_poweroff path through TF-M, which isn't shipped for nRF91 in
# NCS 3.2 by default. Secure-only is fine for development and runs the same
# Zephyr application directly.
BOARD="${BOARD:-nrf9160dk/nrf9160}"
echo "build.sh: BOARD=${BOARD}" >&2
cd "${NCS_ROOT}"
west build -b "${BOARD}" -p always -d "${HERE}/build" "${HERE}"
